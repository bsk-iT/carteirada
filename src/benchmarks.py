"""Índices de referência para comparar um ativo, sempre em reais.

Cada série vem de fonte pública e fica guardada na tabela `indicador` do banco da bolsa (série `bm_ID`, valor = nível
do índice em reais). CDI e IPCA já são guardados por `bolsa_indicadores`. Índice sem fonte aberta usa um ETF que o
acompanha, e isso aparece em `nota`: a tela nunca chama o ETF de índice.
"""
from __future__ import annotations

import base64
import bisect
import io
import json
import re
import sqlite3
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import bolsa_historica as bh
import bolsa_indicadores as bi

ANO_MIN = 2000
ANO_B3 = {"IFIX": 2010, "IDIV": 2005, "IBSD": 2019, "IDVR": 2019, "IBBR": 2020}   # primeiro ano publicado; os outros começam em ANO_MIN
ANO_SEGUIDOS = 2017   # a cota oficial de ETF no FNET começa em 2018: antes disso a série do índice não teria uso
VALIDADE_H = 12
ESPERA_FALHA_S = 600

_B3 = "B3 (fechamento oficial do índice)"
_ANBIMA = "ANBIMA (histórico oficial do índice)"
_DOLAR = "convertido pelo dólar PTAX do Banco Central"
# id: (rótulo, nome, tipo, código na fonte, fonte, nota)
CATALOGO = {
    "CDI": ("CDI", "Taxa DI acumulada", "taxa", "cdi", "Banco Central (SGS 12)", ""),
    "IPCA": ("IPCA", "Inflação oficial do Brasil", "ipca", "ipca", "IBGE via Banco Central (SGS 433)", ""),
    "IFIX": ("IFIX", "Índice de Fundos Imobiliários", "b3", "IFIX", _B3, ""),
    "IBOV": ("Ibovespa", "Índice Bovespa", "b3", "IBOV", _B3, ""),
    "IDIV": ("IDIV", "Índice Dividendos", "b3", "IDIV", _B3, ""),
    "IMAB": ("IMA-B", "Títulos públicos ligados ao IPCA", "anbima", "IMAB", _ANBIMA, ""),
    "IMAB5": ("IMA-B 5", "Títulos ligados ao IPCA de até 5 anos", "anbima", "IMAB5", _ANBIMA, ""),
    "IMAB5MAIS": ("IMA-B 5+", "Títulos ligados ao IPCA acima de 5 anos", "anbima", "IMAB5MAIS", _ANBIMA, ""),
    "CPI": ("CPI", "Inflação dos Estados Unidos", "cpi", "CUUR0000SA0", f"BLS, {_DOLAR}", "Em reais, com a variação do dólar."),
    "SP500": ("S&P 500", "S&P 500 com dividendos", "yahoo", "^SP500TR", f"S&P via Yahoo, {_DOLAR}", "Em reais, com a variação do dólar."),
    "TSM": ("Ações globais (TSM)", "MSCI ACWI IMI, medido pelo ETF VT", "yahoo", "VT", f"Yahoo, {_DOLAR}",
            "O índice não tem fonte aberta: usa o ETF VT, em reais."),
    "TBMUS": ("Renda fixa EUA (TBMUS)", "Bloomberg US Aggregate, medido pelo ETF AGG", "yahoo", "AGG", f"Yahoo, {_DOLAR}",
              "O índice não tem fonte aberta: usa o ETF AGG, em reais."),
    "TBM": ("Renda fixa global (TBM)", "Bloomberg Global Aggregate, medido pelo ETF BNDW", "yahoo", "BNDW", f"Yahoo, {_DOLAR}",
            "O índice não tem fonte aberta: usa o ETF BNDW, em reais. Começa em setembro de 2018."),
}

# Índices que só servem para medir o ETF que os segue (etf_indices.py): ficam fora do menu de comparação
SEGUIDOS = {
    **{k: (k, n, "b3", k, _B3, "") for k, n in (
        ("SMLL", "Índice Small Cap"), ("IBXX", "IBrX 100"), ("IBXL", "IBrX 50"), ("ICO2", "Índice Carbono Eficiente"),
        ("IGCT", "Índice de Governança Corporativa Trade"), ("IMAT", "Índice de Materiais Básicos"),
        ("ISEE", "Índice de Sustentabilidade Empresarial"), ("IFNC", "Índice Financeiro"), ("UTIL", "Índice Utilidade Pública"),
        ("IFIL", "IFIX-L"), ("IBSD", "Ibovespa Smart Dividendos"), ("IBBR", "Ibovespa BR+"), ("IBHB", "Ibovespa Smart High Beta"),
        ("IBLV", "Ibovespa Smart Low Volatility"), ("IEEX", "Índice de Energia Elétrica"), ("IDVR", "Índice Diversidade"))},
    **{k: (r, r, "anbima", k, _ANBIMA, "") for k, r in (("IMAB5P2", "IMA-B 5 P2"), ("IRFMP2", "IRF-M P2"), ("IRFMP3", "IRF-M P3"))},
}
_TODOS = {**CATALOGO, **SEGUIDOS}

_TRAVAS = {k: threading.Lock() for k in (*_TODOS, "ptax")}
_FALHA: dict[str, tuple[float, str]] = {}


def catalogo() -> list[dict]:
    return [{"id": k, "rotulo": r, "nome": n, "fonte": f, "nota": o} for k, (r, n, _, _, f, o) in CATALOGO.items()]


def _iso(d: int) -> str:
    return f"{d // 10000:04d}-{d // 100 % 100:02d}-{d % 100:02d}"


def _pedir(url: str, corpo: bytes | None = None) -> bytes:
    cab = {"User-Agent": "Mozilla/5.0 (Carteirada)"}
    if corpo:
        cab["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=corpo, headers=cab), timeout=30) as r:
        return r.read()


# ------------------------------------------------------------------ fontes: [(AAAAMMDD, nível)]
def _b3_ano(indice: str, ano: int) -> list[tuple[int, float]]:
    pedido = base64.b64encode(json.dumps({"language": "pt-br", "index": indice, "year": str(ano)}).encode()).decode()
    d = json.loads(_pedir(f"https://sistemaswebb3-listados.b3.com.br/indexStatisticsProxy/IndexCall/GetPortfolioDay/{pedido}"))
    out = []
    for linha in (d or {}).get("results") or []:
        for mes in range(1, 13):
            v = linha.get(f"rateValue{mes}")
            if v:
                out.append((ano * 10000 + mes * 100 + int(linha["day"]), float(v.replace(".", "").replace(",", "."))))
    return sorted(out)


def _b3(indice: str, desde_ano: int) -> list[tuple[int, float]]:
    # a B3 às vezes responde vazio para um ano que existe (visto em 21/12/2026): pede de novo e, se continuar
    # vazio num ano já encerrado, desiste da atualização inteira para não guardar uma série com buraco
    def ano_certo(a: int) -> list[tuple[int, float]]:
        for espera in (0.5, 1.5, 3):
            linhas = _b3_ano(indice, a)
            if linhas:
                return linhas
            time.sleep(espera)
        return []

    anos = range(desde_ano, date.today().year + 1)
    with ThreadPoolExecutor(4) as ex:
        por_ano = dict(zip(anos, ex.map(ano_certo, anos)))
    furos = [a for a in anos if a < date.today().year and not por_ano[a]]
    if furos:
        raise RuntimeError(f"a B3 não devolveu {', '.join(map(str, furos))}")
    return [x for a in anos for x in por_ano[a]]


def _anbima(indice: str) -> list[tuple[int, float]]:
    raw = _pedir(f"https://s3-data-prd-use1-precos.s3.us-east-1.amazonaws.com/arquivos/indices-historico/{indice}-HISTORICO.xls")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:   # a extensão é .xls, o conteúdo é xlsx
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    base = date(1899, 12, 30)
    return [(int((base + timedelta(days=int(float(d)))).strftime("%Y%m%d")), float(v))
            for d, v in re.findall(r'<c r="B\d+" t="n"[^>]*><v>([\d.]+)</v></c><c r="C\d+" t="n"[^>]*><v>([\d.]+)</v>', xml)]


def _yahoo(simbolo: str) -> list[tuple[int, float]]:
    fim = int(time.time())
    d = json.loads(_pedir(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(simbolo)}"
                          f"?period1=946684800&period2={fim}&interval=1d&events=div"))["chart"]["result"][0]
    ind = d["indicators"]
    vals = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0]["close"]
    return [(int(time.strftime("%Y%m%d", time.gmtime(t))), float(v)) for t, v in zip(d["timestamp"], vals) if v]


def _cpi(serie: str) -> list[tuple[int, float]]:
    out = []
    for ano in range(ANO_MIN, date.today().year + 1, 10):   # a API aberta do BLS entrega até 10 anos por pedido
        corpo = json.dumps({"seriesid": [serie], "startyear": str(ano), "endyear": str(min(ano + 9, date.today().year))}).encode()
        d = json.loads(_pedir("https://api.bls.gov/publicAPI/v1/timeseries/data/", corpo))
        if d.get("status") != "REQUEST_SUCCEEDED":
            raise RuntimeError("BLS: " + "; ".join(d.get("message") or ["pedido recusado"])[:120])
        for x in d["Results"]["series"][0]["data"]:
            if re.fullmatch(r"M(0\d|1[0-2])", x["period"]) and re.fullmatch(r"[\d.]+", x["value"]):
                out.append((int(x["year"]) * 10000 + int(x["period"][1:]) * 100 + 1, float(x["value"])))
    return sorted(out)


# ------------------------------------------------------------------ guarda
def _ler(conn, serie: str) -> list[tuple[int, float]]:
    return [(r[0], r[1]) for r in conn.execute("SELECT data, valor FROM indicador WHERE serie = ? ORDER BY data", (serie,))]


def _gravar(conn, chave: str, serie: str, linhas, trocar_tudo: bool) -> None:
    if not linhas:
        raise RuntimeError("a fonte não devolveu dados")
    with conn:
        if trocar_tudo:
            conn.execute("DELETE FROM indicador WHERE serie = ?", (serie,))
        conn.executemany("INSERT OR REPLACE INTO indicador (serie, data, valor) VALUES (?,?,?)", [(serie, d, v) for d, v in linhas])
        conn.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES (?,?)", ("bm_" + chave, datetime.now().isoformat(timespec="seconds")))


def _vencido(conn, chave: str) -> bool:
    r = conn.execute("SELECT valor FROM meta WHERE chave = ?", ("bm_" + chave,)).fetchone()
    return not r or datetime.now() - datetime.fromisoformat(r[0]) > timedelta(hours=VALIDADE_H)


def _em_reais(linhas, dolar, mensal: bool = False) -> list[tuple[int, float]]:
    """Nível em dólar vezes a PTAX do dia (ou da última antes dele). Série mensal vale do dia 1º ao fim do mês dela."""
    out = []
    if mensal:
        por_mes = {d // 100: v for d, v in linhas}
        return [(d, por_mes[d // 100] * u) for d, u in dolar if d // 100 in por_mes]
    dias = [d for d, _ in dolar]
    for d, v in linhas:
        i = bisect.bisect_right(dias, d) - 1
        if i >= 0:
            out.append((d, v * dolar[i][1]))
    return out


def _atualizar_dolar(conn) -> list[tuple[int, float]]:
    with _TRAVAS["ptax"]:
        if _vencido(conn, "ptax"):
            ult = conn.execute("SELECT MAX(data) FROM indicador WHERE serie = 'ptax'").fetchone()[0]
            ini = datetime.strptime(str(ult), "%Y%m%d").date() if ult else date(ANO_MIN, 1, 1)
            novos = []
            while ini <= date.today():
                fim = min(date.today(), date(ini.year + 9, 12, 31))
                novos += bi._baixar(1, ini, fim)
                ini = date(ini.year + 10, 1, 1)
            _gravar(conn, "ptax", "ptax", novos, False)
        return _ler(conn, "ptax")


def _atualizar(conn, chave: str) -> None:
    _, _, tipo, codigo, _, _ = _TODOS[chave]
    serie = "bm_" + chave
    if tipo == "b3":
        ult = conn.execute("SELECT MAX(data) FROM indicador WHERE serie = ?", (serie,)).fetchone()[0]
        _gravar(conn, chave, serie, _b3(codigo, ult // 10000 if ult else ANO_B3.get(codigo, ANO_SEGUIDOS if chave in SEGUIDOS else ANO_MIN)), False)
    elif tipo == "anbima":
        _gravar(conn, chave, serie, _anbima(codigo), True)
    else:   # em dólar: o ajuste por dividendos muda o passado, então a série inteira é trocada
        linhas = _cpi(codigo) if tipo == "cpi" else _yahoo(codigo)
        _gravar(conn, chave, serie, _em_reais(linhas, _atualizar_dolar(conn), tipo == "cpi"), True)


def _niveis_taxa(conn, serie: str) -> list[tuple[int, float]]:
    nivel, out = 1.0, []
    for d, v in _ler(conn, serie):
        nivel *= 1 + v / 100
        out.append((d, nivel))
    return out


# ------------------------------------------------------------------ contrato
def serie(chave: str, desde: str = "", ate: str = "") -> dict:
    """{ok, id, rotulo, fonte, nota, aviso, ate, t: [iso], v: [nível]}. `ate` é o último dia em que o nível vale.
    Inclui a última observação antes de `desde`, para dar base a um início sem pregão do índice."""
    chave = str(chave or "").strip().upper()
    if chave not in _TODOS:
        return {"ok": False, "erro": f"Índice desconhecido: {chave}."}
    rotulo, nome, tipo, codigo, fonte, nota = _TODOS[chave]
    aviso = ""
    conn = bh.conectar()
    try:
        if tipo in ("taxa", "ipca"):
            linhas = _niveis_taxa(conn, codigo)
        else:
            with _TRAVAS[chave]:
                if _vencido(conn, chave):
                    quando, erro = _FALHA.get(chave, (0.0, ""))
                    if time.time() - quando > ESPERA_FALHA_S:
                        try:
                            _atualizar(conn, chave)
                            _FALHA.pop(chave, None)
                            erro = ""
                        except Exception as e:   # fonte fora do ar: usa o que já está guardado e avisa
                            erro = f"{e.__class__.__name__}: {str(e)[:100]}"
                            _FALHA[chave] = (time.time(), erro)
                    if erro:
                        aviso = f"Não consegui atualizar {rotulo} agora ({erro})."
            linhas = _ler(conn, "bm_" + chave)
    except sqlite3.Error as e:
        return {"ok": False, "id": chave, "rotulo": rotulo, "erro": f"Não consegui ler {rotulo} no banco da bolsa ({e})."}
    finally:
        conn.close()
    if not linhas:
        return {"ok": False, "id": chave, "rotulo": rotulo, "erro": aviso or f"Sem dados de {rotulo} guardados. Atualize a memória da bolsa."}
    ultimo = linhas[-1][0]
    vale_ate = date(ultimo // 10000, ultimo // 100 % 100, ultimo % 100)
    if tipo == "ipca":   # o índice do mês vale até o último dia dele
        vale_ate = (vale_ate.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    dias = [_iso(d) for d, _ in linhas]
    i = max(0, bisect.bisect_right(dias, desde) - 1) if desde else 0
    j = bisect.bisect_right(dias, ate) if ate else len(dias)
    return {"ok": True, "id": chave, "rotulo": rotulo, "nome": nome, "fonte": fonte, "nota": nota, "aviso": aviso,
            "ate": vale_ate.isoformat(), "t": dias[i:j], "v": [round(v, 6) for _, v in linhas[i:j]]}
