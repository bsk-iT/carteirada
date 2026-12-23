"""Debêntures em mercado: cadastro, taxa de hoje, negócios, pagamentos e retorno.

Cadastro, PU, pagamentos, agenda e negócios vêm do Sistema Nacional de Debêntures (SND); taxa de referência, da ANBIMA. São
consultas abertas. A lista é uma leitura só, com todos os papéis; o histórico é lido por papel, quando a ficha abre.

PU na curva é o valor pelo contrato: principal corrigido mais o juro acumulado. No dia do pagamento ele já vem descontado.
"""
from __future__ import annotations

import bisect
import gzip
import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import etf_cvm
import fii_cvm

SND = "https://www.debentures.com.br/exploreosnd/consultaadados/"
URL_CADASTRO = SND + "emissoesdedebentures/caracteristicas_e.asp?tip_deb=publicas&selecao="
URL_PU = SND + "emissoesdedebentures/puhistorico_e.asp?"
URL_EVENTOS = SND + "eventosfinanceiros/pudeeventos_e.asp?"
URL_AGENDA = SND + "eventosfinanceiros/agenda_e.asp?"
URL_NEGOCIOS = SND + "mercadosecundario/precosdenegociacao_e.asp?"
URL_ANBIMA = "https://www.anbima.com.br/informacoes/merc-sec-debentures/arqs/db{d:%y%m%d}.txt"
VALIDADE_H = 12
NOVA_TENTATIVA_H = 0.5     # quando alguma fonte faltou
DIAS_NEGOCIO = 30
POR_PAGINA = 25
SALTO = 0.03               # o PU na curva anda centésimos por dia: acima disso o SND refez o valor do papel
SALTO_NEGOCIO = 0.5        # preço de negócio pode despencar num calote, mas não dobrar ou sumir de um negócio para o outro
DIFERENCA_PU = 0.05        # SND e ANBIMA calculam o mesmo valor na curva; acima disso o SND errou o principal do papel
PCT_MAX = 125.0            # ninguém paga tanto acima da curva: sem ANBIMA para conferir, é o PU do SND que está errado
MIN_PRESENCA = 0.6         # parte dos dias úteis com negócio para a Análise fazer sentido
DIAS_REFEITO = 10          # prazo para o pagamento "não liquidado" reaparecer como liquidado
INCORPORADO = "Juros somados ao principal"   # não cai na conta, e o SND marca como inadimplente sem ser calote
CODIGO = re.compile(r"[A-Z0-9]{5,8}")
ORDENS = ("codigo", "emissor", "venc", "taxa", "taxa_hoje", "pct", "volume30", "estoque")

_TRAVA = threading.Lock()
_TRAVA_PAPEL = threading.Lock()
_MEMO: dict = {}
_ATUALIZANDO = threading.Event()


# ------------------------------------------------------------------ leitura
def _num(s) -> float | None:
    try:
        return float(str(s).strip().replace(".", "").replace(",", "."))
    except ValueError:   # "-", "ND", "Não Calculável"
        return None


def _data(s: str) -> str | None:
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", (s or "").strip())
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else None


def _baixar(url: str) -> str:
    for tentativa in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
                return r.read().decode("cp1252", "replace")   # latin1 perderia o travessão dos nomes
        except urllib.error.HTTPError:
            raise
        except OSError:
            if tentativa:
                raise
            time.sleep(1)
    raise OSError(url)


def _linhas(texto: str, cabecalho: str, minimo: int) -> list[list[str]]:
    """Linhas de dados de um arquivo do SND. Sem o cabeçalho esperado, o site devolveu outra coisa: é falha, não lista vazia."""
    linhas = [[c.strip() for c in ln.split("\t")] for ln in texto.splitlines()]
    i = next((k for k, x in enumerate(linhas) if x[0] == cabecalho), None)
    if i is None:
        raise ValueError("resposta inesperada do SND")
    return [x for x in linhas[i + 1:] if len(x) >= minimo and x[0]]


def _br(d: date | str) -> str:
    return "/".join(reversed(str(d).split("-")))


def _q(url: str, codigo: str, de: date | str, ate: date | str) -> str:
    comum = {"op_exc": "False", "ativo": codigo, "emissor": ""}
    if url == URL_NEGOCIOS:
        return url + urllib.parse.urlencode({**comum, "isin": "", "dt_ini": str(de).replace("-", ""), "dt_fim": str(ate).replace("-", "")})
    datas = {"dt_ini": _br(de), "dt_fim": _br(ate)}
    extra = {URL_EVENTOS: {"evento": "", "evento_liq": ""}, URL_AGENDA: {"evento": "", "dt_pgto_ini": "", "dt_pgto_fim": ""}}.get(url, {})
    return url + urllib.parse.urlencode({**comum, **datas, **extra})


def ler_pu(texto: str) -> list[tuple]:
    """(papel, dia, valor nominal, juros, PU, padrão)"""
    out = [(x[1], _data(x[0]), _num(x[2]), _num(x[3]) or 0.0, _num(x[5]), x[6].startswith("Padr")) for x in _linhas(texto, "Data do PU", 7)]
    return [x for x in out if x[1]]


def ler_eventos(texto: str) -> list[tuple]:
    """(papel, dia, evento, valor por debênture, situação da liquidação)"""
    out = [(x[1], _data(x[0]), _nome_evento(x[2]), _num(x[3]), x[5]) for x in _linhas(texto, "Data", 6)]
    return [x for x in out if x[1]]


def ler_agenda(texto: str) -> list[tuple]:
    """(papel, dia do pagamento, evento, taxa ou percentual)"""
    out = [(x[3], _data(x[1]) or _data(x[0]), _nome_evento(x[4]), _num(x[6])) for x in _linhas(texto, "Data do Evento", 7)]
    return [x for x in out if x[1]]


def ler_negocios(texto: str) -> list[tuple]:
    """(papel, dia, quantidade, negócios, mínimo, médio, máximo, % da curva)"""
    out = [(x[2], _data(x[0]), int(_num(x[4]) or 0), int(_num(x[5]) or 0), _num(x[6]), _num(x[7]), _num(x[8]), _num(x[9]))
           for x in _linhas(texto, "Data", 10)]
    return [x for x in out if x[1] and x[5]]


def ler_anbima(texto: str) -> dict[str, dict]:
    out = {}
    for ln in texto.splitlines():
        x = [c.strip() for c in ln.split("@")]
        if len(x) >= 13 and CODIGO.fullmatch(x[0]):
            out[x[0]] = {"correcao": x[3], "compra": _num(x[4]), "venda": _num(x[5]), "taxa": _num(x[6]), "min": _num(x[8]), "max": _num(x[9]),
                         "pu": _num(x[10]), "pct_par": _num(x[11]), "duration": _num(x[12])}
    return out


def _nome_evento(s: str) -> str:
    """O SND mistura "Juros", "AMORTIZACAO EXTRAORDINARIA" e "incorporacao de juros"."""
    return {"amortizacao extraordinaria": "Amortização extraordinária", "incorporacao de juros": INCORPORADO,
            "evento generico": "Outro pagamento", "recompra pelo emissor": "Recompra pelo emissor"}.get(_sem_acento(s).lower(), s)


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn")


def sem_pagamento(evento: str, situacao: str) -> bool:
    return situacao.upper().startswith("INADIMPLENTE") and evento != INCORPORADO


def falhas(eventos: list) -> dict | None:
    """Pagamentos que o SND marca como inadimplentes depois do último que foi liquidado. [(dia, evento, valor, situação)]

    A marca sozinha não prova calote: aparece também em carência, renegociação e valor que ninguém lançou a tempo na B3.
    É alerta quando se repete ou quando o valor foi lançado e mesmo assim não foi pago.
    """
    ultimo = max((d for d, _, valor, sit in eventos if sit.startswith("LIQUIDADO") and valor), default="")
    abertos = [(d, valor) for d, ev, valor, sit in eventos if d > ultimo and sem_pagamento(ev, sit)]
    dias = sorted({d for d, _ in abertos})
    return {"desde": dias[0], "ultima": dias[-1], "vezes": len(dias), "alerta": len(dias) > 1 or any(v for _, v in abertos)} if dias else None


def _remuneracao(indice: str, mult: float | None, taxa: float | None) -> str:
    t = f"{taxa:.4f}".rstrip("0").rstrip(".").replace(".", ",") + "%" if taxa else ""
    if indice == "PRÉ":
        return t and f"{t} ao ano"
    if indice == "SEM-ÍNDICE":
        return t and f"{t} ao ano, sem índice"
    if mult and mult != 100:
        base = f"{mult:g}".replace(".", ",") + f"% do {indice}"
    else:
        base = indice
    return f"{base} + {t}" if t else base if mult and mult != 100 else ""


def ler_cadastro(texto: str, hoje: str) -> dict[str, dict]:
    """Papéis registrados, com quantidade em mercado e ainda não vencidos."""
    cab = next((ln for ln in texto.splitlines() if ln.startswith("Codigo do Ativo")), "").split("\t")
    pos = {k.strip(): i for i, k in reversed(list(enumerate(cab)))}
    out = {}
    for x in _linhas(texto, "Codigo do Ativo", len(cab) or 1):
        def v(k: str) -> str | None:
            s = x[pos[k]]
            return s if s not in ("", "-") else None
        venc = _data(x[pos["Data de Vencimento"]])
        qtd = int(re.sub(r"\D", "", x[pos["Quantidade em Mercado"]]) or 0)
        if v("Situacao") != "Registrado" or not venc or venc < hoje or not qtd:
            continue
        # estes dois campos usam ponto decimal; o resto do arquivo usa vírgula
        mult = fii_cvm._n(x[pos["Percentual Multiplicador/Rentabilidade"]])
        taxa = _num(x[pos["Juros Criterio Novo - Taxa"]])
        out[x[0]] = {
            "codigo": x[0], "emissor": re.sub(r"\s+", " ", v("Empresa") or ""), "cnpj": v("CNPJ"), "isin": v("ISIN"), "serie": v("Serie"),
            "emissao": int(v("Emissao") or 0) or None, "indice": v("indice"), "mult": mult, "taxa": taxa or None, "garantia": v("Garantia/Especie"),
            "classe": v("Classe"), "isenta": v("Deb. Incent. (Lei 12.431)") == "S", "venc": venc, "emitida": _data(x[pos["Data de Emissao"]]),
            "inicio": _data(x[pos["Data do Inicio da Rentabilidade"]]), "vne": fii_cvm._n(x[pos["Valor Nominal na Emissao"]]),
            "emitidas": int(re.sub(r"\D", "", x[pos["Quantidade Emitida"]]) or 0), "quantidade": qtd, "registro": v("Registro CVM da Emissao"),
            "amortizacao": v("Tipo de Amortizacao"), "resgate_antecipado": v("Resgate Antecipado") == "S", "padrao": (v("Criterio de Calculo") or "").startswith("Padr"),
            "fiduciario": v("Agente Fiduciario"), "coordenador": v("Coordenador Lider"), "banco": v("Banco Mandatario")}
    return out


# ------------------------------------------------------------------ base com todos os papéis
def _pasta() -> str:
    p = os.path.join(fii_cvm.CACHE, "debentures")
    os.makedirs(p, exist_ok=True)
    return p


def _abrir(nome: str) -> dict | None:
    try:
        with gzip.open(os.path.join(_pasta(), nome), "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, EOFError, ValueError):
        return None


def _guardar(nome: str, d: dict) -> None:
    etf_cvm._gravar(os.path.join(_pasta(), nome), gzip.compress(json.dumps(d, ensure_ascii=False).encode(), 6))


def _anbima_recente() -> tuple[str | None, dict]:
    """Último dia publicado. O site guarda só os mais novos."""
    for n in range(8):
        d = date.today() - timedelta(days=n)
        if d.weekday() > 4:
            continue
        try:
            t = ler_anbima(_baixar(URL_ANBIMA.format(d=d)))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            raise
        if t:
            return d.isoformat(), t
    raise ValueError("sem dia publicado pela ANBIMA")


def montar(cad: dict, pus: list, eventos: list, agenda: list, negocios: list, anbima: tuple[str | None, dict]) -> dict[str, dict]:
    """Junta as fontes no cadastro. Ausência fica como None: não é zero."""
    for p in cad.values():
        p.update(pu=None, pu_data=None, vna=None, estoque=None, falha=None, proximo=None, negocio=None, volume30=None, dias30=0, anbima=None, pct=None, taxa_hoje=None, taxa_hoje_texto=None, confere=True)
    for cod, dia, vn, _, pu, padrao in sorted(pus, key=lambda x: x[1]):
        if cod in cad and pu:
            # fora do cálculo padrão o PU do SND vem sem os juros: serve o principal, não o valor na curva
            padrao = padrao and cad[cod]["padrao"]   # o cadastro e o arquivo de PU às vezes discordam
            cad[cod].update(pu=pu if padrao else None, pu_data=dia, vna=vn, estoque=(pu if padrao else vn or 0) * cad[cod]["quantidade"] or None)
    por_papel: dict[str, list] = {}
    for cod, *resto in eventos:
        por_papel.setdefault(cod, []).append(resto)
    for cod, evs in por_papel.items():
        if cod in cad:
            cad[cod]["falha"] = falhas(evs)
    for cod, dia, ev, taxa in sorted(agenda, key=lambda x: x[1]):
        p = cad.get(cod)
        if not p:
            continue
        if not p["proximo"]:
            p["proximo"] = {"data": dia, "eventos": [ev]}
        elif p["proximo"]["data"] == dia and ev not in p["proximo"]["eventos"]:
            p["proximo"]["eventos"].append(ev)
        if ev == "Juros" and taxa and not p["taxa"] and not (p["mult"] and p["mult"] != 100):
            p["taxa"] = taxa   # papel fora do padrão: o cadastro vem sem taxa, a agenda traz
    for cod, dia, qtd, n, _, medio, _, pct in sorted(negocios, key=lambda x: x[1]):
        if cod in cad:
            p = cad[cod]
            p["volume30"] = (p["volume30"] or 0) + qtd * medio
            p["dias30"] += 1
            p["negocio"] = {"data": dia, "preco": medio, "pct": pct, "quantidade": qtd, "negocios": n}
    for cod, a in anbima[1].items():
        if cod in cad:
            # "% do DI" e "DI + taxa" não se comparam: o primeiro fica fora da ordenação
            cad[cod].update(anbima={**a, "data": anbima[0]}, taxa_hoje=None if "% d" in a["correcao"] else a["taxa"], taxa_hoje_texto=_taxa_hoje(a))
    for p in cad.values():
        _conferir_pu(p)
        # a ANBIMA traz a taxa já com os aditamentos da escritura
        p["remuneracao"] = (p["anbima"] or {}).get("correcao") or _remuneracao(p["indice"], p["mult"], p["taxa"]) or None
        if p["remuneracao"] and p["remuneracao"].startswith("PREFIXADO "):
            p["remuneracao"] = p["remuneracao"][10:] + " ao ano"
        m = re.search(r"([\d,]+)%$", (p["anbima"] or {}).get("correcao") or "")
        if m:
            p["taxa"] = _num(m[1])
        if p["remuneracao"] == p["indice"]:
            p["remuneracao"] = None
        p["busca"] = _sem_acento(f"{p['codigo']} {p['emissor']} {p['cnpj'] or ''} {p['isin'] or ''}").upper()
    return cad


def _taxa_hoje(a: dict) -> str | None:
    """A forma da remuneração com a taxa de hoje: "DI + 1,6%" vira "DI + 0,86%"."""
    if a["taxa"] is None:
        return None
    t = f"{abs(a['taxa']):.2f}".replace(".", ",") + "%"
    if "% d" in a["correcao"]:
        return re.sub(r"^[\d,.]+%", t, a["correcao"])
    if a["correcao"].startswith("PREFIXADO"):
        return f"{t} ao ano"
    return f"{a['correcao'].split(' + ')[0]} {'−' if a['taxa'] < 0 else '+'} {t}"


def _conferir_pu(p: dict) -> None:
    """Troca o PU do SND pelo da ANBIMA quando os dois não batem, e tira o que depende dele."""
    a, n = p["anbima"] or {}, p["negocio"]
    ref = a["pu"] / a["pct_par"] * 100 if a.get("pu") and a.get("pct_par") else None
    if ref and p["pu"] and abs(p["pu"] / ref - 1) > DIFERENCA_PU:
        p.update(confere=False, pu=ref, pu_data=a["data"], vna=None, estoque=ref * p["quantidade"])
        if n:
            perto = abs((date.fromisoformat(n["data"]) - date.fromisoformat(a["data"])).days) <= 7
            n["pct"] = round(n["preco"] / ref * 100, 2) if perto else None
    elif not ref and n and n["pct"] and n["pct"] > PCT_MAX:
        p.update(confere=False, pu=None, pu_data=None, vna=None, estoque=None)
        n["pct"] = None
    if n:
        p["pct"] = n["pct"]


def _atualizar_base() -> dict:
    hoje = date.today()
    pedidos = {
        "cadastro": lambda: ler_cadastro(_baixar(URL_CADASTRO), hoje.isoformat()),
        "PU": lambda: ler_pu(_baixar(_q(URL_PU, "", hoje - timedelta(days=5), hoje))),
        "pagamentos": lambda: ler_eventos(_baixar(_q(URL_EVENTOS, "", hoje - timedelta(days=365), hoje))),
        "agenda": lambda: ler_agenda(_baixar(_q(URL_AGENDA, "", hoje, hoje + timedelta(days=370)))),
        "negócios": lambda: ler_negocios(_baixar(_q(URL_NEGOCIOS, "", hoje - timedelta(days=DIAS_NEGOCIO), hoje))),
        "taxas da ANBIMA": _anbima_recente}
    lido, faltou = {}, []
    with ThreadPoolExecutor(3) as ex:
        tarefas = {k: ex.submit(f) for k, f in pedidos.items()}
        for k, t in tarefas.items():
            try:
                lido[k] = t.result()
            except Exception:   # uma fonte fora do ar não derruba as outras: a tela diz qual faltou
                faltou.append(k)
    if len(lido.get("cadastro") or {}) < 1000:
        raise ValueError("cadastro incompleto")
    papeis = montar(lido["cadastro"], lido.get("PU") or [], lido.get("pagamentos") or [], lido.get("agenda") or [], lido.get("negócios") or [],
                    lido.get("taxas da ANBIMA") or (None, {}))
    agora = time.time()
    return {"lido_em": agora, "tentou_em": agora, "faltou": faltou, "anbima_data": (lido.get("taxas da ANBIMA") or (None,))[0], "papeis": papeis}


def _vencida(b: dict) -> bool:
    return time.time() - b["tentou_em"] > (NOVA_TENTATIVA_H if b["faltou"] or b["lido_em"] < b["tentou_em"] else VALIDADE_H) * 3600


def _renovar() -> None:
    try:
        b = _atualizar_base()
        velha = _MEMO.get("base")
        if not velha or set(b["faltou"]) <= set(velha["faltou"]):
            _guardar("base.json.gz", b)
            _MEMO["base"] = b
        else:   # leitura capenga não troca a completa, por mais velha que seja: a tela mostra a data dela
            velha["tentou_em"] = time.time()
    except Exception:
        etf_cvm._FALHOU["debentures-base"] = time.time()
    finally:
        _ATUALIZANDO.clear()


def base() -> dict | None:
    """Todos os papéis. A primeira leitura espera; as seguintes entregam a guardada e renovam atrás."""
    with _TRAVA:
        b = _MEMO.get("base") or _abrir("base.json.gz")
        if b:
            _MEMO["base"] = b
        if (not b or _vencida(b)) and etf_cvm._tentar("debentures-base") and not _ATUALIZANDO.is_set():
            _ATUALIZANDO.set()
            if b:
                threading.Thread(target=_renovar, daemon=True, name="debentures").start()
            else:
                _renovar()
                b = _MEMO.get("base")
        return b


# ------------------------------------------------------------------ lista
def lista(q: str = "", indice: str = "", isenta: str = "", prazo: str = "", todos: bool = False, ordem: str = "volume30", desc: bool = True, pagina: int = 1) -> dict:
    """Uma página. Sem `todos`, só o que teve negócio nos últimos 30 dias: o resto quase não há como comprar."""
    b = base()
    if not b:
        return {"ok": False, "erro": "O Sistema Nacional de Debêntures não respondeu agora. Tente de novo em alguns minutos."}
    hoje, palavras = date.today(), _sem_acento(re.sub(r"(?<=\d)[./-](?=\d)", "", q)).upper().split()[:8]
    limites = {"ate2": (0, 2), "2a5": (2, 5), "5a10": (5, 10), "mais10": (10, 100)}.get(prazo)
    itens = []
    for p in b["papeis"].values():
        if p["venc"] < hoje.isoformat() or (not todos and not p["dias30"]) or (indice and p["indice"] != indice) or (isenta and p["isenta"] != (isenta == "sim")):
            continue
        if limites and not limites[0] <= (date.fromisoformat(p["venc"]) - hoje).days / 365.25 < limites[1]:
            continue
        if all(w in p["busca"] for w in palavras):
            itens.append(p)
    ordem = ordem if ordem in ORDENS else "volume30"
    com = sorted((p for p in itens if p.get(ordem) is not None), key=lambda p: p["codigo"])
    com.sort(key=lambda p: p[ordem], reverse=desc)
    itens = com + [p for p in itens if p.get(ordem) is None]
    paginas = max(1, math.ceil(len(itens) / POR_PAGINA))
    pagina = min(max(1, pagina), paginas)
    campos = ("codigo", "emissor", "remuneracao", "indice", "venc", "taxa_hoje_texto", "pct", "volume30", "dias30", "estoque", "isenta", "falha", "negocio")
    return {"ok": True, "total": len(itens), "pagina": pagina, "paginas": paginas, "faltou": b["faltou"], "anbima_data": b["anbima_data"], "lido_em": b["lido_em"],
            "indices": sorted({p["indice"] for p in b["papeis"].values() if p["indice"]}),
            "itens": [{k: p[k] for k in campos} for p in itens[(pagina - 1) * POR_PAGINA:pagina * POR_PAGINA]]}


# ------------------------------------------------------------------ histórico do papel
def _negocios(cod: str, desde: str, hoje: date) -> list[tuple]:
    """Negócios desde a emissão. O SND devolve erro 500 em alguns períodos (PETR26 em 2019 e 2020): aí vai ano a ano, sem o ano com defeito."""
    try:
        return ler_negocios(_baixar(_q(URL_NEGOCIOS, cod, desde, hoje)))
    except urllib.error.HTTPError as erro:
        if erro.code != 500:
            raise
        out, leu = [], False
        for ano in range(int(desde[:4]), hoje.year + 1):
            try:
                out += ler_negocios(_baixar(_q(URL_NEGOCIOS, cod, max(desde, f"{ano}-01-01"), min(hoje.isoformat(), f"{ano}-12-31"))))
                leu = True
            except urllib.error.HTTPError as e:
                if e.code != 500:
                    raise
        if not leu:
            raise erro
        return out


def _historico(cod: str, desde: str) -> dict | None:
    """PU, pagamentos, agenda e negócios do papel, desde a emissão. Sem rede, serve o guardado."""
    nome, hoje = f"p_{cod}.json.gz", date.today()
    with _TRAVA_PAPEL:
        h = _abrir(nome)
        if h and time.time() - h["lido_em"] < VALIDADE_H * 3600:
            return h
        if not etf_cvm._tentar("deb:" + cod):
            return h
        pedidos = [lambda: ler_pu(_baixar(_q(URL_PU, cod, desde, hoje))), lambda: ler_eventos(_baixar(_q(URL_EVENTOS, cod, desde, hoje))),
                   lambda: ler_agenda(_baixar(_q(URL_AGENDA, cod, hoje, hoje + timedelta(days=40 * 365)))), lambda: _negocios(cod, desde, hoje)]
        try:
            with ThreadPoolExecutor(4) as ex:
                pu, ev, ag, ng = (t.result() for t in [ex.submit(f) for f in pedidos])
        except Exception:
            etf_cvm._FALHOU["deb:" + cod] = time.time()
            return h
        novo = {"lido_em": time.time(), **{k: sorted((x[1:] for x in linhas if x[0] == cod), key=lambda x: x[0]) for k, linhas in
                                           (("pu", pu), ("eventos", ev), ("agenda", ag), ("negocios", ng))}}
        _guardar(nome, novo)
        return novo


def _pagos(eventos: list) -> tuple[dict[str, float], set[str]]:
    """Dinheiro que caiu na conta por dia, e os dias em que não dá para saber se caiu.

    "Não liquidado" pode ter sido pago fora da B3 ou não ter sido pago. Quando o mesmo pagamento sai liquidado dias depois, vale o
    valor do segundo na data do primeiro: é nela que o preço do papel cai.
    """
    out: dict[str, float] = {}
    duvida: set[str] = set()
    original: dict[tuple[str, str], str] = {}
    liquidados = sorted((d, ev) for d, ev, valor, sit in eventos if sit.startswith("LIQUIDADO") and valor)
    for dia, ev, valor, sit in eventos:
        if sit.upper().startswith("NÃO LIQUIDADO") or (valor is None and not sem_pagamento(ev, sit) and ev != INCORPORADO):
            limite = (date.fromisoformat(dia) + timedelta(days=DIAS_REFEITO)).isoformat()
            # o acerto pode vir em um "evento genérico" só, com juros e amortização somados
            refeito = next((k for k in liquidados if k[1] in (ev, "Outro pagamento") and dia < k[0] <= limite and original.get(k, dia) == dia), None)
            if refeito:
                original[refeito] = dia
            else:
                duvida.add(dia)
    for dia, ev, valor, sit in eventos:
        if valor and ev != INCORPORADO and not sem_pagamento(ev, sit) and not sit.upper().startswith("NÃO LIQUIDADO"):
            d = original.get((dia, ev), dia)
            out[d] = out.get(d, 0.0) + valor
    return out, duvida


def _acumular(pontos: list[tuple[str, float]], pagos: dict[str, float], duvida: set[str], vale) -> tuple[list[str], list[float], bool]:
    """Retorno total em índice, reinvestindo cada pagamento. Recomeça depois de salto que `vale` recusa ou de pagamento duvidoso."""
    dias = sorted(pagos)
    t, v, cortou = [], [], False
    for i, (d, p) in enumerate(pontos):
        if i:
            d0, p0 = pontos[i - 1]
            caixa = sum(pagos[x] for x in dias[bisect.bisect_right(dias, d0):bisect.bisect_right(dias, d)])
            f = (p + caixa) / p0
            if vale(f) and not any(d0 < x <= d for x in duvida):
                t.append(d)
                v.append(v[-1] * f)
                continue
            cortou = True
        t, v = [d], [1.0]
    return t, v, cortou


def series(h: dict, confere: bool = True) -> dict:
    """Retorno na curva (só papel no cálculo padrão do SND e com PU conferido) e a mercado (preço médio dos negócios de cada dia)."""
    pagos, duvida = _pagos(h["eventos"])
    pu = [(d, x) for d, _, _, x, padrao in h["pu"] if x and padrao and confere]
    out: dict = {"curva": None, "mercado": None}
    corte = ""
    if len(pu) > 1:
        t, v, cortou = _acumular(pu, pagos, duvida, lambda f: abs(f - 1) <= SALTO)
        if len(t) > 1:
            out["curva"] = {"t": t, "a": [float(f"{x:.8g}") for x in v], "refeito": cortou}
        corte = t[0] if cortou else ""
    ng = [(d, medio) for d, _, _, _, medio, _, _ in h["negocios"] if d >= corte]
    if len(ng) > 1:
        t, v, cortou = _acumular(ng, pagos, duvida, lambda f: 1 - SALTO_NEGOCIO <= f <= 1 + SALTO_NEGOCIO)
        if len(t) > 1:
            out["mercado"] = {"t": t, "a": [float(f"{x:.8g}") for x in v], "refeito": cortou or bool(corte)}
    return out


def _presenca(h: dict) -> float | None:
    """Parte dos dias úteis dos últimos 12 meses (ou desde a emissão) com negócio. None em papel com menos de três meses."""
    from renda_fixa import dias_uteis_entre
    primeiro = min((x[0][0] for x in (h["pu"], h["negocios"]) if x), default=None)
    if not primeiro:
        return None
    de = max(date.today() - timedelta(days=365), date.fromisoformat(primeiro))
    uteis = dias_uteis_entre(de, date.today())
    return min(1.0, sum(d > de.isoformat() for d, *_ in h["negocios"]) / uteis) if uteis >= 60 else None


def _papel(cod: str) -> dict | None:
    b = base()
    return b["papeis"].get(cod) if b else None


def _indice(p: dict) -> str:
    return {"IPCA": "IMAB", "DI": "CDI"}.get(p["indice"] or "", "CDI")


def ficha(cod: str) -> dict:
    if not CODIGO.fullmatch(cod or ""):
        return {"ok": False, "erro": "Código inválido."}
    b = base()
    if not b:
        return {"ok": False, "erro": "O Sistema Nacional de Debêntures não respondeu agora. Tente de novo em alguns minutos."}
    p = b["papeis"].get(cod)
    if not p:
        return {"ok": False, "erro": f"{cod} não está entre as debêntures em mercado. Ela pode ter vencido, sido resgatada ou o código estar errado."}
    h = _historico(cod, min(x for x in (p["emitida"], p["inicio"], p["venc"]) if x))
    import demonstracoes
    acoes = sorted(t for t, c in demonstracoes.mapa_ticker_cnpj().items() if c == p["cnpj"]) if p["cnpj"] else []
    irmas = [x for x in b["papeis"].values() if x["cnpj"] == p["cnpj"] and x["codigo"] != cod] if p["cnpj"] else []
    ano = lambda x: int(x["venc"][:4])  # noqa: E731
    parecidas = sorted((x for x in b["papeis"].values() if x["indice"] == p["indice"] and x["isenta"] == p["isenta"] and x["cnpj"] != p["cnpj"] and x["dias30"]
                        and abs(ano(x) - ano(p)) <= 1), key=lambda x: -(x["volume30"] or 0))[:20]
    resumo = lambda x: {k: x[k] for k in ("codigo", "emissor", "remuneracao", "venc", "taxa_hoje", "taxa_hoje_texto", "pct", "volume30", "falha", "isenta")}  # noqa: E731
    out = {"ok": True, **{k: v for k, v in p.items() if k != "busca"}, "referencia": _indice(p), "acao": acoes[0] if acoes else None, "faltou": b["faltou"],
           "outras": [resumo(x) for x in sorted(irmas, key=lambda x: x["venc"])], "parecidas": [resumo(x) for x in parecidas], "historico": bool(h)}
    if h:
        presenca = _presenca(h)
        out.update(series=series(h, p["confere"] and p["padrao"]), presenca=None if presenca is None else round(presenca * 100), analisa=(presenca or 0) >= MIN_PRESENCA,
                   eventos=[{"data": d, "evento": e, "valor": v, "situacao": "falha" if sem_pagamento(e, s) else "incorporado" if e == INCORPORADO
                             else "pago" if s.startswith("LIQUIDADO") else "sem confirmação"} for d, e, v, s in reversed(h["eventos"])],
                   agenda=[{"data": d, "evento": e, "taxa": x} for d, e, x in h["agenda"]],
                   negocios=[{"data": d, "quantidade": q, "negocios": n, "min": mi, "medio": me, "max": ma, "pct": pc if p["confere"] and pc and pc <= PCT_MAX else None}
                             for d, q, n, mi, me, ma, pc in reversed(h["negocios"])])
    return out


def precos(cod: str) -> dict:
    """Mesmo contrato da memória da bolsa, para a Análise: preço médio dos negócios, com os pagamentos reinvestidos."""
    p = _papel(cod)
    h = _historico(cod, p["emitida"] or p["inicio"]) if p else None
    if not h:
        return {"ok": False, "erro": "O Sistema Nacional de Debêntures não respondeu com o histórico deste papel agora."}
    m, presenca = series(h, p["confere"] and p["padrao"])["mercado"], _presenca(h)
    if presenca is None:
        return {"ok": False, "erro": "Este papel tem menos de três meses. É pouco tempo para medir volatilidade, quedas e janelas."}
    if not m or presenca < MIN_PRESENCA:
        return {"ok": False, "erro": f"Este papel teve negócio em menos de {MIN_PRESENCA:.0%} dos dias. Sem preço quase todo dia, volatilidade, quedas e janelas sairiam erradas, então a análise fica de fora."}
    return {"ok": True, "t": m["t"], "c": m["a"], "a": m["a"], "total_desde": m["t"][0], "fonte": "SND, preço médio dos negócios",
            "avisos_memoria": ["Preço médio dos negócios de cada dia, com juros e amortizações reinvestidos no próprio papel. Antes do imposto e do custo da corretora."]}
