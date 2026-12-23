"""Fundos de investimento fora da bolsa (FIF): renda fixa, multimercado, ações e cambial. Tudo da CVM.

A CVM publica a cota de todos os fundos em um arquivo por mês, então não dá para baixar um fundo só. O app baixa o histórico
uma vez, com o aceite do usuário na tela, e guarda as cotas em `data/fundos.db`. Depois relê só os meses que a CVM mudou.

Fundo que paga rendimento ou amortização tem a cota reduzida no dia do pagamento, e a CVM só registra parte dos valores
(Legacy Infraestrutura: 6 de cerca de 25). Sem todos eles o retorno total não existe: esses fundos ficam com aviso.
"""
from __future__ import annotations

import bisect
import calendar
import csv
import io
import json
import math
import os
import re
import sqlite3
import statistics
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile
from array import array
from datetime import date, timedelta

import fii_cvm

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CVM = "https://dados.cvm.gov.br/dados/FI/"
URL_REGISTRO = CVM + "CAD/DADOS/registro_fundo_classe.zip"
URL_EXTRATO = CVM + "DOC/EXTRATO/DADOS/extrato_fi.csv"
URL_MES = CVM + "DOC/INF_DIARIO/DADOS/inf_diario_fi_{am}.zip"
URL_ANO = CVM + "DOC/INF_DIARIO/DADOS/HIST/inf_diario_fi_{ano}.zip"
ANO_INICIAL = 2016        # dez anos de retorno
PRIMEIRO_ANO_MENSAL = 2021   # antes disso a CVM junta o ano em um arquivo
MESES_CONFERIDOS = 12     # a CVM corrige informes de até um ano atrás
VALIDADE_H = 12
MESES_CARTEIRA = 6
POR_PAGINA = 25
DIAS_SEM_COTA = 20        # fundo sem informe há mais tempo que isso sai da ordenação por retorno
SALTO = 0.40              # variação diária acima disso pode ser erro de informe
MIN_COTISTAS = 10         # abaixo disso é fundo de família ou "master", que só recebe dinheiro de outros fundos
TAXA_MAX = 20.0           # há fundo que declara a taxa em reais no campo de percentual

ID = re.compile(r"\d{14}(?:-[A-Z0-9]{1,20})?")
INDICES = {"DI de um dia": "CDI", "Taxa Selic": "CDI", "Ibovespa": "IBOV", "IBrX": "IBXX", "IBrX-50": "IBXL",
           "Índice de Mercado Andima todas NTN-B": "IMAB", "Índice de Mercado Andima NTN-B até 5 anos": "IMAB5",
           "Índice de Mercado Andima NTN-B mais de 5 anos": "IMAB5MAIS", "Índice de Preços ao Consumidor Amplo (IPCA/IBGE)": "IPCA"}
PERIODOS = (("m1", 1), ("m6", 6), ("ytd", None), ("m12", 12), ("m36", 36), ("m60", 60), ("m120", 120))   # coluna, meses
ORDENS = ("nome", "pl", "cotistas", "taxa", "vol12", *(p[0] for p in PERIODOS))

_TRAVA = threading.Lock()
_ESTADO: dict = {"lendo": False, "feito": 0, "total": 0, "etapa": "", "erro": ""}


# ------------------------------------------------------------------ banco
def caminho_banco() -> str:
    return os.environ.get("CARTEIRADA_FUNDOS_DB_PATH") or os.path.join(BASE_DIR, "data", "fundos.db")


def conectar() -> sqlite3.Connection:
    p = caminho_banco()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    conn = sqlite3.connect(p, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS fundo (id INTEGER PRIMARY KEY, chave TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS mes (
            fundo INTEGER NOT NULL, am INTEGER NOT NULL,
            dias INTEGER NOT NULL,          -- um bit por dia do mês com cota
            cotas BLOB NOT NULL,            -- float32, na base do fim do mês
            ini REAL, pl_ini REAL, fim REAL, pl REAL, cotistas INTEGER, captacao REAL, resgate REAL,
            fator REAL NOT NULL,            -- leva as cotas anteriores ao mês para a base do fim dele
            saltos INTEGER NOT NULL, pagos INTEGER NOT NULL,
            PRIMARY KEY (fundo, am)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS arquivo (nome TEXT PRIMARY KEY, marca TEXT, lido_em REAL);
        CREATE TABLE IF NOT EXISTS cadastro (
            chave TEXT PRIMARY KEY, nome TEXT, busca TEXT, classe TEXT, tipo TEXT, publico TEXT, exclusivo INTEGER, previdencia INTEGER,
            fechado INTEGER, taxa REAL, dados TEXT
        );
        CREATE TABLE IF NOT EXISTS resumo (
            chave TEXT PRIMARY KEY, data TEXT, inicio TEXT, cota REAL, pl REAL, cotistas INTEGER, captacao12 REAL, vol12 REAL,
            {', '.join(p[0] + ' REAL' for p in PERIODOS)}, pagou INTEGER, salto INTEGER, parado INTEGER
        );
    """)
    return conn


# ------------------------------------------------------------------ leitura do informe diário
def _divisao(c0: float, pl0: float, c1: float, pl1: float) -> float:
    """Desdobramento ou grupamento de cotas entre dois dias: fator que leva a cota antiga à base nova. 1 = não houve."""
    if min(c0, pl0, c1, pl1) <= 0:
        return 1.0
    r = c1 / c0
    k = round(1 / r) if r < 1 else round(r)
    if k < 2:
        return 1.0
    vezes = k if r < 1 else 1 / k   # quantas cotas novas para cada antiga
    q = (pl1 / c1) / (pl0 / c0)
    return 1 / vezes if abs(r * vezes - 1) < 0.2 and abs(q / vezes - 1) < 0.2 else 1.0


def _pagou(c0: float, pl0: float, c1: float, pl1: float, captacao: float, resgate: float) -> bool:
    """Dinheiro saiu sem cancelar cota, e a cota caiu na mesma medida: rendimento ou amortização, não resgate."""
    parte = resgate / pl0
    return parte > 0.002 and captacao == 0 and abs((pl1 / c1) / (pl0 / c0) - 1) < 1e-5 and abs(c1 / c0 - 1 + parte) < 0.35 * parte


def _salto(c0: float, pl0: float, c1: float, pl1: float, fluxo: float) -> bool:
    """Variação grande demais que não é resultado: alta acima de 40% no dia, ou queda em que o patrimônio não acompanhou a cota."""
    if min(c0, pl0, c1) <= 0:
        return False
    r, esperado = c1 / c0, pl0 * c1 / c0 + fluxo
    return r > 1 + SALTO or (r < 1 - SALTO and (esperado <= 0 or abs(pl1 / esperado - 1) > 0.1))


def resumir_mes(dias: list[tuple]) -> tuple | None:
    """[(dia do mês, cota, patrimônio, captação, resgate, cotistas)] em ordem -> linha da tabela `mes`, sem fundo e mês."""
    dias = [d for d in dias if d[1] > 0]
    # cota que muda mais de 20% e volta no dia seguinte é erro de digitação do administrador, não preço
    dias = [d for a, d, z in zip([None, *dias], dias, [*dias[1:], None]) if not (a and z and abs(d[1] / a[1] - 1) > 0.2 and abs(z[1] / a[1] - 1) < 0.1)]
    if not dias:
        return None
    cotas, fator, saltos, pagos, mascara, ultima = [], 1.0, 0, 0, 0, 1.0
    for i, (dia, c, pl, cap, res, _) in enumerate(dias):
        mascara |= 1 << dia
        if i:
            _, c0, pl0, *_ = dias[i - 1]
            f = _divisao(c0, pl0, c, pl)
            if f != 1.0:
                if abs(f * ultima - 1) < 0.2:   # erro de escala corrigido dias depois: volta exatamente ao que era
                    f = 1 / ultima
                ultima = f
                cotas = [x * f for x in cotas]
                fator *= f
            elif _salto(c0, pl0, c, pl, cap - res):
                saltos += 1
            elif pl0 > 0 and pl > 0 and _pagou(c0, pl0, c, pl, cap, res):
                pagos += 1
        cotas.append(c)
    return (mascara, array("f", cotas).tobytes(), dias[0][1], dias[0][2], dias[-1][1], dias[-1][2], dias[-1][5],
            sum(d[3] for d in dias), sum(d[4] for d in dias), fator, saltos, pagos)


def ler_informe(raw: bytes, ids: dict[str, int]) -> list[tuple]:
    """Linhas de `mes` de um arquivo mensal da CVM, só dos fundos do catálogo. Serve ao formato antigo e ao da Resolução 175."""
    linhas = raw.split(b"\n")
    cab = linhas[0].decode("latin1").strip().split(";")
    ic = next(i for i, c in enumerate(cab) if c.startswith("CNPJ_FUNDO"))
    isub = cab.index("ID_SUBCLASSE") if "ID_SUBCLASSE" in cab else None
    idt, icota, ipl, icap, ires, icot = (cab.index(c) for c in ("DT_COMPTC", "VL_QUOTA", "VL_PATRIM_LIQ", "CAPTC_DIA", "RESG_DIA", "NR_COTST"))
    memo: dict[tuple, int | None] = {}
    grupos: dict[tuple[int, int], list] = {}
    for ln in linhas[1:]:
        p = ln.split(b";")
        if len(p) < len(cab):
            continue
        k = (p[ic], p[isub] if isub is not None else b"")
        if k not in memo:
            cnpj, sub = fii_cvm._digitos(k[0].decode("latin1")).zfill(14), k[1].decode("latin1").strip().upper()
            memo[k] = ids.get(f"{cnpj}-{sub}" if sub else cnpj)
        f = memo[k]
        if f is None:
            continue
        dt = p[idt]
        try:
            v = (int(dt[8:10]), float(p[icota] or 0), float(p[ipl] or 0), float(p[icap] or 0), float(p[ires] or 0), int(float(p[icot] or 0)))
        except ValueError:
            continue
        grupos.setdefault((f, int(dt[:4] + dt[5:7])), []).append(v)
    out = []
    for (f, am), dias in grupos.items():
        unicos = {d[0]: d for d in dias}   # o mesmo dia informado de novo vale pela última linha
        r = resumir_mes([unicos[d] for d in sorted(unicos)])
        if r:
            out.append((f, am, *r))
    return out


# ------------------------------------------------------------------ catálogo
def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").upper()


def _csv(raw: bytes):
    # há nomes com aspas soltas: sem QUOTE_NONE o leitor engole linhas inteiras
    return csv.DictReader(io.StringIO(raw.decode("latin1")), delimiter=";", quoting=csv.QUOTE_NONE)


def nome_curto(nome: str) -> str:
    n = re.sub(r"\s+", " ", nome or "").strip(' "')
    return re.sub(r"[\s,–-]*(DE )?RESP(ONSABILIDADE|ONS|\.)?\s*(LIMITADA|LTDA|LIM)\.?$", "", n, flags=re.I).strip(" -–,") or n


def montar_catalogo(registro: bytes, extrato: bytes) -> list[tuple]:
    """Linhas de `cadastro`: uma por classe em funcionamento, mais uma por subclasse."""
    z = zipfile.ZipFile(io.BytesIO(registro))
    donos = {x["ID_Registro_Fundo"]: x for x in _csv(z.read("registro_fundo.csv"))}
    extr: dict[str, dict] = {}
    for x in _csv(extrato):
        c = fii_cvm._digitos(x.get("CNPJ_FUNDO_CLASSE") or x.get("CNPJ_FUNDO")).zfill(14)
        if c not in extr or (x.get("DT_COMPTC") or "") >= extr[c]["DT_COMPTC"]:
            extr[c] = x
    num = lambda v: float(v) if v not in (None, "") else None  # noqa: E731
    taxa_valida = lambda v: v if v is not None and v <= TAXA_MAX else None  # noqa: E731
    out, por_id = [], {}

    def linha(chave: str, nome: str, c: dict, publico: str, exclusivo: str, forma: str, previdencia: bool, extra: dict) -> tuple:
        x, dono = extr.get(chave[:14]) or {}, donos.get(c["ID_Registro_Fundo"]) or {}
        dados = {"nome": nome, "classe": c["Classificacao"] or None, "tipo": c["Classificacao_Anbima"] or None, "publico": publico or None,
                 "forma": forma or None, "indicador": c["Indicador_Desempenho"] or None, "cotas_de_fundos": c["Classe_Cotas"] == "S",
                 "gestor": dono.get("Gestor") or None, "administrador": dono.get("Administrador") or None, "custodiante": c["Custodiante"] or None,
                 "auditor": c["Auditor"] or None, "constituicao": dono.get("Data_Constituicao") or c["Data_Constituicao"] or None,
                 "situacao": c["Situacao"], **extra}
        if x:
            dados["extrato"] = {"data": x["DT_COMPTC"], "taxa_adm": taxa_valida(num(x.get("TAXA_ADM"))), "tem_performance": x.get("EXISTE_TAXA_PERFM") == "S",
                                "taxa_performance": num(x.get("TAXA_PERFM")), "performance_sobre": x.get("PARAM_TAXA_PERFM") or None,
                                "aplicacao_minima": num(x.get("APLIC_MIN")), "dias_cota_resgate": num(x.get("QT_DIA_CONVERSAO_COTA")),
                                "dias_pagamento": num(x.get("QT_DIA_PAGTO_RESGATE")), "tipo_dia": (x.get("TP_DIA_PAGTO_RESGATE") or "").lower() or None,
                                "taxa_saida": x.get("EXISTE_TAXA_SAIDA") == "S", "previdencia": "PREVID" in _sem_acento(x.get("PUBLICO_ALVO") or "")}
            previdencia = previdencia or dados["extrato"]["previdencia"] or "PREVID" in _sem_acento(x.get("CLASSE_ANBIMA") or "")
        previdencia = previdencia or "PREVID" in _sem_acento(f"{nome} {dados['tipo'] or ''}")
        taxa = (dados.get("extrato") or {}).get("taxa_adm")
        return (chave, nome, _sem_acento(f"{nome} {dados['gestor'] or ''} {chave}"), dados["classe"], dados["tipo"], dados["publico"],
                int(exclusivo == "S"), int(previdencia), int(forma == "Fechado"), taxa, json.dumps(dados, ensure_ascii=False))
    # o registro repete alguns CNPJs: vale o último, que é o que tem patrimônio informado
    classes = {fii_cvm._digitos(c["CNPJ_Classe"]).zfill(14): c for c in _csv(z.read("registro_classe.csv"))
               if "FIF" in c["Tipo_Classe"] and c["Situacao"] == "Em Funcionamento Normal"}
    for chave, c in classes.items():
        por_id[c["ID_Registro_Classe"]] = (chave, c)
        out.append(linha(chave, nome_curto(c["Denominacao_Social"]), c, c["Publico_Alvo"], c["Exclusivo"], c["Forma_Condominio"], False, {}))
    for s in _csv(z.read("registro_subclasse.csv")):
        if s["ID_Registro_Classe"] in por_id and s["Situacao"] == "Em Funcionamento Normal" and s["ID_Subclasse"]:
            chave, c = por_id[s["ID_Registro_Classe"]]
            out.append(linha(f"{chave}-{s['ID_Subclasse'].strip().upper()}", nome_curto(s["Denominacao_Social"]), c, s["Publico_Alvo"] or c["Publico_Alvo"],
                             s["Exclusivo"] or c["Exclusivo"], s["Forma_Condominio"] or c["Forma_Condominio"], s.get("Previdenciario") == "S",
                             {"classe_mae": nome_curto(c["Denominacao_Social"])}))
    return out


# ------------------------------------------------------------------ coleta
def _pedir(url: str, metodo: str = "GET"):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}, method=metodo), timeout=60)


def _baixar(url: str) -> tuple[bytes, str]:
    for tentativa in range(3):
        try:
            with _pedir(url) as r:
                return r.read(), r.headers.get("Last-Modified") or ""
        except OSError:
            if tentativa == 2:
                raise
            time.sleep(2 * (tentativa + 1))
    raise OSError("a CVM não respondeu")


def _marca(url: str) -> str:
    with _pedir(url, "HEAD") as r:
        return r.headers.get("Last-Modified") or ""


def _arquivos() -> list[tuple[str, str]]:
    """(nome, endereço) do mais novo ao mais antigo: quem abre a tela durante a leitura já vê o período recente."""
    hoje = date.today()
    meses = [f"{a}{m:02d}" for a in range(PRIMEIRO_ANO_MENSAL, hoje.year + 1) for m in range(1, 13) if (a, m) <= (hoje.year, hoje.month)]
    return [(am, URL_MES.format(am=am)) for am in reversed(meses)] + \
           [(str(a), URL_ANO.format(ano=a)) for a in range(PRIMEIRO_ANO_MENSAL - 1, ANO_INICIAL - 1, -1)]


def _guardar_catalogo(conn: sqlite3.Connection) -> None:
    linhas = montar_catalogo(_baixar(URL_REGISTRO)[0], _baixar(URL_EXTRATO)[0])
    if len(linhas) < 1000:
        raise OSError("o registro da CVM veio incompleto")
    with conn:
        conn.execute("DELETE FROM cadastro")
        conn.executemany("INSERT INTO cadastro VALUES (?,?,?,?,?,?,?,?,?,?,?)", linhas)
        conn.executemany("INSERT OR IGNORE INTO fundo (chave) VALUES (?)", [(x[0],) for x in linhas])
        conn.execute("INSERT OR REPLACE INTO arquivo VALUES ('catalogo', '', ?)", (time.time(),))


def _guardar_arquivo(conn: sqlite3.Connection, nome: str, url: str, ids: dict[str, int]) -> None:
    raw, marca = _baixar(url)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        del raw
        for membro in z.namelist():
            linhas = ler_informe(z.read(membro), ids)
            with conn:
                conn.executemany(f"INSERT OR REPLACE INTO mes VALUES ({','.join('?' * 14)})", linhas)
    with conn:
        conn.execute("INSERT OR REPLACE INTO arquivo VALUES (?, ?, ?)", (nome, marca, time.time()))


def _faltantes(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    lidos = {r[0]: r[1] for r in conn.execute("SELECT nome, marca FROM arquivo")}
    out = []
    for i, (nome, url) in enumerate(_arquivos()):
        if nome not in lidos:
            out.append((nome, url))
        elif i < MESES_CONFERIDOS:
            try:
                if _marca(url) != lidos[nome]:
                    out.append((nome, url))
            except OSError:
                pass   # não deu para conferir agora: fica o que está guardado
    return out


def _coletar() -> None:
    conn = None
    try:
        conn = conectar()
        _ESTADO.update(etapa="Lendo o cadastro dos fundos", feito=0, total=0)
        _guardar_catalogo(conn)
        # shortcut: fundo que entra no registro depois da primeira leitura só tem os meses lidos dali em diante; reler tudo se fizer falta
        ids = {r[1]: r[0] for r in conn.execute("SELECT f.id, f.chave FROM fundo f JOIN cadastro c ON c.chave = f.chave")}
        fila = _faltantes(conn)
        _ESTADO.update(etapa="Lendo as cotas", total=len(fila))
        primeira = not conn.execute("SELECT 1 FROM resumo LIMIT 1").fetchone()
        for i, (nome, url) in enumerate(fila, 1):
            try:
                _guardar_arquivo(conn, nome, url, ids)
            except urllib.error.HTTPError as e:
                if e.code != 404:   # mês que a CVM ainda não publicou
                    raise
            _ESTADO["feito"] = i
            if primeira and conn.execute("SELECT COUNT(*) FROM arquivo WHERE nome GLOB '20????'").fetchone()[0] >= 14:   # já dá o retorno de um ano
                _resumir(conn)
                primeira = False
        _ESTADO["etapa"] = "Calculando a rentabilidade"
        _resumir(conn)
        with conn:
            conn.execute("INSERT OR REPLACE INTO arquivo VALUES ('conferido', '', ?)", (time.time(),))
        _ESTADO["erro"] = ""
        import vivo
        vivo.envelhecer()   # fundo na carteira: as telas refazem a conta com a cota nova
    except Exception as e:   # linha de execução própria: o erro precisa chegar à tela
        _ESTADO["erro"] = f"A leitura parou ({e.__class__.__name__}). O que já foi lido está guardado; tente de novo para continuar."
    finally:
        if conn:
            conn.close()
        _ESTADO["lendo"] = False


def iniciar() -> dict:
    """Começa ou continua a leitura da CVM em segundo plano."""
    with _TRAVA:
        if not _ESTADO["lendo"]:
            _ESTADO.update(lendo=True, erro="", feito=0, total=0, etapa="Começando")
            threading.Thread(target=_coletar, daemon=True, name="fundos").start()
    return estado()


def estado() -> dict:
    if not os.path.exists(caminho_banco()):
        return {"ok": True, "pronto": False, **_ESTADO}
    try:
        conn = conectar()
    except sqlite3.Error as e:
        return {"ok": False, "erro": f"Não consegui abrir o arquivo dos fundos em {caminho_banco()} ({e})."}
    try:
        n = conn.execute("SELECT COUNT(*) FROM resumo").fetchone()[0]
        ultimo = conn.execute("SELECT MAX(data) FROM resumo").fetchone()[0]
        conferido = conn.execute("SELECT lido_em FROM arquivo WHERE nome = 'conferido'").fetchone()
        primeiro = conn.execute("SELECT MIN(CASE WHEN length(nome) = 4 THEN nome || '01' ELSE nome END) FROM arquivo WHERE nome GLOB '20*'").fetchone()[0]
    finally:
        conn.close()
    return {"ok": True, "pronto": n > 0, "fundos": n, "ultimo": ultimo, "completo": bool(conferido),
            "vencido": bool(conferido) and time.time() - conferido[0] > VALIDADE_H * 3600, "desde": primeiro and f"{primeiro[:4]}-{primeiro[4:6]}", **_ESTADO}


# ------------------------------------------------------------------ séries
def _decodificar(r) -> tuple[list[int], array]:
    c = array("f")
    c.frombytes(r["cotas"])
    return [d for d in range(1, 32) if r["dias"] >> d & 1], c


def _bases(linhas: list) -> list[float]:
    """Fator de cada mês (em ordem) que leva as cotas dele à base de hoje, atravessando desdobramentos."""
    out, acc = [1.0] * len(linhas), 1.0
    for i in range(len(linhas) - 1, -1, -1):
        out[i] = acc
        acc *= linhas[i]["fator"]
        if i:
            acc *= _divisao(linhas[i - 1]["fim"], linhas[i - 1]["pl"], linhas[i]["ini"], linhas[i]["pl_ini"])
    return out


def _mes_antes(iso: str, meses: int) -> str:
    a, m = divmod(int(iso[:4]) * 12 + int(iso[5:7]) - 1 - meses, 12)
    return f"{a}-{m + 1:02d}-{min(int(iso[8:]), calendar.monthrange(a, m + 1)[1]):02d}"


def _nivel(linhas: list, bases: list[float], alvo: str) -> float | None:
    """Cota do último dia informado até `alvo`. None se o fundo não existia ou ficou mais de dez dias sem informe."""
    am = int(alvo[:4] + alvo[5:7])
    i = bisect.bisect_right([r["am"] for r in linhas], am) - 1
    while i >= 0:
        r = linhas[i]
        dias, cotas = _decodificar(r)
        n = bisect.bisect_right(dias, int(alvo[8:])) if r["am"] == am else len(dias)
        if n:
            achado = date(r["am"] // 100, r["am"] % 100, dias[n - 1])
            return cotas[n - 1] * bases[i] if (date.fromisoformat(alvo) - achado).days <= 10 else None
        i -= 1
    return None


def _calcular(linhas: list, fechado: bool, hoje: str) -> tuple:
    """Linha de `resumo`, sem a chave."""
    bases, u = _bases(linhas), linhas[-1]
    dias, _ = _decodificar(u)
    data = f"{u['am'] // 100}-{u['am'] % 100:02d}-{dias[-1]:02d}"
    d0, _ = _decodificar(linhas[0])
    inicio = f"{linhas[0]['am'] // 100}-{linhas[0]['am'] % 100:02d}-{d0[0]:02d}"
    ret = []
    for _, meses in PERIODOS:
        base = _nivel(linhas, bases, _mes_antes(data, meses) if meses else f"{int(data[:4]) - 1}-12-31")
        ret.append((u["fim"] / base - 1) * 100 if base else None)
    ano = _mes_antes(data, 12)
    corte = int(ano[:4] + ano[5:7])
    recentes = [(r, b) for r, b in zip(linhas, bases) if r["am"] >= corte]
    v = [c * b for r, b in recentes for c in _decodificar(r)[1]]
    lr = [math.log(b / a) for a, b in zip(v, v[1:]) if a > 0 and b > 0]
    vol = statistics.stdev(lr) * math.sqrt(252) * 100 if len(lr) >= 120 else None
    fluxo = sum((r["captacao"] or 0) - (r["resgate"] or 0) for r, _ in recentes if r["am"] > corte)
    # na virada do mês não há o fluxo do dia: conta só a alta
    salto = any(r["saltos"] for r, _ in recentes) or any(
        b["ini"] / (a["fim"] * _divisao(a["fim"], a["pl"], b["ini"], b["pl_ini"])) > 1 + SALTO for (a, _), (b, _) in zip(recentes, recentes[1:]))
    # um pagamento isolado em fundo aberto pode ser coincidência de resgate com queda da cota
    pagos = sum(r["pagos"] for r in linhas)
    return (data, inicio, u["fim"], u["pl"], u["cotistas"], fluxo, vol, *ret, int(pagos >= (1 if fechado else 2)), int(salto),
            int((date.fromisoformat(hoje) - date.fromisoformat(data)).days > DIAS_SEM_COTA))


def _resumir(conn: sqlite3.Connection) -> None:
    info = {r[0]: (r[1], bool(r[2])) for r in conn.execute("SELECT f.id, f.chave, c.fechado FROM fundo f JOIN cadastro c ON c.chave = f.chave")}
    ultimo = conn.execute("SELECT MAX(am) FROM mes").fetchone()[0]
    if not ultimo:
        return
    hoje = date.today().isoformat()
    out, atual, linhas = [], None, []

    def fechar():
        if atual in info and linhas:
            chave, fechado = info[atual]
            out.append((chave, *_calcular(linhas, fechado, hoje)))
    for r in conn.execute("SELECT * FROM mes ORDER BY fundo, am"):
        if r["fundo"] != atual:
            fechar()
            atual, linhas = r["fundo"], []
        linhas.append(r)
    fechar()
    with conn:
        conn.execute("DELETE FROM resumo")
        conn.executemany(f"INSERT INTO resumo VALUES ({','.join('?' * (11 + len(PERIODOS)))})", out)


def _linhas(conn: sqlite3.Connection, chave: str) -> list:
    return conn.execute("SELECT m.* FROM mes m JOIN fundo f ON f.id = m.fundo WHERE f.chave = ? ORDER BY m.am", (chave,)).fetchall()


def serie(chave: str) -> tuple[list[str], list[float]]:
    """Dias e cotas na base de hoje."""
    if not os.path.exists(caminho_banco()):
        return [], []
    conn = conectar()
    try:
        linhas = _linhas(conn, chave)
    finally:
        conn.close()
    t, v = [], []
    for r, b in zip(linhas, _bases(linhas)):
        dias, cotas = _decodificar(r)
        t += [f"{r['am'] // 100}-{r['am'] % 100:02d}-{d:02d}" for d in dias]
        v += [float(f"{c * b:.7g}") for c in cotas]
    return t, v


def precos(chave: str) -> dict:
    """Mesmo contrato da memória da bolsa, para a Análise. Fundo que paga ao cotista não tem retorno total conhecido."""
    t, v = serie(chave)
    if not t:
        return {"ok": False, "erro": "Ainda não há cotas deste fundo no computador. Baixe a base da CVM na tela Fundos."}
    conn = conectar()
    try:
        r = conn.execute("SELECT r.pagou, c.fechado FROM resumo r JOIN cadastro c ON c.chave = r.chave WHERE r.chave = ?", (chave,)).fetchone()
    finally:
        conn.close()
    if r and r["pagou"]:
        return {"ok": False, "erro": "Este fundo paga rendimento ou amortização ao cotista, e a CVM não publica todos os valores. "
                                     "Sem eles, a rentabilidade sairia menor do que o real, então a análise fica de fora."}
    avisos = ["Cota diária informada à CVM, já descontadas as taxas do fundo e antes do imposto do investidor."]
    if r and r["fechado"]:
        avisos.append("Fundo fechado: se ele pagou rendimento sem registrar na CVM, a rentabilidade real é maior que a mostrada.")
    return {"ok": True, "t": t, "c": v, "a": v, "total_desde": t[0], "fonte": "CVM, informe diário", "avisos_memoria": avisos}


# ------------------------------------------------------------------ lista
def lista(q: str = "", classe: str = "", tipo: str = "", publico: str = "", todos: bool = False, ordem: str = "pl", desc: bool = True, pagina: int = 1) -> dict:
    """Uma página do catálogo. Sem `todos`, deixa de fora fundo exclusivo, com poucos cotistas ou sem cota recente."""
    if not os.path.exists(caminho_banco()):
        return {"ok": True, "total": 0, "pagina": 1, "paginas": 1, "itens": [], "classes": [], "tipos": []}
    onde, args = ["1 = 1"], []
    if not todos:
        onde.append(f"c.exclusivo = 0 AND r.parado = 0 AND r.cotistas >= {MIN_COTISTAS}")
    for campo, v in (("c.classe", classe), ("c.publico", publico)):
        if v:
            onde.append(f"{campo} = ?")
            args.append(v)
    base_tipos = (list(onde), list(args))
    if tipo:
        onde.append("c.tipo = ?")
        args.append(tipo)
    numeros = fii_cvm._digitos(q)
    if len(numeros) >= 8 and not re.search(r"[A-Za-z]", q):
        onde.append("c.chave LIKE ?")
        args.append(f"%{numeros}%")
    else:
        for palavra in _sem_acento(q).split()[:8]:
            onde.append("c.busca LIKE ? ESCAPE '\\'")
            args.append("%" + re.sub(r"([%_\\])", r"\\\1", palavra) + "%")
    ordem = ordem if ordem in ORDENS else "pl"
    coluna = {"nome": "c.nome", "taxa": "c.taxa"}.get(ordem, f"r.{ordem}")
    # retorno de quem paga ao cotista, ou com salto na cota, não disputa posição: vai para o fim, com aviso
    fim = f"({coluna} IS NULL{' OR r.pagou = 1 OR r.salto = 1' if ordem in {p[0] for p in PERIODOS} | {'vol12'} else ''})"
    conn = conectar()
    try:
        de = "FROM resumo r JOIN cadastro c ON c.chave = r.chave WHERE "
        total = conn.execute(f"SELECT COUNT(*) {de}{' AND '.join(onde)}", args).fetchone()[0]
        paginas = max(1, math.ceil(total / POR_PAGINA))
        pagina = min(max(1, pagina), paginas)
        itens = [dict(r) for r in conn.execute(
            f"SELECT r.*, c.nome, c.classe, c.tipo, c.publico, c.taxa, c.fechado, c.exclusivo, c.previdencia {de}{' AND '.join(onde)} "
            f"ORDER BY {fim}, {coluna} {'DESC' if desc else 'ASC'}, r.chave LIMIT ? OFFSET ?", (*args, POR_PAGINA, (pagina - 1) * POR_PAGINA))]
        classes = [r[0] for r in conn.execute("SELECT classe FROM cadastro WHERE classe IS NOT NULL GROUP BY 1 ORDER BY COUNT(*) DESC")]
        tipos = [r[0] for r in conn.execute(f"SELECT c.tipo {de}{' AND '.join(base_tipos[0])} AND c.tipo IS NOT NULL GROUP BY 1 ORDER BY 1", base_tipos[1])]
    finally:
        conn.close()
    return {"ok": True, "total": total, "pagina": pagina, "paginas": paginas, "itens": itens, "classes": classes, "tipos": tipos}


# ------------------------------------------------------------------ ficha
def _indice(dados: dict) -> str:
    """Índice de comparação além do CDI: o que o fundo declara ou, em fundo de ações, o Ibovespa."""
    return INDICES.get(dados.get("indicador") or "") or ("IBOV" if dados.get("classe") == "Ações" else "CDI")


def ficha(chave: str) -> dict:
    import etf_cvm
    if not ID.fullmatch(chave or ""):
        return {"ok": False, "erro": "Fundo inválido."}
    if not os.path.exists(caminho_banco()):
        return {"ok": False, "erro": "Baixe a base da CVM na tela Fundos para abrir a ficha."}
    conn = conectar()
    try:
        c = conn.execute("SELECT * FROM cadastro WHERE chave = ?", (chave,)).fetchone()
        r = conn.execute("SELECT * FROM resumo WHERE chave = ?", (chave,)).fetchone()
        meses = [{"mes": f"{m['am'] // 100}-{m['am'] % 100:02d}", "pl": m["pl"], "cotistas": m["cotistas"],
                  "fluxo": (m["captacao"] or 0) - (m["resgate"] or 0)} for m in _linhas(conn, chave)]
        parecidos = [] if not c or not c["tipo"] else [dict(x) for x in conn.execute(
            "SELECT r.chave, r.pl, r.cotistas, r.m12, r.m36, r.vol12, r.pagou, r.salto, c.nome, c.taxa, c.fechado FROM resumo r JOIN cadastro c ON c.chave = r.chave "
            "WHERE c.tipo = ? AND c.publico IS ? AND c.exclusivo = 0 AND c.previdencia = ? AND r.parado = 0 AND r.chave != ? ORDER BY r.cotistas DESC LIMIT 20",
            (c["tipo"], c["publico"], c["previdencia"], chave))]
    finally:
        conn.close()
    if not c:
        return {"ok": False, "erro": "Este CNPJ não está entre os fundos em funcionamento no registro da CVM."}
    dados = json.loads(c["dados"])
    out = {"ok": True, "id": chave, "cnpj": chave[:14], "exclusivo": bool(c["exclusivo"]), "previdencia": bool(c["previdencia"]), "fechado": bool(c["fechado"]),
           **dados, "resumo": dict(r) if r else None, "meses": meses, "parecidos": parecidos, "indice": _indice(dados),
           "ticker": next((s + "11" for s, x in etf_cvm.fundos_b3().items() if x.get("cnpj") == chave[:14]), None)}
    if r:
        t, v = serie(chave)
        out["precos"] = {"t": t, "v": v}
    return out


# ------------------------------------------------------------------ carteira (CDA)
def _cnpj_cvm(c: str) -> str:
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def ler_carteira(blocos: dict[str, bytes], cnpj: str) -> dict[str, dict]:
    """Posições do fundo e dos fundos que pesam nele, lidas direto do texto: o mês inteiro tem 160 MB e só interessam poucas linhas."""
    import fi_infra
    out: dict[str, dict] = {}

    def ler(c: str) -> dict | None:
        f = {"pl": None, "nome": None, "linhas": []}
        alvo = _cnpj_cvm(c).encode()
        for nome, raw in blocos.items():
            if not re.search(r"cda_fi_(BLC_\d|CONFID|PL)_", nome):
                continue
            cab, i = raw[:raw.find(b"\n")].decode("latin1").strip().split(";"), 0
            ic = next(k for k, x in enumerate(cab) if x.startswith("CNPJ_FUNDO"))
            while (i := raw.find(alvo, i)) >= 0:
                a, z = raw.rfind(b"\n", 0, i) + 1, raw.find(b"\n", i)
                z = len(raw) if z < 0 else z
                i = z
                campos = raw[a:z].decode("latin1").strip("\r").split(";")
                if len(campos) <= ic or campos[ic] != alvo.decode():   # o CNPJ aparece como cota na carteira de outro fundo
                    continue
                x = dict(zip(cab, campos))
                f["nome"] = f["nome"] or x.get("DENOM_SOCIAL")
                if "_PL_" in nome:
                    f["pl"] = fii_cvm._n(x.get("VL_PATRIM_LIQ"))
                else:
                    f["linhas"].append(fi_infra.linha_cda(x, "CONFID" in nome))
        return f if f["nome"] else None
    nivel = [cnpj]
    for _ in range(fi_infra.NIVEIS):
        seguinte = []
        for c in nivel:
            f = out.get(c) or ler(c)
            if not f:
                continue
            out[c] = f
            seguinte += [x["j"] for x in f["linhas"] if x.get("j") and (x.get("t") or "").upper().startswith("COTAS DE FUNDOS") and f["pl"]
                         and (x.get("v") or 0) / f["pl"] >= fi_infra.PARTE_QUE_ABRE and x["j"] not in out]
        nivel = list(dict.fromkeys(seguinte))
    return out


def _no_catalogo(chave: str) -> bool:
    if not os.path.exists(caminho_banco()):
        return False
    conn = conectar()
    try:
        return conn.execute("SELECT 1 FROM cadastro WHERE chave = ?", (chave,)).fetchone() is not None
    finally:
        conn.close()


def _zip_carteira(am: str, atras: int) -> str | None:
    import etf_cvm
    pasta = os.path.join(fii_cvm.CACHE, "fundos_cda")
    os.makedirs(pasta, exist_ok=True)
    arq = os.path.join(pasta, f"cda_fi_{am}.zip")
    # o sigilo cai em até 90 dias: os meses recentes são relidos
    ok = fii_cvm._baixar(etf_cvm.URL_CDA.format(am=am), arq, fii_cvm.IDADE_MAX_DIAS if atras <= etf_cvm.MESES_REVISTOS else 3650)
    return arq if ok and os.path.exists(arq) else None


def carteira(chave: str, mes: str = "") -> dict:
    import fi_infra
    if not ID.fullmatch(chave or ""):
        return {"ok": False, "erro": "Fundo inválido."}
    if not _no_catalogo(chave):   # nada é baixado sem o aceite nem para CNPJ qualquer
        return {"ok": False, "erro": "Este CNPJ não está entre os fundos guardados neste computador."}
    cnpj, hist, caminhos = chave[:14], {}, {}
    with _TRAVA_CARTEIRA:
        for atras in range(MESES_CARTEIRA, 0, -1):
            am = fi_infra._mes_atras(atras)
            guardado = _MEMO_CARTEIRA.get((cnpj, am))
            arq = _zip_carteira(am, atras)
            if not arq:
                continue
            marca = os.path.getmtime(arq)
            if not guardado or guardado[0] != marca:
                try:
                    with zipfile.ZipFile(arq) as z:
                        guardado = (marca, ler_carteira({n: z.read(n) for n in z.namelist()}, cnpj))
                except (zipfile.BadZipFile, OSError):
                    continue
                if len(_MEMO_CARTEIRA) > 60:
                    _MEMO_CARTEIRA.clear()
                _MEMO_CARTEIRA[(cnpj, am)] = guardado
            todos = guardado[1]
            if cnpj in todos and todos[cnpj]["linhas"]:
                m = f"{am[:4]}-{am[4:]}"
                linhas, caminhos[m] = fi_infra.abrir(todos, cnpj)
                hist[m] = {"pl": todos[cnpj]["pl"], "linhas": linhas}
        _limpar_carteiras()
    if not hist:
        return {"ok": False, "erro": "A CVM não tem carteira publicada deste fundo nos últimos meses, ou não respondeu agora."}
    return fi_infra.responder(chave, cnpj, hist, caminhos, mes)


def _limpar_carteiras() -> None:
    """Só os meses que a tela usa ficam no computador."""
    import fi_infra
    pasta = os.path.join(fii_cvm.CACHE, "fundos_cda")
    usados = {f"cda_fi_{fi_infra._mes_atras(n)}.zip" for n in range(1, MESES_CARTEIRA + 1)}
    for nome in os.listdir(pasta):
        if re.fullmatch(r"cda_fi_\d{6}\.zip", nome) and nome not in usados:
            os.remove(os.path.join(pasta, nome))


_TRAVA_CARTEIRA = threading.Lock()
_MEMO_CARTEIRA: dict[tuple[str, str], tuple] = {}
