"""Criptoativos para consulta: as 250 maiores moedas, preço em reais, histórico, ETFs que têm e onde há par em real.

Preço, valor de mercado e quantidade emitida: CoinGecko, de graça e sem chave, com limite de poucos pedidos por minuto (daí as
memórias longas e os grupos lidos em segundo plano). Histórico: fechamento diário da Binance em dólar, com a Bitstamp antes de 2017 no
bitcoin, convertido pela PTAX. Código de moeda se repete entre projetos: só vale o par cujo preço bate com o da CoinGecko.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

import benchmarks
import bolsa_historica as bh
import etf_cvm
import fii_cvm

CG = "https://api.coingecko.com/api/v3/coins/markets?vs_currency=brl&order=market_cap_desc&per_page=250&page=1"
BINANCE = "https://api.binance.com/api/v3/"
BITSTAMP = "https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=1000&start="
MB = "https://api.mercadobitcoin.net/api/v4/"
ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,60}")
AGORA_S = 300
GRUPOS_S = 7 * 86400
PAUSA_CG_S = 30            # quatro pedidos por minuto já dão erro 429
PARES_S = 86400
DIFERENCA_MAX = 0.10
BURACO_DIAS = 3            # par que ficou suspenso e voltou costuma ser outra moeda com o mesmo código (LUNA em 2022)
# grupo na CoinGecko -> como aparece. A ordem decide quando a moeda está em mais de um
GRUPOS = {"stablecoins": "Stablecoin", "tokenized-products": "Ativo tokenizado", "exchange-based-tokens": "Corretora",
          "meme-token": "Meme", "decentralized-finance-defi": "Finanças (DeFi)", "smart-contract-platform": "Rede"}
MISTOS = re.compile(r"HIGH INCOME|CARRY|GOLD|OURO|ARBITRAGE|TREASUR|MOMENTUM")

_TRAVA = threading.Lock()
_TRAVA_HIST = threading.Lock()
_MEMO: dict = {}


# ------------------------------------------------------------------ rede e disco
def _json(url: str, timeout: int = 20):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _arquivo(nome: str) -> str:
    d = os.path.join(fii_cvm.CACHE, "cripto")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, nome)


def _ler(nome: str):
    try:
        with gzip.open(_arquivo(nome), "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, EOFError, ValueError):
        return None


def _guardar(nome: str, obj) -> None:
    etf_cvm._gravar(_arquivo(nome), gzip.compress(json.dumps(obj, ensure_ascii=False).encode(), 6))


# ------------------------------------------------------------------ lista
def ler_mercado(linhas: list[dict]) -> list[dict]:
    out = []
    for x in linhas:
        if not x.get("id") or not x.get("current_price") or not ID.fullmatch(x["id"]):
            continue
        var = lambda k: x.get(f"price_change_percentage_{k}_in_currency")  # noqa: E731
        out.append({"id": x["id"], "sigla": str(x.get("symbol") or "").upper(), "nome": x.get("name"), "posicao": x.get("market_cap_rank"), "preco": x["current_price"], "valor": x.get("market_cap") or None,
                    "volume": x.get("total_volume"), "d1": var("24h"), "d7": var("7d"), "d30": var("30d"), "m12": var("1y"), "em_circulacao": x.get("circulating_supply"),
                    "limite": x.get("max_supply"), "maximo": x.get("ath"), "maximo_data": str(x.get("ath_date") or "")[:10] or None, "do_maximo": x.get("ath_change_percentage"), "quando": x.get("last_updated")})
    if len(out) < 200:
        raise ValueError("lista da CoinGecko incompleta")
    return out


def _mercado() -> dict | None:
    with _TRAVA:
        g = _MEMO.get("mercado")
        if g and time.time() - g["lido"] < AGORA_S:
            return g
        if etf_cvm._tentar("cripto-mercado"):
            try:
                g = _MEMO["mercado"] = {"lido": time.time(), "itens": ler_mercado(_json(CG + "&price_change_percentage=24h,7d,30d,1y"))}
                _guardar("mercado.json.gz", g)
                return g
            except (OSError, ValueError, KeyError, AttributeError):
                etf_cvm._FALHOU["cripto-mercado"] = time.time()
        g = _MEMO["mercado"] = g or _ler("mercado.json.gz")   # a hora da leitura vai junto e a tela diz de quando é
        return g


def _grupos() -> dict[str, str]:
    """id -> grupo. Um pedido por grupo, uma vez por semana, espaçados em segundo plano."""
    with _TRAVA:
        g = _MEMO["grupos"] = _MEMO.get("grupos") or _ler("grupos.json.gz") or {}
        velho = any(time.time() - g.get(k, {"lido": 0})["lido"] > GRUPOS_S for k in GRUPOS)
        if velho and not _MEMO.get("lendo_grupos") and etf_cvm._tentar("cripto-grupos"):
            _MEMO["lendo_grupos"] = True
            threading.Thread(target=_ler_grupos, daemon=True, name="cripto-grupos").start()
    de: dict[str, str] = {}
    for k, nome in GRUPOS.items():
        for i in g.get(k, {"ids": []})["ids"]:
            de.setdefault(i, nome)
    return de


def _ler_grupos() -> None:
    """Cada grupo lido é guardado na hora: se a CoinGecko cortar no meio, a próxima tentativa segue do que falta."""
    try:
        for k in GRUPOS:
            g = _MEMO["grupos"]
            if time.time() - g.get(k, {"lido": 0})["lido"] <= GRUPOS_S:
                continue
            time.sleep(PAUSA_CG_S)
            _MEMO["grupos"] = {**g, k: {"lido": time.time(), "ids": [x["id"] for x in _json(f"{CG}&category={k}")]}}
            _guardar("grupos.json.gz", _MEMO["grupos"])
    except (OSError, ValueError, KeyError, TypeError):
        etf_cvm._FALHOU["cripto-grupos"] = time.time()
    finally:
        _MEMO["lendo_grupos"] = False


def _pares() -> dict[str, list[str]]:
    """Códigos com par em dólar e em real na Binance e em real no Mercado Bitcoin."""
    with _TRAVA:
        g = _MEMO.get("pares")
        if g and time.time() - g["lido"] < PARES_S:
            return g
        if etf_cvm._tentar("cripto-pares"):
            try:
                nomes = [x["symbol"] for x in _json(BINANCE + "ticker/price")]
                g = {"lido": time.time(), "usd": [x[:-4] for x in nomes if x.endswith("USDT")], "brl": [x[:-3] for x in nomes if x.endswith("BRL")],
                     "mb": [x[:-4] for x in _json(MB + "symbols")["symbol"] if x.endswith("-BRL")]}
                _guardar("pares.json.gz", g)
            except (OSError, ValueError, KeyError, TypeError):
                etf_cvm._FALHOU["cripto-pares"] = time.time()
        g = _MEMO["pares"] = g or _ler("pares.json.gz") or {"lido": 0, "usd": [], "brl": [], "mb": []}
        return g


def lista() -> dict:
    m = _mercado()
    if not m:
        return {"ok": False, "erro": "A CoinGecko não respondeu agora. Ela limita os pedidos por minuto: tente de novo em um minuto."}
    grupos, pares = _grupos(), _pares()
    real = set(pares["brl"]) | set(pares["mb"])
    itens = [{**{k: x[k] for k in ("id", "sigla", "nome", "posicao", "preco", "valor", "volume", "d1", "d30", "m12")}, "grupo": grupos.get(x["id"]), "em_real": x["sigla"] in real} for x in m["itens"]]
    return {"ok": True, "lido": m["lido"], "itens": itens, "grupos": sorted(set(grupos.values())), "lendo_grupos": bool(_MEMO.get("lendo_grupos"))}


# ------------------------------------------------------------------ histórico
def _dia(ms: float) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


def sem_buraco(pontos: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Só o trecho contínuo mais recente."""
    ini = 0
    for i in range(1, len(pontos)):
        if (date.fromisoformat(pontos[i][0]) - date.fromisoformat(pontos[i - 1][0])).days > BURACO_DIAS:
            ini = i
    return pontos[ini:]


def _binance(sigla: str, desde: str) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    ini = int(datetime.fromisoformat(desde).replace(tzinfo=timezone.utc).timestamp() * 1000)
    while True:
        v = _json(f"{BINANCE}klines?symbol={urllib.parse.quote(sigla)}USDT&interval=1d&limit=1000&startTime={ini}")
        out += [(_dia(k[0]), float(k[4])) for k in v]
        if len(v) < 1000:
            return out
        ini = v[-1][0] + 1


def _bitstamp(ate: str) -> list[tuple[str, float]]:
    out: dict[str, float] = {}
    ini, fim = 1313625600, int(datetime.fromisoformat(ate).replace(tzinfo=timezone.utc).timestamp())   # 18/08/2011
    while ini < fim:
        for k in _json(BITSTAMP + str(ini))["data"]["ohlc"]:
            d = _dia(int(k["timestamp"]) * 1000)
            if float(k["close"]) > 0 and d < ate:
                out[d] = float(k["close"])
        ini += 1000 * 86400
    return sorted(out.items())


def _em_dolar(x: dict) -> dict:
    """{"fonte", "p": [(dia, US$)]} até ontem no horário UTC. Guarda em disco e só busca os dias novos."""
    nome = f"h_{x['id']}.json.gz"
    hoje = datetime.now(timezone.utc).date().isoformat()
    ontem = (date.fromisoformat(hoje) - timedelta(days=1)).isoformat()
    with _TRAVA_HIST:
        g = _MEMO.get(nome) or _ler(nome)
        if g and g["p"][-1][0] >= ontem:
            _MEMO[nome] = g
            return g
        chave = "cripto-" + x["id"]
        if etf_cvm._tentar(chave):
            try:
                novos = _binance(x["sigla"], g["p"][-1][0] if g else "2017-01-01")
                antes = [tuple(p) for p in g["p"][:-1]] if g else _bitstamp(novos[0][0]) if x["id"] == "bitcoin" and novos else []
                p = sem_buraco([q for q in antes + novos if q[0] < hoje])
                if p:
                    g = {"fonte": "Bitstamp até 2017 e Binance depois" if x["id"] == "bitcoin" else "Binance", "p": p}
                    _guardar(nome, g)
            except (OSError, ValueError, KeyError, IndexError):
                etf_cvm._FALHOU[chave] = time.time()
        if g:
            _MEMO[nome] = g
        return g or {}


def _dolares() -> list[tuple[int, float]]:
    """PTAX. Vazia quando nunca foi baixada: a ficha ainda mostra o preço em dólar."""
    conn = bh.conectar()
    try:
        return benchmarks._atualizar_dolar(conn)
    except Exception:   # Banco Central fora do ar: vale o que já está guardado
        return benchmarks._ler(conn, "ptax")
    finally:
        conn.close()


def _achar(id_: str) -> tuple[dict | None, dict | None]:
    m = _mercado()
    return next((x for x in m["itens"] if x["id"] == id_), None) if m else None, m


def _bate(preco: float, referencia: float) -> bool:
    return abs(preco - referencia) <= referencia * DIFERENCA_MAX * (1 + 1e-9)


def _historico(x: dict, m: dict) -> dict | None:
    """Dia a dia em dólar e em real, ou None quando não há par confiável."""
    if x["sigla"] not in _pares()["usd"]:
        return None
    g = _em_dolar(x)
    if not g:
        return None
    usdt = next((y["preco"] for y in m["itens"] if y["id"] == "tether"), None)
    velho = (datetime.now(timezone.utc).date() - date.fromisoformat(g["p"][-1][0])).days
    # a comparação é com o fechamento de ontem: a variação do dia entra na conta
    d1 = x["d1"] or 0
    ontem = x["preco"] / (1 + d1 / 100) if d1 > -100 else x["preco"]
    if velho > BURACO_DIAS or not usdt or not any(_bate(g["p"][-1][1] * usdt, p) for p in (ontem, x["preco"])):
        return None
    dolar = _dolares()
    reais = benchmarks._em_reais([(int(d.replace("-", "")), v) for d, v in g["p"]], dolar)
    limite = int((datetime.strptime(str(dolar[-1][0]), "%Y%m%d") + timedelta(days=10)).strftime("%Y%m%d")) if dolar else 0
    return {"fonte": g["fonte"], "t": [d for d, _ in g["p"]], "usd": [v for _, v in g["p"]], "brl": [(benchmarks._iso(d), v) for d, v in reais if d <= limite]}


def dias_uteis(pontos: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Cripto fecha todo dia; CDI e bolsa, não. Só com os dias úteis (a segunda carrega o fim de semana) as datas casam e os 252 dias
    por ano das contas de risco valem também aqui."""
    from renda_fixa import dia_util
    return [p for p in pontos if dia_util(date.fromisoformat(p[0]))]


# ------------------------------------------------------------------ quem tem e onde comprar
def _etfs(x: dict, m: dict) -> dict:
    """ETFs da B3 com a moeda na carteira (CVM) e os que só acompanham ela, que costumam investir por um fundo lá fora."""
    import acao_cvm
    nome, sigla = (x["nome"] or "").upper(), re.escape(x["sigla"])
    com_sigla = re.compile(rf"{sigla}(?: *[-?] .*| USD(?: C20)?)?")
    d = acao_cvm.etfs_com(lambda p: p["tipo"] in ("Exterior", "Outros") and bool(com_sigla.fullmatch(p["nome"].upper().strip()) or p["nome"].upper().strip() == nome), x["sigla"], x["nome"], nome)
    fundos = {s + "11": f for s, f in etf_cvm.fundos_b3().items() if f["tipo"] == "ETF-CRIPTO"}
    itens = [y for y in d["itens"] if y["ticker"] in fundos]
    alvo = re.compile(rf"\b(?:{re.escape(nome)}{'|ETHER' if x['id'] == 'ethereum' else ''})\b")
    outras = re.compile(r"\b(?:" + "|".join(re.escape(y["nome"].upper()) for y in m["itens"] if y["id"] != x["id"] and (y["posicao"] or 999) <= 100) + r")\b")
    so = [] if (x["posicao"] or 999) > 100 or len(nome) < 3 else sorted(
        ({"ticker": t, "nome": f["nome"]} for t, f in fundos.items() if alvo.search(f["nome"].upper()) and not MISTOS.search(f["nome"].upper()) and not outras.search(f["nome"].upper())),
        key=lambda y: y["ticker"])
    so_t = {y["ticker"] for y in so}
    return {"mes": d["mes"], "so": so, "itens": [y for y in itens if y["ticker"] not in so_t]}


def _em_real(x: dict) -> list[dict]:
    """Preço de agora em quem negocia a moeda em real. Preço muito diferente é outra moeda com o mesmo código."""
    pares, out = _pares(), []
    for nome, tem, ler in (("Binance", x["sigla"] in pares["brl"], lambda: float(_json(f"{BINANCE}ticker/price?symbol={urllib.parse.quote(x['sigla'])}BRL", 6)["price"])),
                           ("Mercado Bitcoin", x["sigla"] in pares["mb"], lambda: float(_json(f"{MB}tickers?symbols={urllib.parse.quote(x['sigla'])}-BRL", 6)[0]["last"]))):
        if not tem:
            continue
        try:
            p = ler()
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
        if p and _bate(p, x["preco"]):
            out.append({"nome": nome, "preco": p, "diferenca": (p / x["preco"] - 1) * 100})
    return out


def ficha(id_: str) -> dict:
    if not ID.fullmatch(id_ or ""):
        return {"ok": False, "erro": "Moeda inválida."}
    x, m = _achar(id_)
    if not m:
        return lista()
    if not x:
        return {"ok": False, "erro": "Esta moeda não está entre as 250 maiores da CoinGecko."}
    h = _historico(x, m)
    usdt = next((y["preco"] for y in m["itens"] if y["id"] == "tether"), None)
    out = {"ok": True, **x, "lido": m["lido"], "grupo": _grupos().get(id_), "preco_usd": x["preco"] / usdt if usdt else None, "etfs": _etfs(x, m), "em_real": _em_real(x), "historico": None, "rentabilidade": None}
    if h:
        out["historico"] = {"fonte": h["fonte"], "brl": {"t": [d for d, _ in h["brl"]], "v": [float(f"{v:.6g}") for _, v in h["brl"]]}, "usd": {"t": h["t"], "v": h["usd"]}}
        u = dias_uteis(h["brl"])
        if len(u) > 1:
            out["rentabilidade"] = {"t": [d for d, _ in u], "a": [float(f"{v / u[0][1]:.8g}") for _, v in u]}
    return out


def precos(id_: str) -> dict:
    """Mesmo contrato da memória da bolsa, para a Análise."""
    x, m = _achar(id_) if ID.fullmatch(id_ or "") else (None, None)
    h = _historico(x, m) if x else None
    u = dias_uteis(h["brl"]) if h else []
    if len(u) < 2:
        return {"ok": False, "erro": "Não há histórico confiável desta moeda, ou a fonte não respondeu agora."}
    menor = min(v for _, v in u)   # base no menor valor: a Análise corta índice abaixo de 0,01, comum em moeda que caiu 99%
    a = [v / menor for _, v in u]
    return {"ok": True, "t": [d for d, _ in u], "c": a, "a": a, "total_desde": u[0][0], "fonte": h["fonte"],
            "avisos_memoria": ["Fechamento em dólar à meia-noite UTC (21h em Brasília), convertido pelo dólar PTAX. Entram só os dias úteis: a variação do fim de semana aparece no dia útil seguinte."]}
