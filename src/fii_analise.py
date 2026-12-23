"""Análise de desempenho e risco de um FII sobre a memória local da bolsa.

Contrato público: `analise(ticker, indice='CDI', desde='', ate='') -> dict` JSON, com `ok` e
`erro` na falha. O retorno total usa `bolsa_ajuste.precos_para_pagina`, só começa onde
`total_desde` (ISO, obrigatório quando a chave existe) diz que o ajuste por proventos é
comparável ao preço, e nunca preenche lacuna: benchmark sem cobertura entra como
indisponível com o motivo, sem dado inventado. Métricas de risco vêm de `quant`.
"""
from __future__ import annotations

import bisect
import math
import re
import sqlite3
from datetime import date

import benchmarks
import bolsa_ajuste
import bolsa_historica as bh
import quant

_TICKER_RE = re.compile(r"^(?:[A-Z0-9]{1,12}|DEB-[A-Z0-9]{5,8}|TD-[A-Z]{3,7}-[0-9]{8}|CR-[A-Z0-9][A-Z0-9_.-]{0,60}|\d{14}(?:-[A-Z0-9]{1,20})?)$")
_INDICES = tuple(benchmarks.CATALOGO)
_FIXOS = ("CDI", "IPCA", "IFIX", "IBOV")   # sempre no comparativo; o índice escolhido entra junto
_ALIAS = {"IBOVESPA": "IBOV", "^BVSP": "IBOV"}
_MIN_PREGOES = 30
_HORIZONTES = (1, 3, 5, 10, 15)
_MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


def _r(x, nd=2):
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, nd) if math.isfinite(x) else None


def _pct(x):
    return _r(x * 100.0) if x is not None else None


def _data(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def _int(d: date) -> int:
    return int(d.strftime("%Y%m%d"))


def _br(d) -> str:
    d = _data(d) if isinstance(d, str) else d
    return d.strftime("%d/%m/%Y") if d else "—"


def _percentil(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    pos = q / 100.0 * (len(s) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return s[int(pos)]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _ulcer(vals: list[float]) -> float | None:
    if len(vals) < 2:
        return None
    pico, soma = vals[0], 0.0
    for v in vals:
        pico = max(pico, v)
        soma += ((pico - v) / pico * 100.0) ** 2 if pico > 0 else 0.0
    return _r(math.sqrt(soma / len(vals)))


def _drawdown(datas: list[str], vals: list[float]) -> dict:
    if len(vals) < 2:
        return {"max_drawdown_pct": None, "pico": None, "fundo": None, "recuperacao": None,
                "recuperado": False, "dias_ate_o_fundo": None, "dias_de_recuperacao": None,
                "pregoes_de_recuperacao": None}
    pico_i = melhor_pico_i = fundo_i = 0
    pico = vals[0]
    pior = 0.0
    for i, v in enumerate(vals):
        if v > pico:
            pico, pico_i = v, i
        if pico > 0 and (v - pico) / pico < pior:
            pior, fundo_i, melhor_pico_i = (v - pico) / pico, i, pico_i
    pico_i = melhor_pico_i
    rec_i = next((j for j in range(fundo_i + 1, len(vals)) if vals[j] >= vals[pico_i]), None)
    d0, d1 = _data(datas[pico_i]), _data(datas[fundo_i])
    out = {"max_drawdown_pct": _pct(pior), "pico": datas[pico_i], "fundo": datas[fundo_i],
           "dias_ate_o_fundo": (d1 - d0).days if d0 and d1 else None,
           "recuperado": rec_i is not None, "recuperacao": datas[rec_i] if rec_i is not None else None,
           "dias_de_recuperacao": None, "pregoes_de_recuperacao": None}
    if rec_i is not None:
        d2 = _data(datas[rec_i])
        out.update(dias_de_recuperacao=(d2 - d0).days if d0 and d2 else None,
                   pregoes_de_recuperacao=rec_i - pico_i)
    return out


def _cagr_calendario(datas: list[str], vals: list[float]) -> float | None:
    if len(vals) < 2 or not vals[0] or vals[0] <= 0 or vals[-1] <= 0:
        return None
    d0, d1 = _data(datas[0]), _data(datas[-1])
    if not d0 or not d1 or (d1 - d0).days <= 0:
        return None
    return _pct((vals[-1] / vals[0]) ** (365.25 / (d1 - d0).days) - 1.0)


def _anos_completos(datas: list[str], vals: list[float]) -> dict:
    """Melhor e pior ano entre os anos inteiros da janela: ano pela metade não entra na disputa."""
    fecho = {}
    for d, v in zip(datas, vals):
        fecho[int(d[:4])] = (d, v)
    rets = [(fecho[a][1] / fecho[a - 1][1] - 1.0, a) for a in fecho
            if a - 1 in fecho and fecho[a - 1][1] > 0 and fecho[a][0][5:] >= "12-26" and fecho[a - 1][0][5:] >= "12-26"]
    if not rets:
        return {"melhor_ano_pct": None, "melhor_ano": None, "pior_ano_pct": None, "pior_ano": None}
    (m, am), (p, ap) = max(rets), min(rets)
    return {"melhor_ano_pct": _pct(m), "melhor_ano": am, "pior_ano_pct": _pct(p), "pior_ano": ap}


def _resumo(datas: list[str], vals: list[float], rf_anual: float | None) -> dict:
    """Pacote de `quant` + CAGR de calendário, Ulcer e datas do drawdown. Sem CDI (None), Sharpe e Sortino ficam vazios."""
    q = quant.indices_risco_retorno(vals, rf_anual=rf_anual or 0.0)
    if rf_anual is None:
        q = {**q, "sharpe": None, "sortino": None}
    dd = _drawdown(datas, vals)
    return {
        "inicio": datas[0], "fim": datas[-1], "pregoes": len(vals),
        "retorno_acumulado_pct": q.get("retorno_acumulado_pct"),
        "cagr_pct": _cagr_calendario(datas, vals),
        "volatilidade_anualizada_pct": q.get("volatilidade_anualizada_pct"),
        "sharpe": q.get("sharpe"), "sortino": q.get("sortino"), "calmar": q.get("calmar"),
        "var_95_diaria_pct": q.get("var_95_diario_pct"),
        "expected_shortfall_95_pct": q.get("expected_shortfall_95_pct"),
        "assimetria": q.get("assimetria"), "curtose_excesso": q.get("curtose_excesso"),
        "ulcer_pct": _ulcer(vals), **_anos_completos(datas, vals), **dd,
    }


# ------------------------------------------------------------------ fontes (seams p/ teste)
def _precos_pagina(ticker: str):
    if ticker.startswith("DEB-"):
        import debentures
        return debentures.precos(ticker[4:])
    if ticker.startswith("TD-"):
        import titulos_publicos
        return titulos_publicos.precos(ticker[3:])
    if ticker.startswith("CR-"):
        import criptoativos
        return criptoativos.precos(ticker[3:].lower())
    if ticker[:14].isdigit() and len(ticker) >= 14:   # fundo fora da bolsa: a chave é o CNPJ
        import fundos
        return fundos.precos(ticker)
    p = bolsa_ajuste.precos_para_pagina(ticker)
    from fii_cvm import classe_pelo_local
    if p or classe_pelo_local(ticker)["classe"] != "etf":
        return p
    # o arquivo histórico da B3 não traz ETF de renda fixa: vale a mesma série que a ficha mostra
    from ativo_historico import precos
    p = precos(ticker)
    return {**p, "avisos_memoria": ["Preços e proventos do Yahoo: o arquivo histórico da B3 não traz este ETF, então não há conferência "
                                    "com a bolsa.", *([p["aviso"]] if p.get("aviso") else [])]} if p.get("ok") else p


def _linhas_indicador(serie: str, de_exclusivo: int, ate_inclusivo: int) -> list[tuple[int, float]]:
    conn = bh.conectar()
    try:
        return [(int(d), float(v)) for d, v in conn.execute(
            "SELECT data, valor FROM indicador WHERE serie = ? AND data > ? AND data <= ? ORDER BY data",
            (serie, de_exclusivo, ate_inclusivo))]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _linhas_preco_indice(nome: str, ini: str, fim: str) -> list[tuple[str, float]]:
    """Nível do índice em reais (ver `benchmarks`). Vazio = sem cobertura, nunca inventar."""
    d = benchmarks.serie(nome, ini, fim)
    return list(zip(d["t"], d["v"])) if d["ok"] else []


# ------------------------------------------------------------------ benchmarks
def _indice_cdi(datas: list[str]) -> dict:
    linhas = _linhas_indicador("cdi", _int(_data(datas[0])), _int(_data(datas[-1])))
    if not linhas:
        return _sem_bench("CDI", "sem linha diária de CDI na memória local (indicador do BCB) no período")
    fator, j, idx = 1.0, 0, {}
    ultimo = linhas[-1][0]
    ultimo_iso = f"{ultimo // 10000:04d}-{(ultimo // 100) % 100:02d}-{ultimo % 100:02d}"
    for d in datas:
        di = _int(_data(d))
        while j < len(linhas) and linhas[j][0] <= di:
            fator *= 1.0 + linhas[j][1] / 100.0
            j += 1
        if d <= ultimo_iso:  # antes da 1a linha o fator acumulado desde o inicio vale 1
            idx[d] = fator
    return _com_bench("CDI", idx, datas, "Banco Central (SGS 12, % ao dia) guardado em indicador", linhas[0][0])


def _indice_ipca(datas: list[str]) -> dict:
    d0, d1 = _data(datas[0]), _data(datas[-1])
    # mesma regra de bolsa_indicadores.fator: meses cheios depois do mês de `de` até o mês de `ate`
    linhas = _linhas_indicador("ipca", int(d0.strftime("%Y%m")) * 100 + 99, int(d1.strftime("%Y%m")) * 100 + 1)
    if not linhas:
        return _sem_bench("IPCA", "sem mês de IPCA publicado na memória local (indicador do BCB) no período")
    fator, j, idx = 1.0, 0, {}
    meses = {int(str(d)[:6]): float(v) for d, v in linhas}  # data YYYYMM01 -> AAAAMM
    chaves = sorted(meses)
    primeiro = f"{chaves[0] // 100:04d}-{chaves[0] % 100:02d}"
    ultimo = f"{chaves[-1] // 100:04d}-{chaves[-1] % 100:02d}"
    for d in datas:
        chave = int(d[:4]) * 100 + int(d[5:7])
        while j < len(chaves) and chaves[j] <= chave:
            fator *= 1.0 + meses[chaves[j]] / 100.0
            j += 1
        if datas[0][:7] <= d[:7] <= ultimo:  # no mes inicial o fator desde o inicio vale 1
            idx[d] = fator
    return _com_bench("IPCA", idx, datas, "IBGE via Banco Central (SGS 433, % no mês) guardado em indicador",
                      int(primeiro.replace("-", "")) * 100 + 1)


def _indice_preco(nome: str, datas: list[str]) -> dict:
    linhas = _linhas_preco_indice(nome, datas[0], datas[-1])
    mapa = {d: v for d, v in linhas}
    idx = {d: mapa[d] for d in datas if d in mapa}
    if len(idx) < _MIN_PREGOES:
        return _sem_bench(nome, f"sem fechamentos suficientes de {nome} neste período "
                                f"({len(idx)} dia(s) comum(ns) com o fundo; mínimo {_MIN_PREGOES})")
    return _com_bench(nome, idx, datas, benchmarks.CATALOGO[nome][4])


def _com_bench(nome, idx: dict, datas: list[str], fonte: str, cobertura_desde: int | None = None) -> dict:
    comum = [d for d in datas if d in idx]
    return {"nome": nome, "disponivel": len(comum) >= 2, "motivo": None, "fonte": fonte,
            "idx": idx, "datas": comum,
            "inicio": comum[0] if comum else None, "fim": comum[-1] if comum else None,
            "pregoes": len(comum), "cobertura_desde": cobertura_desde}


def _sem_bench(nome: str, motivo: str) -> dict:
    return {"nome": nome, "disponivel": False, "motivo": motivo, "fonte": None, "idx": {},
            "datas": [], "inicio": None, "fim": None, "pregoes": 0, "cobertura_desde": None}


def _mes_fim(datas: list[str]) -> list[int]:
    return [i for i, d in enumerate(datas) if i == len(datas) - 1 or datas[i + 1][:7] != d[:7]]


def _nivel(b: dict, d: str) -> float | None:
    """Nível do índice em `d` ou, se ele ainda não saiu, o último de até 7 dias antes: o CDI sai um pregão depois da
    bolsa, e sem isto o mês, o ano e o acumulado correntes ficariam vazios. Inflação mensal não entra: mês sem índice não é zero."""
    if d in b["idx"] or b["nome"] in ("IPCA", "CPI") or not b["fim"] or d < b["fim"]:
        return b["idx"].get(d)
    return b["idx"][b["fim"]] if (_data(d) - _data(b["fim"])).days <= 7 else None


def _rets_mensais(datas: list[str], vals: list[float], fins: list[int]) -> dict[str, float]:
    out = {}
    for k in range(1, len(fins)):
        a, b = fins[k - 1], fins[k]
        if vals[a] > 0 and vals[b] > 0:
            out[datas[b][:7]] = vals[b] / vals[a] - 1.0
    return out


def _stats_janela(rets: list[float]) -> dict:
    return {"n_janelas": len(rets), "p5_pct": _pct(_percentil(rets, 5)), "p20_pct": _pct(_percentil(rets, 20)),
            "p50_pct": _pct(_percentil(rets, 50)), "p80_pct": _pct(_percentil(rets, 80)),
            "p95_pct": _pct(_percentil(rets, 95)), "melhor_pct": _pct(max(rets)) if rets else None,
            "pior_pct": _pct(min(rets)) if rets else None}


def _janelas_moveis(datas, total, bench_idx: dict, fins: list[int]) -> list[dict]:
    out = []
    for anos in _HORIZONTES:
        rets, vit, emp, dec = [], 0, 0, 0
        for fi in fins:
            d0 = _data(datas[fi])
            try:
                alvo = d0.replace(year=d0.year + anos)
            except ValueError:  # 29/02 -> 28/02
                alvo = d0.replace(year=d0.year + anos, day=28)
            j = bisect.bisect_left(datas, alvo.isoformat())
            if j >= len(datas) or j <= fi or (_data(datas[j]) - alvo).days > 10:
                continue
            r = total[j] / total[fi] - 1.0
            rets.append(r)
            if datas[fi] in bench_idx and datas[j] in bench_idx and bench_idx[datas[fi]] > 0:
                dec += 1
                rb = bench_idx[datas[j]] / bench_idx[datas[fi]] - 1.0
                if abs(r - rb) <= 1e-12:
                    emp += 1
                elif r > rb:
                    vit += 1
        out.append({"horizonte": f"{anos}a", "anos": anos, **_stats_janela(rets),
                    "janelas_com_indice": dec, "vitorias": vit if dec else None, "empates": emp if dec else None,
                    "pct_vitorias": _r(vit / dec * 100.0) if dec else None})
    return out


# ------------------------------------------------------------------ contrato
def analise(ticker: str, indice: str = "CDI", desde: str = "", ate: str = "", extras: list[str] | None = None) -> dict:
    tk = str(ticker or "").strip().upper()
    if not _TICKER_RE.fullmatch(tk):
        return {"ok": False, "erro": f"Ticker inválido: {ticker!r}."}
    ind = _ALIAS.get(str(indice or "CDI").strip().upper(), str(indice or "CDI").strip().upper())
    if ind not in _INDICES:
        return {"ok": False, "erro": f"Índice inválido: {indice!r}. Use um de {', '.join(_INDICES)}."}
    extras = [x for x in dict.fromkeys(_ALIAS.get(str(x).strip().upper(), str(x).strip().upper()) for x in extras or [])
              if x in _INDICES and x != ind]
    d_desde, d_ate = _data(desde), _data(ate)
    if (desde and d_desde is None) or (ate and d_ate is None):
        return {"ok": False, "erro": "Data inválida: use AAAA-MM-DD em `desde` e `ate`."}
    if d_desde and d_ate and d_desde > d_ate:
        return {"ok": False, "erro": "`desde` é depois de `ate`."}

    try:
        p = _precos_pagina(tk)
    except Exception as e:  # memória local ilegível: falha explícita, sem fonte inventada
        return {"ok": False, "erro": f"Não consegui ler os preços locais de {tk} ({e.__class__.__name__})."}
    if p and (tk[:14].isdigit() or tk.startswith(("DEB-", "TD-", "CR-"))) and p.get("erro"):
        return {"ok": False, "erro": p["erro"]}
    if not p or not p.get("ok") or not p.get("t"):
        return {"ok": False, "erro": f"A memória local da bolsa não tem preços comparáveis de {tk} "
                                     f"(sem cobertura ou série atrasada). Sincronize a bolsa e tente de novo."}
    datas_all = [str(x)[:10] for x in p["t"]]
    c_all = [float(x) for x in p.get("c") or []]
    a_all = [float(x) for x in p.get("a") or []]
    lacunas: list[str] = []
    if len(datas_all) == len(c_all) == len(a_all):
        # antes do Real o preço ajustado cai a frações de centavo; com 4 casas, o arredondamento vira retorno falso
        corte = max((i + 1 for i, par in enumerate(zip(c_all, a_all)) if min(par) < 0.01), default=0)
        if corte == len(datas_all):
            return {"ok": False, "erro": f"O preço ajustado de {tk} fica abaixo de R$ 0,01, sem precisão para calcular rentabilidade."}
        if corte:
            datas_all, c_all, a_all = datas_all[corte:], c_all[corte:], a_all[corte:]
            lacunas.append(f"A análise começa em {_br(datas_all[0])}: antes disso o preço ajustado fica abaixo de R$ 0,01, "
                           "sem precisão para calcular rentabilidade.")
    if not (len(datas_all) == len(c_all) == len(a_all)) or min(c_all + a_all) <= 0:
        return {"ok": False, "erro": f"Série local de {tk} veio incompleta (datas, preço e rentabilidade total desencontrados)."}
    if "total_desde" not in p:
        total_desde = _data(datas_all[0])
        if not p.get("proventos"):
            lacunas.append("Nenhum provento registrado nesta série: a rentabilidade total é igual à do preço.")
    elif p.get("total_desde") is None:
        return {"ok": False, "erro": f"A B3 marcou proventos de {tk} que as fontes do app não têm com valor. Sem eles, a rentabilidade total "
                                     "sairia menor do que o real, então a análise fica de fora."}
    else:
        total_desde = _data(p["total_desde"])
        if total_desde is None:
            return {"ok": False, "erro": f"`total_desde` inválido na série local de {tk}: {p['total_desde']!r}."}
    lacunas += [str(a) for a in (p.get("avisos_memoria") or [])]
    if p.get("provento_pendente") and (not d_ate or d_ate >= _data(p["provento_pendente"])):
        lacunas.append(f"O rendimento com data ex em {_br(p['provento_pendente'])} ainda não tem valor publicado: "
                       "fica fora da rentabilidade total até sair.")

    ini_req = d_desde or _data(datas_all[0])
    fim_req = d_ate or _data(datas_all[-1])
    i_preco = bisect.bisect_left(datas_all, ini_req.isoformat())
    j_preco = bisect.bisect_right(datas_all, fim_req.isoformat())
    corte_total = max(ini_req, total_desde)
    i_tot = bisect.bisect_left(datas_all, corte_total.isoformat())
    j_tot = bisect.bisect_right(datas_all, fim_req.isoformat())
    if j_preco - i_preco < 2:
        return {"ok": False, "erro": f"Sem pregões de {tk} entre {_br(ini_req)} e {_br(fim_req)}."}
    if j_tot - i_tot < _MIN_PREGOES:
        return {"ok": False, "erro": f"O período comparável de rentabilidade total de {tk} tem só {max(0, j_tot - i_tot)} pregão(ões) "
                                     f"(de {_br(total_desde)}; pedido de {_br(ini_req)} a {_br(fim_req)}). "
                                     f"A análise exige ao menos {_MIN_PREGOES}."}
    if corte_total > ini_req:
        lacunas.append(f"Rentabilidade total só é comparável a partir de {_br(total_desde)}: os pregões antes disso "
                       f"ficam fora das janelas, do mapa mensal e da acumulação (o preço, só ele, tem bloco próprio).")

    datas = datas_all[i_tot:j_tot]
    total = a_all[i_tot:j_tot]
    preco_datas = datas_all[i_preco:j_preco]
    preco = c_all[i_preco:j_preco]
    buracos = [((_data(b) - _data(a)).days, a, b) for a, b in zip(datas, datas[1:]) if (_data(b) - _data(a)).days > 15]
    if len(buracos) > 3:   # papel pouco negociado: um aviso só, com o maior intervalo
        gap, a, b = max(buracos)
        lacunas.append(f"O papel ficou {len(buracos)} vezes mais de 15 dias sem negociar entre {_br(buracos[0][1])} e {_br(buracos[-1][2])}. "
                       f"O maior intervalo foi de {_br(a)} a {_br(b)} ({gap} dias corridos). Nada foi preenchido nesses intervalos.")
    else:
        lacunas += [f"Lacuna na série: sem pregão de {_br(a)} a {_br(b)} ({gap} dias corridos). Nada foi preenchido nesse intervalo."
                    for gap, a, b in buracos]

    usados = tuple(dict.fromkeys((*_FIXOS, ind, *extras)))
    benches = {"CDI": _indice_cdi(datas), "IPCA": _indice_ipca(datas),
               **{n: _indice_preco(n, datas) for n in usados if n not in ("CDI", "IPCA")}}
    pos = {d: i for i, d in enumerate(datas)}
    fins = _mes_fim(datas)
    rets_mes_ativo = _rets_mensais(datas, total, fins)
    sel = benches[ind]
    rets_mes_idx = {}
    for k in range(1, len(fins)):
        a, b = fins[k - 1], fins[k]
        va, vb = _nivel(sel, datas[a]), _nivel(sel, datas[b])
        if va and vb and va > 0:
            rets_mes_idx[datas[b][:7]] = vb / va - 1.0

    cdi = benches["CDI"]
    def rf_para(ini: str, fim: str) -> float | None:
        """CDI ao ano na janela, até o último dia publicado: ele sai um pregão depois da bolsa."""
        k = bisect.bisect_right(cdi["datas"], fim) - 1
        ate = cdi["datas"][k] if k >= 0 else None
        if ate is None or ini not in cdi["idx"] or ate <= ini:
            return None
        return (cdi["idx"][ate] / cdi["idx"][ini]) ** (365.25 / (_data(ate) - _data(ini)).days) - 1.0

    ipca = benches["IPCA"]

    def real_de(ds: list[str], vs: list[float]) -> dict:
        """Retorno acima do IPCA, até o último dia da janela com IPCA publicado."""
        fim = next((i for i in range(len(ds) - 1, 0, -1) if ds[i] in ipca["idx"]), None)
        if fim is None or not ipca["idx"].get(ds[0]):
            return {"retorno_real_pct": None, "cagr_real_pct": None, "real_ate": None}
        r = vs[fim] / vs[0] / (ipca["idx"][ds[fim]] / ipca["idx"][ds[0]])
        dias = (_data(ds[fim]) - _data(ds[0])).days
        return {"retorno_real_pct": _pct(r - 1.0), "real_ate": ds[fim],
                "cagr_real_pct": _pct(r ** (365.25 / dias) - 1.0) if dias > 0 else None}

    # comparativo: ativo e cada referência na JANELA COMUM de cada uma
    comparativo = []
    bloco_ativo = _resumo(datas, total, rf_para(datas[0], datas[-1]))
    comparativo.append({"nome": tk, "rotulo": f"{tk} (rentabilidade total)", "disponivel": True, "motivo": None,
                        "fonte": p.get("fonte") or "memória local da bolsa", **bloco_ativo, **real_de(datas, total)})
    for nome in usados:
        b, rotulo = benches[nome], benchmarks.CATALOGO[nome][0]
        if not b["disponivel"]:
            comparativo.append({"nome": nome, "rotulo": rotulo, "disponivel": False, "motivo": b["motivo"],
                                "fonte": b["fonte"]})
            lacunas.append(f"{nome}: {b['motivo']}.")
            continue
        vals_b = [b["idx"][d] for d in b["datas"]]
        vals_a = [total[pos[d]] for d in b["datas"]]
        rf = rf_para(b["inicio"], b["fim"])
        linha_b = {"nome": nome, "rotulo": rotulo, "disponivel": True, "motivo": None, "fonte": b["fonte"],
                   "nota": benchmarks.CATALOGO[nome][5],
                   "ativo_na_janela": _resumo(b["datas"], vals_a, rf),
                   **_resumo(b["datas"], vals_b, rf), **real_de(b["datas"], vals_b)}
        comparativo.append(linha_b)
        if b["inicio"] > datas[0] or b["fim"] < datas[-1]:
            lacunas.append(f"{nome}: comparação na janela comum {_br(b['inicio'])}–{_br(b['fim'])} "
                           f"({b['pregoes']} pregões); fora dela não há dado local.")
    # correlação / beta com o índice selecionado
    correl = {"indice": ind, "disponivel": sel["disponivel"],
              "motivo": sel["motivo"] if not sel["disponivel"] else None,
              "corr_diaria": None, "corr_mensal": None, "beta_mensal": None, "n_mensal": 0, "n_diario": 0}
    if sel["disponivel"]:
        comum = sel["datas"]
        va = [total[pos[d]] for d in comum]
        vb = [sel["idx"][d] for d in comum]
        ra, rb = quant.retornos_simples(va), quant.retornos_simples(vb)
        if ind != "IPCA":
            correl["n_diario"] = len(ra)
            correl["corr_diaria"] = _r(quant.correlacao_pearson(ra, rb), 3)
        meses = sorted((m, rets_mes_ativo[m], rets_mes_idx[m]) for m in rets_mes_ativo if m in rets_mes_idx)
        ma = [x[1] for x in meses]
        mb = [x[2] for x in meses]
        correl["n_mensal"] = len(meses)
        if len(meses) >= 6:
            correl["corr_mensal"] = _r(quant.correlacao_pearson(ma, mb), 3)
            capm = quant.beta_e_alpha(ma, mb, rf_anual=rf_para(comum[0], comum[-1]) or 0.0, periodos_ano=12)
            correl["beta_mensal"] = capm.get("beta")
        else:
            lacunas.append(f"Correlação mensal com {ind}: só {len(meses)} mês(es) comum(ns); mínimo 6.")

    # matriz: retornos mensais do fundo e das referências, cada par nos meses que os dois têm
    def mensais(b: dict) -> dict[str, float]:
        out = {}
        for k in range(1, len(fins)):
            va, vb = _nivel(b, datas[fins[k - 1]]), _nivel(b, datas[fins[k]])
            if va and vb:
                out[datas[fins[k]][:7]] = vb / va - 1.0
        return out

    por_serie = [(tk, rets_mes_ativo)] + [(benchmarks.CATALOGO[n][0], mensais(benches[n])) for n in usados if benches[n]["disponivel"]]
    matriz = []
    for _, ra_ in por_serie:
        linha = []
        for _, rb_ in por_serie:
            comuns = [m for m in ra_ if m in rb_]
            linha.append(_r(quant.correlacao_pearson([ra_[m] for m in comuns], [rb_[m] for m in comuns]), 2) if len(comuns) >= 6 else None)
        matriz.append(linha)

    # vitórias mensais e janelas móveis contra o selecionado
    meses_v = [(m, rets_mes_ativo[m], rets_mes_idx[m]) for m in sorted(rets_mes_ativo) if m in rets_mes_idx]
    vit_mes = {"meses": len(meses_v),
               "vitorias": sum(1 for _, a, b in meses_v if a > b + 1e-12),
               "empates": sum(1 for _, a, b in meses_v if abs(a - b) <= 1e-12),
               "pct_vitorias": _r(sum(1 for _, a, b in meses_v if a > b + 1e-12) / len(meses_v) * 100.0) if meses_v else None}
    janelas = _janelas_moveis(datas, total, sel["idx"] if sel["disponivel"] else {}, fins)

    # séries diárias dos gráficos (base 100 no primeiro pregão da janela total): acumulação, quedas e janelas móveis.
    # Índice que começa depois do fundo tem base 100 no primeiro dia dele.
    base_ipca = ipca["idx"].get(datas[0]) if ipca["disponivel"] else None
    base_sel = sel["idx"][sel["datas"][0]] if sel["disponivel"] else None
    diaria = {
        "t": datas,
        "nominal": [_r(v / total[0] * 100.0, 3) for v in total],
        "real": [_r(v / total[0] * 100.0 / (ipca["idx"][d] / base_ipca), 3) if base_ipca and d in ipca["idx"] else None
                 for d, v in zip(datas, total)],
        "indice": [_r(sel["idx"][d] / base_sel * 100.0, 3) if base_sel and d in sel["idx"] else None for d in datas],
    }
    series_extras = [{"id": n, "nome": benchmarks.CATALOGO[n][0],
                      "v": [_r(b["idx"][d] / b["idx"][b["datas"][0]] * 100.0, 3) if d in b["idx"] else None for d in datas]}
                     for n in extras if (b := benches[n])["disponivel"]]
    real_bloco = None
    if base_ipca and ipca["disponivel"] and ipca["fim"] in ipca["idx"] and ipca["idx"][ipca["fim"]] > 0:
        # o real vai até o último mês de IPCA publicado (o mês corrente ainda não tem IPCA)
        fim_real = ipca["fim"]
        fator_ipca = ipca["idx"][fim_real] / base_ipca
        nom = total[pos[fim_real]] / total[0] - 1.0
        real_ret = (1.0 + nom) / fator_ipca - 1.0
        dias = (_data(fim_real) - _data(datas[0])).days
        real_bloco = {"ipca_acumulado_pct": _pct(fator_ipca - 1.0), "retorno_real_pct": _pct(real_ret),
                      "cagr_real_pct": _pct((1.0 + real_ret) ** (365.25 / dias) - 1.0) if dias > 0 else None,
                      "inicio": datas[0], "fim": fim_real, "motivo": None}
        if fim_real < datas[-1]:
            lacunas.append(f"Rentabilidade real e IPCA vão até {_br(fim_real)} (último IPCA publicado); "
                           f"{tk} segue até {_br(datas[-1])} no bloco nominal.")
    else:
        lacunas.append("Rentabilidade real: sem IPCA cobrindo a janela total; o bloco real fica indisponível.")

    # mapa mensal: retorno do fundo, do índice selecionado e a diferença, por ano
    mapa = []
    anos = sorted({int(d[:4]) for d in datas}, reverse=True)
    fim_por_ano = {int(datas[fi][:4]): fi for fi in fins}
    for ano in anos:
        meses = []
        for m in range(1, 13):
            chave = f"{ano:04d}-{m:02d}"
            if chave in rets_mes_ativo or chave in rets_mes_idx:
                a_pct = _pct(rets_mes_ativo[chave]) if chave in rets_mes_ativo else None
                b_pct = _pct(rets_mes_idx[chave]) if chave in rets_mes_idx else None
                meses.append({"mes": m, "rotulo": _MESES[m - 1], "ativo_pct": a_pct, "indice_pct": b_pct,
                              "dif_pct": _r(a_pct - b_pct) if a_pct is not None and b_pct is not None else None})
            else:
                meses.append({"mes": m, "rotulo": _MESES[m - 1], "ativo_pct": None, "indice_pct": None, "dif_pct": None})
        fi_ano = fim_por_ano.get(ano)
        ano_pct = acum_pct = ano_idx = acum_idx = None
        if fi_ano is not None:
            acum_pct = _pct(total[fi_ano] / total[0] - 1.0)
            fim_idx = _nivel(sel, datas[fi_ano])
            if datas[0] in sel["idx"] and fim_idx:   # só compara acumulados que partem do mesmo dia
                acum_idx = _pct(fim_idx / sel["idx"][datas[0]] - 1.0)
            if ano - 1 in fim_por_ano:
                pa = fim_por_ano[ano - 1]
                ano_pct = _pct(total[fi_ano] / total[pa] - 1.0)
                if fim_idx and _nivel(sel, datas[pa]):
                    ano_idx = _pct(fim_idx / _nivel(sel, datas[pa]) - 1.0)
        mapa.append({"ano": ano, "meses": meses, "ano_pct": ano_pct, "indice_ano_pct": ano_idx,
                     "acumulado_pct": acum_pct, "indice_acumulado_pct": acum_idx})

    return {
        "ok": True,
        "ticker": tk,
        "indice": ind,
        "indice_rotulo": benchmarks.CATALOGO[ind][0],
        "periodo": {
            "solicitado_desde": ini_req.isoformat(), "solicitado_ate": fim_req.isoformat(),
            "inicio": datas[0], "fim": datas[-1], "total_desde": total_desde.isoformat(),
            "preco_inicio": preco_datas[0], "preco_fim": preco_datas[-1],
            "pregoes_total": len(datas), "pregoes_preco": len(preco_datas),
            "dias_corridos": (_data(datas[-1]) - _data(datas[0])).days,
            "meses": len(fins),
        },
        "fonte": p.get("fonte") or "memória local da bolsa",
        "lacunas": lacunas,
        "preco": {"inicio": preco_datas[0], "fim": preco_datas[-1],
                  "retorno_comparavel_pct": _pct(c_all[j_tot - 1] / c_all[i_tot] - 1.0),
                  "preco_inicial": _r(preco[0], 4), "preco_final": _r(preco[-1], 4),
                  "retorno_pct": _pct(preco[-1] / preco[0] - 1.0),
                  "cagr_pct": _cagr_calendario(preco_datas, preco),
                  "volatilidade_anualizada_pct": _resumo(preco_datas, preco, rf_para(preco_datas[0], preco_datas[-1]))["volatilidade_anualizada_pct"]},
        "total": bloco_ativo,
        "valor_1000": _r(1000.0 * total[-1] / total[0]),
        "real": real_bloco,
        "comparativo": comparativo,
        "janelas_moveis": janelas,
        "vitorias_mensais": vit_mes,
        "correlacao": correl,
        "matriz": {"nomes": [n for n, _ in por_serie], "valores": matriz},
        "diaria": diaria, "extras": series_extras,
        "mapa_mensal": mapa,
        "metodologia": [
            "A rentabilidade total considera reinvestimento na data ex e começa quando há cobertura dos proventos.",
            "Janelas móveis: início em fim de mês, fim no primeiro pregão na data-irmã de 1/3/5/10/15 anos (tolerância de 10 dias).",
            "Sharpe/Sortino usam o CDI acumulado na mesma janela como taxa livre de risco; sem CDI local, 0% (avisado em lacunas).",
            "Ulcer = raiz da média dos quadrados do desvio da cotação total em relação ao pico anterior (em %).",
            "Correlação diária usa rentabilidades de pregão; com IPCA só a mensal vale (o índice é mensal).",
            "Nenhum pregão é preenchido: benchmark sem cobertura aparece como indisponível, com o motivo.",
            "Rentabilidade real desconta o IPCA e vai até o último mês publicado. Melhor e pior ano consideram só anos completos.",
            "Matriz de correlação: rentabilidades mensais, com pelo menos 6 meses em comum.",
        ],
    }
