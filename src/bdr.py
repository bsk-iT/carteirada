"""BDR: programa na B3 e ligação com o papel de origem negociado nos Estados Unidos.

A fonte de mercado erra os números por BDR (AAPL34 saía com P/L de 42 mil) e converte cada ano de balanço por um dólar
diferente. Índices, balanços e lucro por ação vêm do papel de origem, em dólar; preço e proventos, do próprio BDR.
"""
import base64
import json
import os
import re
import sqlite3
import statistics
import threading
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import etf_cvm
import fii_cvm

HEADERS = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"}
URL_TV = "https://scanner.tradingview.com/{mercado}/scan"
URL_B3 = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/{metodo}/{pedido}"
# o final do código diz o programa (conferido com a lista da B3)
PROGRAMAS = {"31": "Patrocinado, nível I", "32": "Patrocinado, nível II", "33": "Patrocinado, nível III",
             "34": "Não patrocinado", "35": "Não patrocinado", "39": "BDR de ETF"}
BOLSAS = {"NASDAQ": "Nasdaq", "NYSE": "NYSE", "AMEX": "NYSE Arca / American", "CBOE": "Cboe"}
VALIDADE_MAPA_H = 24
VALIDADE_PROVENTOS_DIAS = 7
TOLERANCIA_PRECO = 0.12   # BDR pouco negociado fica com preço de dias atrás

_COLS_BR = ["name", "description", "close", "total_shares_outstanding_fundamental", "industry"]
_COLS_US = ["name", "description", "exchange", "close", "total_shares_outstanding_fundamental", "industry", "sector", "country", "currency",
            "fundamental_currency_code", "market_cap_basic", "price_earnings_ttm", "price_book_fq", "dividends_yield_current", "ebit_ttm",
            "enterprise_value_current", "earnings_per_share_diluted_yoy_growth_ttm", "total_revenue_yoy_growth_ttm", "type"]

_TRAVA = threading.Lock()      # memória do módulo, sempre por instantes
_BAIXANDO = threading.Lock()   # uma varredura por vez; quem já tem o mapa antigo não espera por ela
_MEMO: dict = {}
_FALHOU: dict[str, float] = {}


def eh_bdr(ticker: str) -> bool:
    return bool(re.fullmatch(r"[A-Z0-9]{4}(3[1-5]|39)", (ticker or "").strip().upper()))


def de_etf(ticker: str) -> bool:
    return eh_bdr(ticker) and ticker.strip().upper().endswith("39")


# ------------------------------------------------------------------ papel de origem
def _varrer(mercado: str, colunas: list[str], filtro: list[dict]) -> list[dict]:
    out: list[dict] = []
    while True:
        corpo = {"filter": filtro, "columns": colunas, "sort": {"sortBy": "name", "sortOrder": "asc"}, "range": [len(out), len(out) + 5000]}
        req = urllib.request.Request(URL_TV.format(mercado=mercado), json.dumps(corpo).encode(), HEADERS)
        with urllib.request.urlopen(req, timeout=40) as r:
            linhas = json.loads(r.read()).get("data") or []
        out += [{**dict(zip(colunas, x["d"])), "simbolo": x["s"]} for x in linhas]
        if len(linhas) < 5000:
            return out


_SEM_PESO = re.compile(r"\b(inc|corp|corporation|incorporated|company|cos?|ltd|limited|plc|the|group|s a|sa|nv|n v|ag|se|a s|as|lp|llc|class [a-c]|cl|"
                       r"holdings?|adr|gdr|ads|spon|sponsored|american depositary shares?|new|ord|ordinary|shares?|shs|trust|de|unit|registered)\b")


def _nome(texto: str) -> str:
    """Nome do emissor sem tipo de papel nem forma jurídica, para casar os dois lados."""
    s = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    s = re.split(r"\s(?:un\s?sponsored|sponsored|shs|brazilian|bdr)\b", s)[0].replace("u.s.", "us").replace("'", "")
    s = re.sub(r"\s-[a-d]-", " ", s)
    return re.sub(r"\s[a-d]$", "", " ".join(_SEM_PESO.sub(" ", re.sub(r"[^a-z0-9]+", " ", s)).split()))


def _da_descricao(texto: str) -> float | None:
    """'... Repr 0.05 Sh' -> 0,05 ação por BDR."""
    m = re.search(r"Repr\w*\.?\s*([\d.]+)\s*Sh", texto or "")
    return float(m[1]) or None if m else None


def _paridades(b: dict, u: dict) -> list[float]:
    """Ações por BDR segundo a descrição e segundo as quantidades emitidas (a fonte conta as ações da empresa em BDRs)."""
    ab, au = b.get("total_shares_outstanding_fundamental"), u.get("total_shares_outstanding_fundamental")
    return [p for p in (_da_descricao(b["description"]), au / ab if ab and au else None) if p]


# quantas ações da empresa cabem num ADR: a descrição do BDR conta ações, e o papel negociado nos EUA é o ADR
_ACOES_POR_ADR = (2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 50, 100, 0.5, 0.25, 0.2, 0.1)


def _paridades_do_adr(b: dict, u: dict) -> list[float]:
    d = _da_descricao(b["description"])
    if u["type"] != "dr" or not d:
        return []
    inteira = lambda p: abs(1 / p - round(1 / p)) < 0.01 * (1 / p) if p < 1 else abs(p - round(p)) < 0.01  # noqa: E731
    return [d / k for k in _ACOES_POR_ADR if inteira(d / k)]


def _desvio(b: dict, u: dict, dolar: float) -> tuple[float, float | None]:
    """(distância entre o preço do BDR e o da origem convertido, paridade que chega mais perto)."""
    if not b.get("close") or not u.get("close"):
        return 9.0, None
    longe = lambda p: abs(b["close"] / p / u["close"] / dolar - 1)  # noqa: E731
    certa = min(((longe(p), p) for p in _paridades(b, u)), default=(9.0, None))
    if certa[0] <= TOLERANCIA_PRECO:
        return certa
    return min(((longe(p), p) for p in _paridades_do_adr(b, u) if longe(p) <= 0.03), default=certa)


def _arredondar(p: float) -> float:
    """Paridade é sempre N BDRs por ação ou N ações por BDR; a conta pelas quantidades deixa resto."""
    n = 1 / p if p < 1 else p
    if abs(n - round(n)) / n > 0.03:
        return round(p, 6)
    return 1 / round(n) if p < 1 else float(round(n))


def casar(brs: list[dict], uss: list[dict]) -> dict[str, dict]:
    """BDR -> papel de origem. Vale nome igual no mesmo ramo; nome parecido só com o preço confirmando."""
    por_nome: dict[str, list[dict]] = {}
    por_inicio: dict[str, list[tuple[set, dict]]] = {}
    for u in uss:
        nm = _nome(u["description"])
        if nm:
            por_nome.setdefault(nm, []).append(u)
            por_inicio.setdefault(nm.split()[0], []).append((set(nm.split()), u))
    fundo = lambda b, u: (u["type"] == "fund") == b["name"].endswith("39")  # noqa: E731
    cambios = []
    for b in brs:
        us = [u for u in por_nome.get(_nome(b["description"]), []) if fundo(b, u)]
        p = _da_descricao(b["description"])
        if len(us) == 1 and p and b.get("close") and us[0].get("close"):
            cambios.append(b["close"] / p / us[0]["close"])
    if len(cambios) < 20:
        return {}
    dolar = statistics.median(cambios)   # o dólar que o próprio pregão usou, sem depender de outra fonte
    out = {}
    for b in brs:
        nm = _nome(b["description"])
        exatos = [u for u in por_nome.get(nm, []) if fundo(b, u)]
        cand = sorted(((*_desvio(b, u, dolar), u) for u in exatos), key=lambda x: x[0])
        # sem o preço para confirmar, só serve nome único no mesmo ramo: com duas classes de ação não dá para saber qual é
        if not cand or cand[0][0] > TOLERANCIA_PRECO and not (len(cand) == 1 and cand[0][2]["industry"] == b.get("industry") and not b["name"].endswith("39")):
            pals = set(nm.split())
            cand = sorted(((*_desvio(b, u, dolar), u) for q, u in por_inicio.get(nm.split()[0] if nm else "", [])
                           if fundo(b, u) and len(pals & q) / len(pals | q) >= 0.5), key=lambda x: x[0])
            if not cand or cand[0][0] > 0.03:
                continue
        desvio, par, u = cand[0]
        ev, ebit = u["enterprise_value_current"], u["ebit_ttm"]
        out[b["name"]] = {
            "simbolo": u["simbolo"], "codigo": u["name"], "bolsa": u["exchange"], "nome": u["description"], "emissor": _nome(u["description"]),
            "pais": u["country"], "setor": u["sector"], "ramo": u["industry"], "preco": u["close"], "moeda": u["currency"],
            "moeda_balanco": u["fundamental_currency_code"], "valor_mercado": u["market_cap_basic"], "pl": u["price_earnings_ttm"],
            "pvp": u["price_book_fq"], "dy": u["dividends_yield_current"], "ebit_ev": ebit / ev * 100 if ebit is not None and ev and ev > 0 else None,
            "cresc_lucro": u["earnings_per_share_diluted_yoy_growth_ttm"], "cresc_receita": u["total_revenue_yoy_growth_ttm"],
            "paridade": _arredondar(par) if par and desvio <= TOLERANCIA_PRECO else None, "preco_bdr": b["close"], "dolar": round(dolar, 4)}
    return out


def _mapa_guardado(arq: str) -> tuple[dict, float | None]:
    with _TRAVA:
        try:
            marca = (arq, os.path.getmtime(arq))
            if _MEMO.get("marca") != marca:
                with open(arq, encoding="utf-8") as fh:
                    _MEMO["mapa"] = json.load(fh)
                _MEMO["marca"] = marca
            return _MEMO["mapa"], (time.time() - marca[1]) / 3600
        except (OSError, ValueError):
            return {}, None


def mapa(baixar: bool = False) -> dict[str, dict]:
    """BDR -> papel de origem, refeito uma vez por dia. Sem `baixar`, só o que já está no computador."""
    arq = os.path.join(fii_cvm.CACHE, "bdr_origem.json")
    em_dia = lambda h: h is not None and h < VALIDADE_MAPA_H or time.time() - _FALHOU.get("mapa", 0) < etf_cvm.ESPERA_FALHA_S  # noqa: E731
    atual, idade_h = _mapa_guardado(arq)
    if not baixar or em_dia(idade_h) or not _BAIXANDO.acquire(blocking=not atual):
        return atual
    try:
        atual, idade_h = _mapa_guardado(arq)   # quem esperou encontra o mapa que o outro baixou
        if em_dia(idade_h):
            return atual
        try:
            novo = casar(_varrer("brazil", _COLS_BR, [{"left": "type", "operation": "equal", "right": "dr"}]),
                         _varrer("america", _COLS_US, [{"left": "type", "operation": "in_range", "right": ["stock", "dr", "fund"]},
                                                       {"left": "exchange", "operation": "in_range", "right": list(BOLSAS)}]))
        except (OSError, ValueError, KeyError):
            novo = {}
        if not novo:
            _FALHOU["mapa"] = time.time()
            return atual
        etf_cvm._gravar(arq, json.dumps(novo, ensure_ascii=False).encode())
        return novo
    finally:
        _BAIXANDO.release()


def origem(ticker: str, baixar: bool = False) -> dict | None:
    return mapa(baixar).get((ticker or "").strip().upper()) if eh_bdr(ticker) else None


def setor_id(ticker: str) -> str:
    """Setor do app a partir do setor e do ramo do papel de origem."""
    o = origem(ticker)
    if not o or de_etf(ticker):
        return "etf_indice" if de_etf(ticker) else "outros"
    ramo = (o["ramo"] or "").lower()
    for trecho, sid in (("bank", "bancos"), ("insurance", "seguradoras"), ("real estate", "construcao_imobiliario"), ("homebuilding", "construcao_imobiliario"),
                        ("water", "saneamento"), ("forest", "papel_celulose"), ("pulp", "papel_celulose"), ("containers", "papel_celulose"),
                        ("agricultur", "agronegocio"), ("aerospace", "industria_bens_capital"), ("food", "alimentos_bebidas"), ("beverages", "alimentos_bebidas")):
        if trecho in ramo and not ("retail" in ramo or "distributors" in ramo or "machinery" in ramo):
            return sid
    return {"finance": "servicos_financeiros", "energy minerals": "petroleo_gas", "utilities": "energia_eletrica", "non-energy minerals": "mineracao_siderurgia",
            "consumer non-durables": "varejo_consumo", "consumer durables": "varejo_consumo", "consumer services": "varejo_consumo", "retail trade": "varejo_consumo",
            "producer manufacturing": "industria_bens_capital", "industrial services": "industria_bens_capital", "transportation": "aviacao_transporte",
            "health services": "saude_farma", "health technology": "saude_farma", "technology services": "tecnologia", "electronic technology": "tecnologia",
            "communications": "telecom", "process industries": "quimicos"}.get((o["setor"] or "").lower(), "outros")


def financeiro(ticker: str) -> bool:
    return setor_id(ticker) in ("bancos", "seguradoras")


# ------------------------------------------------------------------ proventos e desdobramentos
_FATORES = (*(float(n) for n in range(2, 101)), *(1 / n for n in range(2, 101)), 1.5, 2 / 3, 2.5, 0.4)
JANELA_SESSOES = 7


def achar_desdobramentos(bdr: list[tuple[str, float]], fora: dict[str, float], do_yahoo: list[dict], fora_splits: list[tuple[str, float]] = ()) -> list[dict]:
    """Desdobramentos do BDR conferidos contra o papel de origem.

    O Yahoo perde parte deles (M2ST34 caiu a um décimo em 08/2024 sem registro) e inventa outros (BIAU39: a origem agrupou,
    o BDR não). O preço de origem já vem ajustado: se a razão entre os dois muda de patamar num pregão, foi o BDR que mudou.
    `bdr` é o preço nominal na B3; `fora`, o da origem ajustado; `fora_splits`, os desdobramentos da origem."""
    dias = [(d, p / fora[d]) for d, p in bdr if p > 0 and fora.get(d)]
    datas = [d for d, _ in dias]

    def degrau(i: int) -> float | None:
        """Por quanto a razão se multiplica do pregão i em diante; None sem pregões dos dois lados."""
        antes, depois = [r for _, r in dias[max(0, i - JANELA_SESSOES):i]], [r for _, r in dias[i:i + JANELA_SESSOES]]
        return statistics.median(depois) / statistics.median(antes) if min(len(antes), len(depois)) >= 3 else None

    iso = lambda n: f"{str(n)[:4]}-{str(n)[4:6]}-{str(n)[6:]}"  # noqa: E731
    dist = lambda a, b: abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).days)  # noqa: E731
    out: list[dict] = []
    i = 1
    while i < len(dias):
        salto = dias[i][1] / dias[i - 1][1]
        perto = [f for d, f in fora_splits if dist(d, datas[i]) <= 30]
        # mudança pequena (5:4) só conta quando a origem fez a mesma; sem isso é oscilação de papel pouco negociado
        pequena = 0.74 < salto < 1.35 and any(abs(f - 1) >= 0.1 and abs(salto * f - 1) < 0.07 for f in perto)
        g = degrau(i) if pequena or not 0.74 < salto < 1.35 else None
        if g and abs(salto / g - 1) < 0.15:
            # cisão da empresa de origem vem como desdobramento quebrado (Dell/VMware, 1,973): vale o fator dela
            la_fora = [f for f in perto if abs(g * f - 1) < (0.07 if pequena else 0.15)]
            f = la_fora[0] if la_fora else min(_FATORES, key=lambda x: abs(g * x - 1))
            # meses sem pregão deixam o dólar mudar no meio (AWII34 em 2020): sem a origem confirmar, só vale o que o câmbio não explica
            parado = dist(datas[i - 1], datas[i]) > 20
            if la_fora or not pequena and abs(g * f - 1) < 0.10 and not (parado and 0.53 < f < 1.9):
                out.append({"tipo": "desdobramento" if f > 1 else "grupamento", "tipo_original": "Conferido com o papel de origem",
                            "data_ex": int(datas[i].replace("-", "")), "fator": f, "proporcao": f"{f:g}:1" if f > 1 else f"1:{1 / f:g}"})
        i += 1
    achados = list(out)
    for e in do_yahoo:
        mesmo = next((a for a in achados if dist(iso(e["data_ex"]), iso(a["data_ex"])) <= 45 and abs(a["fator"] / e["fator"] - 1) < 0.15), None)
        if mesmo:   # vale a data em que o preço mudou na B3; a proporção do Yahoo só desempata o que a origem não confirmou
            if mesmo["fator"] not in [f for d, f in fora_splits if dist(d, iso(mesmo["data_ex"])) <= 30] and abs(mesmo["fator"] / e["fator"] - 1) < 0.05:
                mesmo.update({**e, "data_ex": mesmo["data_ex"]})
            continue
        if any(dist(iso(e["data_ex"]), iso(a["data_ex"])) <= 15 for a in achados):
            continue   # o preço mostrou outra proporção nesses dias: vale a que o pregão confirma
        i = next((k for k, d in enumerate(datas) if d >= iso(e["data_ex"])), None)
        g = degrau(i) if i else None
        if g is None or abs(g * e["fator"] - 1) < abs(g - 1):   # sem como medir, ou o preço acompanhou o evento
            out.append(e)
    return sorted(out, key=lambda e: e["data_ex"])


def conferir_desdobramentos(conn: sqlite3.Connection, ticker: str, do_yahoo: list[dict]) -> list[dict]:
    """O que veio do Yahoo, corrigido pelo preço de origem. Sem o papel de origem, fica como veio."""
    from ativo_historico import precos_da_origem
    px = precos_da_origem(ticker)
    if not px.get("t"):
        return do_yahoo
    nominal = [(f"{str(d)[:4]}-{str(d)[4:6]}-{str(d)[6:]}", float(p)) for d, p in conn.execute(
        "SELECT data, fechamento FROM pregao WHERE ticker = ? AND fechamento > 0 ORDER BY data", (ticker,))]
    fora_splits = []
    for d, r in px.get("desdobramentos") or []:
        a, _, b = str(r).partition(":")
        if a and b and float(b):
            fora_splits.append((d, float(a) / float(b)))
    return achar_desdobramentos(nominal, dict(zip(px["t"], px["c"])), do_yahoo, fora_splits)


def garantir_proventos(ticker: str) -> None:
    """A coleta de fundo da bolsa só varre ações e FIIs: o BDR é coletado quando alguém abre a ficha dele."""
    import bolsa_eventos as be
    import bolsa_historica as bh
    tk = ticker.strip().upper()
    with _TRAVA:
        trava = _MEMO.setdefault("travas", {}).setdefault(tk, threading.Lock())
    with trava:
        try:
            conn = bh.conectar()
            try:
                r = conn.execute("SELECT atualizado_em FROM cobertura_evento WHERE ticker = ? AND fonte = 'yahoo'", (tk,)).fetchone()
                if not r or datetime.fromisoformat(r[0]).date() <= (datetime.now() - timedelta(days=VALIDADE_PROVENTOS_DIAS)).date():
                    be.coletar_yahoo(conn, tk)
            finally:
                conn.close()
        except (sqlite3.Error, ValueError):
            pass   # base da bolsa ocupada ou ausente: a ficha segue sem os proventos


# ------------------------------------------------------------------ programa na B3
def _b3(metodo: str, pedido: dict) -> dict:
    p = base64.b64encode(json.dumps({"language": "pt-br", **pedido}).encode()).decode()
    with urllib.request.urlopen(urllib.request.Request(URL_B3.format(metodo=metodo, pedido=p), headers=HEADERS), timeout=20) as r:
        d = json.loads(r.read())
    return json.loads(d) if isinstance(d, str) else d


def _programas() -> dict[str, dict]:
    """Raiz do código -> registro na lista de BDRs da B3, refeita a cada `IDADE_MAX_DIAS`."""
    arq = os.path.join(fii_cvm.CACHE, "b3_bdrs.json")
    try:
        with open(arq, encoding="utf-8") as fh:
            atual = json.load(fh)
        if time.time() - os.path.getmtime(arq) < fii_cvm.IDADE_MAX_DIAS * 86400:
            return atual
    except (OSError, ValueError):
        atual = {}
    if time.time() - _FALHOU.get("programas", 0) < etf_cvm.ESPERA_FALHA_S:
        return atual
    try:
        pagina = lambda n: _b3("GetCompaniesBDR", {"pageNumber": n, "pageSize": 100})  # noqa: E731
        primeira = pagina(1)
        with ThreadPoolExecutor(4) as ex:
            todas = [primeira, *ex.map(pagina, range(2, primeira["page"]["totalPages"] + 1))]
        novo = {x["issuingCompany"]: {"cvm": x["codeCVM"], "empresa": x["companyName"], "desde": x["dateListing"], "categoria": x["describleCategoryBVMF"]}
                for d in todas for x in d["results"]}
    except (OSError, ValueError, KeyError, TypeError):
        novo = {}
    if not novo:
        _FALHOU["programas"] = time.time()
        return atual
    etf_cvm._gravar(arq, json.dumps(novo, ensure_ascii=False).encode())
    return novo


def ficha(ticker: str) -> dict:
    tk = ticker.strip().upper()
    if not eh_bdr(tk):
        return {"ok": False, "erro": f"{tk} não é um BDR."}
    p, det = _programas().get(tk[:4]) or {}, {}
    if p:
        try:
            det = _b3("GetDetail", {"codeCVM": p["cvm"]})
        except (OSError, ValueError):
            pass
    codigos = {x.get("code"): x.get("isin") for x in det.get("otherCodes") or []}
    o = origem(tk, baixar=True)
    if o:   # o yield da fonte sai errado em quem ela divide o dividendo por mil (XP): vale a soma dos pagamentos de 12 meses
        from ativo_historico import precos_da_origem
        px = precos_da_origem(tk)
        um_ano = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
        o = {**o, "dy": sum(v for d, v in px["proventos"] if d > um_ano) / px["c"][-1] * 100 if px.get("c") else None}
    return {"ok": True, "ticker": tk, "programa": PROGRAMAS[tk[4:]], "de_etf": de_etf(tk), "empresa": p.get("empresa") or (o or {}).get("nome"),
            "isin": codigos.get(tk) or fii_cvm.isin_do_ticker(tk), "depositario": (det.get("institutionPreferred") or det.get("institutionCommon") or "").strip() or None,
            "registro": "-".join(reversed(p["desde"].split("/"))) if p.get("desde") else None, "categoria": p.get("categoria"), "b3_ok": bool(det),
            "origem": {**o, "bolsa": BOLSAS.get(o["bolsa"], o["bolsa"])} if o else None}
