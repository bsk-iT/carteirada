"""Eventos corporativos lançados à mão, para o que o extrato da B3 não trouxe.

- incorporação ou troca de ticker: sai um papel, entra outro no mesmo dia; o custo passa inteiro de um para o outro
  (as mesmas linhas incorporacao_saida/incorporacao_entrada que o extrato de Movimentação gera);
- amortização: o fundo devolveu capital; o custo das cotas cai pelo valor por cota (a memória da bolsa deixa de
  sintetizar a amortização do mesmo dia, porque o livro já tem);
- resgate: o fundo foi liquidado e pagou as cotas; entra como venda, como o extrato faz;
- anotação: só um registro na linha do tempo do ativo (troca de gestora, mudança de nome). Não muda nada.
"""
from __future__ import annotations

from datetime import date, timedelta

from db import agora_iso, conectar


def _dia(data: str) -> str | None:
    try:   # isoformat: "20250401" também é aceito pelo fromisoformat e precisa virar 2025-04-01
        d = date.fromisoformat((data or "").strip()[:10]).isoformat()
    except ValueError:
        return None
    return d if d <= date.today().isoformat() else None


def _numero(v, nome: str) -> float:
    from dividendos import numero_digitado as n
    try:
        return n(v)
    except ValueError:
        raise ValueError(f"{nome} precisa ser um número.")


def _br(d: str) -> str:
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}"


def incorporar(antigo: str, novo: str, data: str, qtd_saida, qtd_entrada, observacao: str = "", db_path: str | None = None) -> dict:
    from dividendos import registrar_movimentacao
    import lancamentos as L
    a, b = (antigo or "").strip().upper(), (novo or "").strip().upper()
    d = _dia(data)
    if not a or not b:
        return {"ok": False, "erro": "Informe o código antigo e o novo."}
    if a == b:
        return {"ok": False, "erro": "O código novo precisa ser diferente do antigo."}
    if not d:
        return {"ok": False, "erro": "Informe a data do evento (não pode ser no futuro)."}
    try:
        sai, entra = _numero(qtd_saida, "A quantidade que saiu"), _numero(qtd_entrada, "A quantidade que entrou")
    except ValueError as ex:
        return {"ok": False, "erro": str(ex)}
    if sai <= 0 or entra <= 0:
        return {"ok": False, "erro": "As duas quantidades precisam ser maiores que zero."}
    # a conta do imposto aplica a incorporação antes das compras e vendas do mesmo dia: vale o que havia na véspera
    vespera = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
    tinha = L._posicao_livro(a, vespera)["qtd"]
    if sai - tinha > 1e-6:
        return {"ok": False, "erro": f"Na véspera de {_br(d)} o livro tinha {L._num(tinha)} de {a}. Não dá para sair {L._num(sai)}."
                                     " A incorporação conta antes das compras do próprio dia; lance antes as compras desse papel, ou importe o extrato."}
    with conectar(db_path) as conn:
        # o imposto junta o custo de todas as saídas do dia e divide entre as entradas: duas conversões no mesmo dia se misturariam
        if conn.execute("SELECT 1 FROM movimentacoes WHERE data = ? AND tipo IN ('incorporacao_saida', 'incorporacao_entrada')", (d,)).fetchone():
            return {"ok": False, "erro": f"Já existe uma incorporação em {_br(d)}. Só dá para registrar uma por dia; apague a outra antes, se for o caso."}
    obs = (observacao or "").strip() or f"{a} → {b}"
    r1 = registrar_movimentacao(a, d, "incorporacao_saida", sai, 0, observacao=obs, db_path=db_path)
    if not r1.get("ok"):
        return r1
    r2 = registrar_movimentacao(b, d, "incorporacao_entrada", entra, 0, observacao=obs, db_path=db_path)
    if not r2.get("ok"):
        from dividendos import excluir_movimentacao
        excluir_movimentacao(r1["id"], db_path=db_path)
        return r2
    pa, pb = L.sincronizar_posicao(a, db_path=db_path), L.sincronizar_posicao(b, db_path=db_path)
    L._invalidar()
    return {"ok": True, "tipo": "incorporacao", "ids": [r1["id"], r2["id"]], "antigo": a, "novo": b, "posicao_antigo": pa, "posicao_novo": pb}


def amortizar(ticker: str, data: str, valor_por_cota, observacao: str = "", db_path: str | None = None) -> dict:
    from dividendos import registrar_movimentacao
    import lancamentos as L
    tk, d = (ticker or "").strip().upper(), _dia(data)
    if not tk:
        return {"ok": False, "erro": "Informe o código do fundo."}
    if not d:
        return {"ok": False, "erro": "Informe a data ex da amortização (não pode ser no futuro)."}
    try:
        v = _numero(valor_por_cota, "O valor por cota")
    except ValueError as ex:
        return {"ok": False, "erro": str(ex)}
    if v <= 0:
        return {"ok": False, "erro": "O valor por cota precisa ser maior que zero."}
    if L._posicao_livro(tk, d)["qtd"] <= 1e-9:
        return {"ok": False, "erro": f"Em {_br(d)} o livro não tinha cotas de {tk}: a amortização não teria para quem pagar."}
    r = registrar_movimentacao(tk, d, "amortizacao", 0, v, observacao=(observacao or "").strip(), db_path=db_path)
    if not r.get("ok"):
        return r
    pos = L.sincronizar_posicao(tk, db_path=db_path)
    L._invalidar()
    return {"ok": True, "tipo": "amortizacao", "ids": [r["id"]], "ticker": tk, "posicao": pos}


def resgatar(ticker: str, data: str, quantidade, preco, observacao: str = "", db_path: str | None = None) -> dict:
    import lancamentos as L
    try:
        q, px = _numero(quantidade, "A quantidade"), _numero(preco, "O valor por cota")
    except ValueError as ex:
        return {"ok": False, "erro": str(ex)}
    r = L.lancar(ticker, "venda", data, q, px, db_path=db_path)
    if not r.get("ok"):
        return r
    with conectar(db_path) as conn:
        conn.execute("UPDATE movimentacoes SET observacao = ? WHERE id = ?", (("resgate: " + observacao.strip()) if (observacao or "").strip() else "resgate", r["id"]))
    return {**r, "tipo": "resgate", "ids": [r["id"]]}


def _tabela(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS anotacoes_ativo (id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT NOT NULL, "
                 "data TEXT NOT NULL, texto TEXT NOT NULL, criado_em TEXT NOT NULL)")


def anotar(ticker: str, data: str, texto: str, db_path: str | None = None) -> dict:
    tk, d, t = (ticker or "").strip().upper(), _dia(data), (texto or "").strip()
    if not tk:
        return {"ok": False, "erro": "Informe o código do ativo."}
    if not d:
        return {"ok": False, "erro": "Informe a data (não pode ser no futuro)."}
    if not t:
        return {"ok": False, "erro": "Escreva o que aconteceu."}
    if len(t) > 500:
        return {"ok": False, "erro": "A anotação passa de 500 caracteres."}
    with conectar(db_path) as conn:
        _tabela(conn)
        cur = conn.execute("INSERT INTO anotacoes_ativo (ticker, data, texto, criado_em) VALUES (?, ?, ?, ?)", (tk, d, t, agora_iso()))
    return {"ok": True, "tipo": "anotacao", "id": cur.lastrowid, "ticker": tk}


def anotacoes(ticker: str = "", db_path: str | None = None) -> list[dict]:
    with conectar(db_path) as conn:
        _tabela(conn)
        if (ticker or "").strip():
            rows = conn.execute("SELECT id, ticker, data, texto FROM anotacoes_ativo WHERE ticker = ? ORDER BY data DESC, id DESC",
                                (ticker.strip().upper(),))
        else:
            rows = conn.execute("SELECT id, ticker, data, texto FROM anotacoes_ativo ORDER BY data DESC, id DESC LIMIT 500")
        return [dict(r) for r in rows]


def apagar_anotacao(nota_id: int, db_path: str | None = None) -> dict:
    with conectar(db_path) as conn:
        _tabela(conn)
        n = conn.execute("DELETE FROM anotacoes_ativo WHERE id = ?", (int(nota_id),)).rowcount
    return {"ok": bool(n)} if n else {"ok": False, "erro": "Anotação não encontrada."}


def lancar(body: dict, db_path: str | None = None) -> dict:
    """Entrada única da tela: escolhe o evento pelo `tipo`."""
    tipo = str(body.get("tipo") or "").strip().lower()
    g = lambda k: body.get(k)
    if tipo == "incorporacao":
        return incorporar(str(g("ticker") or ""), str(g("ticker_novo") or ""), str(g("data") or ""), g("quantidade"), g("quantidade_nova"),
                          str(g("observacao") or ""), db_path=db_path)
    if tipo == "amortizacao":
        return amortizar(str(g("ticker") or ""), str(g("data") or ""), g("valor"), str(g("observacao") or ""), db_path=db_path)
    if tipo == "resgate":
        return resgatar(str(g("ticker") or ""), str(g("data") or ""), g("quantidade"), g("valor"), str(g("observacao") or ""), db_path=db_path)
    if tipo == "anotacao":
        return anotar(str(g("ticker") or ""), str(g("data") or ""), str(g("observacao") or ""), db_path=db_path)
    return {"ok": False, "erro": "Escolha o tipo de evento."}
