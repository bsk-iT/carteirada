"""Eventos corporativos da bolsa inteira: proventos (dividendo, JCP, rendimento, amortização)
e mudanças na quantidade de ações (desdobramento, grupamento, bonificação).

Fontes, cada uma no que ela faz melhor:
  - B3: proventos dos últimos 12 meses de qualquer papel, com data com, tipo e pagamento; das ações, também o histórico
    inteiro (sem pagamento). É o que a empresa ou o fundo informou, por isso manda sobre as outras.
  - Fundamentus: histórico dos fundos, datas de pagamento antigas e o que falta no histórico da B3.
  - Yahoo Finance: desdobramentos e grupamentos (data ex e proporção; a lista da B3 tem buracos) e proventos de reserva.

Tudo vai para a tabela `evento` do banco da bolsa (data/bolsa.db), com chave de deduplicação,
e a tabela `cobertura_evento` diz o que já foi coletado de cada ativo e quando.
"""
from __future__ import annotations

import base64
import bisect
import html
import json
import os
import re
import sqlite3
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone

import bdr

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
URL_FUND_ACAO = "https://www.fundamentus.com.br/proventos.php?papel={tk}&tipo=2"
URL_FUND_FII = "https://www.fundamentus.com.br/fii_proventos.php?papel={tk}&tipo=2"
URL_YAHOO = "https://{host}/v8/finance/chart/{tk}.SA?period1=0&period2={p2}&interval=1mo&events=div%7Csplit"
# página da empresa no site de listados da B3: proventos em dinheiro com a data em que cada um foi aprovado
URL_B3_EMPRESA = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetListedSupplementCompany/{p}"
PAUSA_B3_S = 1.0
URL_B3_FUNDO = "https://sistemaswebb3-listados.b3.com.br/fundsProxy/fundsCall/GetListedSupplementFunds/{p}"
URL_B3_HISTORICO = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetListedCashDividends/{p}"
CLASSE_B3 = {"3": "ON", "4": "PN", "5": "PNA", "6": "PNB", "7": "PNC", "8": "PND", "11": "UNT"}   # final do código -> classe no histórico

PAUSA_FUNDAMENTUS_S = 0.8  # educado com o site: no máximo ~1 pedido por segundo
PAUSA_YAHOO_S = 0.4
VALIDADE_DIAS = 7          # recoleta semanal (novos anúncios)
VALIDADE_CARTEIRA_DIAS = 1  # ativos da carteira do usuário: todo dia
VALIDADE_ANTIGOS_DIAS = 90  # tickers que deixaram de existir numa troca: o histórico não muda mais

CODBDI_ACAO = ("02",)
CODBDI_FII = ("12", "13", "14")  # FII, Fiagro e FI-Infra (14 também traz ETFs: a coleta só não acha proventos)
TIPOS_DINHEIRO = ("dividendo", "jcp", "rendimento", "amortizacao")


# ------------------------------------------------------------------ util
def _get(url: str, timeout: int = 15, tentativas: int = 2, ua: str = UA) -> bytes | None:
    """GET com nova tentativa (espera mais quando o site pede calma, HTTP 429). None se não existe (404)."""
    ultimo = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Language": "pt-BR,pt;q=0.9"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            ultimo = e
            if e.code == 429:
                time.sleep(8.0 * (i + 1))
                continue
        except Exception as e:
            ultimo = e
        time.sleep(1.0 * (i + 1))
    raise ultimo  # type: ignore[misc]


def _data_br(s: str) -> int | None:
    s = (s or "").strip()
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s)
    return int(m.group(3) + m.group(2) + m.group(1)) if m else None


def _num_br(s: str) -> float | None:
    s = (s or "").strip().replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def tipo_normalizado(bruto: str) -> str:
    t = (bruto or "").upper()
    t = t.replace("Ó", "O").replace("Ç", "C").replace("Ã", "A")
    if "JRS" in t or "JUROS" in t or "JCP" in t:
        return "jcp"
    if "DIVID" in t:
        return "dividendo"
    if "RENDIMENTO" in t:
        return "rendimento"
    if "AMORTIZA" in t:
        return "amortizacao"
    if "RESTITUI" in t or "REST CAP DIN" in t:   # restituição de capital em dinheiro
        return "amortizacao"
    return "outro"


# ------------------------------------------------------------------ parsers (puros, testáveis)
def _linhas_tabela(pagina: str) -> list[list[str]]:
    linhas = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", pagina, re.S | re.I):
        cels = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        if cels:
            linhas.append(cels)
    return linhas


def interpretar_fundamentus(pagina: str, fii: bool = False) -> list[dict]:
    """Extrai proventos da página do Fundamentus (ação: Data, Valor, Tipo, Pagamento, Por quantas ações;
    FII: Última Data Com, Tipo, Pagamento, Valor). Valores nominais da época, por ação."""
    out = []
    for c in _linhas_tabela(pagina):
        if fii:
            if len(c) < 4:
                continue
            data_com, tipo, pag, valor, por = _data_br(c[0]), c[1], _data_br(c[2]), _num_br(c[3]), 1.0
        else:
            if len(c) < 5:
                continue
            data_com, valor, tipo, pag = _data_br(c[0]), _num_br(c[1]), c[2], _data_br(c[3])
            por = _num_br(c[4]) or 1.0
        if not data_com or valor is None or valor <= 0:
            continue
        out.append({
            "tipo": tipo_normalizado(tipo),
            "tipo_original": tipo,
            "data_com": data_com,
            "data_pagamento": pag,
            "valor": valor / (por or 1.0),
        })
    return out


def interpretar_yahoo_desdobramentos(dados: dict) -> list[dict]:
    """Desdobramentos/grupamentos/bonificações do Yahoo: data ex e fator (ações novas por ação antiga)."""
    res = ((dados.get("chart") or {}).get("result") or [None])[0] or {}
    out = []
    for v in ((res.get("events") or {}).get("splits") or {}).values():
        num, den = float(v.get("numerator") or 0), float(v.get("denominator") or 0)
        if num <= 0 or den <= 0 or num == den:
            continue
        f = num / den
        inteiro = abs(f - round(f)) < 1e-9 or abs(1 / f - round(1 / f)) < 1e-9
        tipo = "desdobramento" if f > 1 and inteiro else "grupamento" if f < 1 else "bonificacao"
        # o Yahoo marca a data ex no começo do pregão (10h de Brasília = 13h UTC): a data UTC é a data ex
        d = datetime.fromtimestamp(int(v["date"]), tz=timezone.utc)
        out.append({"tipo": tipo, "data_ex": int(d.strftime("%Y%m%d")), "fator": f, "proporcao": v.get("splitRatio") or f"{num:g}:{den:g}"})
    return sorted(out, key=lambda e: e["data_ex"])


def interpretar_yahoo_dividendos(dados: dict, fii: bool = False) -> list[dict]:
    """Proventos do Yahoo de volta ao valor da época (base nominal, como o Fundamentus).

    O Yahoo divide os proventos antigos pelos desdobramentos que vieram depois; aqui multiplica de volta.
    Não separa dividendo de JCP: entra como dividendo (rendimento, se for FII). Data ex = data UTC."""
    res = ((dados.get("chart") or {}).get("result") or [None])[0] or {}
    evs = res.get("events") or {}
    splits = interpretar_yahoo_desdobramentos(dados)
    out = []
    for v in (evs.get("dividends") or {}).values():
        valor = float(v.get("amount") or 0)
        if valor <= 0:
            continue
        dex = int(datetime.fromtimestamp(int(v["date"]), tz=timezone.utc).strftime("%Y%m%d"))
        f = 1.0
        for sp in splits:
            if sp["data_ex"] > dex:
                f *= sp["fator"]
        out.append({"tipo": "rendimento" if fii else "dividendo", "tipo_original": "Yahoo", "data_ex": dex,
                    "valor": round(valor * f, 8)})
    return sorted(out, key=lambda e: e["data_ex"])


# ------------------------------------------------------------------ gravação
def proximo_pregao(conn: sqlite3.Connection, data_int: int) -> int:
    """Data ex = primeiro pregão depois da data com (calendário real da B3; dia útil se ainda não houve)."""
    r = conn.execute("SELECT MIN(data) FROM calendario WHERE data > ?", (data_int,)).fetchone()
    if r and r[0]:
        return int(r[0])
    d = datetime.strptime(str(data_int), "%Y%m%d").date() + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return int(d.strftime("%Y%m%d"))


def gravar_eventos(conn: sqlite3.Connection, ticker: str, eventos: list[dict], fonte: str) -> int:
    isin_row = conn.execute("SELECT isin FROM ativo_b3 WHERE ticker = ?", (ticker,)).fetchone()
    isin = (isin_row[0] if isin_row else "") or ""
    regs = []
    vistos: dict[str, int] = {}
    for e in eventos:
        data_ex = e.get("data_ex") or (proximo_pregao(conn, e["data_com"]) if e.get("data_com") else None)
        if not data_ex:
            continue
        base = f"{ticker}|{e['tipo']}|{e.get('data_com') or data_ex}|{round(float(e.get('valor') or e.get('fator') or 0), 8)}"
        if fonte == "b3":   # chave própria: o mesmo provento gravado depois pelo Fundamentus não substitui o da B3
            base = f"b3|{base}"
        # dois pagamentos idênticos na mesma data (acontece) não podem colidir
        n = vistos.get(base, 0)
        vistos[base] = n + 1
        regs.append((
            ticker, isin, e["tipo"], e.get("tipo_original", ""), e.get("data_com"), data_ex, e.get("data_pagamento"),
            e.get("valor"), e.get("fator"), e.get("proporcao", ""), fonte, f"{base}|{n}", _agora(),
        ))
    with conn:
        conn.execute("DELETE FROM evento WHERE ticker = ? AND fonte = ?", (ticker, fonte))
        conn.executemany(
            """INSERT OR REPLACE INTO evento (ticker, isin, tipo, tipo_original, data_com, data_ex, data_pagamento,
                   valor, fator, proporcao, fonte, chave, coletado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            regs,
        )
    return len(regs)


def marcar_cobertura(conn: sqlite3.Connection, ticker: str, fonte: str, status: str, n: int, erro: str = "") -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO cobertura_evento (ticker, fonte, status, eventos, erro, atualizado_em) VALUES (?,?,?,?,?,?)",
            (ticker, fonte, status, n, erro[:200], _agora()),
        )


# ------------------------------------------------------------------ data de aprovação (B3)
_TIPO_B3 = {"DIVIDENDO": "dividendo", "JRS CAP PROPRIO": "jcp"}


def interpretar_aprovacoes_b3(bruto: bytes) -> list[dict]:
    """Proventos em dinheiro da página da empresa na B3: ISIN, tipo, data com, pagamento e data de aprovação. É a data
    de aprovação que decide a regra de transição dos dividendos (Lei 15.270/2025), e só a B3 publica ela."""
    out = []
    for x in _abrir_b3(bruto).get("cashDividends") or []:
        tipo = _TIPO_B3.get(str(x.get("label") or "").strip().upper())
        aprov, dcom = _data_br(str(x.get("approvedOn") or "")), _data_br(str(x.get("lastDatePrior") or ""))
        if not (tipo and aprov and dcom and x.get("isinCode")):
            continue
        out.append({"isin": str(x["isinCode"]).strip().upper(), "tipo": tipo, "data_com": dcom, "aprovado_em": aprov,
                    "data_pagamento": _data_br(str(x.get("paymentDate") or "")), "valor": _num_br(str(x.get("rate") or ""))})
    return out


def coletar_aprovacoes_b3(conn: sqlite3.Connection, ticker: str, fii: bool = False) -> int:
    """Uma consulta por empresa (raiz do código): grava as datas de aprovação de todos os papéis dela."""
    raiz = ticker.strip().upper()[:4]
    p = base64.b64encode(json.dumps({"issuingCompany": raiz, "language": "pt-br"}).encode()).decode()
    try:
        bruto = _get(URL_B3_EMPRESA.format(p=p), timeout=25, tentativas=3)
        regs = interpretar_aprovacoes_b3(bruto) if bruto else []
        with conn:
            conn.executemany("INSERT OR REPLACE INTO aprovacao_b3 (isin, tipo, data_com, data_pagamento, aprovado_em, valor, coletado_em) "
                             "VALUES (?,?,?,?,?,?,?)", [(r["isin"], r["tipo"], r["data_com"], r["data_pagamento"], r["aprovado_em"],
                                                        r["valor"], _agora()) for r in regs])
        marcar_cobertura(conn, ticker, "b3_aprovacao", "ok" if regs else "sem_dados", len(regs))
        return len(regs)
    except Exception as e:
        marcar_cobertura(conn, ticker, "b3_aprovacao", "erro", 0, f"{e.__class__.__name__}: {e}")
        return 0


def fila_de_aprovacoes(conn: sqlite3.Connection, hoje: date | None = None) -> list[tuple[str, bool]]:
    """Só as ações da carteira (a regra é para dividendo de empresa), uma por empresa, a cada 7 dias."""
    hoje = hoje or date.today()
    cob = {r[0]: r[1] for r in conn.execute("SELECT ticker, atualizado_em FROM cobertura_evento WHERE fonte = 'b3_aprovacao' AND status != 'erro'")}
    fila, raizes = [], set()
    for tk in tickers_da_carteira():
        bdi = conn.execute("SELECT codbdi FROM ativo_b3 WHERE ticker = ?", (tk,)).fetchone()
        if not bdi or bdi[0] not in CODBDI_ACAO or tk[:4] in raizes:
            continue
        raizes.add(tk[:4])
        quando = cob.get(tk)
        try:
            vencido = not quando or datetime.fromisoformat(quando).date() <= hoje - timedelta(days=VALIDADE_DIAS)
        except ValueError:
            vencido = True
        if vencido:
            fila.append((tk, False))
    return fila


# ------------------------------------------------------------------ proventos (B3)
_B3 = {"falhas": 0, "pausa_ate": 0.0}


def _pedir_b3(url: str, pedido: dict, timeout: int) -> bytes:
    """A B3 às vezes para de responder por minutos: depois de 5 falhas seguidas a coleta deixa ela quieta por 10 minutos."""
    if time.time() < _B3["pausa_ate"]:
        raise ConnectionError("B3 sem resposta há pouco")
    try:
        bruto = _get(url.format(p=base64.b64encode(json.dumps(pedido).encode()).decode()), timeout=timeout)
    except Exception:
        _B3["falhas"] += 1
        if _B3["falhas"] >= 5:
            _B3.update(falhas=0, pausa_ate=time.time() + 600)
        raise
    _B3["falhas"] = 0
    return bruto or b""


def _abrir_b3(bruto: bytes) -> dict:
    d = json.loads(bruto.decode("utf-8", errors="replace") or "null")
    if isinstance(d, str):          # a B3 devolve o JSON dentro de uma string
        d = json.loads(d or "null")
    return (d[0] if isinstance(d, list) and d else d) or {}


def interpretar_proventos_b3(bruto: bytes, isin: str) -> list[dict]:
    """Proventos do papel na página da B3, só os do ISIN negociado: ela mistura outras classes, recibos de emissão e séries."""
    out = []
    for x in _abrir_b3(bruto).get("cashDividends") or []:
        dcom, valor = _data_br(str(x.get("lastDatePrior") or "")), _num_br(str(x.get("rate") or ""))
        tipo = tipo_normalizado(str(x.get("label") or ""))
        if str(x.get("isinCode") or "").strip().upper() != isin or not dcom or not valor or valor <= 0 or tipo not in TIPOS_DINHEIRO:
            continue
        pag = _data_br(str(x.get("paymentDate") or ""))
        out.append({"tipo": tipo, "tipo_original": str(x["label"]).strip(), "data_com": dcom, "valor": valor,
                    "data_pagamento": pag if pag and pag < 21000101 else None})   # 31/12/9999 = a definir
    return out


def interpretar_historico_b3(d: dict, classe: str) -> list[dict]:
    """Histórico de proventos da empresa na B3, por ação e sem data de pagamento (antes de 1995 a moeda era outra)."""
    out = []
    for x in d.get("results") or []:
        dcom, valor = _data_br(str(x.get("lastDatePriorEx") or "")), _num_br(str(x.get("valueCash") or ""))
        tipo = tipo_normalizado(str(x.get("corporateAction") or ""))
        if str(x.get("typeStock") or "").strip() != classe or not dcom or dcom < 19950101 or not valor or valor <= 0 or tipo not in TIPOS_DINHEIRO:
            continue
        out.append({"tipo": tipo, "tipo_original": str(x["corporateAction"]).strip(), "data_com": dcom, "data_pagamento": None,
                    "valor": valor / (_num_br(str(x.get("ratio") or "")) or 1.0)})
    return out


def _historico_b3(nome: str, classe: str, timeout: int) -> list[dict]:
    out, pagina, paginas = [], 1, 1
    while pagina <= paginas:
        d = _abrir_b3(_pedir_b3(URL_B3_HISTORICO, {"language": "pt-br", "pageNumber": pagina, "pageSize": 100, "tradingName": nome}, timeout))
        paginas = int((d.get("page") or {}).get("totalPages") or 0)
        out += interpretar_historico_b3(d, classe)
        pagina += 1
    return out


def _eh_etf(ticker: str) -> bool:
    import etf_cvm
    return (etf_cvm.fundo_b3(ticker) or {}).get("classe") == "etf"


def _avisos_etf(ticker: str, baixar: bool) -> list[dict]:
    """Proventos de ETF pelos avisos aos cotistas vigentes no FNET, desde o começo do fundo. A lista da B3 cobre 12 meses e
    não recebe a correção que o fundo publica no dia seguinte (GDIV11 em 17/11/2026: R$ 0,766 virou R$ 0,901)."""
    import etf_fnet
    e = etf_fnet.documentos(ticker, baixar=baixar)
    num = lambda iso: int(iso[:10].replace("-", "")) if iso else None  # noqa: E731
    return [{"tipo": p["tipo"], "tipo_original": p["tipo"].upper(), "data_com": num(p["data_com"]), "data_pagamento": num(p["pagamento"]), "valor": p["valor"]}
            for p in (etf_fnet.proventos(e) if e else [])]


def juntar_avisos_etf(conn: sqlite3.Connection, ticker: str) -> None:
    """Põe na memória da bolsa os avisos do FNET que já estão no computador, sem consultar a B3."""
    avisos = _avisos_etf(ticker, baixar=False)
    vistos = {(e["tipo"], e["data_com"]) for e in avisos}
    campos = ("tipo", "tipo_original", "data_com", "data_ex", "data_pagamento", "valor")
    conn.execute("BEGIN IMMEDIATE")   # a coleta em segundo plano não pode gravar entre esta leitura e a gravação
    try:
        outros = [dict(zip(campos, x)) for x in conn.execute(f"SELECT {', '.join(campos)} FROM evento WHERE ticker = ? AND fonte = 'b3'", (ticker,))]
        gravar_eventos(conn, ticker, avisos + [e for e in outros if (e["tipo"], e["data_com"]) not in vistos], "b3")
    finally:
        if conn.in_transaction:
            conn.rollback()


def coletar_b3(conn: sqlite3.Connection, ticker: str, timeout: int = 25) -> int:
    """Proventos oficiais do papel. A B3 detalha só os últimos 12 meses: o que já estava guardado e saiu da janela continua.
    Para ação ela também publica o histórico inteiro, relido a cada `VALIDADE_ANTIGOS_DIAS`. Em ETF vale o aviso do fundo."""
    r = conn.execute("SELECT isin, codbdi FROM ativo_b3 WHERE ticker = ?", (ticker,)).fetchone()
    if not r or not r[0]:
        marcar_cobertura(conn, ticker, "b3", "sem_dados", 0)
        return 0
    try:
        if r[1] in CODBDI_FII:   # o número do tipo é obrigatório no pedido, mas a B3 responde qualquer fundo com ele
            bruto = _pedir_b3(URL_B3_FUNDO, {"cnpj": "", "identifierFund": ticker[:4], "typeFund": 7}, timeout)
        else:
            bruto = _pedir_b3(URL_B3_EMPRESA, {"issuingCompany": ticker[:4], "language": "pt-br"}, timeout)
        novos = interpretar_proventos_b3(bruto, r[0])
        inicio = min((e["data_com"] for e in novos), default=99999999)
        # a maioria dos ETFs não distribui: sem provento na B3, só olha o que já está guardado
        avisos = _avisos_etf(ticker, baixar=bool(novos)) if r[1] in CODBDI_FII and _eh_etf(ticker) else []
        campos = ("tipo", "tipo_original", "data_com", "data_ex", "data_pagamento", "valor")
        velhos = [dict(zip(campos, x)) for x in conn.execute(
            f"SELECT {', '.join(campos)} FROM evento WHERE ticker = ? AND fonte = 'b3' AND data_com < ?", (ticker, inicio))]
        classe = CLASSE_B3.get(ticker[4:]) if r[1] in CODBDI_ACAO else None
        lido = conn.execute("SELECT atualizado_em FROM cobertura_evento WHERE ticker = ? AND fonte = 'b3_historico'", (ticker,)).fetchone()
        if classe and (not lido or lido[0][:10] <= (date.today() - timedelta(days=VALIDADE_ANTIGOS_DIAS)).isoformat()):
            nome = str(_abrir_b3(bruto).get("tradingName") or "").strip()
            historico = [e for e in _historico_b3(nome, classe, timeout) if e["data_com"] < inicio] if nome else []
            if historico:   # o pagamento conhecido enquanto o provento estava na janela não se perde
                guardados: dict[tuple, list] = {}
                for e in sorted(velhos, key=lambda e: not e["data_pagamento"]):
                    guardados.setdefault((e["tipo"], e["data_com"], round(e["valor"], 6)), []).append(e)
                # datas em que a B3 trouxe valor novo: ali o guardado sem pagamento foi corrigido e sai; o resto que falta no histórico fica
                corrigidas = {(e["tipo"], e["data_com"]) for e in historico if (e["tipo"], e["data_com"], round(e["valor"], 6)) not in guardados}
                velhos = [achou.pop(0) if (achou := guardados.get((e["tipo"], e["data_com"], round(e["valor"], 6)))) else e for e in historico]
                velhos += [e for k, resto in guardados.items() for e in resto if e["data_pagamento"] or k[:2] not in corrigidas]
            marcar_cobertura(conn, ticker, "b3_historico", "ok" if historico else "sem_dados", len(historico))
        vistos = {(e["tipo"], e["data_com"]) for e in avisos}
        n = gravar_eventos(conn, ticker, avisos + [e for e in velhos + novos if (e["tipo"], e["data_com"]) not in vistos], "b3")
        marcar_cobertura(conn, ticker, "b3", "ok" if n else "sem_dados", n)
        return n
    except Exception as e:
        marcar_cobertura(conn, ticker, "b3", "erro", 0, f"{e.__class__.__name__}: {e}")
        return 0


def garantir_b3(ticker: str) -> None:
    """Ficha aberta antes da coleta da semana: busca os proventos oficiais do papel uma vez por dia."""
    import bolsa_historica as bh
    import etf_cvm
    tk = (ticker or "").strip().upper()
    conn = bh.conectar()
    try:
        papel = conn.execute("SELECT codbdi FROM ativo_b3 WHERE ticker = ?", (tk,)).fetchone()
        if not papel:
            return
        if papel[0] in ("13", "14"):
            etf_cvm.fundos_b3(baixar=True)   # lista guardada antes de o app conhecer Fiagro não traz a classe deles
        r = conn.execute("SELECT atualizado_em FROM cobertura_evento WHERE ticker = ? AND fonte = 'b3'", (tk,)).fetchone()
        if not r or r[0][:10] < date.today().isoformat():
            coletar_b3(conn, tk, timeout=8)
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def sem_repetidos(eventos: list) -> list:
    """O mesmo provento em mais de uma fonte fica uma vez: B3, depois Fundamentus, depois Yahoo.

    A B3 publica o que a empresa ou o fundo informou. O Fundamentus arredonda rendimento de fundo para 2 casas (MXRF11
    paga R$ 0,095 e lá sai R$ 0,10), repete alguns e não atualiza todos. O Yahoo pula meses e já errou valor por 10
    vezes (AAZQ11). O histórico da B3 também tem buracos (FRAS3): onde ela não tem nada, vale o Fundamentus."""
    eventos = [dict(e) for e in eventos]
    dia = [date(e["data_ex"] // 10000, e["data_ex"] // 100 % 100, e["data_ex"] % 100).toordinal() for e in eventos]

    def da(fonte: str) -> list[tuple[int, int]]:
        return sorted((dia[i], i) for i, e in enumerate(eventos) if e["fonte"] == fonte and e["tipo"] in TIPOS_DINHEIRO and e["valor"])

    def perto(lista: list[tuple[int, int]], d: int, folga: int) -> list[int]:
        return [i for _, i in lista[bisect.bisect_left(lista, (d - folga, -1)):bisect.bisect_right(lista, (d + folga, len(eventos)))]]
    b3, fund, yahoo = da("b3"), da("fundamentus"), da("yahoo_div")
    # cada provento da B3 cobre um só do Fundamentus, o mais parecido: dois pagamentos no mesmo mês são dois proventos
    pares = []
    for d, i in b3:
        for j in perto(fund, d, 10):
            a, b = eventos[i], eventos[j]
            dif, dias = abs(a["valor"] - b["valor"]) / max(a["valor"], b["valor"]), abs(dia[j] - d)
            # valor bem diferente só é o mesmo provento na mesma data (erro do Fundamentus); nome diferente, também
            if dif <= 0.01 and dias == 0 or a["tipo"] == b["tipo"] and (dias == 0 or dif <= 0.10):
                pares.append((a["tipo"] != b["tipo"], dias, dif, i, j))
    fora, usados = set(), set()
    for _, _, _, i, j in sorted(pares):
        if i in usados or j in fora:
            continue
        usados.add(i)
        fora.add(j)
        if not eventos[i].get("data_pagamento"):   # o histórico da B3 não traz o pagamento
            eventos[i]["data_pagamento"] = eventos[j].get("data_pagamento")
    for d, j in fund:
        if j in fora:
            continue
        e = eventos[j]
        if any(eventos[i]["tipo"] == e["tipo"] for i in perto(b3, d, 0)):
            fora.add(j)   # o Fundamentus repetiu o provento (AFHF11, EMET11)
        elif e["tipo"] == "rendimento" and abs(e["valor"] - round(e["valor"], 2)) < 1e-9:
            # casas que o Fundamentus cortou: só valem do Yahoo quando ele não ajustou o valor (até 4 casas)
            certo = next((eventos[i]["valor"] for i in perto(yahoo, d, 3) if abs(eventos[i]["valor"] - round(eventos[i]["valor"], 4)) < 1e-9
                          and abs(eventos[i]["valor"] - e["valor"]) <= 0.00501), None)
            e["valor"] = certo or e["valor"]
    fora |= {i for d, i in yahoo if perto(b3, d, 20)}
    return [e for i, e in enumerate(eventos) if i not in fora]


# ------------------------------------------------------------------ coleta por ativo
def coletar_fundamentus(conn: sqlite3.Connection, ticker: str, fii: bool) -> int:
    coletar_b3(conn, ticker)
    url = (URL_FUND_FII if fii else URL_FUND_ACAO).format(tk=ticker)
    try:
        bruto = _get(url)
        if bruto is None:
            marcar_cobertura(conn, ticker, "fundamentus", "sem_dados", 0)
            return 0
        evs = interpretar_fundamentus(bruto.decode("latin-1", errors="replace"), fii=fii)
        n = gravar_eventos(conn, ticker, evs, "fundamentus")
        marcar_cobertura(conn, ticker, "fundamentus", "ok" if n else "sem_dados", n)
        return n
    except Exception as e:
        marcar_cobertura(conn, ticker, "fundamentus", "erro", 0, f"{e.__class__.__name__}: {e}")
        return 0


def coletar_yahoo(conn: sqlite3.Connection, ticker: str, fii: bool = False) -> int:
    p2 = int(time.time())
    ultimo = None
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        try:
            # o Yahoo recusa (429) o user-agent completo de navegador e aceita o genérico
            bruto = _get(URL_YAHOO.format(host=host, tk=ticker, p2=p2), timeout=10, tentativas=2, ua="Mozilla/5.0")
            if bruto is None:
                marcar_cobertura(conn, ticker, "yahoo", "sem_dados", 0)
                marcar_cobertura(conn, ticker, "yahoo_div", "sem_dados", 0)
                return 0
            dados = json.loads(bruto)
            splits = interpretar_yahoo_desdobramentos(dados)
            if bdr.eh_bdr(ticker):
                splits = bdr.conferir_desdobramentos(conn, ticker, splits)
            n = gravar_eventos(conn, ticker, splits, "yahoo")
            marcar_cobertura(conn, ticker, "yahoo", "ok", n)
            # proventos do Yahoo: reserva para quem o Fundamentus não cobre e para antes do registro dele
            nd = gravar_eventos(conn, ticker, interpretar_yahoo_dividendos(dados, fii), "yahoo_div")
            marcar_cobertura(conn, ticker, "yahoo_div", "ok" if nd else "sem_dados", nd)
            return n
        except Exception as e:
            ultimo = e
    marcar_cobertura(conn, ticker, "yahoo", "erro", 0, f"{ultimo.__class__.__name__}: {ultimo}")
    return 0


# ------------------------------------------------------------------ fila de prioridade
def tickers_da_carteira() -> list[str]:
    """Ativos da carteira do usuário (banco principal), coletados primeiro e todo dia."""
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = os.environ.get("CARTEIRADA_DB_PATH") or os.path.join(base, "data", "carteirada.db")
    if not os.path.exists(p):
        return []
    try:
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
        rows = c.execute("SELECT DISTINCT UPPER(ticker) FROM ativos WHERE classe != 'renda_fixa'").fetchall()
        c.close()
        return [r[0] for r in rows if r[0]]
    except sqlite3.Error:
        return []


def fila_de_coleta(conn: sqlite3.Connection, fonte: str, hoje: date | None = None) -> list[tuple[str, bool]]:
    """(ticker, é_fii) na ordem: carteira do usuário, depois ações e FIIs vivos por volume negociado.

    Pula quem foi coletado dentro da validade. Ativos que não negociam há mais de 30 dias ficam de fora
    (não anunciam proventos novos); o histórico deles continua no banco.
    """
    hoje = hoje or date.today()
    ult = conn.execute("SELECT MAX(data) FROM calendario").fetchone()[0]
    if not ult:
        return []
    corte_vivo = int((datetime.strptime(str(ult), "%Y%m%d").date() - timedelta(days=30)).strftime("%Y%m%d"))
    corte_vol = int((datetime.strptime(str(ult), "%Y%m%d").date() - timedelta(days=365)).strftime("%Y%m%d"))
    bdis = CODBDI_ACAO + CODBDI_FII
    vivos = conn.execute(
        f"""SELECT a.ticker, a.codbdi,
                   (SELECT COALESCE(SUM(p.volume),0) FROM pregao p WHERE p.ticker = a.ticker AND p.data >= ?) AS vol
            FROM ativo_b3 a WHERE a.ultimo_pregao >= ? AND a.codbdi IN ({','.join('?' * len(bdis))})""",
        (corte_vol, corte_vivo, *bdis),
    ).fetchall()
    info = {r[0]: (r[1] in CODBDI_FII, r[2]) for r in vivos}
    cob = {r[0]: r[1] for r in conn.execute("SELECT ticker, atualizado_em FROM cobertura_evento WHERE fonte = ? AND status != 'erro'", (fonte,))}
    if fonte == "yahoo":
        # a coleta do Yahoo passou a trazer proventos também: quem só tem desdobramentos volta para a fila
        com_div = {r[0] for r in conn.execute("SELECT ticker FROM cobertura_evento WHERE fonte = 'yahoo_div' AND status != 'erro'")}
        cob = {tk: q for tk, q in cob.items() if tk in com_div}
    else:
        # os proventos da B3 vêm junto com os do Fundamentus: papel sem eles volta para a fila
        com_b3 = {r[0] for r in conn.execute("SELECT ticker FROM cobertura_evento WHERE fonte = 'b3' AND status != 'erro'")}
        cob = {tk: q for tk, q in cob.items() if tk in com_b3}
    carteira = [t for t in tickers_da_carteira() if t in info or conn.execute("SELECT 1 FROM ativo_b3 WHERE ticker=?", (t,)).fetchone()]

    def vencido(tk: str, dias: int) -> bool:
        quando = cob.get(tk)
        if not quando:
            return True
        try:
            return datetime.fromisoformat(quando).date() <= hoje - timedelta(days=dias)
        except ValueError:
            return True

    fila, vistos = [], set()
    for tk in carteira:
        if vencido(tk, VALIDADE_CARTEIRA_DIAS):
            fila.append((tk, info.get(tk, (False, 0))[0]))
        vistos.add(tk)
    # tickers antigos de empresas que trocaram de ticker (TIMP3 -> TIMS3): histórico parado, coleta rara
    try:
        antigos = [r[0] for r in conn.execute("SELECT antigo FROM sucessao WHERE status = 'ok'")]
    except sqlite3.OperationalError:
        antigos = []
    for tk in antigos:
        if tk not in vistos and vencido(tk, VALIDADE_ANTIGOS_DIAS):
            bdi = conn.execute("SELECT codbdi FROM ativo_b3 WHERE ticker = ?", (tk,)).fetchone()
            fila.append((tk, bool(bdi) and bdi[0] in CODBDI_FII))
        vistos.add(tk)
    resto = sorted((tk for tk in info if tk not in vistos), key=lambda t: -info[t][1])
    for tk in resto:
        if vencido(tk, VALIDADE_DIAS):
            fila.append((tk, info[tk][0]))
    return fila
