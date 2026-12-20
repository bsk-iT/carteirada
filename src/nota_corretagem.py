"""Nota de corretagem: as taxas totais de uma nota divididas entre as compras e vendas daquele pregão.

O extrato da B3 não traz taxas. A nota da corretora traz um total só (corretagem, emolumentos, liquidação) para
todas as operações do dia. Aqui a pessoa informa esse total uma vez e cada linha recebe a sua parte, proporcional ao
valor da operação. As linhas que faltam no livro entram junto, com a parte delas já calculada.
"""
from __future__ import annotations

import math
from datetime import date

from db import conectar


def ratear(valores: list[float], taxas: float) -> list[float]:
    """Parte de cada linha em reais: valor da linha ÷ valor total × taxas, truncado no centavo. Os centavos que
    sobram do truncamento vão para a linha de maior valor, para a soma bater exatamente com a nota."""
    total_c = round(float(taxas) * 100)
    base = [max(0.0, float(v)) for v in valores]
    soma = sum(base)
    if not base or soma <= 0 or total_c <= 0:
        return [0.0] * len(base)
    partes = [math.floor(v * total_c / soma + 1e-9) for v in base]
    partes[max(range(len(base)), key=lambda i: base[i])] += total_c - sum(partes)
    return [p / 100 for p in partes]


def _dia(data: str) -> str | None:
    d = (data or "").strip()[:10]
    try:
        date.fromisoformat(d)
    except ValueError:
        return None
    return d


def operacoes_do_dia(data: str, corretora: str = "", db_path: str | None = None) -> dict:
    """Compras e vendas já lançadas no pregão. Com corretora, só as dela e as que ainda estão sem corretora."""
    from dividendos import _nome_corretora, corretoras_usadas
    d = _dia(data)
    if not d:
        return {"ok": False, "erro": "Informe a data do pregão."}
    nome = _nome_corretora(corretora) if (corretora or "").strip() else ""
    sql = ("SELECT id, ticker, tipo, quantidade, preco_unitario, COALESCE(custos, 0) AS custos, COALESCE(instituicao, '') AS instituicao "
           "FROM movimentacoes WHERE data = ? AND tipo IN ('compra', 'venda')")
    args: list = [d]
    if nome:
        sql += " AND (instituicao = ? OR COALESCE(instituicao, '') = '')"
        args.append(nome)
    with conectar(db_path) as conn:
        linhas = [dict(r) for r in conn.execute(sql + " ORDER BY id", args)]
    for m in linhas:
        m["valor"] = round(float(m["quantidade"]) * float(m["preco_unitario"]), 2)
        m["sem_corretora"] = not m["instituicao"]
    return {"ok": True, "data": d, "corretora": nome, "operacoes": linhas, "corretoras": corretoras_usadas(db_path=db_path),
            "pendentes": pregoes_sem_custo(db_path=db_path)}


def pregoes_sem_custo(limite: int = 8, db_path: str | None = None) -> list[dict]:
    """Os pregões mais recentes com compra ou venda ainda sem custo: atalhos para a pessoa achar a nota certa."""
    with conectar(db_path) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT data, COALESCE(instituicao, '') AS corretora, COUNT(*) AS operacoes FROM movimentacoes "
            "WHERE tipo IN ('compra', 'venda') AND COALESCE(custos, 0) = 0 AND COALESCE(observacao, '') NOT LIKE 'posição inicial%' "
            "GROUP BY data, COALESCE(instituicao, '') ORDER BY data DESC LIMIT ?", (int(limite),))]


def _linha_nova(x: dict) -> dict | str:
    from dividendos import _numero
    tk = str(x.get("ticker") or "").strip().upper()
    tipo = str(x.get("tipo") or "").strip().lower()
    if tipo not in ("compra", "venda"):
        return "Cada linha nova precisa ser compra ou venda."
    if not tk:
        return "Informe o código do ativo em cada linha nova."
    try:
        q, px = _numero(x.get("quantidade")), _numero(x.get("preco"))
    except ValueError:
        return f"{tk}: quantidade e preço precisam ser números."
    if q <= 0 or px <= 0:
        return f"{tk}: quantidade e preço precisam ser maiores que zero."
    return {"ticker": tk, "tipo": tipo, "quantidade": q, "preco": px, "valor": round(q * px, 2)}


def salvar(data: str, corretora: str = "", taxas=0, existentes=None, novas=None, simular: bool = False,
           liquido=None, db_path: str | None = None) -> dict:
    """Divide as taxas da nota entre as operações marcadas e as linhas novas. `simular` devolve a conta sem gravar.
    Grava tudo ou nada: se uma linha nova não entra (venda acima da posição, por exemplo), as que já entraram saem."""
    from dividendos import _nome_corretora, _numero
    import lancamentos as L
    d = _dia(data)
    if not d:
        return {"ok": False, "erro": "Informe a data do pregão."}
    if d > date.today().isoformat():
        return {"ok": False, "erro": "A data não pode ser no futuro."}
    try:
        t = round(_numero(taxas), 2) if taxas not in (None, "") else 0.0
    except ValueError:
        return {"ok": False, "erro": "As taxas da nota precisam ser um valor em reais, como 12,47."}
    if t < 0:
        return {"ok": False, "erro": "As taxas da nota não podem ser negativas."}
    nome = _nome_corretora(corretora) if (corretora or "").strip() else ""

    ids = []
    for i in existentes or []:
        try:
            ids.append(int(i))
        except (TypeError, ValueError):
            return {"ok": False, "erro": "Operação inválida na nota."}
    with conectar(db_path) as conn:
        velhas = [dict(r) for r in conn.execute(
            f"SELECT id, ticker, tipo, quantidade, preco_unitario, data, COALESCE(custos, 0) AS custos, COALESCE(instituicao, '') AS instituicao "
            f"FROM movimentacoes WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})", ids)]
    if len(velhas) != len(set(ids)):
        return {"ok": False, "erro": "Alguma operação da nota não existe mais. Abra a nota de novo."}
    for m in velhas:
        if m["data"] != d or m["tipo"] not in ("compra", "venda"):
            return {"ok": False, "erro": f"{m['ticker']}: só entram compras e vendas do mesmo pregão da nota."}
        if nome and m["instituicao"] and m["instituicao"] != nome:
            return {"ok": False, "erro": f"{m['ticker']}: essa operação é da corretora {m['instituicao']}, não de {nome}."}
        m["valor"] = round(float(m["quantidade"]) * float(m["preco_unitario"]), 2)
    novos = []
    for x in novas or []:
        ln = _linha_nova(x)
        if isinstance(ln, str):
            return {"ok": False, "erro": ln}
        novos.append(ln)
    if not velhas and not novos:
        return {"ok": False, "erro": "Marque ou acrescente pelo menos uma operação da nota."}

    partes = ratear([m["valor"] for m in velhas] + [n["valor"] for n in novos], t)
    for m, c in zip(velhas, partes):
        m["custo_novo"] = c
    for n, c in zip(novos, partes[len(velhas):]):
        n["custo_novo"] = c
    vendas = sum(x["valor"] for x in velhas + novos if x["tipo"] == "venda")
    compras = sum(x["valor"] for x in velhas + novos if x["tipo"] == "compra")
    out = {"ok": True, "data": d, "corretora": nome, "taxas": t, "existentes": velhas, "novas": novos,
           "vendas": round(vendas, 2), "compras": round(compras, 2), "liquido_calculado": round(vendas - compras - t, 2)}
    if liquido not in (None, ""):
        try:
            out["diferenca_liquido"] = round(_numero(liquido) - out["liquido_calculado"], 2)
        except ValueError:
            return {"ok": False, "erro": "O líquido da nota precisa ser um valor em reais, como -1.234,56."}
    if simular:
        return out

    with conectar(db_path) as conn:
        antes = conn.execute("SELECT COALESCE(MAX(id), 0) FROM movimentacoes").fetchone()[0]
    # compras antes das vendas: no day trade a venda conta com o que foi comprado no mesmo pregão
    for n in sorted(novos, key=lambda x: x["tipo"] != "compra"):
        r = L.lancar(n["ticker"], n["tipo"], d, n["quantidade"], n["preco"], db_path=db_path, corretora=nome, custos=n["custo_novo"])
        if not r.get("ok"):
            # lancar também pode ter gravado a posição inicial do papel: sai tudo o que entrou depois de `antes`
            with conectar(db_path) as conn:
                entrou = [x[0] for x in conn.execute("SELECT id FROM movimentacoes WHERE id > ? ORDER BY id DESC", (antes,))]
            for mid in entrou:
                L.apagar(mid, db_path=db_path)
            return {"ok": False, "erro": f"{n['ticker']}: {r.get('erro') or 'não deu para lançar.'} Nada da nota foi gravado."}
        n["id"] = r["id"]
    with conectar(db_path) as conn:
        for m in velhas:
            conn.execute("UPDATE movimentacoes SET custos = ?, instituicao = CASE WHEN COALESCE(instituicao, '') = '' THEN ? ELSE instituicao END "
                         "WHERE id = ?", (m["custo_novo"], nome, m["id"]))
    L._invalidar()
    out["corretora_preenchida"] = sum(1 for m in velhas if nome and not m["instituicao"])
    return out
