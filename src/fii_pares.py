"""Concorrentes de um FII: fundos do mesmo tipo e segmento, com os números que valem para cota de fundo.

P/L, ROE e ROIC ficam de fora: são medidas de lucro de empresa. Patrimônio, cotas e cotistas vêm do informe mensal
da CVM; preço, volume e rendimentos, da memória local da B3. Nada aqui vai à rede.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import median

import bolsa_ajuste
import bolsa_historica as bh
import fii_cvm

MAXIMO = 15
MINIMO = 4
DIAS_VOLUME = 30


def _iso(d: int) -> str:
    return f"{d // 10000:04d}-{d // 100 % 100:02d}-{d % 100:02d}"


def _linha(conn, tk: str, reg: dict, negocio: dict) -> dict:
    preco, vp = negocio["preco"], reg.get("vp_cota")
    try:
        r = bolsa_ajuste.renda_por_ano(tk, conn)
    except Exception:
        r = {}
    pago = r.get("dpa_12m") if r.get("ok") else None
    return {"ticker": tk, "nome": reg.get("nome"), "classificacao": reg["classificacao"]["rotulo"], "gestao": reg.get("gestao"),
            "preco": preco, "pvp": round(preco / vp, 3) if vp and vp > 0 else None,
            "dy_pct": round(pago / preco * 100, 2) if pago else None,
            "patrimonio": reg.get("patrimonio"), "cotistas": reg.get("cotistas"),
            "volume_dia": negocio["volume_dia"], "informe": reg.get("data")}


def pares(ticker: str) -> dict:
    tk = (ticker or "").strip().upper()
    conn = bh.conectar()
    try:
        ultimo = conn.execute("SELECT MAX(data) FROM calendario").fetchone()[0]
        if not ultimo:
            return {"ok": False, "erro": "A memória da bolsa está vazia. Sincronize a B3 em Mercado."}
        d0 = date(ultimo // 10000, ultimo // 100 % 100, ultimo % 100) - timedelta(days=DIAS_VOLUME)
        desde = int(d0.strftime("%Y%m%d"))
        pregoes = conn.execute("SELECT COUNT(*) FROM calendario WHERE data > ?", (desde,)).fetchone()[0]
        fundos = {}
        for t, isin in conn.execute("SELECT ticker, isin FROM ticker_isin WHERE ultimo > ? ORDER BY ultimo", (desde,)):
            regs = fii_cvm.registros(t, isin, baixar=t == tk)
            if regs and regs[-1]["tipo"] == "FII" and regs[-1].get("classificacao"):
                fundos[t] = regs[-1]
        if tk not in fundos:
            return {"ok": False, "erro": f"Não há informe recente da CVM que diga o tipo de {tk}, então não dá para escolher concorrentes."}
        eu = fundos[tk]["classificacao"]
        chave = "subtipo" if eu["tipo"] == "Papel" else "segmento"
        mesmo_tipo = [t for t, r in fundos.items() if t != tk and r["classificacao"]["tipo"] == eu["tipo"]]
        iguais = [t for t in mesmo_tipo if eu[chave] and fundos[t]["classificacao"][chave] == eu[chave]]
        amplo = len(iguais) < MINIMO
        negocios = {}
        for t in {tk, *(mesmo_tipo if amplo else iguais)}:
            # volume dividido por todos os pregões do período: dia sem negócio conta como zero
            v = conn.execute("SELECT SUM(volume), MAX(data) FROM pregao WHERE ticker = ? AND data > ?", (t, desde)).fetchone()
            if v[1]:
                p = conn.execute("SELECT fechamento FROM pregao WHERE ticker = ? AND data = ?", (t, v[1])).fetchone()[0]
                negocios[t] = {"preco": p, "volume_dia": round((v[0] or 0) / pregoes, 2)}
        if tk not in negocios:
            return {"ok": False, "erro": f"{tk} não teve negócio nos últimos {DIAS_VOLUME} dias."}
        escolhidos = sorted((t for t in negocios if t != tk), key=lambda t: -negocios[t]["volume_dia"])
        linhas = [_linha(conn, t, fundos[t], negocios[t]) for t in [tk, *escolhidos]]
    finally:
        conn.close()
    medianas = {}  # do grupo inteiro; a lista na tela é que para nos mais negociados
    for k in ("pvp", "dy_pct", "patrimonio", "cotistas", "volume_dia"):
        vals = [x[k] for x in linhas[1:] if x[k] is not None]
        medianas[k] = round(median(vals), 3) if vals else None
    return {"ok": True, "ticker": tk, "classificacao": eu, "amplo": amplo, "grupo": eu["tipo"] if amplo else f"{eu['tipo']} · {eu[chave]}",
            "total": len(escolhidos), "fundos": linhas[:MAXIMO + 1], "medianas": medianas, "pregao": _iso(ultimo), "dias_volume": DIAS_VOLUME}
