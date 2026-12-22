"""FI-Infra: cota patrimonial diária, cadastro e carteira aberta por dentro dos fundos investidos.

O fundo listado na B3 só compra cotas de outros fundos da mesma gestora; as debêntures ficam neles. A carteira aqui é a
soma do que há dentro, na proporção que cabe ao fundo listado. Tudo pela CVM: informe diário e CDA, ligados pelo CNPJ da B3.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import etf_cvm
import fii_cvm

URL_DIARIO = "https://dados.cvm.gov.br/dados/FI/DOC/INF_DIARIO/DADOS/inf_diario_fi_{am}.zip"
URL_DEBENTURES = "https://www.debentures.com.br/exploreosnd/consultaadados/emissoesdedebentures/caracteristicas_e.asp?tip_deb=publicas&selecao="
MESES_CARTEIRA = 6         # cada mês é um arquivo de 15 MB com todos os fundos do país
NIVEIS = 4                 # fundo dentro de fundo: o listado, os da gestora e mais dois
PARTE_QUE_ABRE = 0.05      # abaixo disso o fundo investido é caixa, e abrir traria a carteira de um fundo qualquer
TOLERANCIA = 0.05          # diferença aceita entre a soma das posições de um fundo e o patrimônio que ele declara
_TRAVA = threading.Lock()
_MEMO: dict = {}


def _arquivo(nome: str) -> str:
    return os.path.join(fii_cvm.CACHE, nome)


def _baixar(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as r:
        return r.read()


def _mes_atras(n: int) -> str:
    a, m = divmod(date.today().year * 12 + date.today().month - 1 - n, 12)
    return f"{a}{m + 1:02d}"


def fundos(baixar: bool = True) -> dict[str, str]:
    """CNPJ -> ticker de todo FI-Infra da lista da B3."""
    if baixar:
        etf_cvm.fundos_b3(baixar=True)
        etf_cvm.completar_cnpjs("FI-INFRA")
    return {x["cnpj"]: s + "11" for s, x in etf_cvm.fundos_b3().items() if x["tipo"] == "FI-INFRA" and x.get("cnpj")}


def _guardado(nome: str, idade_dias: float | None, cnpjs: set[str], baixar: bool, montar) -> dict:
    """JSON compactado do mês. Refaz quando venceu ou quando entrou fundo novo na lista; sem rede, serve o que houver."""
    arq = _arquivo(nome)
    with _TRAVA:
        try:
            mt = os.path.getmtime(arq)
            if _MEMO.get(nome, (None,))[0] != mt:
                with gzip.open(arq, "rt", encoding="utf-8") as fh:
                    _MEMO[nome] = (mt, json.load(fh))
            d = _MEMO[nome][1]
            if not baixar or (cnpjs <= set(d["pedidos"]) and (idade_dias is None or time.time() - mt < idade_dias * 86400)):
                return d["fundos"]
        except (OSError, ValueError, KeyError, EOFError):
            d = None
        if not baixar or not etf_cvm._tentar(nome):
            return d["fundos"] if d else {}
    try:
        novo = montar()
        if not novo:
            raise ValueError("arquivo sem os fundos")
        etf_cvm._gravar(arq, gzip.compress(json.dumps({"pedidos": sorted(cnpjs), "fundos": novo}, ensure_ascii=False).encode()))
        return novo
    except Exception:   # mês ainda não publicado ou CVM fora do ar
        etf_cvm._FALHOU[nome] = time.time()
        return d["fundos"] if d else {}


# ------------------------------------------------------------------ informe diário
def ler_diario(raw: bytes, cnpjs: set[str]) -> dict[str, list]:
    """CNPJ -> [[data, cota, patrimônio, cotistas]] em ordem de data."""
    linhas = raw.split(b"\n")
    cab = linhas[0].decode("latin1").strip().split(";")
    i = {k: cab.index(k) for k in ("DT_COMPTC", "VL_QUOTA", "VL_PATRIM_LIQ", "NR_COTST")}
    ic = next(k for k, c in enumerate(cab) if c.startswith("CNPJ_FUNDO"))
    out: dict[str, list] = {}
    memo: dict[bytes, str | None] = {}
    for ln in linhas[1:]:
        p = ln.split(b";")
        if len(p) < len(cab):
            continue
        if p[ic] not in memo:
            c = fii_cvm._digitos(p[ic].decode("latin1"))
            memo[p[ic]] = c if c in cnpjs else None
        c = memo[p[ic]]
        cota = fii_cvm._n(p[i["VL_QUOTA"]].decode()) if c else None
        if cota:
            out.setdefault(c, []).append([p[i["DT_COMPTC"]].decode(), cota, fii_cvm._n(p[i["VL_PATRIM_LIQ"]].decode()),
                                          int(fii_cvm._n(p[i["NR_COTST"]].decode().strip()) or 0)])
    for v in out.values():
        v.sort()
    return out


def _diario(atras: int, cnpjs: set[str], baixar: bool) -> dict[str, list]:
    am = _mes_atras(atras)

    def montar():
        with zipfile.ZipFile(io.BytesIO(_baixar(URL_DIARIO.format(am=am)))) as zf:
            return ler_diario(zf.read(zf.namelist()[0]), cnpjs)
    return _guardado(f"infra_diario_{am}.json.gz", 1 if atras == 0 else fii_cvm.IDADE_MAX_DIAS if atras < 3 else None, cnpjs, baixar, montar)


def registros(baixar: bool = True) -> dict[str, dict]:
    """Ticker -> último dia informado: cota, patrimônio e cotistas, no formato dos informes de FII."""
    lista = fundos(baixar)
    if not lista:
        return {}
    meses = [_diario(n, set(lista), baixar) for n in (1, 0)]
    out = {}
    for c, tk in lista.items():
        dias = [d for m in meses for d in m.get(c, [])]
        if not dias:
            continue
        data, cota, pl, cotistas = dias[-1]
        out[tk] = {"tipo": "FI-Infra", "data": data, "cnpj": c, "nome": etf_cvm.fundo_b3(tk)["nome"], "vp_cota": cota, "patrimonio": pl,
                   "cotas": round(pl / cota) if pl else None,
                   # alguns administradores declaram um cotista só: é a central depositária da bolsa, não o número de investidores
                   "cotistas": cotistas if cotistas > 1 else None,
                   "classificacao": {"tipo": "FI-Infra", "subtipo": None, "segmento": None, "rotulo": "FI-Infra"}}
    return out


def dados(ticker: str, baixar: bool = True) -> dict:
    """Mesmo contrato de `fii_cvm.dados_fundo`, com a cota do informe diário."""
    isin = fii_cvm.isin_do_ticker(ticker)
    reg = registros(baixar).get(ticker)
    if not reg:
        return {"ok": False, "isin": isin, "motivo": "A CVM não respondeu com o informe diário deste fundo agora. Tente de novo em alguns minutos."}
    alvo = f"{int(reg['data'][:4]) - 1}{reg['data'][4:]}"
    atras = date.today().year * 12 + date.today().month - (int(alvo[:4]) * 12 + int(alvo[5:7]))
    lista = set(fundos(False))
    # começo de mês pode não ter pregão antes do dia procurado: o mês anterior completa
    antes = [d for n in (atras + 1, atras) for d in _diario(n, lista, baixar and n == atras).get(reg["cnpj"], []) if d[0] <= alvo]
    var = (reg["vp_cota"] / antes[-1][1] - 1) * 100 if antes else None
    try:
        cad = etf_cvm._cadastro().get(reg["cnpj"]) or {}
    except (OSError, KeyError, zipfile.BadZipFile):
        cad = {}
    return {"ok": True, "isin": isin, **{k: v for k, v in cad.items() if k not in ("nome", "patrimonio", "patrimonio_data")}, **reg,
            "inicio": cad.get("constituicao"), "vp_cota_12m_antes": antes[-1][1] if antes else None, "data_12m_antes": antes[-1][0] if antes else None,
            "variacao_vp_12m_pct": round(var, 2) if var is not None else None, "fonte": f"Informe diário da CVM ({reg['data']})"}


# ------------------------------------------------------------------ carteira por dentro (CDA)
def _grafo(zf: zipfile.ZipFile, raizes: set[str]) -> set[str]:
    """Os fundos listados mais os que pesam neles, nível a nível."""
    pl, cotas = {}, {}
    for nome in zf.namelist():
        if "_PL_" in nome:
            for x in etf_cvm._linhas(zf.read(nome)):
                pl[x.get("CNPJ_FUNDO_CLASSE") or x.get("CNPJ_FUNDO")] = fii_cvm._n(x.get("VL_PATRIM_LIQ")) or 0
        elif "BLC_2" in nome:
            for x in etf_cvm._linhas(zf.read(nome)):
                cotas.setdefault(x.get("CNPJ_FUNDO_CLASSE") or x.get("CNPJ_FUNDO"), []).append(
                    (x.get("CNPJ_FUNDO_CLASSE_COTA") or x.get("CNPJ_FUNDO_COTA"), fii_cvm._n(x.get("VL_MERC_POS_FINAL")) or 0))
    nivel = {c for c in pl if fii_cvm._digitos(c) in raizes}
    todos = set(nivel)
    for _ in range(NIVEIS - 1):
        nivel = {alvo for c in nivel for alvo, v in cotas.get(c, []) if alvo in pl and pl.get(c, 0) > 0 and v / pl[c] >= PARTE_QUE_ABRE} - todos
        todos |= nivel
    return {fii_cvm._digitos(c) for c in todos}


def linha_cda(x: dict, sigiloso: bool) -> dict:
    """Uma linha da carteira na CVM no formato curto que `etf_cvm._posicoes` lê."""
    t = x.get("TP_APLIC") or ""
    # na debênture a CVM dá o código (AESLA9), não o emissor
    emissor = x.get("CD_ATIVO") if t.upper().startswith("DEBÊNTURES") else x.get("EMISSOR") or x.get("NM_FUNDO_CLASSE_SUBCLASSE_COTA") or x.get("NM_FUNDO_COTA")
    return {k: v for k, v in {
        "t": t, "c": x.get("CD_ATIVO"), "d": x.get("DS_ATIVO"), "e": emissor, "s": x.get("CD_SELIC"), "m": x.get("DT_VENC") or x.get("DT_FIM_VIGENCIA"),
        "q": fii_cvm._n(x.get("QT_POS_FINAL")), "v": fii_cvm._n(x.get("VL_MERC_POS_FINAL")),
        "j": fii_cvm._digitos(x.get("CNPJ_FUNDO_CLASSE_COTA") or x.get("CNPJ_FUNDO_COTA") or x.get("CPF_CNPJ_EMISSOR") or x.get("CNPJ_EMISSOR")),
        "x": (x.get("DT_CONFID_APLIC") or "sim") if sigiloso else None}.items() if v}


def ler_cda(zf: zipfile.ZipFile, raizes: set[str]) -> dict[str, dict]:
    alvo = _grafo(zf, raizes)
    out: dict[str, dict] = {}
    memo: dict[str, str | None] = {}
    for nome in zf.namelist():
        if not re.search(r"cda_fi_(BLC_\d|CONFID|PL)_", nome):
            continue
        sigiloso = "CONFID" in nome
        for x in etf_cvm._linhas(zf.read(nome)):
            bruto = x.get("CNPJ_FUNDO_CLASSE") or x.get("CNPJ_FUNDO")
            if bruto not in memo:
                c = fii_cvm._digitos(bruto)
                memo[bruto] = c if c in alvo else None
            if not memo[bruto]:
                continue
            f = out.setdefault(memo[bruto], {"pl": None, "nome": x.get("DENOM_SOCIAL"), "linhas": []})
            if "_PL_" in nome:
                f["pl"] = fii_cvm._n(x.get("VL_PATRIM_LIQ"))
                continue
            f["linhas"].append(linha_cda(x, sigiloso))
    return out


def abrir(todos: dict[str, dict], cnpj: str) -> tuple[list[dict], list[dict]]:
    """(linhas do que há por dentro, fundos do caminho com o peso de cada um), na proporção do fundo listado."""
    linhas, caminho = [], {}
    base = todos[cnpj]["pl"] or 0

    fecha: dict[str, bool] = {}

    def aberto(c: str) -> bool:
        """Só abre o fundo cujas posições, descontado o que ele deve, fecham com o patrimônio: senão parte do valor sumiria."""
        if c not in fecha:
            f = todos.get(c) or {}
            fecha[c] = bool(f.get("pl")) and abs(sum(p["valor"] for p in etf_cvm._posicoes(f)) / f["pl"] - 1) <= TOLERANCIA
        return fecha[c]

    def descer(c: str, fator: float, visto: tuple):
        for x in todos[c]["linhas"]:
            v, alvo = (x.get("v") or 0) * fator, todos.get(x.get("j") or "")
            if x.get("t", "").upper().startswith("COTAS DE FUNDOS") and x.get("j") not in visto and len(visto) < NIVEIS and aberto(x.get("j") or ""):
                caminho[x["j"]] = {"nome": alvo["nome"], "pct": caminho.get(x["j"], {}).get("pct", 0) + (v / base * 100 if base else 0)}
                descer(x["j"], v / alvo["pl"], (*visto, x["j"]))
            else:
                linhas.append({**x, "v": v, "q": (x.get("q") or 0) * fator})
    descer(cnpj, 1.0, (cnpj,))
    return linhas, sorted(({**f, "pct": round(f["pct"], 2)} for f in caminho.values()), key=lambda f: -f["pct"])


def _mes(am: str, atras: int, cnpjs: set[str]) -> dict[str, dict]:
    def montar():
        with zipfile.ZipFile(io.BytesIO(_baixar(etf_cvm.URL_CDA.format(am=am)))) as zf:
            return ler_cda(zf, cnpjs)
    # o sigilo cai em até 90 dias: os meses recentes são relidos
    return _guardado(f"infra_carteira_{am}.json.gz", fii_cvm.IDADE_MAX_DIAS if atras <= etf_cvm.MESES_REVISTOS else None, cnpjs, True, montar)


def debentures() -> dict[str, dict]:
    """Código -> emissor e índice, da lista pública do Sistema Nacional de Debêntures."""
    arq = _arquivo("debentures_snd.json")
    try:
        with open(arq, encoding="utf-8") as fh:
            guardado = json.load(fh)
        if time.time() - os.path.getmtime(arq) < fii_cvm.IDADE_MAX_DIAS * 86400:
            return guardado
    except (OSError, ValueError):
        guardado = {}
    if not etf_cvm._tentar("debentures"):
        return guardado
    try:
        novo = ler_debentures(_baixar(URL_DEBENTURES))
        if len(novo) < 1000:
            raise ValueError("lista incompleta")
        etf_cvm._gravar(arq, json.dumps(novo, ensure_ascii=False).encode())
        return novo
    except Exception:
        etf_cvm._FALHOU["debentures"] = time.time()
        return guardado


def ler_debentures(raw: bytes) -> dict[str, dict]:
    cab, out = None, {}
    for ln in raw.decode("latin1").splitlines():
        p = [x.strip() for x in ln.split("\t")]
        if p[0] == "Codigo do Ativo":
            cab = {k: i for i, k in reversed(list(enumerate(p)))}
        elif cab and len(p) > cab["indice"] and p[0]:
            out[p[0]] = {"emissor": p[cab["Empresa"]], "indice": p[cab["indice"]]}
    return out


def carteira(ticker: str, mes: str = "") -> dict:
    lista = fundos()
    c = next((k for k, t in lista.items() if t == ticker), None)
    if not c:
        return {"ok": False, "erro": "A B3 não respondeu com o CNPJ deste fundo agora. Tente de novo em alguns minutos."}
    with ThreadPoolExecutor(3) as ex:
        lidos = list(ex.map(lambda n: (_mes_atras(n), _mes(_mes_atras(n), n, set(lista))), range(MESES_CARTEIRA, 0, -1)))
    hist, caminhos = {}, {}
    for am, todos in lidos:
        if c in todos:
            m = f"{am[:4]}-{am[4:]}"
            linhas, caminhos[m] = abrir(todos, c)
            hist[m] = {"pl": todos[c]["pl"], "linhas": linhas}
    if not hist:
        return {"ok": False, "erro": f"A CVM não tem carteira publicada de {ticker}, ou não respondeu agora."}
    return responder(ticker, c, hist, caminhos, mes)


def responder(ticker: str, c: str, hist: dict[str, dict], caminhos: dict[str, list], mes: str) -> dict:
    """Contrato da aba Composição para carteira aberta por dentro, com emissor e índice das debêntures."""
    d = etf_cvm.montar_carteira(ticker, c, hist, mes)
    snd = debentures()
    indices: dict[str, float] = {}
    for p in d["posicoes"]:
        p["quantidade"] = round(p["quantidade"])   # a parte que cabe ao fundo listado quase nunca dá número inteiro
        reg = snd.get(p["nome"]) if p["tipo"] == "Debêntures" else None
        if reg:
            p["empresa"] = reg["emissor"]
        if p["tipo"] == "Debêntures" and not p["sigilo"]:
            k = {"DI": "CDI"}.get((reg or {}).get("indice"), (reg or {}).get("indice")) or "Não identificado"
            indices[k] = indices.get(k, 0) + (p["pct"] or 0)
    return {**d, "por_dentro": caminhos[d["mes"]], "indices": [{"indice": k, "pct": round(v, 2)} for k, v in sorted(indices.items(), key=lambda kv: -kv[1])]}
