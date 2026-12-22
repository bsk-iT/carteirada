"""Documentos que o administrador do ETF entrega no FNET (B3/CVM): cota, patrimônio e cotistas de cada dia, despesas e proventos.

Os arquivos abertos da CVM não trazem o informe diário nem o balancete de ETF: só o FNET tem, um documento por vez.
A primeira leitura traz o último mês, a semana de um ano atrás e o fim de cada mês; o resto (até 2 mil arquivos) completa em segundo plano.
"""
from __future__ import annotations

import bisect
import gzip
import json
import os
import re
import sqlite3
import statistics
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import benchmarks
import etf_cvm
import fii_cvm
from etf_indices import INDICES

URL = "https://fnet.bmfbovespa.com.br/fnet/publico/"
TIPO_ETF = 3            # código do tipo de fundo no FNET
POR_PAGINA = 100
OPERARIOS = 4           # com mais conexões o FNET responde mais devagar no total
LOTE = 100
DIAS_CHEIOS = 35        # daqui para trás, a primeira leitura pega só o último dia de cada mês e a semana de um ano atrás
VALIDADE_H = 6
MESES_BALANCETE = 26    # 12 meses de despesa pedem 13 balancetes; a folga cobre balancete atrasado
MESES_MINIMOS = 3       # com menos que isso, o custo ao ano seria palpite
DIAS_AGIO = 21
COTISTAS_MINIMOS = 10   # abaixo disso o informe conta só a depositária (HASH11 declara 2)

DESPESAS = "81700006"   # despesas administrativas, no plano de contas COFI
TAXA = "81781001"
PARTES = {"81781001": "Administração e gestão", "81754007": "Custódia, corretagem e taxas de bolsa", "81763005": "Auditoria e serviços técnicos"}

_COMPLETANDO: set[str] = set()
_NA_TELA: list[str] = []                # fundos que alguém está esperando abrir: o segundo plano para e dá a vez
_UM_POR_VEZ = threading.Lock()
_TRAVAS: dict[str, threading.Lock] = {}
_TRAVA = threading.Lock()


def _get(rota: str) -> bytes:
    for tentativa in range(3):
        try:
            pedido = urllib.request.Request(URL + rota, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(pedido, timeout=20) as r:
                return r.read()
        except OSError:
            if tentativa == 2:
                raise
            time.sleep(0.5 * (tentativa + 1))
    raise OSError("o FNET não respondeu")


def _num(v: str | None) -> float:
    v = (v or "").strip()
    return float(v.replace(".", "").replace(",", ".") if "," in v else v or 0)


def _iso(br: str) -> str:
    d, m, a = br.strip()[:10].split("/")
    return f"{a}-{m}-{d}"


# ------------------------------------------------------------------ leitura dos documentos
def ler_informe(raw: bytes, cnpj: str) -> tuple[str, list] | None:
    """Informe diário -> (dia, [cota, patrimônio, cotistas]). None quando o fundo ainda não tinha cota."""
    t = raw.decode("utf-8", "replace")
    campo = lambda nome, onde: (re.search(rf"<{nome}>([^<]*)</{nome}>", onde) or [None, ""])[1]  # noqa: E731
    fundos = re.findall(r"<INFORM>.*?</INFORM>", t, re.S)
    # o modelo antigo traz o CNPJ no cabeçalho e um fundo só
    x = next((f for f in fundos if fii_cvm._digitos(campo("CNPJ_FDO", f) or campo("CNPJ_FDO", t)).zfill(14) == cnpj), None)
    dia = campo("DT_COMPT", t)
    if not x or not dia:
        return None
    cota, pl = _num(campo("VL_QUOTA", x)), _num(campo("PATRIM_LIQ", x))
    return (_iso(dia), [cota, pl, int(_num(campo("NR_COTST", x)))]) if cota > 0 and pl > 0 else None


def ler_balancete(raw: bytes) -> dict[str, float]:
    """Despesas acumuladas no exercício, em reais, só das contas que a ficha usa."""
    out = dict.fromkeys((DESPESAS, *PARTES), 0.0)
    for c in ET.fromstring(raw).iter("Conta"):
        codigo = c.findtext("CodigoConta")
        if codigo in out:   # despesa vem com sinal negativo; positivo é estorno
            out[codigo] = int(c.findtext("ValorSaldo") or 0) / 100 * (-1 if c.findtext("SinalValorSaldo") == "+" else 1)
    return out


def ler_proventos(raw: bytes, sigla: str) -> list[dict]:
    out = []
    for p in ET.fromstring(raw).iter("Provento"):
        if (p.findtext("CodNegociacao") or "").strip().upper() != sigla + "11":
            continue
        for tag, tipo in (("Rendimento", "rendimento"), ("Amortizacao", "amortizacao")):
            for r in p.iter(tag):
                com, valor = (r.findtext("DataBase") or "").strip(), _num(r.findtext("ValorProvento"))
                if re.fullmatch(r"\d{4}-\d\d-\d\d", com) and valor > 0:
                    out.append({"tipo": tipo, "data_com": com, "pagamento": (r.findtext("DataPagamento") or "").strip() or None, "valor": valor})
    return out


def _assunto(x: dict) -> str | None:
    if x.get("situacaoDocumento") != "A" or x.get("status") != "AC":   # cancelado ou substituído
        return None
    tipo, categoria = (x.get("tipoDocumento") or "").strip(), x.get("categoriaDocumento")
    return {"Informe Diário": "dias", "Balancete": "balancetes", "Proventos em dinheiro": "proventos"}.get(tipo) or \
        ("regulamento" if categoria == "Regulamento" else None)


def _listar(cnpj: str, depois_de: int) -> list[dict]:
    """Documentos entregues depois do último já lido, do mais novo ao mais antigo."""
    out, inicio, total = [], 0, 1
    while inicio < total:
        q = urllib.parse.urlencode({"d": 0, "s": inicio, "l": POR_PAGINA, "tipoFundo": TIPO_ETF, "cnpjFundo": cnpj, "o[0][dataEntrega]": "desc"})
        d = json.loads(_get("pesquisarGerenciadorDocumentosDados?" + q))
        total = int(d["recordsTotal"])
        out += [x for x in d["data"] if x["id"] > depois_de]
        if any(x["id"] <= depois_de for x in d["data"]) or not d["data"]:
            break
        inicio += POR_PAGINA
    return out


def _guardar(e: dict, sigla: str, cnpj: str, doc: dict, raw: bytes) -> None:
    """Põe um documento no estado. O mesmo dia ou mês entregue de novo vale pela última entrega."""
    if doc["assunto"] == "proventos":
        e["proventos"][str(doc["id"])] = ler_proventos(raw, sigla)
        return
    if doc["assunto"] == "dias":
        lido = ler_informe(raw, cnpj)
        if not lido:
            return
        chave, valor = lido
    else:
        chave, valor = f"{doc['ref'][3:7]}-{doc['ref'][:2]}", ler_balancete(raw)
    if doc["id"] >= (e[doc["assunto"]].get(chave) or [0])[0]:
        e[doc["assunto"]][chave] = [doc["id"], valor]


def _separar_antigos(pedir: list[dict]) -> tuple[list[dict], list[dict]]:
    """(baixar agora, completar depois): dos dias antigos, agora só o último de cada mês e os que servem ao retorno de 12 meses."""
    dia = lambda n: (date.today() - timedelta(days=n)).isoformat()  # noqa: E731
    antigo = lambda x: x["assunto"] == "dias" and _iso(x["ref"]) < dia(DIAS_CHEIOS) and not dia(375) <= _iso(x["ref"]) <= dia(364)  # noqa: E731
    ultimo: dict[str, dict] = {}
    for x in pedir:
        if antigo(x):
            mes = _iso(x["ref"])[:7]
            if mes not in ultimo or (_iso(x["ref"]), x["id"]) > (_iso(ultimo[mes]["ref"]), ultimo[mes]["id"]):
                ultimo[mes] = x
    fins = {x["id"] for x in ultimo.values()}
    depois = [x for x in pedir if antigo(x) and x["id"] not in fins]
    fora = {x["id"] for x in depois}
    return [x for x in pedir if x["id"] not in fora], depois


def _atualizar(e: dict, sigla: str, cnpj: str) -> None:
    limite = date.today() - timedelta(days=31 * MESES_BALANCETE)
    novos = _listar(cnpj, e["ate_id"])
    pedir = list(e["faltam"])
    e["faltam"] = []
    for x in novos:
        a, ref = _assunto(x), (x.get("dataReferencia") or "").strip()
        if a == "regulamento" and x["id"] > (e["regulamento"] or {}).get("id", 0):
            e["regulamento"] = {"id": x["id"], "data": _iso(x["dataEntrega"])}
        elif a in ("dias", "proventos") or a == "balancetes" and f"{ref[3:7]}-{ref[:2]}" >= limite.isoformat()[:7]:
            pedir.append({"id": x["id"], "assunto": a, "ref": ref})
    agora, depois = _separar_antigos(pedir)
    e["pendentes"] += depois
    _baixar(e, sigla, cnpj, agora)
    e["ate_id"] = max([e["ate_id"], *(x["id"] for x in novos)])


def _baixar(e: dict, sigla: str, cnpj: str, pedir: list[dict]) -> None:
    def baixar(doc: dict) -> bytes | None:
        try:
            raw = _get(f"downloadDocumento?id={doc['id']}")
            return None if not raw.strip() or b"<html" in raw[:500].lower() else raw   # em pane o FNET responde uma página, sem erro
        except OSError:
            return None
    with ThreadPoolExecutor(OPERARIOS) as ex:
        lidos = list(zip(pedir, ex.map(baixar, pedir)))
    for doc, raw in lidos:
        try:
            if raw is None:
                raise OSError
            if b"<?xml" not in raw[:20]:
                raise ValueError("arquivo de outro tipo")
            _guardar(e, sigla, cnpj, doc, raw)
        except OSError:
            e["faltam"].append(doc)   # tenta de novo na próxima leitura
        except (ET.ParseError, ValueError):
            pass   # arquivo malformado na origem: baixar de novo não muda nada


def _arquivo(cnpj: str) -> str:
    return os.path.join(fii_cvm.CACHE, f"fnet_{cnpj}.json.gz")


def _trava(cnpj: str) -> threading.Lock:
    with _TRAVA:
        return _TRAVAS.setdefault(cnpj, threading.Lock())


def _ler(cnpj: str) -> tuple[dict | None, float]:
    """(estado, hora da última consulta à lista)."""
    try:
        with gzip.open(_arquivo(cnpj), "rt", encoding="utf-8") as fh:
            e = json.load(fh)
        return e, e["lido_em"]
    except (OSError, ValueError, KeyError, TypeError, EOFError, zlib.error):   # cache corrompido: lê tudo de novo
        return None, 0.0


def _salvar(cnpj: str, e: dict) -> None:
    etf_cvm._gravar(_arquivo(cnpj), gzip.compress(json.dumps(e, ensure_ascii=False).encode()))


def _completar(sigla: str, cnpj: str) -> None:
    """Baixa os dias antigos em lotes, um fundo por vez, soltando as travas entre eles para a tela não esperar."""
    try:
        while True:
            while _NA_TELA:
                time.sleep(0.3)
            with _UM_POR_VEZ, _trava(cnpj):
                e, _ = _ler(cnpj)
                if not e or not e["pendentes"]:
                    return
                lote, e["pendentes"] = e["pendentes"][:LOTE], e["pendentes"][LOTE:]
                antes = len(e["faltam"])
                _baixar(e, sigla, cnpj, lote)
                _salvar(cnpj, e)
                if len(e["faltam"]) - antes > LOTE // 2:   # o FNET parou de responder: o que faltou volta na próxima consulta
                    return
            time.sleep(0.3)
    finally:
        _COMPLETANDO.discard(cnpj)


def completar(ticker: str) -> None:
    """Dispara o que falta do histórico em segundo plano, um trabalho por fundo."""
    sigla = ticker.strip().upper()[:4]
    cnpj = (etf_cvm.fundos_b3().get(sigla) or {}).get("cnpj")
    with _TRAVA:
        if not cnpj or cnpj in _COMPLETANDO:
            return
        _COMPLETANDO.add(cnpj)
    threading.Thread(target=_completar, args=(sigla, cnpj), daemon=True).start()


def documentos(ticker: str, baixar: bool = True) -> dict | None:
    """Estado guardado do fundo: {dias, balancetes, proventos, regulamento, pendentes, faltam}. None se nunca foi lido e não deu para ler."""
    sigla = ticker.strip().upper()[:4]
    cnpj = etf_cvm.cnpj(ticker) if baixar else (etf_cvm.fundos_b3().get(sigla) or {}).get("cnpj")
    if not cnpj:
        return None
    with _trava(cnpj):
        e, lido = _ler(cnpj)
        if not baixar or time.time() - lido < VALIDADE_H * 3600 or not etf_cvm._tentar("fnet" + cnpj):
            return e
        _NA_TELA.append(cnpj)
        novo = json.loads(json.dumps(e)) if e else {"ate_id": 0, "dias": {}, "balancetes": {}, "proventos": {}, "regulamento": None, "pendentes": [], "faltam": []}
        try:
            _atualizar(novo, sigla, cnpj)
        except (OSError, ValueError, KeyError):
            etf_cvm._FALHOU["fnet" + cnpj] = time.time()
            return e
        finally:
            _NA_TELA.remove(cnpj)
        novo["lido_em"] = time.time()
        _salvar(cnpj, novo)
        return novo


# ------------------------------------------------------------------ contas
def cotas(e: dict) -> list[list]:
    """[[dia, cota na base de hoje, patrimônio, cotistas]] em ordem, com desdobramento e grupamento de cotas desfeitos."""
    linhas = [[d, *v[1]] for d, v in sorted(e["dias"].items())]
    fator = 1.0
    for i in range(len(linhas) - 1, 0, -1):
        antes, agora = linhas[i - 1], linhas[i]
        r = agora[1] / antes[1]
        q = (agora[2] / agora[1]) / (antes[2] / antes[1])
        k = round(1 / r) if r < 1 else round(r)
        vezes = k if r < 1 else 1 / k
        agora[1] *= fator
        # a cota se divide por k e a quantidade se multiplica por k no mesmo dia: não é mercado
        if k >= 2 and abs(r * vezes - 1) < 0.2 and abs(q / vezes - 1) < 0.2:
            fator /= vezes
    if linhas:
        linhas[0][1] *= fator
    return linhas


def _so_na_b3(ticker: str, avisados: list[dict]) -> list[dict]:
    """Proventos que a B3 publicou e o fundo não avisou no FNET. Aviso que a memória da bolsa ainda não tem entra nela agora:
    a coleta do dia pode ter passado antes de o app ler o FNET, e o retorno começaria tarde demais."""
    import bolsa_eventos as be
    import bolsa_historica as bh
    iso = lambda d: f"{d // 10000:04d}-{d // 100 % 100:02d}-{d % 100:02d}" if d else None  # noqa: E731
    try:
        conn = bh.conectar()
        ler = lambda: conn.execute("SELECT tipo, data_com, data_pagamento, valor FROM evento WHERE ticker = ? AND fonte = 'b3' AND valor > 0 "  # noqa: E731
                                   "AND data_com IS NOT NULL", (ticker,)).fetchall()
        try:
            linhas = ler()
            guardados = {(t, iso(c), round(v, 6)) for t, c, _, v in linhas}
            if any((p["tipo"], p["data_com"], round(p["valor"], 6)) not in guardados for p in avisados) and \
                    conn.execute("SELECT 1 FROM ativo_b3 WHERE ticker = ?", (ticker,)).fetchone():
                be.juntar_avisos_etf(conn, ticker)
                linhas = ler()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    vistos = {(p["tipo"], p["data_com"]) for p in avisados}
    return [{"tipo": t, "data_com": iso(c), "pagamento": iso(p), "valor": v} for t, c, p, v in linhas if (t, iso(c)) not in vistos]


def proventos(e: dict) -> list[dict]:
    """Proventos pagos, sem repetir aviso reenviado: vale o último aviso de cada data com."""
    por_data: dict[tuple, dict] = {}
    for _, lista in sorted(e["proventos"].items(), key=lambda x: int(x[0])):
        for p in lista:
            por_data[(p["tipo"], p["data_com"])] = p
    return sorted(por_data.values(), key=lambda p: p["data_com"])


def _retorno_total(linhas: list[list], provs: list[dict], brutas: dict) -> list[tuple[str, float]]:
    """Cota com os proventos reinvestidos no primeiro dia depois da data com."""
    dias, cotistas, out = [x[0] for x in linhas], 1.0, []
    por_dia: dict[int, float] = {}
    for p in provs:
        i = bisect.bisect_right(dias, p["data_com"])
        if 0 < i < len(dias):
            por_dia[i] = por_dia.get(i, 0.0) + p["valor"] / brutas[dias[i]][1][0]
    for i, x in enumerate(linhas):
        cotistas *= 1 + por_dia.get(i, 0.0)
        out.append((x[0], x[1] * cotistas))
    return out


def _despesa_do_mes(b: dict[str, dict]) -> dict[str, dict]:
    """Despesa de cada mês a partir do balancete, que acumula desde o começo do exercício.

    O exercício dos ETFs fecha em 31 de março: o acumulado de abril é o próprio mês, mesmo quando não cai (fundo novo pode ter em
    abril tanto quanto no exercício passado). Só continua o anterior se subiu no ritmo de um mês e já vale vários (T10R11).
    Fora de abril, a diferença entre um mês e o outro vale mesmo negativa, porque estorno e balancete repetido se compensam no
    mês seguinte (UTLL11 em 07/2026). Duas exceções:
    - exercício que não virou em abril e foi acertado depois (IVVB11 em 03/2026): sai o saldo antigo que vinha junto;
    - recomeço de fato em outro mês (ESGB11 em 09/2026): o novo acumulado cabe em um mês e o seguinte segue o ritmo normal.
    Quem mostra a virada é a taxa de administração, que corre todo dia; o total também cai quando estornam outra despesa."""
    meses = sorted(b)
    seguinte = lambda m: f"{int(m[:4]) + 1}-01" if m[5:] == "12" else f"{m[:4]}-{int(m[5:]) + 1:02d}"  # noqa: E731
    pares = [(a, m) for a, m in zip(meses, meses[1:]) if seguinte(a) == m]
    ritmos = {k: statistics.median([b[m][k] - b[a][k] for a, m in pares if b[m][k] > b[a][k]] or [0]) for k in (TAXA, DESPESAS)}
    caiu = lambda a, m, conta: b[a][conta] > 0 and b[m][conta] < 0.8 * b[a][conta]  # noqa: E731
    out, saldo_antigo = {}, None
    for a, m in pares:
        dif, depois = {k: b[m][k] - b[a][k] for k in b[m]}, b.get(seguinte(m))
        sinal = TAXA if b[a][TAXA] > 0 or b[m][TAXA] > 0 else DESPESAS   # taxa zerada nesses meses: vale o total
        ritmo = ritmos[sinal]
        if m[5:] == "04":
            # sem maio para comparar, só continua se já acumula mais de cinco meses: fundo novo confundiria (5PRE11 em 2026)
            normal, vezes = (depois[sinal] - b[m][sinal], 2) if depois and depois[sinal] > b[m][sinal] else (ritmo, 5)
            virou = not (0.5 * normal <= dif[sinal] <= 2 * normal and b[m][sinal] > vezes * normal)
            out[m], saldo_antigo = (b[m], None) if virou else (dif, b[a])
            continue
        out[m] = dif
        if caiu(a, m, sinal) and caiu(a, m, DESPESAS):
            if saldo_antigo:
                out[m] = {k: dif[k] + saldo_antigo[k] for k in dif}
            # queda em maio é acerto de abril (XETH11 em 2026)
            elif m[5:] != "05" and b[m][sinal] <= 1.6 * ritmo and (not depois or depois[sinal] - b[m][sinal] <= 2.5 * ritmo):
                out[m] = b[m]
            saldo_antigo = None
    return out


def custo(e: dict) -> dict | None:
    """Despesas dos últimos 12 balancetes divididas pelo patrimônio médio do período, ao ano."""
    b = {k: v[1] for k, v in e["balancetes"].items()}
    meses = sorted(b)
    if not meses:
        return None
    fluxo = _despesa_do_mes(b)
    if meses[0] == min(e["dias"], default="9999")[:7]:   # primeiro mês do fundo: o acumulado é o próprio mês
        fluxo[meses[0]] = b[meses[0]]
    usados, m = [], meses[-1]
    while m in fluxo and len(usados) < 12:
        usados.append(m)
        m = f"{int(m[:4]) - 1}-12" if m[5:] == "01" else f"{m[:4]}-{int(m[5:]) - 1:02d}"
    certos = [fluxo[m] for m in usados]
    por_mes: dict[str, list] = {}
    for d, v in sorted(e["dias"].items()):
        if usados and usados[-1] <= d[:7] <= usados[0]:
            por_mes.setdefault(d[:7], []).append(v[1][1])
    # com o histórico pela metade, mês já completo pesaria mais que os outros: até lá vale o fim de cada mês
    pl = [x for v in por_mes.values() for x in (v[-1:] if e["pendentes"] else v)]
    if len(certos) < MESES_MINIMOS or not pl:
        return None
    base = statistics.fmean(pl)
    ano = {k: sum(f[k] for f in certos) / len(certos) * 12 / base * 100 for k in certos[0]}
    partes = [{"nome": nome, "pct": round(ano[k], 4)} for k, nome in PARTES.items()]
    partes.append({"nome": "Outras despesas", "pct": round(ano[DESPESAS] - sum(ano[k] for k in PARTES), 4)})
    return {"pct": round(ano[DESPESAS], 4), "por_10_mil": round(ano[DESPESAS] * 100, 2), "meses": len(usados), "de": usados[-1], "ate": usados[0],
            "patrimonio_medio": round(base, 2), "partes": [p for p in partes if abs(p["pct"]) >= 0.0005]}


def _ano_antes(iso: str) -> str:
    return f"{int(iso[:4]) - 1}{iso[4:]}" if iso[5:] != "02-29" else f"{int(iso[:4]) - 1}-02-28"


def comparar(total: list[tuple[str, float]], indice: dict | None) -> dict:
    """Retorno da cota por ano, em 12 meses e desde o início, ao lado do índice nas mesmas datas."""
    dias, v = [x[0] for x in total], [x[1] for x in total]
    ini = 0
    if indice:   # os dois lados começam no mesmo dia
        while ini < len(dias) and dias[ini] < indice["t"][0]:
            ini += 1

    def nivel(dia: str) -> float | None:
        if not indice or dia > indice["ate"]:
            return None
        i = bisect.bisect_right(indice["t"], dia) - 1
        return indice["v"][i] if i >= 0 else None

    def trecho(a: int, b: int) -> dict:
        x, y = nivel(dias[a]), nivel(dias[b])
        f, i = v[b] / v[a] - 1, y / x - 1 if x and y else None
        return {"de": dias[a], "ate": dias[b], "fundo_pct": round(f * 100, 2), "indice_pct": None if i is None else round(i * 100, 2),
                "diferenca": None if i is None else round((f - i) * 100, 2)}

    if len(dias) < 2:
        return {"anos": [], "doze_meses": None, "inicio": None}
    fim = len(dias) - 1
    while indice and fim > ini and dias[fim] > indice["ate"]:   # o índice pode estar um dia atrás da cota
        fim -= 1
    anos = []
    for ano in sorted({d[:4] for d in dias}, reverse=True):
        a, b = bisect.bisect_left(dias, ano) - 1, bisect.bisect_left(dias, str(int(ano) + 1)) - 1
        parcial = a < 0 or b == len(dias) - 1 or bool(indice) and b > fim
        b = min(b, fim) if indice else b
        if b > max(a, 0):
            anos.append({"ano": int(ano), "parcial": parcial, **trecho(max(a, 0), b)})
    alvo = bisect.bisect_right(dias, _ano_antes(dias[fim])) - 1
    doze = trecho(alvo, fim) if alvo >= 0 else None
    desde = trecho(ini, fim) if fim > ini else None
    if desde:
        n = (date.fromisoformat(dias[fim]) - date.fromisoformat(dias[ini])).days / 365.25
        aa = lambda p: ((1 + p / 100) ** (1 / n) - 1) * 100  # noqa: E731
        desde["fundo_aa"] = round(aa(desde["fundo_pct"]), 2) if n >= 1 else None
        if n >= 1 and desde["indice_pct"] is not None:
            desde["indice_aa"] = round(aa(desde["indice_pct"]), 2)
            desde["diferenca_aa"] = round(aa(desde["fundo_pct"]) - aa(desde["indice_pct"]), 2)
    return {"anos": anos, "doze_meses": doze, "inicio": desde}


def _agio(px: dict, linhas: list[list]) -> dict | None:
    """Quanto o preço de fechamento ficou acima ou abaixo da cota do mesmo dia, na média dos últimos pregões."""
    if not px.get("ok"):
        return None
    preco = dict(zip(px["t"], px["c"]))
    pares = [(preco[x[0]] / x[1] - 1) * 100 for x in linhas[-3 * DIAS_AGIO:] if preco.get(x[0])][-DIAS_AGIO:]
    return {"pct": round(statistics.fmean(pares), 2), "dias": len(pares)} if len(pares) >= 5 else None


def informes(ticker: str) -> dict:
    """Contrato da tela: último informe, evolução mensal, custo ao ano e diferença para o índice."""
    if not etf_cvm._etf(ticker):
        return etf_cvm._erro(ticker)
    e = documentos(ticker)
    if e is None:
        return {"ok": False, "erro": "O sistema de documentos da B3 (FNET) não respondeu agora. Tente de novo em alguns minutos."}
    if e["pendentes"]:
        completar(ticker)
    linhas = cotas(e)
    if not linhas:
        return {"ok": True, "ticker": ticker, "vazio": True}
    nome, chave = INDICES.get(ticker[:4]) or ("", None)
    imposto = " O índice conta os dividendos cheios; o fundo os recebe com o imposto dos Estados Unidos já descontado." if chave == "SP500" else ""
    serie = benchmarks.serie(chave, desde=linhas[0][0]) if chave else None
    if serie and not serie["ok"]:
        serie = None
    linhas = [[*x[:3], x[3] if x[3] >= COTISTAS_MINIMOS else None] for x in linhas]
    from ativo_historico import precos
    provs = proventos(e)
    provs += _so_na_b3(ticker, provs)   # antes dos preços: pode gravar proventos que mudam o começo do retorno
    px = precos(ticker)
    # a B3 marca o dia ex mesmo quando ninguém publica o valor (NDIV11 até 04/2024): o retorno só vale depois disso
    conhecido = px.get("total_desde", "")
    desde = conhecido if provs and conhecido and conhecido > linhas[0][0] else None
    contar = [] if conhecido is None and not provs else [x for x in linhas if x[0] >= (desde or "")]
    meses: dict[str, list] = {}
    for d, cota, pl, cotistas in linhas:
        meses[d[:7]] = [d[:7], round(cota, 6), pl, cotistas]
    dia, cota, pl, cotistas = linhas[-1]
    ha_um_ano = next((x for x in reversed(linhas) if x[0] <= _ano_antes(dia)), None)
    return {"ok": True, "ticker": ticker, "dia": dia, "cota": round(cota, 6), "patrimonio": pl, "cotistas": cotistas,
            "cotistas_ano": ha_um_ano and ha_um_ano[3], "meses": list(meses.values()), "custo": custo(e), "agio": _agio(px, linhas),
            "indice": {"nome": nome, "fonte": serie["fonte"] if serie else "", "nota": serie["nota"] + imposto if serie else "", "sem_serie": bool(chave) and not serie} if nome else None,
            "retorno": comparar(_retorno_total(contar, provs, e["dias"]), serie), "retorno_desde": desde, "sem_valor": not contar, "pendentes": len(e["pendentes"]), "faltam": len(e["faltam"]),
            "regulamento": e["regulamento"] and {"data": e["regulamento"]["data"], "url": f"{URL}exibirDocumento?id={e['regulamento']['id']}"}}
