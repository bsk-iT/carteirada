"""Orçamento pessoal do mês: renda, categorias com porcentagem (50/30/20 de saída) e despesas.

Cada mês guarda a própria divisão em porcentagem (`orc_alocacao`): mudar as categorias num mês não reescreve os meses
que já passaram. Mês novo herda a renda base e a divisão do mês anterior mais recente.
"""
from __future__ import annotations

from datetime import date

from db import agora_iso, conectar

PADRAO = (("Despesas fixas", 50.0), ("Lazer", 30.0), ("Investimento", 20.0))


class _Recusa(Exception):
    """Levantada dentro do `with conectar`: o sqlite desfaz o que a função já tinha feito (inclusive criar o mês)."""


def _tabelas(conn) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS orc_categorias (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, pct REAL NOT NULL DEFAULT 0,
            ordem INTEGER NOT NULL DEFAULT 0, arquivada INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orc_meses (mes TEXT PRIMARY KEY, renda_base REAL NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orc_alocacao (mes TEXT NOT NULL, categoria_id INTEGER NOT NULL, pct REAL NOT NULL, PRIMARY KEY (mes, categoria_id));
        CREATE TABLE IF NOT EXISTS orc_rendas (id INTEGER PRIMARY KEY AUTOINCREMENT, mes TEXT NOT NULL, data TEXT NOT NULL, descricao TEXT NOT NULL,
            valor REAL NOT NULL, criado_em TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orc_despesas (id INTEGER PRIMARY KEY AUTOINCREMENT, mes TEXT NOT NULL, data TEXT NOT NULL, categoria_id INTEGER NOT NULL,
            valor REAL NOT NULL, descricao TEXT NOT NULL, criado_em TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS orc_despesas_mes ON orc_despesas (mes);
        CREATE TABLE IF NOT EXISTS orc_inicial (categoria_id INTEGER PRIMARY KEY, pct REAL NOT NULL);
    """)
    if not conn.execute("SELECT 1 FROM orc_categorias LIMIT 1").fetchone():
        for i, (n, p) in enumerate(PADRAO):
            cid = conn.execute("INSERT INTO orc_categorias (nome, pct, ordem) VALUES (?, ?, ?)", (n, p, i)).lastrowid
            conn.execute("INSERT INTO orc_inicial (categoria_id, pct) VALUES (?, ?)", (cid, p))
    elif not conn.execute("SELECT 1 FROM orc_inicial LIMIT 1").fetchone():   # orçamento criado antes desta tabela: fixa a divisão de agora
        conn.execute("INSERT INTO orc_inicial (categoria_id, pct) SELECT id, pct FROM orc_categorias WHERE arquivada = 0")


def _mes(m: str | None) -> str | None:
    import re
    m = (m or "").strip()[:7] or date.today().isoformat()[:7]
    if not re.fullmatch(r"\d{4}-\d{2}", m):
        return None
    try:
        return date.fromisoformat(m + "-01").isoformat()[:7]
    except ValueError:
        return None


def _dia(d: str) -> str | None:
    try:   # isoformat: "20250401" também é aceito pelo fromisoformat e precisa virar 2025-04-01
        return date.fromisoformat((d or "").strip()[:10]).isoformat()
    except ValueError:
        return None


def _valor(v) -> float:
    from dividendos import numero_digitado
    return round(numero_digitado(v), 2)


def _garantir_mes(conn, mes: str) -> None:
    """Mês novo herda a renda base e a divisão do mês anterior mais recente. Sem mês anterior (o primeiro, ou um mês
    antes de todos), começa na divisão inicial, que não muda: editar março não reescreve um fevereiro aberto depois."""
    if conn.execute("SELECT 1 FROM orc_meses WHERE mes = ?", (mes,)).fetchone():
        return
    ant = conn.execute("SELECT mes, renda_base FROM orc_meses WHERE mes < ? ORDER BY mes DESC LIMIT 1", (mes,)).fetchone()
    conn.execute("INSERT INTO orc_meses (mes, renda_base) VALUES (?, ?)", (mes, float(ant["renda_base"]) if ant else 0.0))
    if ant:
        # copia a divisão do mês anterior como ela era: categoria arquivada depois continua valendo nos meses de antes
        conn.execute("INSERT INTO orc_alocacao (mes, categoria_id, pct) SELECT ?, categoria_id, pct FROM orc_alocacao WHERE mes = ?", (mes, ant["mes"]))
    else:
        conn.execute("INSERT INTO orc_alocacao (mes, categoria_id, pct) SELECT ?, categoria_id, pct FROM orc_inicial", (mes,))


def mes(m: str | None = None, db_path: str | None = None) -> dict:
    mm = _mes(m)
    if not mm:
        return {"ok": False, "erro": "Mês inválido."}
    with conectar(db_path) as conn:
        _tabelas(conn)
        _garantir_mes(conn, mm)
        base = float(conn.execute("SELECT renda_base FROM orc_meses WHERE mes = ?", (mm,)).fetchone()[0])
        rendas = [dict(r) for r in conn.execute("SELECT id, data, descricao, valor FROM orc_rendas WHERE mes = ? ORDER BY data, id", (mm,))]
        cats = [dict(r) for r in conn.execute(
            "SELECT c.id, c.nome, a.pct, COALESCE((SELECT SUM(valor) FROM orc_despesas d WHERE d.mes = ? AND d.categoria_id = c.id), 0) AS gasto "
            "FROM orc_alocacao a JOIN orc_categorias c ON c.id = a.categoria_id WHERE a.mes = ? ORDER BY c.ordem, c.id", (mm, mm))]
        despesas = [dict(r) for r in conn.execute(
            "SELECT d.id, d.data, d.valor, d.descricao, d.categoria_id, c.nome AS categoria FROM orc_despesas d "
            "LEFT JOIN orc_categorias c ON c.id = d.categoria_id WHERE d.mes = ? ORDER BY d.data DESC, d.id DESC", (mm,))]
    renda = round(base + sum(r["valor"] for r in rendas), 2)
    for c in cats:
        c["limite"] = round(renda * c["pct"] / 100, 2)
        c["gasto"] = round(c["gasto"], 2)
        c["saldo"] = round(c["limite"] - c["gasto"], 2)
    gasto = round(sum(d["valor"] for d in despesas), 2)
    return {"ok": True, "mes": mm, "renda_base": base, "rendas": rendas, "renda": renda, "gasto": gasto, "sobra": round(renda - gasto, 2),
            "pct_total": round(sum(c["pct"] for c in cats), 2), "categorias": cats, "despesas": despesas}


def salvar_renda(m: str, renda_base, db_path: str | None = None) -> dict:
    mm = _mes(m)
    try:
        v = _valor(renda_base)
    except ValueError:
        return {"ok": False, "erro": "A renda precisa ser um valor em reais, como 5.000,00."}
    if not mm or v < 0:
        return {"ok": False, "erro": "Informe o mês e uma renda que não seja negativa."}
    with conectar(db_path) as conn:
        _tabelas(conn)
        _garantir_mes(conn, mm)
        conn.execute("UPDATE orc_meses SET renda_base = ? WHERE mes = ?", (v, mm))
    return {"ok": True, "mes": mm, "renda_base": v}


def lancar_renda_extra(data: str, descricao: str, valor, db_path: str | None = None) -> dict:
    d, t = _dia(data), (descricao or "").strip()
    try:
        v = _valor(valor)
    except ValueError:
        return {"ok": False, "erro": "O valor precisa ser em reais, como 350,00."}
    if not d or not t or v <= 0:
        return {"ok": False, "erro": "Informe data, descrição e um valor maior que zero."}
    with conectar(db_path) as conn:
        _tabelas(conn)
        _garantir_mes(conn, d[:7])
        cur = conn.execute("INSERT INTO orc_rendas (mes, data, descricao, valor, criado_em) VALUES (?, ?, ?, ?, ?)", (d[:7], d, t, v, agora_iso()))
    return {"ok": True, "id": cur.lastrowid, "mes": d[:7]}


def lancar_despesa(data: str, valor, categoria_id, descricao: str, db_path: str | None = None) -> dict:
    d, t = _dia(data), (descricao or "").strip()
    try:
        v, cid = _valor(valor), int(categoria_id)
    except (ValueError, TypeError):
        return {"ok": False, "erro": "Informe o valor em reais e a categoria."}
    if not d or not t or v <= 0:
        return {"ok": False, "erro": "Informe data, descrição e um valor maior que zero."}
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            _garantir_mes(conn, d[:7])
            if not conn.execute("SELECT 1 FROM orc_alocacao WHERE mes = ? AND categoria_id = ?", (d[:7], cid)).fetchone():
                raise _Recusa("Essa categoria não faz parte do orçamento desse mês.")
            cur = conn.execute("INSERT INTO orc_despesas (mes, data, categoria_id, valor, descricao, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                               (d[:7], d, cid, v, t, agora_iso()))
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, "id": cur.lastrowid, "mes": d[:7]}


def apagar(tabela: str, item_id: int, db_path: str | None = None) -> dict:
    t = {"despesa": "orc_despesas", "renda": "orc_rendas"}.get(tabela)
    if not t:
        return {"ok": False, "erro": "Item inválido."}
    with conectar(db_path) as conn:
        _tabelas(conn)
        n = conn.execute(f"DELETE FROM {t} WHERE id = ?", (int(item_id),)).rowcount
    return {"ok": bool(n)} if n else {"ok": False, "erro": "Não encontrei esse lançamento."}


def salvar_categorias(m: str, categorias: list, db_path: str | None = None) -> dict:
    """A divisão do mês: [{id?, nome, pct}]. Categoria nova é criada; a que saiu da lista sai deste mês e dos próximos
    (fica arquivada se tiver despesas em outros meses). A soma não pode passar de 100%."""
    mm = _mes(m)
    if not mm:
        return {"ok": False, "erro": "Mês inválido."}
    linhas = []
    for c in categorias or []:
        nome = str(c.get("nome") or "").strip()
        try:
            pct = round(float(str(c.get("pct") or 0).replace(",", ".")), 2)
        except ValueError:
            return {"ok": False, "erro": f"{nome or 'Categoria'}: a porcentagem precisa ser um número."}
        if not nome:
            return {"ok": False, "erro": "Toda categoria precisa de um nome."}
        if not 0 <= pct <= 100:
            return {"ok": False, "erro": f"{nome}: a porcentagem vai de 0 a 100."}
        cid = c.get("id")
        linhas.append((int(str(cid)) if str(cid or "").strip().isdigit() else None, nome[:60], pct))   # "01" e 1 são a mesma categoria
    if not linhas:
        return {"ok": False, "erro": "O orçamento precisa de pelo menos uma categoria."}
    if len({n.lower() for _, n, _ in linhas}) != len(linhas):
        return {"ok": False, "erro": "Há duas categorias com o mesmo nome."}
    ids = [cid for cid, _, _ in linhas if cid is not None]
    if len(set(ids)) != len(ids):
        return {"ok": False, "erro": "A mesma categoria apareceu duas vezes. Abra Categorias de novo."}
    soma = round(sum(p for _, _, p in linhas), 2)
    if soma > 100:
        return {"ok": False, "erro": f"As porcentagens somam {str(soma).replace('.', ',')}%: o máximo é 100%."}
    try:
        with conectar(db_path) as conn:
            _salvar_categorias(conn, mm, linhas)
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, "mes": mm, "pct_total": soma}


def _salvar_categorias(conn, mm: str, linhas: list) -> None:
    _tabelas(conn)
    _garantir_mes(conn, mm)
    antes = {r[0] for r in conn.execute("SELECT categoria_id FROM orc_alocacao WHERE mes = ?", (mm,))}
    saem = antes - {int(cid) for cid, _, _ in linhas if str(cid or "").isdigit()}
    for cid in saem:
        if conn.execute("SELECT 1 FROM orc_despesas WHERE mes >= ? AND categoria_id = ?", (mm, cid)).fetchone():   # sai deste mês e dos próximos
            raise _Recusa("Uma categoria que saiu da lista tem despesas neste mês ou nos próximos. Apague ou mude essas despesas antes.")
    ficam = set()
    for ordem, (cid, nome, pct) in enumerate(linhas):
        if str(cid or "").isdigit() and conn.execute("SELECT 1 FROM orc_categorias WHERE id = ?", (int(cid),)).fetchone():
            cid = int(cid)
            conn.execute("UPDATE orc_categorias SET nome = ?, pct = ?, ordem = ?, arquivada = 0 WHERE id = ?", (nome, pct, ordem, cid))
        else:
            cid = conn.execute("INSERT INTO orc_categorias (nome, pct, ordem) VALUES (?, ?, ?)", (nome, pct, ordem)).lastrowid
        conn.execute("INSERT INTO orc_alocacao (mes, categoria_id, pct) VALUES (?, ?, ?) ON CONFLICT(mes, categoria_id) DO UPDATE SET pct = excluded.pct",
                     (mm, cid, pct))
        ficam.add(cid)
    for cid in antes - ficam:
        conn.execute("DELETE FROM orc_alocacao WHERE categoria_id = ? AND mes >= ?", (cid, mm))
        conn.execute("UPDATE orc_categorias SET arquivada = 1 WHERE id = ?", (cid,))
