"""CRI e CRA: preço dos negócios, taxa, pagamentos, nota de risco, devedor e situação.

A B3 publica cada negócio de balcão em um arquivo por dia; a CVM, o informe mensal que a securitizadora entrega. Os dois são
abertos, mas não há consulta por papel: o app baixa um ano, com o aceite do usuário na tela, e guarda em `data/balcao.db`.

O informe é preenchido à mão por centenas de securitizadoras: valor ora por papel, ora do total; taxa em texto livre. O que não dá
para entender com segurança fica vazio.
"""
from __future__ import annotations

import base64
import csv
import gzip
import io
import json
import math
import os
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta

import fii_cvm

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL_DIA = "https://bvmf.bmfbovespa.com.br/NegociosRealizados/Registro/DownloadArquivoDiretorio?data={d:%d-%m-%Y}"
URL_CVM = "https://dados.cvm.gov.br/dados/SECURIT/DOC/INF_MENSAL_{T}/DADOS/inf_mensal_{t}_{ano}.zip"
TIPOS = ("CRI", "CRA")
DIAS = 365
DIAS_PARA_ABRIR = 22       # um mês de negócios já dá a lista
DIAS_VOLUME = 30
HORA_DO_ARQUIVO = 21       # o dia fecha às 20h24
VALIDADE_H = 6
POR_PAGINA = 25
CODIGO = re.compile(r"[A-Z0-9]{8,12}")
ORDENS = ("cod", "taxa", "venc", "taxa_negocio", "volume30", "preco")
VAZIO = re.compile(r"(?i)^(0|-|N/?[AD]|sem\b.*|n[ãa]o (se )?(aplic|h[áa]\b|possui|tem\b|definid|classif|houve).*)?$")
INFORME_S = 5 * 86400      # o informe muda uma vez por mês; conferir a cada poucos dias pega as reapresentações

_TRAVA = threading.Lock()
_ESTADO: dict = {"lendo": False, "feito": 0, "total": 0, "etapa": "", "erro": ""}
_MEMO: dict = {}


# ------------------------------------------------------------------ banco
def caminho_banco() -> str:
    return os.environ.get("CARTEIRADA_BALCAO_DB_PATH") or os.path.join(BASE_DIR, "data", "balcao.db")


def conectar() -> sqlite3.Connection:
    p = caminho_banco()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    c = sqlite3.connect(p, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""
        CREATE TABLE IF NOT EXISTS negocio (cod TEXT, data TEXT, tipo TEXT, isin TEXT, emissor TEXT, quantidade REAL, volume REAL, negocios INTEGER,
            minimo REAL, medio REAL, maximo REAL, taxa REAL, PRIMARY KEY (cod, data)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS dia (data TEXT PRIMARY KEY, lido_em REAL);
        CREATE TABLE IF NOT EXISTS papel (cod TEXT PRIMARY KEY, dados TEXT);
        CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
    """)
    return c


# ------------------------------------------------------------------ negócios (B3)
def _num(s) -> float | None:
    try:
        return float(str(s).strip().replace(".", "").replace(",", "."))
    except ValueError:
        return None


def ler_negocios(texto: str) -> list[tuple]:
    """Uma linha por papel no dia: médias ponderadas pela quantidade. Negócio cancelado não entra."""
    linhas = texto.splitlines()
    i = next((k for k, x in enumerate(linhas[:5]) if x.startswith("Instrumento Financeiro;")), None)
    if i is None:
        raise ValueError("arquivo de negócios da B3 fora do formato")
    pos = {k.strip(): n for n, k in enumerate(linhas[i].split(";"))}
    campo = [pos[k] for k in ("Instrumento Financeiro", "Emissor", "Codigo IF", "Quantidade Negociada", "Preco Negocio", "Taxa Negocio", "Data Negocio", "Cod. Isin", "Situacao Negocio")]
    soma: dict[tuple[str, str], list] = {}
    for ln in linhas[i + 1:]:
        x = ln.split(";")
        if len(x) < len(pos) or x[campo[0]].strip() not in TIPOS or x[campo[8]].strip() != "Confirmado":
            continue
        q, p, t, dt = _num(x[campo[3]]), _num(x[campo[4]]), _num(x[campo[5]]), x[campo[6]].strip()
        if not q or not p or not re.fullmatch(r"\d\d/\d\d/\d{4}", dt):
            continue
        s = soma.setdefault((x[campo[2]].strip().upper(), f"{dt[6:]}-{dt[3:5]}-{dt[:2]}"),
                            [x[campo[0]].strip(), x[campo[7]].strip().upper() or None, " ".join(x[campo[1]].split()), 0.0, 0.0, 0, p, p, 0.0, 0.0])
        s[3] += q
        s[4] += q * p
        s[5] += 1
        s[6], s[7] = min(s[6], p), max(s[7], p)
        if t is not None:
            s[8] += q * t
            s[9] += q
    return [(cod, d, s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[4] / s[3], s[7], s[8] / s[9] if s[9] else None) for (cod, d), s in soma.items()]


def _pedir(url: str) -> bytes:
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"}), timeout=90) as r:
                b = r.read()
                return gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b
        except OSError:
            if tentativa == 2:
                raise
            time.sleep(2 * (tentativa + 1))
    raise OSError(url)


def _baixar_dia(d: date) -> list[tuple]:
    b = _pedir(URL_DIA.format(d=d))
    if not b:   # fim de semana e feriado
        return []
    b = base64.b64decode(b)
    try:
        return ler_negocios(b.decode("utf-8"))
    except UnicodeDecodeError:
        return ler_negocios(b.decode("cp1252", "replace"))


# ------------------------------------------------------------------ informe mensal (CVM)
def _csv(z: zipfile.ZipFile, nome: str):
    if nome not in z.namelist():
        return iter(())
    # há descrições com aspas soltas e textos de centenas de kB: sem QUOTE_NONE o leitor engole linhas
    return csv.DictReader(io.StringIO(z.read(nome).decode("cp1252", "replace")), delimiter=";", quoting=csv.QUOTE_NONE)


def _n(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _texto(v) -> str | None:
    v = " ".join(str(v or "").replace('"', " ").split())
    return None if VAZIO.match(v) else v


def taxa_legivel(s) -> str | None:
    """A taxa vem em texto livre: "IPCA + 6,4400 a.a.", "100% CDI + 1,5% a.a.", "0.1151"."""
    t = _texto(s)
    if not t:
        return None
    if re.fullmatch(r"[\d.,]+\s*%?(\s*a\.?a\.?)?", t):
        v = _n(re.sub(r"[^\d.]", "", t.replace(",", ".")))
        if not v:
            return None
        v = v * 100 if v < 1 and "%" not in t else v
        return f"{v:.4f}".rstrip("0").rstrip(".").replace(".", ",") + "% ao ano"
    return t[:80] if indice(t) or re.search(r"\d\s*%", t) else None   # há quem ponha "1º" ou o nome da série


def indice(taxa: str | None) -> str | None:
    t = (taxa or "").upper()
    for nome, padrao in (("IPCA", r"IPCA|IPC-A"), ("CDI", r"\bC?DI\b"), ("IGP-M", r"IGP"), ("TR", r"\bTR\b"), ("Dólar", r"D[OÓ]LAR|CAMBIAL|USD|VC\b"), ("Prefixado", r"PR[EÉ]|AO ANO|^[\d.,]+\s*%\s*A\.?A")):
        if re.search(padrao, t):
            return nome
    return None


def ler_informe(raw: bytes, tipo: str, ano: int) -> dict[str, dict]:
    """código -> {"ref", ...cadastro do mês mais novo, "meses": {mês: [juros, amortização, valor] por papel}}"""
    t = tipo.lower()
    z = zipfile.ZipFile(io.BytesIO(raw))
    nome = lambda parte: f"inf_mensal_{t}_{parte}_{ano}.csv"  # noqa: E731
    chave = lambda x: (x["Codigo_Identificacao_Certificado"], x["Data_Referencia"], int(x["Versao"] or 1))  # noqa: E731
    geral = {chave(x): x for x in _csv(z, nome("geral"))}
    vencidos: dict[tuple, float] = {}
    for x in _csv(z, nome("ativo_passivo")):
        total, venc = _n(x.get("Creditos") or x.get("Direitos_Creditorios")), _n(x.get("Creditos_Vencidos"))
        if total and venc is not None and 0 <= venc <= total:
            vencidos[chave(x)] = venc / total * 100
    devedores: dict[tuple, list] = {}
    for x in _csv(z, nome("cedente_devedor")):
        if x["Tipo"] == "Devedor" and len(fii_cvm._digitos(x["CNPJ"])) == 14:
            devedores.setdefault(chave(x), []).append({"cnpj": fii_cvm._digitos(x["CNPJ"]), "pct": min(100.0, (_n(x["Percentual"]) or 0) * 100) or None})
    versoes: dict[tuple[str, str], tuple[int, dict]] = {}
    for x in _csv(z, nome("classe")):
        cod = (_texto(x["Codigo_CETIP"]) or _texto(x["Codigo_ISIN"]) or "").upper().replace(" ", "")
        if CODIGO.fullmatch(cod):
            v = versoes.get((cod, x["Data_Referencia"]))
            if not v or int(x["Versao"] or 1) >= v[0]:
                versoes[(cod, x["Data_Referencia"])] = (int(x["Versao"] or 1), x)
    out: dict[str, dict] = {}
    for (cod, ref), (_, x) in sorted(versoes.items(), key=lambda kv: kv[0]):
        p = out.setdefault(cod, {"meses": {}})
        qtd = _n(x.get("Quantidade")) or _n(x.get("Quantidade_Certificados"))
        inteiro = _n(x.get("Total_Integralizado")) or _n(x.get("Valor_Total_Integralizado"))
        valor = _n(x.get("Valor_Certificados")) or None
        # o campo do valor traz ora o preço de um papel, ora o de todos: o tamanho diz qual dos dois
        if valor and qtd and inteiro and valor > 20 * inteiro / qtd:
            valor /= qtd
        elif valor and not (qtd and inteiro):
            valor = None
        por_papel = lambda k: round(_n(x[k]) / qtd, 8) if qtd and _n(x.get(k)) is not None else None  # noqa: E731
        p["meses"][ref[:7]] = [por_papel("Rendimentos"), por_papel("Amortizacoes"), valor]
        g = geral.get(chave(x)) or {}
        p.update(ref=ref[:7], cod=cod, tipo=tipo, isin=_texto(x["Codigo_ISIN"]), classe=_texto(x["Classe"]), serie=_texto(x["Numero_Serie"]), venc=x["Data_Vencimento"][:10] or None, taxa=taxa_legivel(x["Taxa_Juros"]),
                 periodicidade=_texto(x["Pagamento_Periodicidade"]), situacao=_texto(x["Situacao"]), quantidade=qtd, integralizado=inteiro, valor=valor, nota=_texto(x["Classificacao_Risco_Atual"]), publico=_texto(x["Tipo_Oferta"]),
                 nome=_texto(g.get("Nome_Emissao")), securitizadora=_texto(g.get("Companhia_Emissora")), cnpj=fii_cvm._digitos(x["CNPJ_Emissora"]), emissao=_texto(g.get("Numero_Emissao")), emitida=(g.get("Data_Emissao") or "")[:10] or None,
                 fiduciario=_texto(g.get("Agente_Fiduciario")), agencia=_texto(g.get("Agencia_Classificadora")), lastro=_texto(g.get("Detalhamento_Lastro")) or _texto(g.get("Tipo_Lastro")),
                 setor=_texto(g.get("Segmento_Creditos_Vinculados")) or _texto(g.get("Cadeia_Producao")), garantias=_texto(g.get("Tipos_Garantias_Coobrigacao_Terceiros")) or _texto(g.get("Sobrecolateralizacao")),
                 vencidos_pct=vencidos.get(chave(x)), devedores=sorted(devedores.get(chave(x), []), key=lambda d: -(d["pct"] or 0))[:10])
    for p in out.values():
        for k in ("lastro", "garantias"):
            p[k] = p[k] and p[k][:400]
    return out


def _juntar(velho: dict | None, novo: dict) -> dict:
    """O ano mais novo manda no cadastro; os meses se somam."""
    if not velho:
        return novo
    base, outro = (novo, velho) if novo["ref"] >= velho["ref"] else (velho, novo)
    return {**base, "meses": {**outro["meses"], **base["meses"]}}


# ------------------------------------------------------------------ coleta
def _dias_faltantes(c: sqlite3.Connection) -> list[date]:
    """Dias úteis do último ano ainda não lidos, do mais novo ao mais antigo."""
    from renda_fixa import dia_util
    lidos = {r[0] for r in c.execute("SELECT data FROM dia")}
    agora = datetime.now()
    fim = agora.date() if agora.hour >= HORA_DO_ARQUIVO else agora.date() - timedelta(days=1)
    return [d for d in (fim - timedelta(days=n) for n in range(DIAS)) if dia_util(d) and d.isoformat() not in lidos]


def _informes() -> dict[str, dict]:
    papeis: dict[str, dict] = {}
    ano = date.today().year
    for a in (ano - 1, ano):
        for tipo in TIPOS:
            try:
                raw = _pedir(URL_CVM.format(T=tipo, t=tipo.lower(), ano=a))
            except urllib.error.HTTPError as e:
                if e.code == 404 and a == ano:   # em janeiro o arquivo do ano ainda não existe
                    continue
                raise
            for cod, p in ler_informe(raw, tipo, a).items():
                papeis[cod] = _juntar(papeis.get(cod), p)
    if len(papeis) < 1000:
        raise OSError("o informe da CVM veio incompleto")
    return papeis


def _coletar() -> None:
    c = None
    try:
        c = conectar()
        lido = c.execute("SELECT valor FROM meta WHERE chave = 'informe'").fetchone()
        if not lido or time.time() - float(lido[0]) > INFORME_S:
            _ESTADO.update(etapa="Lendo os informes da CVM", feito=0, total=0)
            papeis = _informes()
            # a CVM é lida só nos dois últimos anos: os meses mais antigos já guardados continuam valendo para quem tem o papel na carteira
            for cod, dados in c.execute("SELECT cod, dados FROM papel"):
                if cod in papeis:
                    papeis[cod] = _juntar(json.loads(dados), papeis[cod])
            with c:
                c.executemany("INSERT OR REPLACE INTO papel VALUES (?,?)", [(k, json.dumps(p, ensure_ascii=False)) for k, p in papeis.items()])
                c.execute("INSERT OR REPLACE INTO meta VALUES ('informe', ?)", (str(time.time()),))
        fila = _dias_faltantes(c)
        _ESTADO.update(etapa="Lendo os negócios da B3", total=len(fila))
        aberto = c.execute("SELECT 1 FROM meta WHERE chave = 'pronto'").fetchone()
        for i, d in enumerate(fila, 1):
            linhas = _baixar_dia(d)
            with c:
                c.executemany("INSERT OR REPLACE INTO negocio VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", linhas)
                if linhas or d < date.today() - timedelta(days=3):   # arquivo vazio de ontem pode ser atraso da B3
                    c.execute("INSERT OR REPLACE INTO dia VALUES (?,?)", (d.isoformat(), time.time()))
            _ESTADO["feito"] = i
            if not aberto and i >= min(DIAS_PARA_ABRIR, len(fila)):
                with c:
                    c.execute("INSERT OR REPLACE INTO meta VALUES ('pronto', '1')")
                aberto = True
                _MEMO.clear()
        with c:
            c.execute("DELETE FROM negocio WHERE data < ?", ((date.today() - timedelta(days=DIAS + 400)).isoformat(),))
            c.execute("INSERT OR REPLACE INTO meta VALUES ('conferido', ?)", (str(time.time()),))
        _ESTADO["erro"] = ""
        import vivo
        vivo.envelhecer()   # papel na carteira: as telas refazem a conta com o preço novo
    except Exception as e:   # linha de execução própria: o erro precisa chegar à tela
        _ESTADO["erro"] = f"A leitura parou ({e.__class__.__name__}). O que já foi lido está guardado; tente de novo para continuar."
    finally:
        if c:
            c.close()
        _MEMO.clear()
        _ESTADO["lendo"] = False


def iniciar() -> dict:
    with _TRAVA:
        if not _ESTADO["lendo"]:
            _ESTADO.update(lendo=True, erro="", feito=0, total=0, etapa="Começando")
            threading.Thread(target=_coletar, daemon=True, name="credito").start()
    return estado()


def estado() -> dict:
    if not os.path.exists(caminho_banco()):
        return {"ok": True, "aceito": False, "pronto": False, **_ESTADO}
    try:
        c = conectar()
    except sqlite3.Error as e:
        return {"ok": False, "erro": f"Não consegui abrir o arquivo de CRI e CRA em {caminho_banco()} ({e})."}
    try:
        meta = {r[0]: r[1] for r in c.execute("SELECT chave, valor FROM meta")}
        ultimo = c.execute("SELECT MAX(data) FROM negocio").fetchone()[0]
    finally:
        c.close()
    conferido = float(meta.get("conferido") or 0)
    return {"ok": True, "aceito": True, "pronto": "pronto" in meta, "ultimo": ultimo, "vencido": time.time() - conferido > VALIDADE_H * 3600, **_ESTADO}


# ------------------------------------------------------------------ telas
def _sem_acento(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s or "") if unicodedata.category(ch) != "Mn").upper()


def _em_atraso(p: dict) -> bool:
    return (p.get("situacao") or "").lower().startswith("em atraso")


def _conferir_unidade(p: dict) -> None:
    """Informe em outra unidade (milhares, total no lugar do valor de um papel): nada que dependa dela aparece."""
    p["unidade"] = bool(p.get("valor") and (not p["preco"] or 0.2 <= p["preco"] / p["valor"] <= 3))
    if not p["unidade"]:
        p["valor"] = None


def guardado(cod: str) -> tuple[dict, list[dict]]:
    """(cadastro, negócios do mais novo ao mais antigo) de um papel, mesmo já vencido. Vazio se a base não o tem."""
    if not os.path.exists(caminho_banco()):
        return {}, []
    c = conectar()
    try:
        neg = [dict(r) for r in c.execute("SELECT * FROM negocio WHERE cod = ? ORDER BY data DESC", (cod,))]
        r = c.execute("SELECT dados FROM papel WHERE cod = ?", (cod,)).fetchone()
        if not r and neg and neg[0]["isin"]:   # a B3 às vezes usa outro código para o mesmo ISIN
            r = c.execute("SELECT dados FROM papel WHERE json_extract(dados, '$.isin') = ?", (neg[0]["isin"],)).fetchone()
    finally:
        c.close()
    if not r and not neg:
        return {}, []
    p = json.loads(r[0]) if r else {"tipo": neg[0]["tipo"], "isin": neg[0]["isin"], "securitizadora": neg[0]["emissor"], "meses": {}}
    p.update(cod=cod, preco=neg[0]["medio"] if neg else None, indice=indice(p.get("taxa")), atraso=_em_atraso(p),
             valor=p.get("valor") or next((x[2] for _, x in sorted(p["meses"].items(), reverse=True) if x[2]), None))   # no mês em que o papel é pago, o valor vem vazio
    _conferir_unidade(p)
    return p, neg


def _base() -> dict[str, dict]:
    """Papéis com informe ou com negócio, sem os que já venceram. Fica na memória até a próxima leitura."""
    if "base" in _MEMO:
        return _MEMO["base"]
    c = conectar()
    try:
        ultimo = c.execute("SELECT MAX(data) FROM negocio").fetchone()[0]
        if not ultimo:
            return {}
        corte = (date.fromisoformat(ultimo) - timedelta(days=DIAS_VOLUME)).isoformat()
        papeis = {r[0]: json.loads(r[1]) for r in c.execute("SELECT cod, dados FROM papel")}
        por_isin = {p["isin"]: cod for cod, p in papeis.items() if p.get("isin")}
        volume = {r["cod"]: r for r in c.execute("SELECT cod, SUM(volume) v, COUNT(*) n FROM negocio WHERE data > ? GROUP BY cod", (corte,))}
        out: dict[str, dict] = {}
        com_negocio = set()   # código do informe já representado: a B3 às vezes usa outro código para o mesmo ISIN
        for r in c.execute("SELECT n.* FROM negocio n JOIN (SELECT cod, MAX(data) d FROM negocio GROUP BY cod) u ON u.cod = n.cod AND u.d = n.data"):
            p = papeis.get(r["cod"]) or papeis.get(por_isin.get(r["isin"] or "", "")) or {"cod": r["cod"], "tipo": r["tipo"], "isin": r["isin"], "securitizadora": r["emissor"], "meses": {}}
            com_negocio.add(p["cod"])
            v = volume.get(r["cod"])
            out[r["cod"]] = {**p, "cod": r["cod"], "data": r["data"], "preco": r["medio"], "taxa_negocio": r["taxa"], "volume30": v["v"] if v else None, "dias30": v["n"] if v else 0}
    finally:
        c.close()
    for cod, p in papeis.items():
        if cod not in com_negocio:
            out.setdefault(cod, {**p, "data": None, "preco": None, "taxa_negocio": None, "volume30": None, "dias30": 0})
    hoje, out2 = date.today().isoformat(), {}
    for cod, p in out.items():
        if (p.get("venc") or "9999") < hoje or (not p["data"] and (p.get("ref") or "") < (date.today() - timedelta(days=150)).isoformat()[:7]):
            continue   # vencido, ou sem negócio e sem informe recente: já saiu do mercado
        p["indice"] = indice(p.get("taxa"))
        _conferir_unidade(p)
        p["atraso"] = _em_atraso(p)
        p["busca"] = _sem_acento(f"{cod} {p.get('isin') or ''} {p.get('nome') or ''} {p.get('securitizadora') or ''} {p.get('setor') or ''}")
        out2[cod] = p
    _MEMO["base"] = out2
    return out2


def lista(q: str = "", tipo: str = "", ind: str = "", atraso: bool = False, todos: bool = False, ordem: str = "volume30", desc: bool = True, pagina: int = 1) -> dict:
    """Uma página. Sem `todos`, só o que teve negócio nos últimos 30 dias."""
    if not os.path.exists(caminho_banco()):
        return {"ok": False, "erro": "Baixe os dados de CRI e CRA para ver a lista."}
    b, palavras = _base(), _sem_acento(q).split()[:8]
    itens = [p for p in b.values() if (todos or p["dias30"]) and (not tipo or p["tipo"] == tipo) and (not ind or p["indice"] == ind) and (not atraso or p["atraso"])
             and all(w in p["busca"] for w in palavras)]
    ordem = ordem if ordem in ORDENS else "volume30"
    com = sorted((p for p in itens if p.get(ordem) is not None), key=lambda p: p["cod"])
    com.sort(key=lambda p: p[ordem], reverse=desc)
    itens = com + [p for p in itens if p.get(ordem) is None]
    paginas = max(1, math.ceil(len(itens) / POR_PAGINA))
    pagina = min(max(1, pagina), paginas)
    return {"ok": True, "total": len(itens), "pagina": pagina, "paginas": paginas, "indices": sorted({p["indice"] for p in b.values() if p["indice"]}),
            "itens": [_resumo(p) for p in itens[(pagina - 1) * POR_PAGINA:pagina * POR_PAGINA]]}


def _resumo(p: dict) -> dict:
    return {k: p.get(k) for k in ("cod", "tipo", "nome", "securitizadora", "taxa", "venc", "data", "preco", "taxa_negocio", "volume30", "dias30", "nota", "atraso", "ref")}


def _pagamentos(p: dict, negocios: list[dict]) -> list[dict]:
    """Meses do informe na mesma unidade do preço. Há securitizadora que acerta um mês e erra o seguinte: cada mês é conferido."""
    if not p["unidade"]:
        return []
    precos = {x["data"][:7]: x["medio"] for x in reversed(negocios)}
    return [{"mes": m, "juros": x[0], "amortizacao": x[1], "valor": x[2]} for m, x in sorted((p.get("meses") or {}).items(), reverse=True)
            if x[2] and 0.1 <= x[2] / (precos.get(m) or p["preco"] or p["valor"]) <= 10]


def ficha(cod: str) -> dict:
    if not CODIGO.fullmatch(cod or ""):
        return {"ok": False, "erro": "Código inválido."}
    if not os.path.exists(caminho_banco()):
        return {"ok": False, "erro": "Baixe os dados de CRI e CRA para abrir a ficha."}
    b = _base()
    p = b.get(cod)
    if not p:
        return {"ok": False, "erro": f"{cod} não está entre os CRIs e CRAs em mercado. Ele pode ter vencido ou o código estar errado."}
    c = conectar()
    try:
        neg = [dict(r) for r in c.execute("SELECT data, quantidade, volume, negocios, minimo, medio, maximo, taxa FROM negocio WHERE cod = ? ORDER BY data DESC", (cod,))]
        desde = c.execute("SELECT MIN(data) FROM dia").fetchone()[0]
    finally:
        c.close()
    nomes = _nomes([d["cnpj"] for d in p.get("devedores") or []])
    outros = sorted((x for x in b.values() if x["cod"] != cod and x.get("cnpj") and x["cnpj"] == p.get("cnpj") and x.get("emissao") and x.get("emissao") == p.get("emissao") and x["tipo"] == p["tipo"]), key=lambda x: x["cod"])
    return {"ok": True, **{k: v for k, v in p.items() if k not in ("busca", "meses")}, "negocios": neg, "desde": desde,
            "pagamentos": _pagamentos(p, neg),
            "devedores": [{**d, "nome": nomes.get(d["cnpj"])} for d in p.get("devedores") or []], "mesma_emissao": [_resumo(x) for x in outros[:30]]}


def _nomes(cnpjs: list[str]) -> dict[str, str]:
    """Nome de quem deve, quando a empresa também tem debênture no cadastro já guardado. O informe da CVM só traz o CNPJ."""
    import debentures
    b = debentures._MEMO.get("base") or debentures._abrir("base.json.gz")
    return {p["cnpj"]: p["emissor"] for p in b["papeis"].values() if p["cnpj"] in cnpjs} if b and cnpjs else {}
