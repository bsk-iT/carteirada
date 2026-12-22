"""Dados oficiais de ETF: tipo pela lista da B3, cadastro e carteira mensal pela CVM.

A lista de fundos da B3 também confirma Fiagro, FI-Infra e FIP, que o histórico de pregões mistura com ETF (codbdi 14).
O ticker chega ao fundo pelo CNPJ que a B3 publica, nunca pelo nome. Carteira: arquivo CDA da CVM, mês a mês.
"""
from __future__ import annotations

import csv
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

import fii_cvm
from etf_indices import INDICES

# tipo na B3 -> (classe no app, rótulo do tipo)
TIPOS = {"ETF": ("etf", "Renda variável"), "ETF-RF": ("etf", "Renda fixa"), "ETF-FII": ("etf", "Fundos imobiliários"),
         "ETF-CRIPTO": ("etf", "Criptoativos"), "FI-INFRA": ("fi_infra", ""), "FIAGRO": ("fiagro", ""), "FIP": ("fip", "")}
URL_CDA = "https://dados.cvm.gov.br/dados/FI/DOC/CDA/DADOS/cda_fi_{am}.zip"
URL_CADASTRO = "https://dados.cvm.gov.br/dados/FI/CAD/DADOS/registro_fundo_classe.zip"
PRIMEIRO_MES = (2023, 1)      # a CVM publica a carteira de ETF em arquivo mensal desde aqui
MESES_REVISTOS = 4            # o sigilo da carteira cai em até 90 dias: os meses recentes são relidos
ESPERA_FALHA_S = 600
MAXIMO_SIMILARES = 15

# códigos SELIC como a ANBIMA publica na carteira do IMA
TITULOS = {"100000": "Tesouro Prefixado (LTN)", "210100": "Tesouro Selic (LFT)", "760199": "Tesouro IPCA+ (NTN-B)",
           "770100": "Tesouro IGP-M+ (NTN-C)", "950199": "Tesouro Prefixado com juros (NTN-F)"}
# começo do tipo na CVM, em maiúsculas (até 01/2024 o arquivo vinha todo assim) -> grupo na tela
GRUPOS = (
    ("AÇÕES", "Ações"), ("CERTIFICADO OU RECIBO DE DEPÓSITO", "Ações"), ("BRAZILIAN DEPOSITORY", "BDRs"), ("INVESTIMENTO NO EXTERIOR", "Exterior"),
    ("TÍTULOS PÚBLICOS", "Títulos públicos"), ("DEBÊNTURES", "Debêntures"), ("COTAS DE FUNDOS", "Cotas de fundos"),
    ("DISPONIBILIDADES", "Caixa"), ("OPERAÇÕES COMPROMISSADAS", "Caixa"), ("MERCADO FUTURO", "Futuros"),
    ("VALORES A RECEBER", "A receber"), ("COMPRAS A TERMO", "A receber"), ("VENDAS A TERMO", "A receber"),
    ("VALORES A PAGAR", "A pagar"), ("OBRIGAÇÕES", "A pagar"), ("OUTRAS OPERAÇÕES PASSIVAS", "A pagar"),
    ("DIFERENCIAL DE SWAP A RECEBER", "A receber"), ("DIFERENCIAL DE SWAP A PAGAR", "A pagar"), ("OPÇÕES", "Opções"),
    ("DEPÓSITOS A PRAZO", "Títulos de bancos"), ("TÍTULOS DE CRÉDITO PRIVADO", "Crédito privado"), ("TÍTULOS LIGADOS AO AGRO", "Crédito privado"),
)
SEM_SETOR = "Sem setor no catálogo"
SEM_COMPARAR = ("Caixa", "A receber", "A pagar", "Futuros")

_TRAVA = threading.Lock()
_MEMO: dict = {}
_FALHOU: dict[str, float] = {}


def _n(v) -> float:
    return fii_cvm._n(v) or 0.0


def _tentar(chave: str) -> bool:
    return time.time() - _FALHOU.get(chave, 0) > ESPERA_FALHA_S


def _gravar(arq: str, dados: bytes) -> None:
    os.makedirs(fii_cvm.CACHE, exist_ok=True)
    with open(arq + ".parcial", "wb") as fh:
        fh.write(dados)
    os.replace(arq + ".parcial", arq)


# ------------------------------------------------------------------ lista da B3
def _arq_lista() -> str:
    return os.path.join(fii_cvm.CACHE, "b3_fundos.json")


def _baixar_lista(atual: dict) -> tuple[dict, bool]:
    """(lista nova, completa?). Em pane a B3 responde "zero fundos" sem erro: o tipo que vier vazio mantém o que já se sabia."""
    out, completa = {}, True
    for tipo in TIPOS:
        do_tipo, pagina, total = {}, 1, 1
        try:
            while pagina <= total:
                d = fii_cvm._pedir_b3("GetListFunds", {"language": "pt-br", "typeFund": tipo, "pageNumber": pagina, "pageSize": 120})
                total = d["page"]["totalPages"]
                for x in d["results"]:
                    do_tipo[x["acronym"]] = {"tipo": tipo, "nome": x.get("fundName") or "", "id": x["id"]}
                pagina += 1
        except Exception:
            do_tipo = {}
        if not do_tipo:
            completa = False
            do_tipo = {s: x for s, x in atual.items() if x["tipo"] == tipo}
        out.update(do_tipo)
    return out, completa


def fundos_b3(baixar: bool = False) -> dict[str, dict]:
    """Sigla -> {tipo, nome, id, cnpj?}. Sem `baixar`, só o que já está no computador."""
    arq = _arq_lista()
    with _TRAVA:
        try:
            marca = (arq, os.path.getmtime(arq))
            if _MEMO.get("lista_marca") != marca:
                with open(arq, encoding="utf-8") as fh:
                    _MEMO["lista"] = json.load(fh)
                _MEMO["lista_marca"] = marca
            atual, idade = _MEMO["lista"], time.time() - marca[1]
        except (OSError, ValueError):
            atual, idade = {}, None
        inteira = {x["tipo"] for x in atual.values()} >= set(TIPOS)   # lista gravada antes de um tipo novo entrar no app
        if not baixar or (inteira and idade is not None and idade < fii_cvm.IDADE_MAX_DIAS * 86400) or not _tentar("lista"):
            return atual
        novo, completa = _baixar_lista(atual)
        for s, x in novo.items():
            if (atual.get(s) or {}).get("id") == x["id"] and atual[s].get("cnpj"):
                x["cnpj"] = atual[s]["cnpj"]
        if novo:
            _gravar(arq, json.dumps(novo, ensure_ascii=False).encode())
        if not completa:
            _FALHOU["lista"] = time.time()
            if novo:
                os.utime(arq, (0, 0))  # segue vencida: tenta de novo em 10 minutos
        return novo


def fundo_b3(ticker: str) -> dict | None:
    """Registro do papel na lista da B3: {tipo, nome, id, classe, rotulo}. Só cota principal (final 11)."""
    tk = (ticker or "").strip().upper()
    x = fundos_b3().get(tk[:4]) if re.fullmatch(r"[A-Z0-9]{4}11", tk) else None
    return {**x, "classe": TIPOS[x["tipo"]][0], "rotulo": TIPOS[x["tipo"]][1]} if x and x["tipo"] in TIPOS else None


def _buscar_cnpjs(siglas: list[str]) -> None:
    lista = fundos_b3()

    def um(s: str):
        try:
            d = fii_cvm._pedir_b3("GetDetailFund", {"language": "pt-br", "idFNET": lista[s]["id"], "idCEM": s, "typeFund": lista[s]["tipo"]})
            c = fii_cvm._digitos(d.get("cnpj"))
            return s, c if len(c) == 14 else None
        except Exception:
            return s, None
    faltam = [s for s in siglas if s in lista and not lista[s].get("cnpj") and _tentar("cnpj:" + s)]
    if not faltam:
        return
    with ThreadPoolExecutor(8) as ex:
        achados = dict(ex.map(um, faltam))
    _FALHOU.update({"cnpj:" + s: time.time() for s, c in achados.items() if not c})
    if not any(achados.values()):
        return
    with _TRAVA:
        idade = os.stat(_arq_lista())
        with open(_arq_lista(), encoding="utf-8") as fh:
            atual = json.load(fh)
        for s, c in achados.items():
            if c and s in atual:
                atual[s]["cnpj"] = c
        _gravar(_arq_lista(), json.dumps(atual, ensure_ascii=False).encode())
        os.utime(_arq_lista(), (idade.st_atime, idade.st_mtime))  # a idade é a da lista, não a do CNPJ acrescentado
        _MEMO.pop("lista_marca", None)


def completar_cnpjs(tipo: str = "ETF") -> None:
    """CNPJ de todos os fundos do tipo na lista. Cada código é perguntado à B3 uma vez só."""
    _buscar_cnpjs([s for s, x in fundos_b3().items() if x["tipo"].startswith(tipo)])


def cnpj(ticker: str) -> str | None:
    s = ticker.strip().upper()[:4]
    _buscar_cnpjs([s])
    return (fundos_b3().get(s) or {}).get("cnpj")


# ------------------------------------------------------------------ cadastro da CVM
def _linhas(raw: bytes):
    # há denominações com aspas soltas: sem QUOTE_NONE o leitor engole linhas inteiras
    return csv.DictReader(io.StringIO(raw.decode("latin1")), delimiter=";", quoting=csv.QUOTE_NONE)


def _cadastro() -> dict[str, dict]:
    infra = {x["cnpj"] for x in fundos_b3().values() if x["tipo"] == "FI-INFRA" and x.get("cnpj")}
    os.makedirs(fii_cvm.CACHE, exist_ok=True)
    zp = os.path.join(fii_cvm.CACHE, "registro_fundo_classe.zip")
    if not fii_cvm._baixar(URL_CADASTRO, zp, fii_cvm.IDADE_MAX_DIAS):
        return {}
    marca = (zp, os.path.getmtime(zp), len(infra))
    if _MEMO.get("cadastro_marca") == marca:
        return _MEMO["cadastro"]
    with zipfile.ZipFile(zp) as zf:
        fundos = {f["ID_Registro_Fundo"]: f for f in _linhas(zf.read("registro_fundo.csv"))
                  if f.get("Tipo_Fundo") == "FIIM" or fii_cvm._digitos(f.get("CNPJ_Fundo")).zfill(14) in infra}
        out = {}
        for c in _linhas(zf.read("registro_classe.csv")):
            f = fundos.get(c.get("ID_Registro_Fundo"))
            if f:
                pl = fii_cvm._n(c.get("Patrimonio_Liquido"))
                out[fii_cvm._digitos(c["CNPJ_Classe"]).zfill(14)] = {
                    "nome": c.get("Denominacao_Social"), "situacao": c.get("Situacao"), "constituicao": f.get("Data_Constituicao"),
                    "administrador": f.get("Administrador"), "administrador_cnpj": f.get("CNPJ_Administrador"),
                    "gestor": f.get("Gestor"), "gestor_cnpj": f.get("CPF_CNPJ_Gestor"),
                    "custodiante": c.get("Custodiante"), "auditor": c.get("Auditor"), "classe_anbima": c.get("Classificacao_Anbima"),
                    "patrimonio": pl, "patrimonio_data": c.get("Data_Patrimonio_Liquido") if pl is not None else None}
    _MEMO.update(cadastro_marca=marca, cadastro=out)
    return out


def _erro(ticker: str) -> dict:
    if not any(x["tipo"].startswith("ETF") for x in fundos_b3().values()):
        return {"ok": False, "erro": "A lista de fundos da B3 não respondeu agora, e ela é que liga o código ao fundo na CVM. Tente de novo em alguns minutos."}
    return {"ok": False, "erro": f"A lista de fundos da B3 não confirma {ticker} como ETF."}


def _etf(ticker: str) -> dict | None:
    fundos_b3(baixar=True)
    f = fundo_b3(ticker)
    return f if f and f["classe"] == "etf" else None


def ficha(ticker: str) -> dict:
    f = _etf(ticker)
    if not f:
        return _erro(ticker)
    c = cnpj(ticker)
    try:
        cad = _cadastro().get(c or "") or {}
    except (OSError, KeyError, zipfile.BadZipFile):
        cad = {}
    return {"ok": True, "ticker": ticker, "tipo": f["rotulo"], "tipo_b3": f["tipo"], "indice": (INDICES.get(ticker[:4]) or ("",))[0], "cnpj": c, "isin": fii_cvm.isin_do_ticker(ticker),
            **{"nome": f["nome"], **{k: v for k, v in cad.items() if v not in (None, "")}}, "cadastro_cvm": bool(cad)}


# ------------------------------------------------------------------ carteira mensal (CDA)
class _Remoto(io.RawIOBase):
    """Arquivo da CVM lido por partes: a carteira dos ETFs é uma tabela de 0,5 MB dentro de um zip de 15 a 27 MB."""

    def __init__(self, url: str):
        self.url, self.pos = url, 0
        with self._abrir(method="HEAD") as r:
            self.tam = int(r.headers["Content-Length"])

    def _abrir(self, faixa: str = "", method: str = "GET"):
        h = {"User-Agent": "Mozilla/5.0", **({"Range": faixa} if faixa else {})}
        return urllib.request.urlopen(urllib.request.Request(self.url, headers=h, method=method), timeout=30)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, desloc, origem=0):
        self.pos = (0, self.pos, self.tam)[origem] + desloc
        return self.pos

    def readinto(self, buf):
        if self.pos >= self.tam:
            return 0
        with self._abrir(f"bytes={self.pos}-{min(self.tam, self.pos + len(buf)) - 1}") as r:
            if r.status != 206:
                raise OSError("a CVM não aceitou leitura parcial")
            d = r.read()
        buf[:len(d)] = d
        self.pos += len(d)
        return len(d)


def _ler_cda(zf: zipfile.ZipFile) -> dict[str, dict]:
    fundos: dict[str, dict] = {}
    for nome in zf.namelist():
        if not re.search(r"cda_fi(e|im)_", nome):
            continue
        sigiloso = "CONFID" in nome
        for x in _linhas(zf.read(nome)):
            if "FIIM" not in (x.get("TP_FUNDO_CLASSE") or x.get("TP_FUNDO") or ""):
                continue
            c = fii_cvm._digitos(x.get("CNPJ_FUNDO_CLASSE") or x.get("CNPJ_FUNDO"))
            f = fundos.setdefault(c, {"pl": None, "linhas": []})
            if x.get("VL_PATRIM_LIQ"):
                f["pl"] = _n(x["VL_PATRIM_LIQ"])
            f["linhas"].append({k: v for k, v in {
                "t": x.get("TP_APLIC"), "c": x.get("CD_ATIVO"), "d": x.get("DS_ATIVO"), "e": x.get("EMISSOR"), "s": x.get("CD_SELIC"),
                "m": x.get("DT_VENC"), "q": _n(x.get("QT_POS_FINAL")), "v": _n(x.get("VL_MERC_POS_FINAL")),
                "j": fii_cvm._digitos(x.get("CPF_CNPJ_EMISSOR")), "x": (x.get("DT_CONFID_APLIC") or "sim") if sigiloso else None}.items() if v})
    return fundos


def _meses() -> list[str]:
    """Do primeiro mês publicado ao mês passado, do mais velho ao mais novo."""
    a, m = PRIMEIRO_MES
    hoje, out = date.today(), []
    while (a, m) < (hoje.year, hoje.month):
        out.append(f"{a}{m:02d}")
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return out


def _mes(am: str) -> dict[str, str]:
    """CNPJ -> carteira do mês em JSON. Só a do fundo pedido é decodificada."""
    arq = os.path.join(fii_cvm.CACHE, f"etf_carteira_{am}.json.gz")
    existe = os.path.isfile(arq)
    velho = existe and am in _meses()[-MESES_REVISTOS:] and time.time() - os.path.getmtime(arq) > fii_cvm.IDADE_MAX_DIAS * 86400
    if (not existe or velho) and _tentar("cda:" + am):
        try:
            with zipfile.ZipFile(io.BufferedReader(_Remoto(URL_CDA.format(am=am)), 1 << 17)) as zf:
                fundos = _ler_cda(zf)
            if not fundos:
                raise ValueError("mês sem ETF")
            _gravar(arq, gzip.compress(json.dumps({c: json.dumps(f, ensure_ascii=False) for c, f in fundos.items()}, ensure_ascii=False).encode()))
            existe = True
        except Exception:  # mês ainda não publicado ou CVM fora do ar
            _FALHOU["cda:" + am] = time.time()
    if not existe:
        return {}
    try:
        with gzip.open(arq, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, EOFError, ValueError):
        return {}


def _posicoes(f: dict) -> list[dict]:
    """Posições do mês, com a ação emprestada somada à ação em carteira e as obrigações como valor negativo."""
    out: dict = {}
    fundos = {x["j"] for x in f["linhas"] if x.get("j") and (x.get("t") or "").upper().startswith("COTAS DE FUNDOS")}
    for x in sorted(f["linhas"], key=lambda x: "EMPRÉSTIMO" in (x.get("t") or "").upper()):
        t = (x.get("t") or "").upper()
        grupo = next((g for ini, g in GRUPOS if t.startswith(ini)), "Outros")
        passivo = grupo == "A pagar" or t.startswith("OPÇÕES - POSIÇÕES LANÇADAS")   # opção vendida é dívida do fundo
        if grupo == "Ações" and x.get("j") in fundos:
            grupo = "Cotas de fundos"   # cota emprestada vem declarada como ação; o CNPJ do emissor é o da cota em carteira
        codigo = x.get("c") if re.fullmatch(r"[A-Z0-9]{4}\d{1,2}", x.get("c") or "") and grupo in ("Ações", "BDRs", "Cotas de fundos") else None
        venc = x.get("m") if grupo not in ("Exterior", "Cotas de fundos") else None   # nestes a CVM preenche data sem sentido
        if x.get("x"):
            nome, codigo, venc = "Itens em sigilo", None, None
        elif grupo == "Títulos públicos":
            nome = TITULOS.get(x.get("s"), f"Título público {x.get('s') or ''}".strip())
        elif t.startswith("OPERAÇÕES COMPROMISSADAS"):
            nome, venc = "Operações compromissadas", None
        elif grupo in ("Caixa", "A receber", "A pagar"):
            nome = t.capitalize()
        else:
            nome = codigo or x.get("e") or x.get("d") or x.get("c") or t.capitalize() or "Não informado"
        chave = x["j"] if grupo == "Cotas de fundos" and x.get("j") else nome
        p = out.setdefault((grupo, chave, venc), {"nome": nome, "chave": chave, "codigo": codigo, "tipo": grupo, "vencimento": venc, "quantidade": 0.0,
                                                 "valor": 0.0, "emprestado": 0.0, "sigilo": x.get("x")})
        v = -x.get("v", 0.0) if passivo else x.get("v", 0.0)
        p["valor"] += v
        p["quantidade"] += x.get("q", 0.0)
        if "CEDIDOS EM EMPRÉSTIMO" in t:
            p["emprestado"] += v
    return sorted((p for p in out.values() if p["valor"]), key=lambda p: -p["valor"])


def _aberta(pos: list[dict]) -> float:
    total = sum(abs(p["valor"]) for p in pos)
    return sum(abs(p["valor"]) for p in pos if not p["sigilo"]) / total if total else 0.0


def _catalogo(tickers) -> dict[str, dict]:
    """Setor, volume e variação do catálogo do app, gravados na última sincronização."""
    from db import conectar
    tks = sorted(set(tickers))
    if not tks:
        return {}
    try:
        with conectar() as c:
            return {r["ticker"]: dict(r) for r in c.execute(
                f"""SELECT a.ticker, a.nome_comercial, a.setor, a.liquidez_diaria, q.preco, q.perf_1a, q.data_ref FROM mercado_ativos a
                    LEFT JOIN mercado_cotacoes q ON q.ticker = a.ticker
                      AND q.data_ref = (SELECT MAX(data_ref) FROM mercado_cotacoes WHERE ticker = a.ticker)
                    WHERE a.ticker IN ({','.join('?' * len(tks))})""", tks)}
    except Exception:
        return {}


def _historico(c: str) -> dict[str, dict]:
    meses = _meses()
    with ThreadPoolExecutor(6) as ex:
        todos = list(ex.map(lambda am: (_mes(am) or {}).get(c), meses))
    return {f"{am[:4]}-{am[4:]}": json.loads(x) for am, x in zip(meses, todos) if x}


def _mes_padrao(hist: dict[str, dict]) -> str:
    """O mês mais novo com a maior parte dos itens aberta; se nenhum tem, o mais novo."""
    return next((m for m in reversed(hist) if _aberta(_posicoes(hist[m])) >= 0.5), list(hist)[-1])


def carteira(ticker: str, mes: str = "") -> dict:
    fundos_b3(baixar=True)
    classe = (fundo_b3(ticker) or {}).get("classe")
    if classe == "fi_infra":
        import fi_infra
        return fi_infra.carteira(ticker, mes)
    if classe == "fiagro":
        import fiagro
        return fiagro.carteira(ticker, mes)
    f = _etf(ticker)
    if not f:
        return _erro(ticker)
    c = cnpj(ticker)
    if not c:
        return {"ok": False, "erro": "A B3 não respondeu com o CNPJ deste ETF agora. Tente de novo em alguns minutos."}
    hist = _historico(c)
    if not hist:
        return {"ok": False, "erro": f"A CVM não tem carteira publicada de {ticker}, ou não respondeu agora."}
    return montar_carteira(ticker, c, hist, mes)


def montar_carteira(ticker: str, c: str, hist: dict[str, dict], mes: str = "") -> dict:
    """A resposta da aba Composição a partir das carteiras mensais já lidas ({mês: {pl, linhas}})."""
    padrao = _mes_padrao(hist)
    if mes not in hist:
        mes = padrao
    pos = _posicoes(hist[mes])
    pl = hist[mes]["pl"]
    base = pl or sum(p["valor"] for p in pos)
    cat = _catalogo(p["codigo"] for p in pos if p["codigo"])
    tipos: dict[str, float] = {}
    setores: dict[str, float] = {}
    for p in pos:
        p["pct"] = round(p["valor"] / base * 100, 3) if base else None
        p["emprestado_pct"] = round(p["emprestado"] / p["valor"] * 100, 1) if p["emprestado"] else 0
        tipos[p["tipo"]] = tipos.get(p["tipo"], 0) + p["valor"]
        info = cat.get(p["codigo"]) or {}
        p["empresa"] = info.get("nome_comercial")
        if p["tipo"] == "Ações" and p["codigo"]:
            s = info.get("setor")
            s = s if s and s != "Geral" else SEM_SETOR
            setores[s] = setores.get(s, 0) + p["valor"]
    itens = [p for p in pos if p["tipo"] not in SEM_COMPARAR and not p["sigilo"]]
    serie = []
    for m, h in hist.items():
        t: dict[str, float] = {}
        for p in _posicoes(h):
            if p["valor"] > 0:
                t[p["tipo"]] = t.get(p["tipo"], 0) + p["valor"]
        serie.append({"mes": m, "patrimonio": h["pl"], "tipos": t})
    ultimo = list(hist)[-1]
    recentes = _posicoes(hist[ultimo])
    pct = lambda v: round(v / base * 100, 2) if base else None  # noqa: E731
    return {"ok": True, "ticker": ticker, "cnpj": c, "mes": mes, "meses": list(hist), "patrimonio": pl, "base": "patrimonio" if pl else "soma",
            "aberta_pct": round(_aberta(pos) * 100, 1), "sigilo_ate": next((p["sigilo"] for p in pos if p["sigilo"]), None),
            "ultimo": ultimo, "ultimo_sigilo_ate": next((p["sigilo"] for p in recentes if p["sigilo"]), None) if _aberta(recentes) < 0.5 else None,
            "itens": len(itens), "top10_pct": pct(sum(p["valor"] for p in itens[:10])) if itens else None,
            "emprestado_pct": pct(sum(p["emprestado"] for p in pos)), "so_um_fundo": len(itens) > 0 and itens[0]["tipo"] in ("Exterior", "Cotas de fundos")
            and itens[0]["pct"] is not None and itens[0]["pct"] > 90,
            "tipos": [{"tipo": k, "valor": v, "pct": pct(v)} for k, v in sorted(tipos.items(), key=lambda kv: -kv[1])],
            "setores": [{"setor": k, "pct": pct(v)} for k, v in sorted(setores.items(), key=lambda kv: -kv[1])] if set(setores) != {SEM_SETOR} else [],
            "posicoes": pos, "serie": serie}


def _pesos(f: dict) -> dict | None:
    """Peso de cada item no patrimônio, para medir a carteira em comum. None quando a maior parte está em sigilo."""
    pos = _posicoes(f)
    base = f["pl"] or sum(p["valor"] for p in pos)
    if base <= 0 or _aberta(pos) < 0.5:
        return None
    return {(p["tipo"], p["chave"], p["vencimento"]): p["valor"] / base for p in pos
            if p["valor"] > 0 and p["tipo"] not in SEM_COMPARAR and not p["sigilo"]}


def _principal(f: dict) -> str | None:
    pos = [p for p in _posicoes(f) if p["tipo"] not in SEM_COMPARAR]
    return pos[0]["tipo"] if pos else None


def similares(ticker: str) -> dict:
    """ETFs do mesmo tipo na B3, do que tem mais carteira em comum ao que tem menos; empate pelo patrimônio.

    Quem investe por meio de outro fundo não abre o que há dentro: ali só o mesmo fundo prova semelhança, e zero vira
    "não dá para comparar". Esses ficam junto dos que também aplicam no mesmo grupo (exterior, por exemplo)."""
    eu = _etf(ticker)
    if not eu:
        return _erro(ticker)
    completar_cnpjs()
    lista = {s + "11": x for s, x in fundos_b3().items() if x["tipo"] == eu["tipo"]}
    meu = lista[ticker].get("cnpj")
    hist = _historico(meu) if meu else {}
    mes = _mes_padrao(hist) if hist else None
    todos = _mes(mes.replace("-", "")) if mes else {}
    base = _pesos(hist[mes]) if mes else None
    try:
        cad = _cadastro()
    except (OSError, KeyError, zipfile.BadZipFile):
        cad = {}
    cat = _catalogo(lista)
    grupo = _principal(hist[mes]) if mes else None
    fechado = lambda g: g in ("Exterior", "Cotas de fundos")  # noqa: E731
    linhas = []
    for tk, x in lista.items():
        c = x.get("cnpj") or ""
        f = json.loads(todos[c]) if c in todos else None
        g, outro = _principal(f) if f else None, _pesos(f) if f and base and tk != ticker else None
        comum = round(sum(min(v, outro.get(k, 0)) for k, v in base.items()) * 100, 1) if outro is not None else None
        if not comum and g == grupo and fechado(g):
            comum = None
        info, reg = cat.get(tk) or {}, cad.get(c) or {}
        linhas.append({"ticker": tk, "nome": x["nome"], "preco": info.get("preco"), "ano_pct": info.get("perf_1a"),
                       "volume_dia": info.get("liquidez_diaria"), "patrimonio": reg.get("patrimonio"), "mesmo_grupo": g == grupo, "comum_pct": comum})
    este = next(x for x in linhas if x["ticker"] == ticker)
    outros = sorted((x for x in linhas if x is not este), key=lambda x: (-(x["comum_pct"] or 0), not x["mesmo_grupo"], -(x["patrimonio"] or 0)))
    return {"ok": True, "ticker": ticker, "grupo": eu["rotulo"], "mes": mes, "comparou": base is not None and not fechado(grupo), "total": len(outros),
            "cotacao": max((i["data_ref"] for i in cat.values() if i.get("data_ref")), default=None), "fundos": [este, *outros[:MAXIMO_SIMILARES]]}
