"""Aba Rendimentos de FII, Fiagro e FI-Infra: DY patrimonial CVM × DY de mercado × pagamentos locais.

FI-Infra não entrega informe mensal: fica sem o DY patrimonial e com a cota do informe diário.

Três bases, nunca misturadas:
- CVM (informe mensal oficial, desde 2017, ligado pelo ISIN): VP da cota e DY do mês *declarado*
  (`Percentual_Dividend_Yield_Mes`, fração → %). O DY *calculado* confere declarado contra
  proventos nominais da competência ÷ VP do mês anterior (mesma base nominal da época; split
  entre o VP e o evento ajusta a base). Sem VP anterior ou sem provento na competência, não há
  conferência — nunca se inventa.
- Memória local da bolsa (B3/Fundamentus/Yahoo via `bolsa_ajuste.serie`): eventos brutos com
  data-com/ex/pagamento; valor nominal da época e valor ajustado para a base de cotas de hoje.
- DY de mercado/preço: fica com a tela (`raiox.indicadores_atuais.dy_pct`); aqui só o calculado
  sobre o último fechamento ajustado, rotulado como tal.

Outras classes do fundo, IR e FNET não são inventados: os eventos locais são só os da classe
negociada neste ticker.
"""
from __future__ import annotations

import csv
import io
import os
import re
import zipfile
from datetime import date, timedelta

import fii_cvm

ANO_INICIAL_CVM = 2017
TIPOS_RENDA = ("dividendo", "jcp", "rendimento")
TIPOS_CASH = TIPOS_RENDA + ("amortizacao",)
TIPOS_SPLIT = ("desdobramento", "grupamento", "bonificacao")
FONTE_ROTULO = {"fundamentus": "Fundamentus", "yahoo_div": "Yahoo", "yahoo": "Yahoo", "b3": "B3"}
_MES_CACHE: dict = {}


def _n(v) -> float | None:
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _iso(n) -> str:
    s = str(int(n)) if n else ""
    return f"{s[:4]}-{s[4:6]}-{s[6:]}" if len(s) == 8 else ""


def _int(iso: str) -> int:
    s = (iso or "").replace("-", "")
    return int(s) if len(s) == 8 and s.isdigit() else 0


def _rotulo_fonte(f) -> str:
    return FONTE_ROTULO.get(str(f or ""), str(f or "Memória local"))


# ------------------------------------------------------------------ CVM mensal (desde 2017, por ISIN, com cache)
def _baixar_ano(ano: int, baixar: bool, hoje: date) -> str | None:
    zp = os.path.join(fii_cvm.CACHE, f"inf_mensal_fii_{ano}.zip")
    if not baixar:
        return zp if os.path.isfile(zp) and os.path.getsize(zp) > 1000 else None
    os.makedirs(fii_cvm.CACHE, exist_ok=True)
    idade = None if ano < hoje.year else fii_cvm.IDADE_MAX_DIAS
    return zp if fii_cvm._baixar(fii_cvm.URL_FII.format(ano=ano), zp, idade) else None


def _ler_ano(zp: str, ano: int, isin: str, dono: str | None = None) -> list[dict]:
    chave = (zp, os.path.getmtime(zp), os.path.getsize(zp), isin, dono)
    if chave in _MES_CACHE:
        return _MES_CACHE[chave]
    out: list[dict] = []
    try:
        with zipfile.ZipFile(zp) as zf:
            def _csv(nome):
                if nome not in zf.namelist():
                    return []
                with zf.open(nome) as fh:
                    return list(csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"))
            geral = _csv(f"inf_mensal_fii_geral_{ano}.csv")
            comp = _csv(f"inf_mensal_fii_complemento_{ano}.csv")
    except Exception:
        _MES_CACHE[chave] = out
        return out
    def _cnpj(r: dict) -> str:  # 2017–2020: CNPJ_Fundo; 2021+: CNPJ_Fundo_Classe
        return (r.get("CNPJ_Fundo_Classe") or r.get("CNPJ_Fundo") or "")

    cnpjs = {_cnpj(g) for g in geral if (g.get("Codigo_ISIN") or "").strip().upper() == isin}
    if len(cnpjs) != 1 and dono:  # outro fundo declarou o mesmo ISIN, ou o fundo declara um que não é o da bolsa: vale o dono do ticker
        cnpjs = {_cnpj(g) for g in geral if fii_cvm._digitos(_cnpj(g)) == dono}
    elif len(cnpjs) > 1:
        cnpjs = set()
    melhor: dict = {}
    for c in comp:
        k = (_cnpj(c), c.get("Data_Referencia") or "")
        if k[0] not in cnpjs or not k[1]:
            continue
        if k not in melhor or int(c.get("Versao") or 1) >= int(melhor[k].get("Versao") or 1):
            melhor[k] = c
    for (_, ref), c in sorted(melhor.items()):
        frac = _n(c.get("Percentual_Dividend_Yield_Mes"))
        out.append({
            "competencia": ref[:7],
            "data": ref,
            "vp_cota": (_n(c.get("Valor_Patrimonial_Cotas")) or None),
            "dy_declarado_pct": round(frac * 100, 4) if frac is not None and 0 <= frac <= 1 else None,
        })
    _MES_CACHE[chave] = out
    return out


def _cvm_mensal(isin: str | None, baixar: bool = True, hoje: date | None = None, dono: str | None = None) -> tuple[list[dict], list[str]]:
    """Informe mensal FII da CVM de 2017 até hoje para o ISIN (cache em data/cvm_cache)."""
    if not isin:
        return [], ["Sem ISIN na memória da B3: o informe mensal da CVM não pôde ser ligado ao ticker."]
    hoje = hoje or date.today()
    meses: list[dict] = []
    for ano in range(ANO_INICIAL_CVM, hoje.year + 1):
        zp = _baixar_ano(ano, baixar, hoje)
        if zp:
            meses.extend(_ler_ano(zp, ano, isin, dono))
    meses.sort(key=lambda r: r["data"])
    # mesmo mês em anos repetidos (zip reapresentado): fica a última leitura já deduplicada por Versao
    vistos: dict[str, dict] = {}
    for m in meses:
        vistos[m["competencia"]] = m
    meses = [vistos[k] for k in sorted(vistos)]
    avisos = [] if meses else [
        "Informe mensal da CVM não localizado para este ISIN (2017–hoje): DY patrimonial indisponível, sem chute."]
    return meses, avisos


# ------------------------------------------------------------------ memória local
def _local(ticker: str) -> dict:
    import bolsa_ajuste
    s = bolsa_ajuste.serie(ticker)
    if not s.get("ok"):
        return {"erro": s.get("erro") or f"{ticker} não tem série na memória da bolsa."}
    classe = fii_cvm.classe_pelo_local(ticker)
    isin = fii_cvm.isin_do_ticker(ticker) or classe.get("isin")
    fim_ano: dict[int, float] = {}
    for d, px in zip(s["datas"], s["ajustado_desdobramento"]):
        fim_ano[int(d) // 10000] = float(px)
    datas = s["datas"]
    return {
        "isin": isin,
        "classe": classe,
        "eventos": s.get("eventos") or [],
        "cobertura": s.get("cobertura") or {},
        "avisos": list(s.get("avisos") or []),
        "ultimo_preco_ajustado": float(s["ajustado_desdobramento"][-1]) if s.get("ajustado_desdobramento") else None,
        "ultimo_pregao": (_iso(datas[-1]) if datas else ""),
        "fechamento_fim_ano": fim_ano,
    }


# ------------------------------------------------------------------ consolidação (pura, testável)
def _fim_do_mes(competencia: str) -> int:
    """Último dia do mês da competência (AAAA-MM) como AAAAMMDD: referência do VP anterior."""
    y, m = int(competencia[:4]), int(competencia[5:7])
    ultimo = date(y + (m == 12), 1 if m == 12 else m + 1, 1) - timedelta(days=1)
    return int(ultimo.strftime("%Y%m%d"))


def _mes(competencia: str) -> int:
    return 12 * int(competencia[:4]) + int(competencia[5:7])


def _consolidar(ticker: str, hoje: date, isin, classe: dict, mensal: list[dict],
                eventos_brutos: list[dict], cobertura: dict, ultimo_preco, fech_fim_ano: dict,
                avisos_local: list[str]) -> dict:
    hoje_int = int(hoje.strftime("%Y%m%d"))
    splits_raw = sorted(
        (e for e in eventos_brutos if e.get("tipo") in TIPOS_SPLIT and e.get("fator")),
        key=lambda e: int(e["data_ex"]))
    splits = [(int(e["data_ex"]), float(e["fator"])) for e in splits_raw]

    def fator_futuro(ex_int: int) -> float:
        f = 1.0
        for d, fat in splits:
            if d > ex_int:
                f *= fat
        return f

    def fator_entre(depois_de: int, ate: int) -> float:
        f = 1.0
        for d, fat in splits:
            if depois_de < d <= ate:
                f *= fat
        return f

    eventos = []
    for e in eventos_brutos:
        if e.get("tipo") not in TIPOS_CASH or not e.get("valor"):
            continue
        ex = int(e["data_ex"])
        f = fator_futuro(ex)
        eventos.append({
            "tipo": e["tipo"],
            "tipo_original": e.get("tipo_original") or e["tipo"],
            "data_com": _iso(e.get("data_com")),
            "data_ex": _iso(ex),
            "pagamento": _iso(e.get("data_pagamento")),
            "valor_nominal": round(float(e["valor"]), 6),
            "valor_ajustado": round(float(e["valor"]) / f, 6),
            "fator_futuro": f,
            "fonte": _rotulo_fonte(e.get("fonte")),
            "futuro": bool(e.get("futuro")),
            "a_receber": bool(e.get("data_pagamento") and int(e["data_pagamento"]) > hoje_int),
        })
    eventos.sort(key=lambda x: x["data_ex"], reverse=True)

    # anos pela data-ex (mesma convenção da aba Dividendos local)
    anos_map: dict[int, dict] = {}
    for ev in eventos:
        if ev["futuro"]:
            continue
        ano = int(ev["data_ex"][:4])
        a = anos_map.setdefault(ano, {"ano": ano, "valor_ajustado": 0.0, "valor_nominal": 0.0,
                                      "pagamentos": 0, "amortizacao_ajustado": 0.0})
        a["valor_nominal"] += ev["valor_nominal"]
        if ev["tipo"] in TIPOS_RENDA:
            a["valor_ajustado"] += ev["valor_ajustado"]
            a["pagamentos"] += 1
        else:
            a["amortizacao_ajustado"] += ev["valor_ajustado"]
    anos = []
    for ano in sorted(anos_map):
        a = dict(anos_map[ano])
        a["valor_ajustado"] = round(a["valor_ajustado"], 6)
        a["valor_nominal"] = round(a["valor_nominal"], 6)
        a["amortizacao_ajustado"] = round(a["amortizacao_ajustado"], 6)
        px = (fech_fim_ano or {}).get(ano)
        a["parcial"] = ano == hoje.year
        a["dy_preco_pct"] = round(a["valor_ajustado"] / px * 100, 2) if px and not a["parcial"] else None
        anos.append(a)

    # Mesma janela da lente de mercado em bolsa_ajuste.renda_por_ano, mesmo quando o fundo parou de pagar.
    realizados = [ev for ev in eventos if ev["tipo"] in TIPOS_RENDA and not ev["futuro"] and _int(ev["data_ex"]) <= hoje_int]
    valor_12m = dy_preco_12m = None
    janela = {"de": "", "ate": ""}
    if realizados:
        janela = {"de": (hoje - timedelta(days=365)).isoformat(), "ate": hoje.isoformat()}
        valor_12m = round(sum(ev["valor_ajustado"] for ev in realizados
                              if ev["data_ex"] >= janela["de"]), 6)
        dy_preco_12m = round(valor_12m / ultimo_preco * 100, 2) if ultimo_preco else None

    futuro = [ev for ev in eventos if ev["a_receber"]]
    futuro.sort(key=lambda x: x["pagamento"])
    ultimo = next((ev for ev in realizados if not ev["a_receber"]), None)

    # frequência preservada da aba local: meses com data-ex nos últimos 5 anos completos
    meses_ex = [0] * 12
    for ev in realizados:
        if hoje.year - 5 <= int(ev["data_ex"][:4]) < hoje.year:
            meses_ex[int(ev["data_ex"][5:7]) - 1] += 1
    frequencia = {
        "pagamentos_12m": sum(1 for ev in realizados if not janela["de"] or _int(ev["data_ex"]) > _int(janela["de"])),
        "meses_ex_5a": meses_ex,
    }

    # CVM: declarado × calculado (competência = mês da data-com; base = VP do mês anterior)
    por_comp: dict[str, list[dict]] = {}
    for ev in eventos:
        if ev["tipo"] in TIPOS_RENDA:
            comp = (ev["data_com"] or ev["data_ex"])[:7]
            por_comp.setdefault(comp, []).append(ev)
    meses = []
    for i, m in enumerate(mensal):
        ant = mensal[i - 1] if i > 0 else None
        if ant and _mes(m["competencia"]) - _mes(ant["competencia"]) != 1:
            ant = None
        evs = por_comp.get(m["competencia"], [])
        calc = vp_base = None
        if ant and ant.get("vp_cota"):
            ant_int = _fim_do_mes(ant["competencia"])  # VP é foto do fim do mês anterior
            calc = 0.0
            for ev in evs:
                f = fator_entre(ant_int, _int(ev["data_com"] or ev["data_ex"]))
                base = ant["vp_cota"] / f
                vp_base = round(base, 6)
                calc += ev["valor_nominal"] / base * 100 if base else 0.0
            if not evs:
                calc = None
            else:
                calc = round(calc, 4)
        decl = m.get("dy_declarado_pct")
        if m.get("dy_unidade_incerta") and decl is not None:
            # no informe de Fiagro uns fundos declaram 1,00 (por cento) e outros 0,01 (fração): o provento pago diz qual é
            if calc:
                decl = min((decl, round(decl * 100, 4)), key=lambda x: abs(x - calc))
            elif decl < 0.3:
                decl = None
        conferido = None
        if decl is not None and calc is not None:
            conferido = abs(calc - decl) <= max(0.05, 0.15 * abs(decl))
        if conferido is False and calc is not None:
            recomendado, origem = calc, "calculado"
        elif decl is not None:
            recomendado, origem = decl, "declarado"
        else:
            recomendado, origem = calc, "calculado"
        meses.append({
            "competencia": m["competencia"],
            "vp_cota": m.get("vp_cota"),
            "vp_base": vp_base,
            "vp_base_competencia": ant["competencia"] if ant else None,
            "eventos": len(evs),
            "valor_nominal": round(sum(ev["valor_nominal"] for ev in evs), 6) if evs else None,
            "dy_declarado_pct": decl,
            "dy_calculado_pct": calc,
            "diferenca_pp": round(calc - decl, 4) if decl is not None and calc is not None else None,
            "conferido": conferido,
            "recomendado_pct": recomendado,
            "origem": origem if recomendado is not None else None,
        })

    def _soma_meses(janela_meses: list[dict]):
        vals = [x["recomendado_pct"] for x in janela_meses if x["recomendado_pct"] is not None]
        return (round(sum(vals), 4) if vals else None), len(vals)

    dy12_pat, n12 = _soma_meses([m for m in meses[-12:] if _mes(meses[-1]["competencia"]) - _mes(m["competencia"]) < 12])
    ano_ref = meses[-1]["competencia"][:4] if meses else ""
    dy_ano_pat, n_ano = _soma_meses([x for x in meses if x["competencia"][:4] == ano_ref]) if ano_ref else (None, 0)
    vp_atual = next(({"valor": x["vp_cota"], "competencia": x["competencia"]}
                     for x in reversed(meses) if x.get("vp_cota")), None)

    avisos = list(avisos_local or [])
    if not mensal:
        avisos.append("DY patrimonial da CVM indisponível para este ISIN; os pagamentos locais seguem abaixo.")
    if splits:
        avisos.append("Split(s) no histórico: valores nominais de eras diferentes não são comparáveis entre si — "
                      "use a coluna ajustada para somar anos. (DY calculado usa nominal ÷ VP da mesma época.)")
    if not eventos:
        avisos.append("Nenhum provento em dinheiro na memória local para este ticker.")

    classe_out = {
        "classe": classe.get("classe"),
        "subtipo": classe.get("subtipo"),
        "nome": classe.get("nome"),
        "fonte": classe.get("fonte"),
        "confirmado_cota": bool(classe.get("confirmado_cota")),
        "identificada": classe.get("classe") not in (None, "pendente"),
    }
    return {
        "ok": True,
        "erro": None,
        "ticker": ticker,
        "isin": isin,
        "classe": classe_out,
        "classe_eventos": {
            "classe": classe.get("classe"),
            "eventos": len(eventos),
            "nota": "Somente pagamentos da classe negociada em bolsa.",
        },
        "vp_atual": vp_atual,
        "dy_patrimonial_12m_pct": dy12_pat if n12 == 12 else None,
        "dy_patrimonial_ano_pct": dy_ano_pat,
        "ano_referencia_patrimonial": int(ano_ref) if ano_ref else None,
        "meses_apurados_12m": n12,
        "meses_apurados_ano": n_ano,
        "ano_patrimonial_parcial": n_ano < 12,
        "valor_12m_ajustado": valor_12m,
        "janela_12m": janela,
        "dy_preco_12m_pct": dy_preco_12m,
        "ultimo_rendimento": ultimo,
        "proximo_pagamento": futuro[0] if futuro else None,
        "agenda": futuro[:12],
        "frequencia": frequencia,
        "anos": anos,
        "eventos": eventos,
        "splits": [{"tipo": e["tipo"], "data_ex": _iso(e["data_ex"]), "fator": float(e["fator"]),
                    "proporcao": e.get("proporcao") or "", "fonte": _rotulo_fonte(e.get("fonte"))}
                   for e in splits_raw],
        "cvm": {
            "disponivel": bool(meses),
            "fonte": "Informe mensal da CVM (Dados Abertos)",
            "cobertura": {"de": meses[0]["competencia"] if meses else "",
                          "ate": meses[-1]["competencia"] if meses else "", "meses": len(meses)},
            "meses": meses,
        },
        "cobertura": {
            "eventos": {"de": eventos[-1]["data_ex"] if eventos else "",
                        "ate": eventos[0]["data_ex"] if eventos else "", "total": len(eventos)},
            "fontes": {k: {"status": v.get("status"), "eventos": v.get("eventos"),
                           "atualizado_em": v.get("atualizado_em")}
                       for k, v in (cobertura or {}).items() if isinstance(v, dict)},
        },
        "avisos": avisos,
    }


def rendimentos(ticker: str, baixar: bool = True, hoje: date | None = None) -> dict:
    """Rendimentos de um FII/Fiagro: CVM mensal desde 2017 por ISIN + pagamentos da memória local.

    Contrato: dict JSON com `ok` sempre; `erro` preenchido quando `ok` é False.
    """
    tk = (ticker or "").strip().upper()
    if not tk or len(tk) > 12 or not tk.replace(".", "").isalnum():
        return {"ok": False, "erro": "Ticker inválido."}
    try:
        loc = _local(tk)
        if loc.get("erro"):
            return {"ok": False, "erro": loc["erro"]}
        hoje = hoje or date.today()
        isin = loc.get("isin")
        infra = (loc.get("classe") or {}).get("classe") == "fi_infra"
        regs = [] if infra else fii_cvm.registros(tk, isin, baixar=False)
        disputado = not regs and bool(fii_cvm.indice(baixar=False).get(isin))
        if disputado and fii_cvm.cnpj_b3(tk, baixar):
            regs = fii_cvm.registros(tk, isin, baixar=False)
        if infra:
            mensal, avisos_cvm = [], ["FI-Infra não entrega informe mensal à CVM. O valor patrimonial da cota vem do informe diário, e o DY sobre o patrimônio não é calculado."]
        elif disputado and not regs:
            mensal, avisos_cvm = [], ["Mais de um fundo declarou este código à CVM e a B3 não confirmou o CNPJ do papel: "
                                      "o informe mensal fica de fora."]
        else:
            mensal, avisos_cvm = _cvm_mensal(isin, baixar=baixar, hoje=hoje,
                                             dono=fii_cvm._digitos(regs[-1].get("cnpj")) if regs else None)
            do_fiagro = {r["data"][:7]: {"competencia": r["data"][:7], "data": r["data"], "vp_cota": r.get("vp_cota"),
                                         "dy_declarado_pct": r.get("dy_mes"), "dy_unidade_incerta": True} for r in regs if r["tipo"] == "Fiagro"}
            if do_fiagro:
                mensal = sorted([m for m in mensal if m["competencia"] not in do_fiagro] + list(do_fiagro.values()), key=lambda m: m["data"])
                avisos_cvm = []
        dados = _consolidar(tk, hoje, loc.get("isin"), loc.get("classe") or {}, mensal,
                           loc.get("eventos") or [], loc.get("cobertura") or {},
                           loc.get("ultimo_preco_ajustado"), loc.get("fechamento_fim_ano") or {},
                           list(loc.get("avisos") or []) + avisos_cvm)
        if infra:
            reg = fii_cvm.dados_fundo(tk, baixar)
            dados["avisos"] = [a for a in dados["avisos"] if not a.startswith("DY patrimonial da CVM indisponível")]
            dados["vp_atual"] = {"valor": reg["vp_cota"], "competencia": reg["data"][:7]} if reg.get("ok") else None
        dados["fechamento"] = {"data": loc.get("ultimo_pregao"), "preco": loc.get("ultimo_preco_ajustado")}
        return dados
    except Exception as exc:  # contrato: falha vira ok=False com erro, nunca exceção solta
        return {"ok": False, "erro": f"Não consegui montar os rendimentos de {tk} ({exc.__class__.__name__})."}
