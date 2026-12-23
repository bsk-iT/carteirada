"""Tesouro Direto para consulta: o que está à venda, taxa, preço e retorno de cada título.

Histórico: arquivo de preços do Tesouro Transparente, o mesmo que `tesouro.py` usa para dar valor à carteira. Agora: a tabela
que o site do Tesouro Direto mostra. O retorno usa o preço de resgate, que é o que o investidor recebe ao vender.

Os juros pagos não estão em nenhum arquivo aberto, mas a regra de cada título diz o valor exato (`_pagamento`).
"""
from __future__ import annotations

import bisect
import csv
import gzip
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

import etf_cvm
import fii_cvm
from tesouro import EDUCA, IGPM, IPCA_J, IPCA_P, PRE_J, PRE_P, RENDA, SELIC, URL, _iso, _num

URL_AGORA = "https://www.tesourodireto.com.br/o/rentabilidade/investir"
URL_RESGATE = "https://www.tesourodireto.com.br/o/rentabilidade/resgatar"
URL_IGPM = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.189/dados?formato=json"
FONTE = "Tesouro Transparente"
CONFERE_S = 3 * 3600       # o arquivo muda uma vez por dia útil
AGORA_S = 300
SIGLAS = {"SELIC": SELIC, "PRE": PRE_P, "PREJ": PRE_J, "IPCA": IPCA_P, "IPCAJ": IPCA_J, "IGPMJ": IGPM, "RENDA": RENDA, "EDUCA": EDUCA, "RESERVA": "Tesouro Reserva"}
SIGLA = {v: k for k, v in SIGLAS.items()}
ID = re.compile(r"(?:" + "|".join(SIGLAS) + r")-[0-9]{8}")
CORRECAO = {IPCA_P: "IPCA", IPCA_J: "IPCA", RENDA: "IPCA", EDUCA: "IPCA", IGPM: "IGP-M", SELIC: "SELIC", "Tesouro Reserva": "SELIC"}
PARCELAS = {EDUCA: 60, RENDA: 240}   # meses recebendo depois da conversão
# nome do mesmo título na carteira dos ETFs (código SELIC na CVM)
NOS_ETFS = {PRE_P: "Tesouro Prefixado (LTN)", SELIC: "Tesouro Selic (LFT)", IPCA_J: "Tesouro IPCA+ (NTN-B)", IGPM: "Tesouro IGP-M+ (NTN-C)", PRE_J: "Tesouro Prefixado com juros (NTN-F)"}

_TRAVA = threading.Lock()
_MEMO: dict = {}


# ------------------------------------------------------------------ dados
def ler_precos(texto: str) -> dict[tuple[str, str], list[tuple]]:
    """(tipo, vencimento) -> [(dia, taxa de compra, taxa de resgate, preço de compra, preço de resgate)], só do que ainda não venceu."""
    linhas = csv.reader(io.StringIO(texto), delimiter=";")
    cab = [h.strip().lower() for h in next(linhas, [])]
    i = [cab.index(k) for k in ("tipo titulo", "data vencimento", "data base", "taxa compra manha", "taxa venda manha", "pu compra manha", "pu venda manha")]
    out: dict[tuple[str, str], list[tuple]] = {}
    for x in linhas:
        if len(x) < len(cab):
            continue
        venda = _num(x[i[6]])
        if venda:   # dias de suspensão vêm com preço zero
            out.setdefault((x[i[0]].strip(), _iso(x[i[1]])), []).append((_iso(x[i[2]]), _num(x[i[3]]), _num(x[i[4]]), _num(x[i[5]]) or None, venda))
    if not out:
        raise ValueError("arquivo do Tesouro sem preços")
    ultimo = max(max(v)[0] for v in out.values())
    return {k: sorted(v) for k, v in out.items() if k[1] > ultimo and k[0] in SIGLA}


def _arquivo() -> str:
    os.makedirs(fii_cvm.CACHE, exist_ok=True)
    return os.path.join(fii_cvm.CACHE, "tesouro_direto.csv.gz")


def _precos() -> dict[tuple[str, str], list[tuple]] | None:
    """Preços guardados, conferindo no Tesouro se há dia novo. Sem rede, serve o que houver."""
    with _TRAVA:
        g = _MEMO.get("precos")
        if g and time.time() - g["conferido"] < CONFERE_S:
            return g["series"]
        arq, marca, texto = _arquivo(), (g or {}).get("marca", ""), None
        if not g:
            try:
                with gzip.open(arq, "rt", encoding="utf-8") as fh:
                    marca, texto = fh.readline().strip(), fh.read()
                g = _MEMO["precos"] = {"marca": marca, "conferido": 0, "series": ler_precos(texto)}
            except (OSError, EOFError, ValueError):
                marca = ""
        if not etf_cvm._tentar("tesouro-precos"):
            return g and g["series"]
        cab = {"User-Agent": "Mozilla/5.0", **({"If-Modified-Since": marca} if g and marca else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(URL, headers=cab), timeout=120) as r:
                novo, marca = r.read().decode("utf-8", "replace"), r.headers.get("Last-Modified") or ""
            g = _MEMO["precos"] = {"marca": marca, "conferido": time.time(), "series": ler_precos(novo)}
            _MEMO.pop("lista", None)
            etf_cvm._gravar(arq, gzip.compress(f"{marca}\n{novo}".encode(), 6))
        except urllib.error.HTTPError as e:
            if e.code != 304:
                etf_cvm._FALHOU["tesouro-precos"] = time.time()
            elif g:
                g["conferido"] = time.time()
        except (OSError, ValueError, IndexError):
            etf_cvm._FALHOU["tesouro-precos"] = time.time()
        return g and g["series"]


def _json(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def ler_agora(investir: dict, resgatar: dict) -> dict[tuple[str, str], dict]:
    """Tabela do site: (tipo, vencimento) -> taxas e preços de agora. `a_venda` só para o que o investidor pode comprar."""
    out: dict[tuple[str, str], dict] = {}
    for tabela, a_venda in ((resgatar, False), (investir, True)):
        for x in (t for grupo in tabela.values() if isinstance(grupo, list) for t in grupo):
            tipo = re.sub(r" \d{4}$", "", str(x.get("treasuryBondName") or ""))
            if tipo not in SIGLA:
                continue
            out[(tipo, str(x["maturityDate"])[:10])] = {
                "a_venda": a_venda, "isin": x.get("isinCode"), "minimo": x.get("investmentBondMinimumValue") or None, "quando": str(x.get("lastMarketPricingDate") or "")[:16],
                "taxa_compra": _taxa(x.get("investmentProfitabilityIndexerName")), "taxa_resgate": _taxa(x.get("redemptionProfitabilityFeeIndexerName")),
                "pu_compra": x.get("unitaryInvestmentValue") or None, "pu_resgate": x.get("unitaryRedemptionValue") or None}
    return out


def _taxa(s) -> float | None:
    """ "IPCA + 7,43%" -> 7.43; "SELIC" -> 0.0 """
    m = re.search(r"([+\-−])?\s*([\d.,]+)\s*%", str(s or ""))
    if not m:
        return 0.0 if str(s or "").strip().upper() == "SELIC" else None
    return float(m[2].replace(".", "").replace(",", ".")) * (-1 if m[1] in ("-", "−") else 1)


def _agora() -> dict[tuple[str, str], dict]:
    with _TRAVA:
        g = _MEMO.get("agora")
        if g and time.time() - g[0] < AGORA_S:
            return g[1]
        if etf_cvm._tentar("tesouro-agora"):
            try:
                g = _MEMO["agora"] = (time.time(), ler_agora(_json(URL_AGORA), _json(URL_RESGATE)))
                return g[1]
            except (OSError, ValueError, KeyError, AttributeError):
                etf_cvm._FALHOU["tesouro-agora"] = time.time()
        return {}   # tabela velha não vale como "agora": a tela usa o último dia do arquivo


# ------------------------------------------------------------------ valor corrigido e pagamentos
def _sem_furo(niveis: dict[str, float]) -> dict[str, float]:
    """Do mês-base até o primeiro mês que falta: depois de um furo o valor corrigido sairia menor que o real."""
    out, m = {}, "2000-06"
    while m in niveis:
        out[m] = niveis[m]
        m = _mes(m, 1)
    return out


def _niveis(indice: str) -> dict[str, float]:
    """AAAA-MM -> nível do índice de preços no fim do mês."""
    if indice == "IPCA":
        import benchmarks
        b = benchmarks.serie("IPCA", "2000-01-01")
        return _sem_furo({d[:7]: v for d, v in zip(b["t"], b["v"])}) if b["ok"] else {}
    g = _MEMO.get("igpm")
    if not g or time.time() - g[0] > 86400:
        arq = os.path.join(fii_cvm.CACHE, "igpm.json")
        linhas = None
        if etf_cvm._tentar("igpm"):
            try:
                linhas = _json(URL_IGPM)
                etf_cvm._gravar(arq, json.dumps(linhas).encode())
            except (OSError, ValueError):
                etf_cvm._FALHOU["igpm"] = time.time()
        if not linhas:
            try:
                with open(arq, encoding="utf-8") as fh:
                    linhas = json.load(fh)
            except (OSError, ValueError):
                return g[1] if g else {}
        nivel, out = 1.0, {}
        for x in linhas:
            nivel *= 1 + float(x["valor"]) / 100
            out[f"{x['data'][6:]}-{x['data'][3:5]}"] = nivel
        g = _MEMO["igpm"] = (time.time(), _sem_furo(out))
    return g[1]


def _mes(ym: str, n: int) -> str:
    a, m = divmod(int(ym[:4]) * 12 + int(ym[5:7]) - 1 + n, 12)
    return f"{a}-{m + 1:02d}"


def _corrigido(tipo: str, dia: str, niveis: dict[str, float]) -> float | None:
    """R$ 1.000 de julho de 2000 corrigidos até o mês anterior a `dia`. None se o índice ainda não saiu."""
    a, z = niveis.get("2000-06"), niveis.get(_mes(dia[:7], -1))
    return 1000 * z / a if a and z else None


def datas_de_pagamento(tipo: str, venc: str, de: str, ate: str) -> list[str]:
    """Dias em que o título paga antes do vencimento, depois de `de` e até `ate`."""
    if tipo in PARCELAS:
        meses = [_mes(venc[:7], -k) for k in range(PARCELAS[tipo])]
    elif tipo in (PRE_J, IPCA_J, IGPM):
        meses = [_mes(venc[:7], -6 * k) for k in range(1, 80)]
    else:
        return []
    return sorted(d for d in (m + venc[7:] for m in meses) if de < d <= ate and d < venc)


def _pagamento(tipo: str, venc: str, dia: str, niveis: dict[str, float]) -> float | None:
    """R$ por título. Prefixado paga 10% ao ano sobre R$ 1.000; IPCA+, 6% sobre o valor corrigido; o IGPM+ 2031, 12%."""
    if tipo == PRE_J:
        return 1000 * (1.10 ** 0.5 - 1)
    v = _corrigido(tipo, dia, niveis)
    if v is None:
        return None
    if tipo in PARCELAS:
        return v / PARCELAS[tipo]
    return v * ((1.12 if tipo == IGPM and venc == "2031-01-01" else 1.06) ** 0.5 - 1)


def retorno(tipo: str, venc: str, serie: list[tuple]) -> dict:
    """Retorno total em índice, com cada pagamento reinvestido no próprio título no dia em que o preço cai."""
    datas = datas_de_pagamento(tipo, venc, serie[0][0], serie[-1][0])
    niveis = _niveis("IGP-M" if tipo == IGPM else "IPCA") if datas and tipo != PRE_J else {}
    t, a, k, nivel, aviso = [serie[0][0]], [1.0], 0, 1.0, ""
    for antes, x in zip(serie, serie[1:]):
        caixa = 0.0
        while k < len(datas) and datas[k] <= x[0]:
            p = _pagamento(tipo, venc, datas[k], niveis)
            if p is None:
                return {"t": t, "a": a, "aviso": f"A conta vai até {_br(t[-1])}: falta o índice de inflação para saber quanto o título pagou em {_br(datas[k])}."}
            caixa += p
            k += 1
        nivel *= (x[4] + caixa) / antes[4]
        t.append(x[0])
        a.append(float(f"{nivel:.8g}"))
    return {"t": t, "a": a, "aviso": aviso}


# ------------------------------------------------------------------ telas
def _br(d: str) -> str:
    return "/".join(reversed(d.split("-")))


def _nome(tipo: str, venc: str) -> str:
    """O ano do Renda+ e do Educa+ é o da conversão, não o do vencimento."""
    return f"{tipo} {int(venc[:4]) - (PARCELAS[tipo] // 12 - 1 if tipo in PARCELAS else 0)}"


def _texto(tipo: str, taxa: float | None) -> str | None:
    if taxa is None:
        return None
    t = f"{abs(taxa):.3f}".rstrip("0")
    t = (t + "00")[:max(len(t), t.index(".") + 3)].replace(".", ",") + "%"
    indice = CORRECAO.get(tipo)
    if not indice:
        return f"{t} ao ano"
    return indice if tipo == "Tesouro Reserva" and not taxa else f"{indice} {'−' if taxa < 0 else '+'} {t}"


def _variacao(r: dict, alvo: str) -> float | None:
    i = bisect.bisect_right(r["t"], alvo) - 1
    if i < 0 or (date.fromisoformat(alvo) - date.fromisoformat(r["t"][i])).days > 10:
        return None
    return (r["a"][-1] / r["a"][i] - 1) * 100


def _um_ano_antes(d: str) -> str:
    return f"{int(d[:4]) - 1}{d[4:]}" if d[5:] != "02-29" else f"{int(d[:4]) - 1}-02-28"


def _linha(chave: tuple[str, str], serie: list[tuple] | None, agora: dict | None, no_ar: bool) -> dict:
    """`no_ar`: a tabela de agora respondeu. Sem ela não dá para dizer o que está à venda, e valem os números do último dia do arquivo."""
    tipo, venc = chave
    u = serie[-1] if serie else None
    a_venda = bool(agora and agora["a_venda"]) if no_ar else None
    if agora:
        taxa, taxa_r, pu, resgate, quando = (agora[k] for k in ("taxa_compra", "taxa_resgate", "pu_compra", "pu_resgate", "quando"))
    else:
        taxa, taxa_r, pu, resgate, quando = u[1], u[2], u[3], u[4], u[0]
    if a_venda is False:
        taxa = pu = None
    r = retorno(tipo, venc, serie) if serie else None
    completo = r and not r["aviso"]
    return {"id": f"{SIGLA[tipo]}-{venc.replace('-', '')}", "nome": _nome(tipo, venc), "tipo": tipo, "indice": CORRECAO.get(tipo, "PRÉ"), "venc": venc, "quando": quando, "a_venda": a_venda,
            "taxa": taxa, "taxa_texto": _texto(tipo, taxa), "taxa_resgate": taxa_r, "resgate_texto": _texto(tipo, taxa_r), "pu": pu, "pu_resgate": resgate, "minimo": agora["minimo"] if a_venda else None,
            "paga": "mensal" if tipo in PARCELAS else "semestral" if tipo in (PRE_J, IPCA_J, IGPM) else "no fim",
            "m12": _variacao(r, _um_ano_antes(r["t"][-1])) if completo else None, "ano": _variacao(r, f"{int(r['t'][-1][:4]) - 1}-12-31") if completo else None}


def lista() -> dict:
    s, agora = _precos(), _agora()
    if not s and not agora:
        return {"ok": False, "erro": "O Tesouro não respondeu agora. Tente de novo em alguns minutos."}
    s, hoje = s or {}, date.today().isoformat()
    itens = [_linha(k, s.get(k), agora.get(k), bool(agora)) for k in sorted(set(s) | set(agora), key=lambda k: (k[1], k[0])) if k[1] > hoje]
    return {"ok": True, "itens": itens, "agora": bool(agora), "ultimo": max((v[-1][0] for v in s.values()), default=None), "tipos": sorted({x["tipo"] for x in itens})}


def _chave(id_: str) -> tuple[str, str] | None:
    if not ID.fullmatch(id_ or ""):
        return None
    sigla, v = id_.split("-")
    return SIGLAS[sigla], f"{v[:4]}-{v[4:6]}-{v[6:]}"


def _etfs(tipo: str, venc: str) -> dict:
    import acao_cvm
    nome = NOS_ETFS.get(tipo)
    return acao_cvm.etfs_com(lambda p: p["tipo"] == "Títulos públicos" and p["nome"] == nome and p["vencimento"] == venc, venc) if nome else {"mes": None, "itens": []}


def ficha(id_: str) -> dict:
    chave = _chave(id_)
    if not chave:
        return {"ok": False, "erro": "Título inválido."}
    s, agora = _precos() or {}, _agora()
    serie = s.get(chave)
    if not serie and chave not in agora:
        return {"ok": False, "erro": "Este título já venceu, não existe ou o Tesouro não respondeu agora."}
    tipo, venc = chave
    hoje = date.today().isoformat()
    out = {"ok": True, **_linha(chave, serie, agora.get(chave), bool(agora)), "isin": (agora.get(chave) or {}).get("isin"), "correcao": CORRECAO.get(tipo),
           "conversao": f"{_mes(venc[:7], 1 - PARCELAS[tipo])}{venc[7:]}" if tipo in PARCELAS else None, "etfs": _etfs(tipo, venc),
           "proximos": [*datas_de_pagamento(tipo, venc, hoje, venc), venc][:6], "rentabilidade": None, "taxas": None}
    if serie:
        out["rentabilidade"] = retorno(tipo, venc, serie)
        out["cotacao"] = {"t": [x[0] for x in serie], "v": [x[4] for x in serie]}
        out["taxas"] = {"t": [x[0] for x in serie], "compra": [x[1] for x in serie], "resgate": [x[2] for x in serie]}
    return out


def precos(id_: str) -> dict:
    """Mesmo contrato da memória da bolsa, para a Análise."""
    chave = _chave(id_)
    serie = (_precos() or {}).get(chave) if chave else None
    if not serie:
        return {"ok": False, "erro": "O Tesouro ainda não publica histórico deste título, ou não respondeu agora."}
    r = retorno(*chave, serie)
    return {"ok": True, "t": r["t"], "c": r["a"], "a": r["a"], "total_desde": r["t"][0], "fonte": FONTE,
            "avisos_memoria": ["Preço de resgate de cada dia, com os juros pagos reinvestidos no próprio título. Antes do imposto e da custódia da B3.", *([r["aviso"]] if r["aviso"] else [])]}
