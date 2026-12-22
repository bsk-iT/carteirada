"""Coleta e persistência de Demonstrações Financeiras — Carteirada V2.0.

Coleta balanço patrimonial, DRE e fluxo de caixa (TTM e período anterior quando disponível)
via TradingView Scanner expandido (26 colunas contábeis reais), alimentando:
- Graham (LPA, VPA, Liquidez Corrente, NCAV, Dívida, Dividendos)
- Buffett (Owner Earnings, ROIC, ROE, Margem Operacional/Líquida, FCF, Conversão de Caixa)
- Piotroski F-Score (9 critérios contábeis reais)
- Altman Z-Score (X1..X5 sobre balanço e DRE reais, excluindo financeiros/FIIs)
- Greenblatt (EBIT/EV e ROIC)
- Peter Lynch (PEG e crescimento de lucros)
- Décio Bazin (Dividend Yield e Preço-Teto 6%)
"""
import csv
import io
import json
import os
import re
import urllib.request
import zipfile
from db import conectar, agora_iso, BASE_DIR
import bdr
from identidade import identificar_ativo, EMISSORES_CONHECIDOS
from regras_ir import TICKER_B3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Content-Type": "application/json",
}

# 26 campos contabeis reais disponiveis no TradingView (sem chave paga)
COLS_CONTABEIS = [
    "close",                              # 0
    "market_cap_basic",                   # 1
    "total_revenue_ttm",                  # 2
    "gross_profit_ttm",                   # 3
    "oper_income_ttm",                    # 4  (EBIT)
    "net_income_ttm",                     # 5
    "cash_f_operating_activities_ttm",    # 6  (FCO)
    "capital_expenditures_ttm",           # 7  (Capex)
    "free_cash_flow_ttm",                 # 8
    "total_assets_fq",                    # 9
    "total_current_assets_fq",            # 10
    "total_current_liabilities_fq",       # 11
    "total_liabilities_fq",               # 12
    "total_debt_fq",                      # 13
    "long_term_debt_fq",                  # 14
    "cash_n_short_term_invest_fq",        # 15
    "total_equity_fq",                    # 16 (PL)
    "retained_earnings_fq",               # 17 (Lucros Retidos)
    "total_shares_outstanding_fundamental", # 18
    "total_cash_dividends_paid_ttm",      # 19
    "dividends_yield_current",            # 20
    "return_on_equity",                   # 21
    "return_on_invested_capital",         # 22
    "return_on_assets",                   # 23
    "earnings_per_share_basic_ttm",       # 24
    "price_book_fq",                      # 25
    "price_earnings_ttm",                 # 26
    "debt_to_equity",                     # 27
    "current_ratio_fq",                   # 28
    "earnings_per_share_diluted_yoy_growth_ttm",  # 29
    "total_revenue_yoy_growth_ttm",       # 30
    "net_margin_ttm",                     # 31
    "operating_margin_ttm",               # 32
    "gross_margin_ttm",                   # 33
    "enterprise_value_fq",                # 34
    "ebitda_ttm",                         # 35
]


def _scan_contabil(mercado: str, syms: list[str]) -> list[dict]:
    if not syms:
        return []
    body = json.dumps({"symbols": {"tickers": syms}, "columns": COLS_CONTABEIS}).encode("utf-8")
    req = urllib.request.Request(
        f"https://scanner.tradingview.com/{mercado}/scan",
        data=body,
        headers=HEADERS,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8")).get("data") or []
    except Exception:
        return []


def _f(vals: list, idx: int) -> float | None:
    if idx >= len(vals) or vals[idx] is None:
        return None
    try:
        return float(vals[idx])
    except Exception:
        return None


def atualizar_demonstracoes(tickers_extras: list[tuple[str, str]] | None = None, db_path: str | None = None) -> dict:
    """Coleta demonstrações contábeis reais para todas as ações da carteira (e extras) e persiste no SQLite."""
    with conectar(db_path) as conn:
        rows = conn.execute(
            "SELECT DISTINCT ticker, classe FROM ativos WHERE classe IN ('acao_br', 'exterior')"
        ).fetchall()

    lista = [(r["ticker"].strip().upper(), r["classe"]) for r in rows]
    if tickers_extras:
        for tk, cls in tickers_extras:
            pair = (tk.strip().upper(), cls)
            if pair not in lista:
                lista.append(pair)

    if tickers_extras and all(bdr.eh_bdr(t) for t, _ in tickers_extras):
        lista = [(t.strip().upper(), c) for t, c in tickers_extras]   # só o papel de origem: BDR não tem balanço na CVM
    br_syms, us_syms, do_bdr = [], [], {}
    for tk, cls in lista:
        if bdr.eh_bdr(tk):   # os números por BDR da fonte vêm na proporção errada: lê o papel de origem
            o = bdr.origem(tk, baixar=True)
            if o and not bdr.de_etf(tk):
                do_bdr.setdefault(o["simbolo"], []).append(tk)
        elif cls == "acao_br" or re.fullmatch(TICKER_B3, tk):
            br_syms.append(f"BMFBOVESPA:{tk}")
        else:
            us_syms.append(f"NASDAQ:{tk}")
            us_syms.append(f"NYSE:{tk}")

    coletados = []
    for row in _scan_contabil("brazil", br_syms):
        coletados.append((row["s"].split(":")[-1].upper(), row["d"], "BRL", "TradingView B3 (CVM/B3)"))
    for row in _scan_contabil("america", us_syms):
        coletados.append((row["s"].split(":")[-1].upper(), row["d"], "USD", "TradingView EUA (SEC)"))
    for row in _scan_contabil("america", list(do_bdr)):
        coletados += [(tk, row["d"], "USD", f"TradingView, papel de origem {row['s']}") for tk in do_bdr[row["s"]]]

    now = agora_iso()
    salvos = 0
    with conectar(db_path) as conn:
        for tk, d, moeda, fonte in coletados:
            if not d or d[0] is None:
                continue
            ebit = _f(d, 4)
            ebitda = _f(d, 35)
            deprec = (ebitda - ebit) if (ebitda is not None and ebit is not None and ebitda >= ebit) else None

            conn.execute(
                """
                INSERT INTO demonstracoes (
                    ticker, periodo, tipo_periodo, data_referencia, moeda,
                    receita, lucro_bruto, ebit, lucro_liquido, fco, capex, depreciacao,
                    ativo_total, ativo_circulante, passivo_circulante, passivo_total,
                    divida_total, divida_lp, caixa, patrimonio_liquido, lucros_retidos,
                    acoes_emitidas, dividendos_pagos, valor_mercado, fonte, status, atualizado_em
                ) VALUES (?, 'TTM', 'ttm', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OBSERVADO', ?)
                ON CONFLICT(ticker, periodo, tipo_periodo) DO UPDATE SET
                    data_referencia = excluded.data_referencia,
                    moeda = excluded.moeda,
                    receita = excluded.receita,
                    lucro_bruto = excluded.lucro_bruto,
                    ebit = excluded.ebit,
                    lucro_liquido = excluded.lucro_liquido,
                    fco = excluded.fco,
                    capex = excluded.capex,
                    depreciacao = excluded.depreciacao,
                    ativo_total = excluded.ativo_total,
                    ativo_circulante = excluded.ativo_circulante,
                    passivo_circulante = excluded.passivo_circulante,
                    passivo_total = excluded.passivo_total,
                    divida_total = excluded.divida_total,
                    divida_lp = excluded.divida_lp,
                    caixa = excluded.caixa,
                    patrimonio_liquido = excluded.patrimonio_liquido,
                    lucros_retidos = excluded.lucros_retidos,
                    acoes_emitidas = excluded.acoes_emitidas,
                    dividendos_pagos = excluded.dividendos_pagos,
                    valor_mercado = excluded.valor_mercado,
                    fonte = excluded.fonte,
                    status = excluded.status,
                    atualizado_em = excluded.atualizado_em
                """,
                (
                    tk, now[:10], moeda,
                    _f(d, 2), _f(d, 3), ebit, _f(d, 5), _f(d, 6), _f(d, 7), deprec,
                    _f(d, 9), _f(d, 10), _f(d, 11), _f(d, 12),
                    _f(d, 13), _f(d, 14), _f(d, 15), _f(d, 16), _f(d, 17),
                    _f(d, 18), _f(d, 19), _f(d, 1), fonte, now,
                ),
            )
            # Salva tambem os multiplos estendidos em config/cache JSON por ticker para acesso rapido
            extras = {
                "close": _f(d, 0),
                "market_cap": _f(d, 1),
                "fcf": _f(d, 8),
                "dy_pct": _f(d, 20),
                "roe": _f(d, 21),
                "roic": _f(d, 22),
                "roa": _f(d, 23),
                "lpa": _f(d, 24),
                "pvp": _f(d, 25),
                "pl": _f(d, 26),
                "div_pl": _f(d, 27),
                "liquidez_corrente": _f(d, 28),
                "eps_growth_yoy": _f(d, 29),
                "rev_growth_yoy": _f(d, 30),
                "margem_liquida": _f(d, 31),
                "margem_operacional": _f(d, 32),
                "margem_bruta": _f(d, 33),
                "ev": _f(d, 34),
                "ebitda": ebitda,
                "fonte": fonte,
                "atualizado_em": now,
            }
            conn.execute(
                "INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                (f"demo_extras_{tk}", json.dumps(extras, ensure_ascii=False)),
            )
            salvos += 1

    if tickers_extras and all(bdr.eh_bdr(t) for t, _ in tickers_extras):
        return {"demonstracoes_atualizadas": salvos, "cvm_dfp": {}, "cvm_itr": {}, "em": now}
    # Integra automaticamente CVM DFP (ultimos 5 exercicios publicados) ao atualizar demonstracoes
    cvm_res = {}
    try:
        cvm_res = coletar_cvm_dfp(limite_anos=5, db_path=db_path, tickers_extras=[t for t, _ in (tickers_extras or [])])
    except Exception:
        pass

    cvm_itr = {}
    extras_itr = [t for t, _ in (tickers_extras or [])]
    if extras_itr:
        # empresa aberta agora na tela: o ITR (~30 s lendo os arquivos da CVM) roda atrás; a tela não espera
        import threading
        threading.Thread(target=lambda: _itr_seguro(db_path, extras_itr), daemon=True, name="itr-sob-demanda").start()
        cvm_itr = {"ok": True, "em_segundo_plano": True}
    else:
        cvm_itr = _itr_seguro(db_path, None)

    return {"demonstracoes_atualizadas": salvos, "cvm_dfp": cvm_res, "cvm_itr": cvm_itr, "em": now}


# Contas de balanço (estoque): valem pelo último balanço fechado. Contas de resultado (fluxo) não.
_BALANCO_ANUAL = ("lucros_retidos", "acoes_emitidas")


def _completar_ttm(ttm: dict, anteriores: list[dict], extras: dict) -> dict:
    """Preenche o que a fonte dos últimos 12 meses não mandou, anotando a origem em `derivados`."""
    t = dict(ttm)
    derivados: dict[str, str] = {}
    rec, mop = t.get("receita"), extras.get("margem_operacional")
    if t.get("ebit") is None and rec and mop is not None:
        t["ebit"] = rec * mop / 100.0
        derivados["ebit"] = f"margem operacional dos últimos 12 meses ({mop:.1f}%) × receita"
    anuais = sorted((a for a in anteriores if a.get("tipo_periodo") == "anual"), key=lambda a: str(a.get("periodo")), reverse=True)
    for campo in _BALANCO_ANUAL:
        if t.get(campo) is None:
            for a in anuais:
                if a.get(campo) is not None:
                    t[campo] = a[campo]
                    derivados[campo] = f"balanço anual de {a['periodo']} (CVM)"
                    break
    if derivados:
        t["derivados"] = derivados
    return t


IR_CSLL = 0.34  # alíquota nominal usada no ROIC (NOPAT = EBIT × (1 − 34%))


def _desdobramentos(tk: str) -> list[tuple[str, float]]:
    """(data ex, fator) conferidos pela memória da B3. Sem a memória: lista vazia."""
    try:
        import bolsa_ajuste
        s = bolsa_ajuste.serie(tk)
        if not s.get("ok"):
            return []
        return [(f"{str(e['data_ex'])[:4]}-{str(e['data_ex'])[4:6]}-{str(e['data_ex'])[6:]}", float(e["fator"])) for e in s["eventos"]
                if e["tipo"] in bolsa_ajuste.TIPOS_DESDOBRAMENTO and e["fator"] and not e.get("futuro")]
    except Exception:
        return []


def _crescimento_12m(trimestrais: list[dict]) -> dict:
    """Receita e lucro por ação dos últimos 12 meses contra os 12 anteriores. Precisa de oito trimestres seguidos."""
    tri = sorted((t for t in trimestrais if t.get("tipo_periodo") == "trimestral"), key=lambda t: str(t["periodo"]), reverse=True)
    agora, antes = ttm_oficial(tri), ttm_oficial(tri[4:])
    if not agora or not antes or int(antes["ate"][2:]) != int(agora["ate"][2:]) - 1 or antes["ate"][0] != agora["ate"][0]:
        return {}
    out = {}
    if agora["receita"] is not None and antes["receita"] and antes["receita"] > 0:
        out["rev_growth_yoy"] = (agora["receita"] / antes["receita"] - 1) * 100
    lucros, _ = _lucros_mesma_base([{"lucro_total": None, "lucro_dividido": None, **t} for t in tri[:8]])
    if None not in lucros and agora["acoes_emitidas"] and antes["acoes_emitidas"] and sum(lucros[4:]) > 0:
        out["eps_growth_yoy"] = (sum(lucros[:4]) / agora["acoes_emitidas"] / (sum(lucros[4:]) / antes["acoes_emitidas"]) - 1) * 100
    return out


def _derivar_da_cvm(tk: str, ttm: dict | None, anteriores: list[dict], extras: dict, preco_ref: float | None) -> tuple[dict | None, dict]:
    """Quando a fonte de mercado não manda os números, calcula pelo balanço oficial da CVM + preço da B3.

    Nunca sobrescreve o que veio; só preenche o que faltou e anota cada campo em `derivados`.
    """
    anuais = sorted((a for a in anteriores if a.get("tipo_periodo") == "anual"), key=lambda a: str(a.get("periodo")), reverse=True)
    if not anuais:
        return ttm, extras
    a0 = anuais[0]
    a1 = anuais[1] if len(anuais) > 1 else {}
    t = dict(ttm or {"ticker": tk, "periodo": "TTM", "tipo_periodo": "ttm", "moeda": "BRL"})
    der = dict(t.get("derivados") or {})
    if t.get("ativo_total") is None or t.get("lucro_liquido") is None or t.get("patrimonio_liquido") is None:
        for campo in ("receita", "lucro_bruto", "ebit", "lucro_liquido", "fco", "capex", "ativo_total", "ativo_circulante",
                      "passivo_circulante", "passivo_total", "divida_total", "divida_lp", "caixa", "patrimonio_liquido", "pl_controladores",
                      "lucros_retidos", "lucro_dividido"):
            if t.get(campo) is None and a0.get(campo) is not None:
                t[campo] = a0[campo]
                der[campo] = f"balanço anual de {a0['periodo']} (CVM)"
    # ações: a contagem do TradingView é por classe; a da CVM é a empresa inteira (o que as contas por ação pedem)
    if a0.get("acoes_emitidas") and not t.get("acoes_da_cvm"):
        if t.get("acoes_emitidas") != a0["acoes_emitidas"]:
            der["acoes_emitidas"] = f"composição do capital {a0['periodo']} (CVM, todas as classes, sem tesouraria)"
        t["acoes_emitidas"] = a0["acoes_emitidas"]
    if der:
        t["derivados"] = der

    e = dict(extras or {})
    feitos: dict[str, str] = {}

    def por(k: str, v, como: str):
        if e.get(k) is None and v is not None:
            e[k] = v
            feitos[k] = como

    antigos = {}
    if preco_ref:   # o preço guardado com os índices é do dia da coleta: tudo que depende dele é refeito
        antigos = {k: e.pop(k) for k in ("close", "pl", "pvp", "market_cap", "ev") if e.get(k) is not None}
        por("close", preco_ref, "preço atual")
    preco = e.get("close")
    acoes = t.get("acoes_emitidas")
    mult = acoes_por_papel(tk)
    ll, pl_, at, rec = t.get("lucro_liquido"), t.get("patrimonio_liquido"), t.get("ativo_total"), t.get("receita")
    ebit, div, cx = t.get("ebit"), t.get("divida_total"), t.get("caixa")
    sd = lambda a, b: (a / b) if (a is not None and b not in (None, 0)) else None
    lpa = sd(ll, acoes) * mult if sd(ll, acoes) is not None else None
    # P/VP e ROE são do acionista da empresa. Sem a divisão do lucro, o ROE usa lucro e patrimônio totais
    pl_ctrl = t.get("pl_controladores") if t.get("pl_controladores") is not None else pl_
    pl_roe = pl_ctrl if t.get("lucro_dividido") or pl_ctrl == pl_ else pl_
    vpa = sd(pl_ctrl, acoes) * mult if sd(pl_ctrl, acoes) is not None else None
    unid = f" × {mult} ações por unit" if mult > 1 else ""
    por("lpa", lpa, f"lucro líquido ÷ ações{unid}")
    por("vpa", vpa, f"patrimônio líquido ÷ ações{unid}")
    if preco:
        por("pl", preco / lpa if lpa and lpa > 0 else None, "preço ÷ LPA")
        por("pvp", preco / vpa if vpa and vpa > 0 else None, "preço ÷ VPA")
        mc = preco * acoes / mult if acoes else None
        por("market_cap", mc, f"preço × ações{(' ÷ ' + str(mult)) if mult > 1 else ''}")
        if mc is not None and div is not None:
            por("ev", mc + div - (cx or 0.0), "valor de mercado + dívida − caixa")
    por("roe", ll / pl_roe * 100 if ll is not None and pl_roe and pl_roe > 0 else None, "lucro líquido ÷ patrimônio")
    por("roa", sd(ll, at) * 100 if sd(ll, at) is not None else None, "lucro líquido ÷ ativo total")
    por("margem_liquida", sd(ll, rec) * 100 if sd(ll, rec) is not None else None, "lucro líquido ÷ receita")
    por("margem_bruta", sd(t.get("lucro_bruto"), rec) * 100 if sd(t.get("lucro_bruto"), rec) is not None else None, "lucro bruto ÷ receita")
    por("margem_operacional", sd(ebit, rec) * 100 if sd(ebit, rec) is not None else None, "EBIT ÷ receita")
    por("liquidez_corrente", sd(t.get("ativo_circulante"), t.get("passivo_circulante")), "ativo circulante ÷ passivo circulante")
    por("div_pl", sd(div, pl_), "dívida bruta ÷ patrimônio")
    if t.get("fco") is not None and t.get("capex") is not None:
        por("fcf", t["fco"] + t["capex"], "caixa operacional − investimentos")
    cap_inv = (pl_ or 0.0) + (div or 0.0) - (cx or 0.0)
    if ebit is not None and cap_inv > 0:
        por("roic", ebit * (1 - IR_CSLL) / cap_inv * 100, "EBIT × (1 − 34%) ÷ (patrimônio + dívida − caixa)")
    for k, v in _crescimento_12m(anteriores).items():
        por(k, v, "12 meses contra os 12 anteriores (CVM)")
    if a1.get("lucro_liquido") and a0.get("lucro_liquido") is not None and a1.get("acoes_emitidas") and a0.get("acoes_emitidas"):
        l0, l1 = a0["lucro_liquido"] / a0["acoes_emitidas"], a1["lucro_liquido"] / a1["acoes_emitidas"]
        if l1 > 0:
            por("eps_growth_yoy", (l0 / l1 - 1) * 100, f"LPA {a0['periodo']} ÷ LPA {a1['periodo']} − 1")
    for k, v in antigos.items():
        e.setdefault(k, v)
    if feitos:
        e["derivados_cvm"] = feitos
    return t, e


def por_mil_acoes(lucro: float | None, acoes: float | None, patrimonio: float | None = None) -> bool:
    """Santander e outros entregam ações em milhares e lucro por mil ações, então um campo não desmente o outro.

    Lucro bilionário com menos de 100 milhões de ações e mais de R$ 100 por ação só acontece por essa escala;
    patrimônio bilionário com mais de R$ 500 por ação, também.
    """
    return bool(acoes and abs(acoes) < 1e8 and (lucro and abs(lucro) >= 1e9 and abs(lucro / acoes) >= 100
                                               or patrimonio and patrimonio >= 1e9 and patrimonio / acoes >= 500))


def garantir_origem_do_bdr(ticker: str, db_path: str | None = None) -> None:
    """Balanço de 12 meses do papel de origem do BDR, uma vez por dia."""
    with conectar(db_path) as conn:
        r = conn.execute("SELECT atualizado_em FROM demonstracoes WHERE ticker = ? AND tipo_periodo = 'ttm' AND moeda = 'USD'", (ticker,)).fetchone()
    if not r or str(r["atualizado_em"])[:10] < agora_iso()[:10]:
        atualizar_demonstracoes([(ticker, "bdr")], db_path=db_path)


_POR_PAPEL = ("close", "lpa")
_TOTAIS = ("receita", "lucro_bruto", "ebit", "lucro_liquido", "fco", "capex", "depreciacao", "ativo_total", "ativo_circulante", "passivo_circulante",
           "passivo_total", "divida_total", "divida_lp", "caixa", "patrimonio_liquido", "lucros_retidos", "dividendos_pagos", "valor_mercado",
           "market_cap", "fcf", "ev", "ebitda")


def _bdr_em_reais(ticker: str, ttm: dict | None, extras: dict, preco: float | None) -> tuple[dict | None, dict]:
    """Balanço em dólar do papel de origem na escala do BDR: totais pelo dólar do pregão, valores por papel pela relação
    entre os dois preços. Índices (P/L, margens, ROE) não mudam, porque os dois lados da conta mudam juntos."""
    o = bdr.origem(ticker)
    preco = preco or (o or {}).get("preco_bdr")
    if not o or not ttm or ttm.get("moeda") != "USD" or not extras.get("close") or not preco:
        return None, {}
    por_papel, dolar = preco / extras["close"], o["dolar"]
    fator = {**dict.fromkeys(_TOTAIS, dolar), **dict.fromkeys(_POR_PAPEL, por_papel), "acoes_emitidas": dolar / por_papel}
    escala = lambda d: {k: v * fator[k] if k in fator and isinstance(v, (int, float)) else v for k, v in d.items()}  # noqa: E731
    return {**escala(ttm), "moeda": "BRL"}, escala(extras)


def carregar_demonstracao(ticker: str, db_path: str | None = None, preco_ref: float | None = None) -> dict:
    """Retorna demonstração TTM + períodos anteriores (se existirem) + extras contábeis do ticker."""
    tk = ticker.strip().upper()
    with conectar(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM demonstracoes WHERE UPPER(ticker) = ? ORDER BY periodo DESC",
            (tk,),
        ).fetchall()
        ext_row = conn.execute(
            "SELECT valor FROM config WHERE chave = ?", (f"demo_extras_{tk}",)
        ).fetchone()
        fund_row = conn.execute(
            "SELECT * FROM fundamentos WHERE UPPER(ticker) = ?", (tk,)
        ).fetchone()

    extras = json.loads(ext_row["valor"]) if ext_row else {}
    ttm = None
    anteriores = []
    anual = {r["periodo"]: r["acoes_emitidas"] for r in rows if r["tipo_periodo"] == "anual" and r["acoes_emitidas"]}
    splits = _desdobramentos(tk) if anual else []
    for r in rows:
        d = dict(r)
        if por_mil_acoes(d.get("lucro_liquido"), d.get("acoes_emitidas"), d.get("patrimonio_liquido")):
            d["acoes_emitidas"] *= 1000
        if d["tipo_periodo"] == "trimestral" and d.get("acoes_emitidas") and anual:
            ref = anual[max(anual)]   # o formulário trimestral às vezes vem em milhares e o anual em unidades
            if 0.0003 < d["acoes_emitidas"] / ref < 0.003:
                d["acoes_emitidas"] *= 1000
        if d["tipo_periodo"] != "ttm" and d.get("acoes_emitidas"):   # base de ações de hoje, a mesma do preço
            for dia, fator in splits:
                if dia > (d.get("data_referencia") or ""):
                    d["acoes_emitidas"] *= fator
        if d["tipo_periodo"] == "ttm" and ttm is None:
            ttm = d
        else:
            anteriores.append(d)

    # Últimos 12 meses OFICIAIS (soma dos 4 ITR/DFP mais recentes) vencem a linha de terceiros quando existem.
    # Os índices do terceiro (ROE, margens, P/L...) foram calculados sobre outros números: saem para serem refeitos
    # sobre os oficiais (cada um com a conta anotada em derivados_cvm) e ficam guardados só para conferência.
    oficial = ttm_oficial(anteriores)
    conferencia = None
    if oficial:
        oficial["acoes_da_cvm"] = bool(oficial.get("acoes_emitidas"))
        if ttm:
            conferencia = {"fonte": ttm.get("fonte"), "receita": ttm.get("receita"), "lucro_liquido": ttm.get("lucro_liquido")}
            for k in ("receita", "lucro_liquido"):
                a_, b_ = oficial.get(k), ttm.get(k)
                conferencia[f"divergencia_{k}_pct"] = round((b_ / a_ - 1) * 100, 2) if a_ and b_ else None
            for k in ("acoes_emitidas", "depreciacao", "dividendos_pagos", "valor_mercado"):
                if oficial.get(k) is None and ttm.get(k) is not None:
                    oficial[k] = ttm[k]
        dr, dl = (conferencia or {}).get("divergencia_receita_pct"), (conferencia or {}).get("divergencia_lucro_liquido_pct")
        diverge = conferencia is not None and ((dr is not None and abs(dr) > 5) or (dl is not None and abs(dl) > 10))
        if diverge:
            # oficial e terceiro discordam além do que arredondamento/definição explicam: não troca sozinho, avisa
            conferencia["situacao"] = "divergente: mantido o número de mercado; conferir o balanço oficial"
            oficial = None
        else:
            extras = {k: v for k, v in extras.items() if k not in _INDICES_TERCEIRO}
            if conferencia is not None:
                conferencia["situacao"] = "confere"
                conferencia["indices"] = {k: v for k, v in (json.loads(ext_row["valor"]) if ext_row else {}).items() if k in _INDICES_TERCEIRO}
            ttm = oficial
    if ttm is not None:
        ttm = _completar_ttm(ttm, anteriores, extras)
    if bdr.eh_bdr(tk):
        ttm, extras = _bdr_em_reais(tk, ttm, extras, preco_ref)
    elif (ttm and ttm.get("moeda", "BRL") == "BRL") or (ttm is None and anteriores):
        ttm, extras = _derivar_da_cvm(tk, ttm, anteriores, extras, preco_ref)
    trimestres = sorted((x for x in anteriores if x.get("tipo_periodo") == "trimestral"), key=lambda x: str(x["periodo"]))
    por_p = {x["periodo"]: x for x in trimestres}
    for x in trimestres:  # evolução contra o trimestre anterior e contra o mesmo trimestre do ano passado
        p, q = x["periodo"], int(x["periodo"][-1])
        ant = por_p.get(f"{p[:4]}T{q - 1}" if q > 1 else f"{int(p[:4]) - 1}T4")
        yoy = por_p.get(f"{int(p[:4]) - 1}T{q}")
        for k in ("receita", "lucro_liquido"):
            v = x.get(k)
            x[f"{k}_qoq_pct"] = round((v / ant[k] - 1) * 100, 1) if ant and v is not None and ant.get(k) and ant[k] > 0 else None
            x[f"{k}_yoy_pct"] = round((v / yoy[k] - 1) * 100, 1) if yoy and v is not None and yoy.get(k) and yoy[k] > 0 else None
        x["margem_liquida"] = round(x["lucro_liquido"] / x["receita"] * 100, 1) if x.get("receita") and x.get("lucro_liquido") is not None else None
    return {
        "ticker": tk,
        "ttm": ttm,
        "anteriores": [x for x in anteriores if x.get("tipo_periodo") != "trimestral"],
        "trimestres": trimestres,
        "conferencia_terceiro": conferencia,
        "extras": extras,
        "fundamentos": dict(fund_row) if fund_row else {},
    }


# índices que o terceiro calcula sobre os números dele; com balanço oficial, são refeitos sobre o oficial
_INDICES_TERCEIRO = ("div_pl", "fcf", "liquidez_corrente", "lpa", "margem_bruta", "margem_liquida", "margem_operacional",
                     "pl", "pvp", "roa", "roe", "roic", "ev", "eps_growth_yoy", "rev_growth_yoy")


def _baixar_cvm(url: str, destino: str, idade_max_dias: float | None = None) -> bool:
    """Baixa um arquivo da CVM Dados Abertos para o cache (só se faltar ou estiver velho)."""
    import time
    if os.path.isfile(destino) and os.path.getsize(destino) > 1000:
        if idade_max_dias is None or (time.time() - os.path.getmtime(destino)) < idade_max_dias * 86400:
            return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
        tmp = destino + ".parcial"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, destino)
        return True
    except Exception:
        return os.path.isfile(destino)


_FCA_CACHE: dict = {}
# Estas empresas entregam o cadastro da CVM sem o código de negociação (campo vazio, "N/A" ou número interno).
_SEM_CODIGO_NA_CVM = {"CSNA3": "33042730000104", "CMIN3": "08902291000115", "AMAR3": "61189288000189", "MBRF3": "03853896000140",
                      "WDCN3": "05917486000140", "BPAC3": "30306294000145", "BPAC5": "30306294000145", "BPAC11": "30306294000145",
                      "RAIZ55": "33453598000123", "RAIZ53": "33453598000123", "RAIZ44": "33453598000123"}


def mapa_ticker_cnpj() -> dict[str, str]:
    """Código de negociação -> CNPJ da companhia, pelo cadastro oficial da CVM (FCA, valores mobiliários).

    Cobre toda companhia aberta listada, não só as conhecidas pelo app. Junta o ano atual com o anterior
    (quem ainda não entregou o cadastro do ano continua aparecendo pelo do ano passado).
    """
    from datetime import date
    cache_dir = os.path.join(BASE_DIR, "data", "cvm_cache")
    os.makedirs(cache_dir, exist_ok=True)
    ano = date.today().year
    chave = []
    arquivos = []
    for a in (ano - 1, ano):
        zp = os.path.join(cache_dir, f"fca_cia_aberta_{a}.zip")
        url = f"https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{a}.zip"
        if _baixar_cvm(url, zp, idade_max_dias=None if a < ano else 15):
            arquivos.append((a, zp))
            chave.append((zp, os.path.getmtime(zp)))
    if _FCA_CACHE.get("chave") == chave:
        return _FCA_CACHE["mapa"]
    mapa: dict[str, str] = {}
    units: dict[str, int] = {}
    ordinarias: dict[str, int] = {}
    setores: dict[str, str] = {}
    for a, zp in arquivos:  # ano mais novo por último: vence
        try:
            with zipfile.ZipFile(zp) as zf:
                geral = f"fca_cia_aberta_geral_{a}.csv"
                if geral in zf.namelist():
                    with zf.open(geral) as fh:
                        for row in csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"):
                            if row.get("Setor_Atividade"):
                                setores[re.sub(r"\D+", "", row.get("CNPJ_Companhia") or "")] = row["Setor_Atividade"].strip()
                nome = f"fca_cia_aberta_valor_mobiliario_{a}.csv"
                if nome not in zf.namelist():
                    continue
                with zf.open(nome) as fh:
                    for row in csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"):
                        tk = (row.get("Codigo_Negociacao") or "").strip().upper()
                        cnpj = re.sub(r"\D+", "", row.get("CNPJ_Companhia") or "")
                        if re.fullmatch(r"[A-Z0-9]{4}\d{1,2}", tk) and cnpj:
                            mapa[tk] = cnpj
                            if (row.get("Valor_Mobiliario") or "").strip().lower() == "units":
                                n = _acoes_na_unit(row.get("Composicao_BDR_Unit") or "")
                                if n:
                                    units[tk] = n
                                    ordinarias[tk] = _ordinarias_no_texto(row.get("Composicao_BDR_Unit") or "")
        except Exception:
            continue
    if mapa:
        for tk, cnpj in _SEM_CODIGO_NA_CVM.items():
            mapa.setdefault(tk, cnpj)
        units.setdefault("BPAC11", 3)   # 1 ON e 2 PNA
        ordinarias.setdefault("BPAC11", 1)
        units.setdefault("RAIZ44", 2)   # 1 ON e 1 PNA
        ordinarias.setdefault("RAIZ44", 1)
        for tk in units:                # quem cadastra só a unit também negocia as ações que a formam
            for n in ("3", "4"):
                mapa.setdefault(tk[:4] + n, mapa[tk])
    _FCA_CACHE.update(chave=chave, mapa=mapa, units=units, ordinarias=ordinarias, setores=setores)
    return mapa


def setor_cvm(ticker: str) -> str | None:
    """Setor de atividade que a empresa declarou no cadastro da CVM."""
    if not _FCA_CACHE:
        mapa_ticker_cnpj()
    return _FCA_CACHE.get("setores", {}).get(_FCA_CACHE.get("mapa", {}).get(ticker.strip().upper(), ""))


def _acoes_na_unit(texto: str) -> int:
    """'1 ON / 2 PN' -> 3; '1 KLBN3 + 4 KLBN4' -> 5. Recibos de subscrição não são ações e ficam de fora."""
    nums = re.findall(r"(\d+)\s*(?:a[cç][oõ]es?\b|a[cç][aã]o\b|ON\b|PN[A-Z]?S?\b|[A-Z]{4}\d\b)", texto, flags=re.I)
    return sum(int(n) for n in nums)


def _ordinarias_no_texto(texto: str) -> int:
    return sum(int(n) for n in re.findall(r"(\d+)\s*(?:ON\b|a[cç][aãoõ]+(?:es)?\s+ordin|[A-Z]{4}3\b)", texto, flags=re.I))


def ordinarias_na_unit(ticker: str) -> int:
    """Quantas das ações da unit são ordinárias; o resto é preferencial."""
    try:
        mapa_ticker_cnpj()
    except Exception:
        return 0
    return int((_FCA_CACHE.get("ordinarias") or {}).get(ticker.strip().upper()) or 0)


def acoes_por_papel(ticker: str) -> int:
    """Quantas ações um papel representa: 1 para ação comum, a soma da composição para units."""
    try:
        mapa_ticker_cnpj()
    except Exception:
        return 1
    return int((_FCA_CACHE.get("units") or {}).get(ticker.strip().upper()) or 1)


def _mapa_cvm_tickers(db_path: str | None = None, extras: list[str] | None = None) -> dict[str, list[str]]:
    """Mapeia CD_CVM e CNPJ limpo -> tickers: os da carteira, os que já têm balanço salvo e os extras pedidos."""
    mapa: dict[str, list[str]] = {}
    with conectar(db_path) as conn:
        rows = conn.execute("SELECT DISTINCT ticker FROM ativos WHERE classe = 'acao_br' "
                            "UNION SELECT DISTINCT ticker FROM demonstracoes WHERE moeda = 'BRL'").fetchall()
    tickers = {r["ticker"].strip().upper() for r in rows} | {t.strip().upper() for t in (extras or [])}
    fca = None
    for tk in sorted(tickers):
        ident = identificar_ativo(tk, classe="acao_br")
        cvm = (ident.get("codigo_cvm") or "").lstrip("0")
        cnpj = re.sub(r"\D+", "", ident.get("cnpj") or "")
        if not cnpj:
            if fca is None:
                try:
                    fca = mapa_ticker_cnpj()
                except Exception:
                    fca = {}
            cnpj = fca.get(tk, "")
        if cvm:
            mapa.setdefault(f"CVM:{cvm}", []).append(tk)
        if cnpj and tk not in mapa.get(f"CNPJ:{cnpj}", []):
            mapa.setdefault(f"CNPJ:{cnpj}", []).append(tk)
    return mapa


def eh_companhia_listada(ticker: str) -> bool:
    try:
        return ticker.strip().upper() in mapa_ticker_cnpj()
    except Exception:
        return False


def garantir_demonstracao(ticker: str, db_path: str | None = None) -> bool:
    """Se a empresa ainda não tem balanço salvo, busca agora (TradingView + DFP da CVM) e guarda.

    Tenta no máximo uma vez por dia por papel, para a tela não ficar batendo na fonte quando ela falha.
    """
    tk = ticker.strip().upper()
    with conectar(db_path) as conn:
        tem = conn.execute("SELECT SUM(tipo_periodo = 'anual' OR COALESCE(moeda, 'BRL') != 'BRL') AS completo, COUNT(*) AS n FROM demonstracoes WHERE UPPER(ticker) = ?", (tk,)).fetchone()
        if tem["completo"]:
            return True
        r = conn.execute("SELECT valor FROM config WHERE chave = ?", (f"demo_tentativa_{tk}",)).fetchone()
        hoje = agora_iso()[:10]
        if r and r["valor"] == hoje:
            return bool(tem["n"])
        conn.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                     (f"demo_tentativa_{tk}", hoje))
    if not eh_companhia_listada(tk):
        return bool(tem["n"])
    try:
        atualizar_demonstracoes([(tk, "acao_br")], db_path=db_path)
    except Exception:
        return bool(tem["n"])
    with conectar(db_path) as conn:
        return bool(conn.execute("SELECT 1 FROM demonstracoes WHERE UPPER(ticker) = ? LIMIT 1", (tk,)).fetchone())


_NOMES_DFP: dict[str, dict[str, str]] = {}

# Cada setor tem seu plano de contas na CVM: no banco o patrimônio é a conta 2.08, na indústria 2.03; o lucro do
# período é 3.09 no banco, 3.11 na indústria, 3.13 na seguradora. A conta é achada pelo NOME oficial e pelo nível.
_CONTA_POR_NOME = {
    "lucro_liquido": ("3", 1, r"^lucro/preju[ií]zo (consolidado )?do per[ií]odo|^lucro ou preju[ií]zo l[ií]quido"),
    "ebit": ("3", 1, r"^resultado antes do resultado financeiro e dos tributos"),
    "lucro_bruto": ("3", 1, r"^resultado bruto"),
    "patrimonio_liquido": ("2", 1, r"^patrim[oô]nio l[ií]quido"),
    "passivo_circulante": ("2", 1, r"^passivo circulante"),
    "ativo_circulante": ("1", 1, r"^ativo circulante"),
    "caixa": ("1", None, r"^caixa e equivalentes de caixa"),
    "fco": ("6", 1, r"atividades operacionais"),
}


_CAPEX = re.compile(r"imobiliz|intang[ií]ve|ativos? (de |do )?contrat|ativo contratual|concess[aã]o (de )?servi|(de|da) concess[aã]o|biol[oó]gic"
                    r"|propriedades? para investimento", re.I)
_COMPRA = re.compile(r"aquisi|adi[cç]|acr[eé]scimo|compra", re.I)
_NAO_CAPEX = re.compile(r"venda|vendid|aliena|baixa|receb|reembols|ganho|obriga|fornecedor|subven|indeniza|parcela|financeir|distrato|revers", re.I)


def _investimento_em_bens(vals: dict, nomes: dict) -> float | None:
    """Capex: o que saiu para imobilizado, intangível, concessão, propriedade de renda e ativo biológico.

    A conta 6.02 inteira não serve: mistura compra de empresas e aplicações financeiras. Sem linha identificada: None.
    """
    achadas = [cd for cd in vals if cd.startswith("6.02.") and _CAPEX.search(nomes.get(cd) or "")
               and (_COMPRA.search(nomes[cd]) or not _NAO_CAPEX.search(nomes[cd]))]
    linhas = [vals[cd] for cd in achadas if not any(cd.startswith(pai + ".") for pai in achadas)]
    total = sum(linhas) if linhas else 0
    return total if total < 0 else None   # linha existente e zerada costuma ser modelo não preenchido


def contas_padrao(vals: dict, nomes: dict) -> dict:
    """{campo: valor} pelas contas da CVM de qualquer plano (indústria, banco, seguradora). Sem a conta: None."""
    out = {}
    for campo, (raiz, nivel, padrao) in _CONTA_POR_NOME.items():
        achado = None
        for cd in sorted(vals, key=lambda c: [int(x) for x in c.split(".") if x.isdigit()]):
            if not cd.startswith(raiz + ".") or (nivel is not None and cd.count(".") != nivel):
                continue
            if re.search(padrao, (nomes.get(cd) or "").lower()):
                achado = vals[cd]
                break
        out[campo] = achado
    # P/L, LPA e ROE são do acionista da empresa: lucro atribuído aos controladores (sem a parte dos minoritários)
    cd_l = next((cd for cd in vals if cd.startswith("3.") and cd.count(".") == 1
                 and re.search(_CONTA_POR_NOME["lucro_liquido"][2], (nomes.get(cd) or "").lower())), None)
    out["lucro_total"], out["lucro_dividido"] = vals[cd_l] if cd_l else None, False
    if cd_l:
        ctrl = next((vals[cd] for cd in vals if cd.startswith(cd_l + ".") and cd.count(".") == 2
                     and re.search(r"atribu[ií]do a(?:os)? s[oó]cios da (empresa )?controladora|(?<!n[aã]o )controladores", (nomes.get(cd) or "").lower())
                     and not re.search(r"n[aã]o[ -]controlador", (nomes.get(cd) or "").lower())), None)
        # muita empresa sem minoritário entrega a divisão do lucro zerada: zero ali só vale se os minoritários ficaram com tudo
        minoritarios = next((vals[cd] for cd in vals if cd.startswith(cd_l + ".") and cd.count(".") == 2
                             and re.search(r"n[aã]o[ -]controlador", (nomes.get(cd) or "").lower())), None)
        if ctrl or (ctrl == 0 and (not vals[cd_l] or minoritarios)):
            out["lucro_liquido"], out["lucro_dividido"] = ctrl, True
    if out["fco"] is None:   # DFC tem o mesmo código em todos os planos
        out["fco"] = vals.get("6.01")
    out["capex"] = _investimento_em_bens(vals, nomes)
    out["ativo_total"] = vals.get("1")
    rec = vals.get("3.01")
    out["receita"] = rec if rec not in (None, 0) else None   # holding/seguradora com 3.01 zerada: receita não se aplica
    # dívida bruta: empréstimos, financiamentos e debêntures no circulante e no não circulante (banco não tem esta conta).
    # Allos e WDC deixam a linha padrão zerada e põem a dívida dentro de "Outras obrigações"
    dividas = {}
    for prazo in ("2.01.", "2.02."):
        contas = {cd: v for cd, v in vals.items() if cd.startswith(prazo) and re.search(r"^empr[eé]stimos,? .*financiamentos", (nomes.get(cd) or "").lower())}
        if contas and not any(contas.values()):   # sem linha que junte tudo naquele prazo, soma as que vierem separadas
            contas = {cd: v for cd, v in vals.items() if v and cd.startswith(prazo)
                      and re.search(r"^(empr[eé]stimos|financiamentos|deb[eê]ntures)\b", (nomes.get(cd) or "").lower())} or contas
        dividas.update(contas)
    dividas = {cd: v for cd, v in dividas.items() if not any(cd.startswith(pai + ".") for pai in dividas)}
    out["divida_total"] = sum(dividas.values()) if dividas else None
    lp = [v for cd, v in dividas.items() if cd.startswith("2.02.")]
    out["divida_lp"] = sum(lp) if lp else None
    pl_cd = next((cd for cd in vals if cd.startswith("2.") and cd.count(".") == 1
                  and re.search(r"^patrim[oô]nio l[ií]quido", (nomes.get(cd) or "").lower())), None)
    lr = [v for cd, v in vals.items() if pl_cd and cd.startswith(pl_cd + ".") and cd.count(".") == 2
          and re.search(r"^reservas de lucros|^lucros/preju[ií]zos acumulados|^lucros ou preju[ií]zos acumulados", (nomes.get(cd) or "").lower())]
    out["lucros_retidos"] = sum(lr) if lr else None
    at, pl = out["ativo_total"], out["patrimonio_liquido"]
    minoritarios = next((v for cd, v in vals.items() if pl_cd and cd.startswith(pl_cd + ".") and cd.count(".") == 2
                         and re.search(r"n[aã]o[ -]controlador", (nomes.get(cd) or "").lower())), None)
    out["pl_controladores"] = pl - (minoritarios or 0) if pl is not None else None
    out["passivo_total"] = (at - pl) if at is not None and pl is not None else None
    return out


def _parse_csv_cvm(zf: zipfile.ZipFile, nome_csv: str, alvo_keys: set[str], ano_alvo: int) -> dict[str, dict[str, float]]:
    """Extrai contas consolidadas da versão mais recente (reapresentação) com ajuste de escala."""
    if nome_csv not in zf.namelist():
        return {}
    # chave: (entity_key, cd_conta) -> (versao, valor_reais)
    melhor: dict[tuple[str, str], tuple[int, float]] = {}
    with zf.open(nome_csv) as fh:
        reader = csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";")
        for row in reader:
            if (row.get("ORDEM_EXERC") or "").strip().upper() != "ÚLTIMO":
                continue
            dt_fim = (row.get("DT_FIM_EXERC") or "").strip()
            if not dt_fim.startswith(str(ano_alvo)):
                continue
            cvm = (row.get("CD_CVM") or "").strip().lstrip("0")
            cnpj = re.sub(r"\D+", "", row.get("CNPJ_CIA") or "")
            ek = f"CVM:{cvm}" if f"CVM:{cvm}" in alvo_keys else (f"CNPJ:{cnpj}" if f"CNPJ:{cnpj}" in alvo_keys else "")
            if not ek:
                continue
            cd = (row.get("CD_CONTA") or "").strip()
            try:
                ver = int(row.get("VERSAO") or 1)
                val = float((row.get("VL_CONTA") or "0").replace(",", "."))
            except ValueError:
                continue
            escala = (row.get("ESCALA_MOEDA") or "").strip().upper()
            if escala == "MIL" and not cd.startswith("3.99"):  # lucro por ação vem em reais mesmo marcado MIL
                val *= 1000.0
            k = (ek, cd)
            if k not in melhor or ver >= melhor[k][0]:
                melhor[k] = (ver, val)
                _NOMES_DFP.setdefault(ek, {})[cd] = (row.get("DS_CONTA") or "").strip()

    out: dict[str, dict[str, float]] = {}
    for (ek, cd), (_, val) in melhor.items():
        out.setdefault(ek, {})[cd] = val
    return out


def _parse_composicao(zf: zipfile.ZipFile, ano: int) -> dict[str, float]:
    """Ações em circulação no fim do exercício, por CNPJ."""
    return {cnpj: v for (cnpj, _), v in _composicao(zf, "dfp", ano).items()}


def _composicao(zf: zipfile.ZipFile, doc: str, ano: int) -> dict[tuple[str, str], float]:
    """(CNPJ, data) -> ações integralizadas menos tesouraria, na versão mais recente do documento."""
    nome = f"{doc}_cia_aberta_composicao_capital_{ano}.csv"
    if nome not in zf.namelist():
        return {}
    melhor: dict[tuple[str, str], tuple[int, float]] = {}
    with zf.open(nome) as fh:
        for row in csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"):
            if not (row.get("DT_REFER") or "").startswith(str(ano)):
                continue
            chave = (re.sub(r"\D+", "", row.get("CNPJ_CIA") or ""), row["DT_REFER"])
            try:
                ver = int(row.get("VERSAO") or 1)
                tot = float(row.get("QT_ACAO_TOTAL_CAP_INTEGR") or 0)
                tes = float(row.get("QT_ACAO_TOTAL_TESOURO") or 0)
            except ValueError:
                continue
            if tot <= 0:
                continue
            if chave not in melhor or ver >= melhor[chave][0]:
                melhor[chave] = (ver, tot - tes)
    return {k: v for k, (_, v) in melhor.items()}


def _lpa_oficial(zf: zipfile.ZipFile, ano: int, cnpjs: set[str]) -> dict[str, float]:
    """Lucro básico por ação declarado na DRE (ON, ou PN se a ON vier zerada), em reais."""
    con = _lpa_na_dre(zf, f"dfp_cia_aberta_DRE_con_{ano}.csv", cnpjs)
    return {**_lpa_na_dre(zf, f"dfp_cia_aberta_DRE_ind_{ano}.csv", cnpjs - set(con)), **con}


def _lpa_na_dre(zf: zipfile.ZipFile, nome: str, cnpjs: set[str]) -> dict[str, float]:
    if not cnpjs or nome not in zf.namelist():
        return {}
    out: dict[str, tuple[int, float]] = {}
    with zf.open(nome) as fh:
        for row in csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"):
            cd = row.get("CD_CONTA") or ""
            if cd not in ("3.99.01.01", "3.99.01.02") or (row.get("ORDEM_EXERC") or "").strip().upper() != "ÚLTIMO":
                continue
            cnpj = re.sub(r"\D+", "", row.get("CNPJ_CIA") or "")
            if cnpj not in cnpjs:
                continue
            try:
                v = float((row.get("VL_CONTA") or "0").replace(",", "."))
            except ValueError:
                continue
            prio = 0 if cd.endswith("01") else 1
            if v and (cnpj not in out or prio < out[cnpj][0]):
                out[cnpj] = (prio, abs(v))
    return {k: v for k, (_, v) in out.items()}


def _escala_acoes(conn, tickers: list[str], periodo: str, qtd: float, lpa: float) -> float:
    """Algumas companhias informam a quantidade de ações em milhares. Lucro ÷ LPA oficial diz qual é a certa."""
    import math
    for tk in tickers:
        r = conn.execute("SELECT lucro_liquido FROM demonstracoes WHERE ticker = ? AND periodo = ? AND tipo_periodo = 'anual'",
                         (tk, periodo)).fetchone()
        if r and r["lucro_liquido"] and lpa > 0:
            implicita = abs(r["lucro_liquido"]) / lpa
            if abs(math.log10(implicita / (qtd * 1000))) < abs(math.log10(implicita / qtd)):
                return qtd * 1000
            return qtd
    return qtd


def completar_acoes_cvm(anos: list[int] | None = None, db_path: str | None = None, tickers_extras: list[str] | None = None) -> int:
    """Preenche a quantidade de ações dos exercícios já salvos usando os DFP em cache (sem baixar nada).

    É o que permite ao Piotroski conferir 'sem emissão de novas ações' comparando um ano com o outro.
    """
    mapa = _mapa_cvm_tickers(db_path=db_path, extras=tickers_extras)
    cache_dir = os.path.join(BASE_DIR, "data", "cvm_cache")
    if not mapa or not os.path.isdir(cache_dir):
        return 0
    anos = anos or sorted(int(m) for m in re.findall(r"dfp_cia_aberta_(\d{4})\.zip", " ".join(os.listdir(cache_dir))))
    n = 0
    for ano in anos:
        zp = os.path.join(cache_dir, f"dfp_cia_aberta_{ano}.zip")
        if not os.path.isfile(zp):
            continue
        try:
            with zipfile.ZipFile(zp) as zf:
                comp = _parse_composicao(zf, ano)
                comp = {k: v for k, v in comp.items() if f"CNPJ:{k}" in mapa}
                suspeitos = {k for k, v in comp.items() if v < 1e8}
                lpa = _lpa_oficial(zf, ano, suspeitos) if suspeitos else {}
        except Exception:
            continue
        with conectar(db_path) as conn:
            for cnpj, qtd in comp.items():
                if cnpj in lpa:
                    qtd = _escala_acoes(conn, mapa.get(f"CNPJ:{cnpj}", []), str(ano), qtd, lpa[cnpj])
                for tk in mapa.get(f"CNPJ:{cnpj}", []):
                    n += conn.execute(
                        "UPDATE demonstracoes SET acoes_emitidas = ? WHERE ticker = ? AND periodo = ? AND tipo_periodo = 'anual' "
                        "AND (acoes_emitidas IS NULL OR acoes_emitidas != ?)", (qtd, tk, str(ano), qtd)).rowcount
    return n


def descobrir_anos_cvm_dfp(limite: int = 5) -> list[int]:
    """Descobre dinamicamente os últimos `limite` exercícios DFP publicados na CVM Dados Abertos."""
    url = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        anos = sorted({int(m) for m in re.findall(r"dfp_cia_aberta_(\d{4})\.zip", html)})
        if anos:
            return anos[-limite:]
    except Exception:
        pass
    from datetime import date
    ano_ref = date.today().year - 1
    return list(range(ano_ref - limite + 1, ano_ref + 1))


def coletar_cvm_dfp(anos: list[int] | None = None, limite_anos: int = 5, db_path: str | None = None,
                    tickers_extras: list[str] | None = None, mapa: dict | None = None, forcar: bool = False) -> dict:
    """Coleta demonstrações anuais oficiais (DFP) da CVM Dados Abertos descobrindo exercícios dinamicamente."""
    mapa = mapa or _mapa_cvm_tickers(db_path=db_path, extras=tickers_extras)
    if not mapa:
        return {"ok": True, "salvos": 0, "exercicios": {}, "aviso": "Nenhuma ação BR com CD_CVM/CNPJ na carteira."}

    anos_alvo = anos if anos else descobrir_anos_cvm_dfp(limite=limite_anos)
    tickers_alvo = sorted({tk for lst in mapa.values() for tk in lst})

    # Checkpoint: pula exercicios que ja possuem demonstracao anual salva para TODOS os tickers BR atuais
    with conectar(db_path) as conn:
        existentes = {
            (r["ticker"].upper(), str(r["periodo"]))
            for r in conn.execute("SELECT ticker, periodo FROM demonstracoes WHERE tipo_periodo = 'anual'").fetchall()
        }

    alvo_keys = set(mapa.keys())
    cache_dir = os.path.join(BASE_DIR, "data", "cvm_cache")
    os.makedirs(cache_dir, exist_ok=True)
    now = agora_iso()
    salvos_total = 0
    por_exercicio: dict[str, int] = {}

    for ano in anos_alvo:
        if not forcar and all((tk, str(ano)) in existentes for tk in tickers_alvo):
            por_exercicio[str(ano)] = len(tickers_alvo)
            continue
        zip_path = os.path.join(cache_dir, f"dfp_cia_aberta_{ano}.zip")
        if not os.path.isfile(zip_path) or os.path.getsize(zip_path) < 10000:
            url = f"https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_{ano}.zip"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw = resp.read()
                with open(zip_path, "wb") as out_f:
                    out_f.write(raw)
            except Exception:
                por_exercicio[str(ano)] = 0
                continue

        salvos_ano = 0
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                def ler(base: str, chaves: set[str]) -> list[dict]:
                    bpa, bpp, dre, dfc, direto = (_parse_csv_cvm(zf, f"dfp_cia_aberta_{t}_{base}_{ano}.csv", chaves, ano)
                                                  for t in ("BPA", "BPP", "DRE", "DFC_MI", "DFC_MD"))
                    return [bpa, bpp, dre, {**direto, **dfc}]

                bpa, bpp, dre, dfc = ler("con", alvo_keys)
                # a TIM entrega o consolidado inteiro zerado quando não consolida ninguém: vale o individual
                com_consolidado = {tk for ek in {*bpa, *bpp, *dre} if any((*bpa.get(ek, {}).values(), *dre.get(ek, {}).values())) for tk in mapa[ek]}
                so_individual = {ek for ek, tks in mapa.items() if not com_consolidado & set(tks)}
                if so_individual:   # empresa sem controladas (Sanepar) não publica consolidado
                    for con, ind in zip((bpa, bpp, dre, dfc), ler("ind", so_individual)):
                        con.update(ind)
        except Exception:
            por_exercicio[str(ano)] = 0
            continue

        entidades_achadas = set(bpa.keys()) | set(bpp.keys()) | set(dre.keys()) | set(dfc.keys())
        with conectar(db_path) as conn:
            for ek in entidades_achadas:
                ca = bpa.get(ek) or {}
                cp = bpp.get(ek) or {}
                cd = dre.get(ek) or {}
                cf = dfc.get(ek) or {}

                nm = _NOMES_DFP.get(ek, {})
                c = contas_padrao({**ca, **cp, **cd, **cf}, nm)
                at, ac, caixa, pc, pl, pt = c["ativo_total"], c["ativo_circulante"], c["caixa"], c["passivo_circulante"], c["patrimonio_liquido"], c["passivo_total"]
                div_tot, div_lp, lr = c["divida_total"], c["divida_lp"], c["lucros_retidos"]
                rec, lb, ebit, ll = c["receita"], c["lucro_bruto"], c["ebit"], c["lucro_liquido"]
                fco, capex = c["fco"], c["capex"]

                for tk in mapa.get(ek, []):
                    conn.execute(
                        """
                        INSERT INTO demonstracoes (
                            ticker, periodo, tipo_periodo, data_referencia, moeda,
                            receita, lucro_bruto, ebit, lucro_liquido, fco, capex, depreciacao,
                            ativo_total, ativo_circulante, passivo_circulante, passivo_total,
                            divida_total, divida_lp, caixa, patrimonio_liquido, lucros_retidos,
                            acoes_emitidas, dividendos_pagos, valor_mercado, fonte, status, atualizado_em, lucro_total, lucro_dividido, pl_controladores
                        ) VALUES (?, ?, 'anual', ?, 'BRL', ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, 'OBSERVADO', ?, ?, ?, ?)
                        ON CONFLICT(ticker, periodo, tipo_periodo) DO UPDATE SET
                            receita = excluded.receita, lucro_bruto = excluded.lucro_bruto,
                            ebit = excluded.ebit, lucro_liquido = excluded.lucro_liquido,
                            fco = excluded.fco, capex = excluded.capex,
                            ativo_total = excluded.ativo_total, ativo_circulante = excluded.ativo_circulante,
                            passivo_circulante = excluded.passivo_circulante, passivo_total = excluded.passivo_total,
                            divida_total = excluded.divida_total, divida_lp = excluded.divida_lp,
                            caixa = excluded.caixa, patrimonio_liquido = excluded.patrimonio_liquido,
                            lucros_retidos = excluded.lucros_retidos, lucro_total = excluded.lucro_total, lucro_dividido = excluded.lucro_dividido,
                            pl_controladores = excluded.pl_controladores, fonte = excluded.fonte, status = excluded.status, atualizado_em = excluded.atualizado_em
                        """,
                        (
                            tk, str(ano), f"{ano}-12-31",
                            rec, lb, ebit, ll, fco, capex,
                            at, ac, pc, pt, div_tot, div_lp, caixa, pl, lr,
                            f"CVM Dados Abertos (DFP {ano} {'Individual' if ek in so_individual else 'Consolidado'})", now, c["lucro_total"], c["lucro_dividido"], c["pl_controladores"],
                        ),
                    )
                    salvos_ano += 1
                    salvos_total += 1
        por_exercicio[str(ano)] = salvos_ano

    try:
        acoes = completar_acoes_cvm(anos_alvo, db_path=db_path, tickers_extras=tickers_extras)
    except Exception:
        acoes = 0
    return {"ok": True, "salvos": salvos_total, "exercicios": por_exercicio, "acoes_preenchidas": acoes, "em": now}


# ------------------------------------------------------------------ ITR (trimestral oficial da CVM)
# Contas de fluxo (somam no tempo) e de estoque (foto na data do balanço).
_FLUXO_DRE = {"receita": ("3.01",), "lucro_bruto": ("3.03",), "ebit": ("3.05",), "lucro_liquido": ("3.11", "3.09")}
_CAMPOS_FLUXO = (*_FLUXO_DRE, "fco", "capex")


def _itr_versoes(zf: zipfile.ZipFile, ano: int) -> dict[tuple[str, str], tuple[int, str]]:
    """(CNPJ, DT_REFER) -> (última versão entregue, data de entrega). Reapresentação substitui a anterior."""
    out: dict[tuple[str, str], tuple[int, str]] = {}
    nome = f"itr_cia_aberta_{ano}.csv"
    if nome not in zf.namelist():
        return out
    with zf.open(nome) as fh:
        for row in csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"):
            k = (re.sub(r"\D+", "", row.get("CNPJ_CIA") or ""), (row.get("DT_REFER") or "").strip())
            try:
                v = int(row.get("VERSAO") or 1)
            except ValueError:
                continue
            if k not in out or v > out[k][0]:
                out[k] = (v, (row.get("DT_RECEB") or "").strip())
    return out


def _itr_ler(zf: zipfile.ZipFile, nome: str, alvo_keys: set[str], versoes: dict) -> dict:
    """{entidade: {DT_REFER: {"tri": {conta: v}, "acum": {conta: v}, "foto": {conta: v}, "antes": {conta: v}}}}

    Última versão, exercício corrente (ORDEM_EXERC = ÚLTIMO); "antes" são os mesmos meses do ano anterior como a empresa
    os reapresenta agora, a única base que combina com o DFP quando ela vendeu ou separou um negócio. Na DRE o ITR traz o trimestre isolado
    (início no 1º dia do trimestre) e o acumulado do ano (início em 1º de janeiro); no 1º trimestre os dois coincidem."""
    out: dict = {}
    if nome not in zf.namelist():
        return out
    with zf.open(nome) as fh:
        for row in csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"):
            antes = (row.get("ORDEM_EXERC") or "").strip().upper() != "ÚLTIMO"
            ini = (row.get("DT_INI_EXERC") or "").strip()
            if antes and not ini.endswith("-01-01"):
                continue
            cnpj = re.sub(r"\D+", "", row.get("CNPJ_CIA") or "")
            cvm = (row.get("CD_CVM") or "").strip().lstrip("0")
            ek = f"CVM:{cvm}" if f"CVM:{cvm}" in alvo_keys else (f"CNPJ:{cnpj}" if f"CNPJ:{cnpj}" in alvo_keys else "")
            if not ek:
                continue
            ref = (row.get("DT_REFER") or "").strip()
            if antes and (row.get("DT_FIM_EXERC") or "").strip() != f"{int(ref[:4]) - 1}{ref[4:]}":
                continue
            try:
                ver = int(row.get("VERSAO") or 1)
                val = float((row.get("VL_CONTA") or "0").replace(",", "."))
            except ValueError:
                continue
            if ver != versoes.get((cnpj, ref), (ver,))[0]:
                continue
            cd = (row.get("CD_CONTA") or "").strip()
            if (row.get("ESCALA_MOEDA") or "").strip().upper() == "MIL" and not cd.startswith("3.99"):
                val *= 1000.0
            _EK_CNPJ[ek] = cnpj
            slot = out.setdefault(ek, {}).setdefault(ref, {"tri": {}, "acum": {}, "foto": {}, "antes": {}, "nomes": {}})
            slot["nomes"][cd] = (row.get("DS_CONTA") or "").strip()
            if antes:
                slot["antes"][cd] = val
            elif not ini:
                slot["foto"][cd] = val
            elif ini[:4] == ref[:4]:
                if ini[5:] == "01-01":
                    slot["acum"][cd] = val
                if int(ini[5:7]) == int(ref[5:7]) - 2:
                    slot["tri"][cd] = val
    return out


_EK_CNPJ: dict[str, str] = {}


def _pega(d: dict, contas: tuple) -> float | None:
    for c in contas:
        if d.get(c) is not None:
            return d[c]
    return None


def _itr_seguro(db_path, extras) -> dict:
    try:
        r = coletar_cvm_itr(db_path=db_path, tickers_extras=extras)
        if r.get("salvos"):
            try:
                import vivo
                vivo.envelhecer()   # telas prontas refazem a conta atrás, sem ninguém esperar (era invalidar(): travava a leitura seguinte)
            except Exception:
                pass
        return r
    except Exception as e:
        return {"ok": False, "erro": str(e)}


def descobrir_anos_cvm_itr() -> list[int]:
    """Três anos: oito trimestres seguidos para comparar 12 meses com os 12 anteriores, e os 9 meses que dão cada 4º trimestre."""
    from datetime import date
    ano = date.today().year
    return [ano - 2, ano - 1, ano]


def coletar_cvm_itr(anos: list[int] | None = None, db_path: str | None = None, tickers_extras: list[str] | None = None,
                    mapa: dict | None = None) -> dict:
    """Balanços trimestrais oficiais (ITR) da CVM Dados Abertos, gravados como tipo_periodo='trimestral'.

    - trimestre isolado da DRE; caixa (DFC, que o ITR só traz acumulado) = acumulado − acumulado do trimestre anterior;
    - balanço patrimonial = foto na data de referência;
    - 4º trimestre = DFP anual − 9 meses do ITR (a CVM não publica ITR do 4º trimestre);
    - consolidado; empresa sem consolidado usa o individual (anotado na fonte);
    - data de entrega (DT_RECEB) vai na fonte: o investidor vê quando o número ficou público."""
    from datetime import date
    mapa = mapa or _mapa_cvm_tickers(db_path=db_path, extras=tickers_extras)
    if not mapa:
        return {"ok": True, "salvos": 0, "aviso": "Nenhuma ação BR com CD_CVM/CNPJ."}
    alvo_keys = set(mapa.keys())
    cache_dir = os.path.join(BASE_DIR, "data", "cvm_cache")
    os.makedirs(cache_dir, exist_ok=True)
    now = agora_iso()
    salvos = 0
    por_ano: dict[str, int] = {}
    for ano in (anos or descobrir_anos_cvm_itr()):
        zp = os.path.join(cache_dir, f"itr_cia_aberta_{ano}.zip")
        # arquivo do ano corrente muda a cada entrega: rebaixa se tiver mais de 3 dias
        if not _baixar_cvm(f"https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/ITR/DADOS/itr_cia_aberta_{ano}.zip", zp,
                           idade_max_dias=3 if ano == date.today().year else 40):
            por_ano[str(ano)] = 0
            continue
        try:
            with zipfile.ZipFile(zp) as zf:
                versoes = _itr_versoes(zf, ano)
                composicao = _composicao(zf, "itr", ano)
                dados = {}
                for tipo in ("con", "ind"):
                    partes = {k: _itr_ler(zf, f"itr_cia_aberta_{k}_{tipo}_{ano}.csv", alvo_keys, versoes)
                              for k in ("DRE", "BPA", "BPP", "DFC_MI", "DFC_MD")}
                    for ek in set().union(*[set(v) for v in partes.values()]):
                        if ek in dados:
                            continue  # já veio do consolidado
                        if tipo == "con" and not any(v for t in ("DRE", "BPA") for s in partes[t].get(ek, {}).values() for k in ("acum", "tri", "foto") for v in s[k].values()):
                            continue  # consolidado entregue em branco
                        dados[ek] = (tipo, partes)
        except (zipfile.BadZipFile, OSError):
            por_ano[str(ano)] = 0
            continue
        n_ano = 0
        with conectar(db_path) as conn:
            for ek, (tipo, partes) in dados.items():
                dre, bpa, bpp = partes["DRE"].get(ek, {}), partes["BPA"].get(ek, {}), partes["BPP"].get(ek, {})
                dfc = partes["DFC_MI"].get(ek) or partes["DFC_MD"].get(ek) or {}
                refs = sorted(set(dre) | set(bpa) | set(bpp))
                acum_ant: dict = {}
                q_ant = 0
                for ref in refs:
                    q = (int(ref[5:7]) + 2) // 3
                    if q != q_ant + 1:
                        acum_ant = {}          # faltou o trimestre anterior: caixa do trimestre fica indisponível, não errado
                    q_ant = q
                    d_tri = (dre.get(ref) or {}).get("tri") or {}
                    d_acum = (dre.get(ref) or {}).get("acum") or {}
                    f_acum = (dfc.get(ref) or {}).get("acum") or {}
                    ca, cp = (bpa.get(ref) or {}).get("foto") or {}, (bpp.get(ref) or {}).get("foto") or {}
                    nomes = {**((dre.get(ref) or {}).get("nomes") or {}), **((dfc.get(ref) or {}).get("nomes") or {}),
                             **((bpa.get(ref) or {}).get("nomes") or {}), **((bpp.get(ref) or {}).get("nomes") or {})}
                    base_dre = d_tri if d_tri else (d_acum if q == 1 else {})
                    c_dre = contas_padrao(base_dre, nomes) if base_dre else {}
                    c_foto = contas_padrao({**ca, **cp}, nomes)
                    c_fc = contas_padrao(f_acum, nomes) if f_acum else {}
                    linha = {k: c_dre.get(k) for k in ("receita", "lucro_bruto", "ebit", "lucro_liquido", "lucro_total", "lucro_dividido")}
                    for k in ("fco", "capex"):
                        v = c_fc.get(k)
                        if v is not None and q > 1:
                            v = (v - acum_ant[k]) if acum_ant.get(k) is not None else None
                        linha[k] = v
                    acum_ant = {k: c_fc.get(k) for k in ("fco", "capex")}
                    linha.update({k: c_foto.get(k) for k in ("ativo_total", "ativo_circulante", "caixa", "passivo_circulante",
                                                             "patrimonio_liquido", "pl_controladores", "passivo_total", "divida_lp", "divida_total", "lucros_retidos")})
                    ver, receb = versoes.get((_EK_CNPJ.get(ek, ""), ref), (1, ""))
                    linha["acoes_emitidas"] = composicao.get((_EK_CNPJ.get(ek, ""), ref))
                    fonte = (f"CVM Dados Abertos (ITR {q}T{ano} {'Consolidado' if tipo == 'con' else 'Individual'}, "
                             f"versão {ver}{', entregue em ' + receb[8:10] + '/' + receb[5:7] + '/' + receb[:4] if receb else ''})")
                    for tk in mapa.get(ek, []):
                        _gravar_trimestre(conn, tk, f"{ano}T{q}", ref, linha, fonte, now)
                        n_ano += 1
                # 4º trimestre do ano anterior a este arquivo: DFP − 9 meses
                set9 = f"{ano}-09-30"
                if set9 in dre:
                    nm9 = {**(dre[set9].get("nomes") or {}), **((dfc.get(set9) or {}).get("nomes") or {})}
                    acum9 = contas_padrao(dre[set9].get("acum") or {}, nm9)
                    f9 = contas_padrao((dfc.get(set9) or {}).get("acum") or {}, nm9)
                    for tk in mapa.get(ek, []):
                        n_ano += _derivar_q4(conn, tk, ano, acum9, f9, now)
                    # com os nove meses do ano anterior reapresentados, refaz o 4º trimestre dele na base do DFP
                    if any((dre[set9].get("antes") or {}).values()):   # a coluna também pode vir em branco (TIM)
                        antes9 = contas_padrao(dre[set9]["antes"], nm9)
                        fa9 = contas_padrao((dfc.get(set9) or {}).get("antes") or {}, nm9)
                        for tk in mapa.get(ek, []):
                            _derivar_q4(conn, tk, ano - 1, antes9, fa9, now)
        por_ano[str(ano)] = n_ano
        salvos += n_ano
    return {"ok": True, "salvos": salvos, "por_ano": por_ano, "em": now}


def _gravar_trimestre(conn, tk: str, periodo: str, ref: str, l: dict, fonte: str, now: str) -> None:
    conn.execute(
        """
        INSERT INTO demonstracoes (
            ticker, periodo, tipo_periodo, data_referencia, moeda,
            receita, lucro_bruto, ebit, lucro_liquido, fco, capex, depreciacao,
            ativo_total, ativo_circulante, passivo_circulante, passivo_total,
            divida_total, divida_lp, caixa, patrimonio_liquido, lucros_retidos,
            acoes_emitidas, dividendos_pagos, valor_mercado, fonte, status, atualizado_em, lucro_total, lucro_dividido, pl_controladores
        ) VALUES (?, ?, 'trimestral', ?, 'BRL', ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, 'OBSERVADO', ?, ?, ?, ?)
        ON CONFLICT(ticker, periodo, tipo_periodo) DO UPDATE SET
            data_referencia = excluded.data_referencia, receita = excluded.receita, lucro_bruto = excluded.lucro_bruto,
            ebit = excluded.ebit, lucro_liquido = excluded.lucro_liquido, fco = excluded.fco, capex = excluded.capex,
            ativo_total = excluded.ativo_total, ativo_circulante = excluded.ativo_circulante,
            passivo_circulante = excluded.passivo_circulante, passivo_total = excluded.passivo_total,
            divida_total = excluded.divida_total, divida_lp = excluded.divida_lp, caixa = excluded.caixa,
            patrimonio_liquido = excluded.patrimonio_liquido, lucros_retidos = excluded.lucros_retidos, lucro_total = excluded.lucro_total,
            lucro_dividido = excluded.lucro_dividido, acoes_emitidas = excluded.acoes_emitidas, pl_controladores = excluded.pl_controladores,
            fonte = excluded.fonte, status = excluded.status, atualizado_em = excluded.atualizado_em
        """,
        (tk, periodo, ref, l.get("receita"), l.get("lucro_bruto"), l.get("ebit"), l.get("lucro_liquido"), l.get("fco"), l.get("capex"),
         l.get("ativo_total"), l.get("ativo_circulante"), l.get("passivo_circulante"), l.get("passivo_total"),
         l.get("divida_total"), l.get("divida_lp"), l.get("caixa"), l.get("patrimonio_liquido"), l.get("lucros_retidos"), l.get("acoes_emitidas"), fonte, now, l.get("lucro_total"), l.get("lucro_dividido"), l.get("pl_controladores")),
    )


def _lucros_mesma_base(linhas: list) -> tuple[list, bool]:
    """Lucro dos controladores de cada período, ou o total em todos quando algum não separou os minoritários.

    Klabin separa num trimestre e no outro não: somar um lucro sem minoritários com outro que os inclui não dá nenhum dos dois.
    """
    mistura = all(x["lucro_total"] is not None for x in linhas) and len({bool(x["lucro_dividido"]) for x in linhas}) == 2
    return [x["lucro_total" if mistura else "lucro_liquido"] for x in linhas], mistura


def _derivar_q4(conn, tk: str, ano: int, acum9: dict, f9: dict, now: str) -> int:
    """4º trimestre = DFP anual − 9 meses do ITR do mesmo ano. Só grava se o anual oficial existir."""
    a = conn.execute("SELECT * FROM demonstracoes WHERE ticker = ? AND periodo = ? AND tipo_periodo = 'anual'", (tk, str(ano))).fetchone()
    if not a or not str(a["fonte"] or "").startswith("CVM"):
        return 0
    l = {}
    for k in ("receita", "lucro_bruto", "ebit", "lucro_liquido"):
        v9 = acum9.get(k)
        l[k] = (a[k] - v9) if a[k] is not None and v9 is not None else None
    if acum9.get("lucro_total") is not None and a["lucro_total"] is not None:
        l["lucro_total"] = a["lucro_total"] - acum9["lucro_total"]
        l["lucro_dividido"] = bool(a["lucro_dividido"] and acum9["lucro_dividido"])
        if _lucros_mesma_base([a, acum9])[1]:
            l["lucro_liquido"] = l["lucro_total"]
    if (l["receita"] or 0) < 0:   # o DFP saiu numa base e o ITR noutra (negócio separado no meio do ano): a diferença não é um trimestre
        l = {}
    for k in ("fco", "capex"):
        v9 = f9.get(k)
        l[k] = (a[k] - v9) if a[k] is not None and v9 is not None and l.get("lucro_liquido") is not None else None
    for k in ("ativo_total", "ativo_circulante", "passivo_circulante", "passivo_total", "divida_total", "divida_lp", "caixa",
              "patrimonio_liquido", "pl_controladores", "lucros_retidos", "acoes_emitidas"):
        l[k] = a[k]
    _gravar_trimestre(conn, tk, f"{ano}T4", f"{ano}-12-31", l, f"CVM: DFP {ano} − 9 meses do ITR {ano} (4º trimestre derivado)", now)
    return 1


def ttm_oficial(trimestrais: list[dict]) -> dict | None:
    """Últimos 12 meses pelos 4 trimestres oficiais mais recentes e CONSECUTIVOS; balanço do mais recente."""
    tri = sorted((t for t in trimestrais if t.get("tipo_periodo") == "trimestral"), key=lambda t: str(t["periodo"]), reverse=True)
    if len(tri) < 4:
        return None
    seq = tri[:4]

    def idx(p: str) -> int:
        return int(p[:4]) * 4 + int(p[-1])
    if [idx(t["periodo"]) for t in seq] != [idx(seq[0]["periodo"]) - i for i in range(4)]:
        return None
    out = {k: seq[0].get(k) for k in ("ativo_total", "ativo_circulante", "passivo_circulante", "passivo_total", "divida_total",
                                      "divida_lp", "caixa", "patrimonio_liquido", "pl_controladores", "lucros_retidos", "acoes_emitidas")}
    for k in _CAMPOS_FLUXO:
        vals = [t.get(k) for t in seq]
        out[k] = sum(vals) if all(v is not None for v in vals) else None
    lucros, com_minoritarios = _lucros_mesma_base([{"lucro_total": None, "lucro_dividido": None, **t} for t in seq])
    if com_minoritarios:
        out["lucro_liquido"] = sum(lucros)
    out["lucro_dividido"] = all(t.get("lucro_dividido") for t in seq)
    p = seq[0]["periodo"]
    out.update(ticker=seq[0]["ticker"], periodo="TTM", tipo_periodo="ttm", moeda="BRL", data_referencia=seq[0]["data_referencia"],
               ate=f"{p[-1]}T{p[2:4]}", fonte=f"CVM: soma dos trimestres {', '.join(t['periodo'][-1] + 'T' + t['periodo'][2:4] for t in reversed(seq))}"
                     + ("; lucro com a parte dos minoritários, que a empresa não separou em todos os trimestres" if com_minoritarios else ""))
    return out


def sincronizar_balancos_mercado(db_path: str | None = None) -> dict:
    """Balanços oficiais (DFP anual + ITR trimestral) de TODAS as companhias listadas negociadas, em segundo plano.

    Incremental: só relê os arquivos da CVM quando algum mudou (a CVM atualiza a cada entrega); o resto do tempo
    sai em milissegundos. Liga ticker -> empresa pelo cadastro oficial (FCA), sem consultar papel por papel."""
    from datetime import date
    try:
        fca = mapa_ticker_cnpj()
    except Exception as e:
        return {"ok": False, "erro": f"cadastro da CVM indisponível: {e}"}
    with conectar(db_path) as conn:
        negociados = {r[0].upper() for r in conn.execute("SELECT ticker FROM mercado_ativos").fetchall()}
        negociados |= {r[0].upper() for r in conn.execute("SELECT DISTINCT ticker FROM ativos WHERE classe = 'acao_br'").fetchall()}
    mapa: dict[str, list[str]] = {}
    for tk, cnpj in fca.items():
        if tk in negociados:
            mapa.setdefault(f"CNPJ:{cnpj}", []).append(tk)
    if not mapa:
        return {"ok": True, "salvos": 0, "aviso": "memória da B3 ainda vazia; tenta de novo na próxima rodada"}
    ano = date.today().year
    cache_dir = os.path.join(BASE_DIR, "data", "cvm_cache")
    for a in descobrir_anos_cvm_itr():   # garante os arquivos (ano corrente rebaixa se tiver mais de 3 dias)
        _baixar_cvm(f"https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/ITR/DADOS/itr_cia_aberta_{a}.zip",
                    os.path.join(cache_dir, f"itr_cia_aberta_{a}.zip"), idade_max_dias=3 if a == ano else 40)
    assinatura = json.dumps(sorted(
        (f, os.path.getsize(os.path.join(cache_dir, f)), int(os.path.getmtime(os.path.join(cache_dir, f))))
        for f in os.listdir(cache_dir) if f.startswith(("itr_cia_aberta_", "dfp_cia_aberta_")) and f.endswith(".zip")
    ) + [len(mapa), "contas-5"])   # o sufixo muda quando a leitura das contas muda, para refazer o que já foi gravado
    with conectar(db_path) as conn:
        r = conn.execute("SELECT valor FROM config WHERE chave = 'balancos_mercado_assinatura'").fetchone()
    if r and r["valor"] == assinatura:
        return {"ok": True, "salvos": 0, "sem_mudanca": True, "empresas": len(mapa)}
    dfp = coletar_cvm_dfp(limite_anos=3, db_path=db_path, mapa=mapa, forcar=True)
    itr = coletar_cvm_itr(db_path=db_path, mapa=mapa)
    with conectar(db_path) as conn:
        conn.execute("INSERT INTO config (chave, valor) VALUES ('balancos_mercado_assinatura', ?) "
                     "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor", (assinatura,))
    try:
        import vivo
        vivo.envelhecer()   # chegou por rotina: entrega o guardado e refaz atrás
    except Exception:
        pass
    return {"ok": True, "empresas": len(mapa), "dfp": dfp.get("salvos"), "itr": itr.get("salvos"), "itr_por_ano": itr.get("por_ano")}
