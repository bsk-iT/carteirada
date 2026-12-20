"""Orçamento pessoal do mês: renda, categorias com porcentagem (50/30/20 de saída) e despesas.

Cada mês guarda a própria divisão em porcentagem (`orc_alocacao`): mudar as categorias num mês não reescreve os meses
que já passaram. Mês novo herda a renda base e a divisão do mês anterior mais recente.
"""
from __future__ import annotations

import re
from datetime import date

from db import agora_iso, conectar

PADRAO = (("Despesas fixas", 50.0), ("Lazer", 30.0), ("Investimento", 20.0))


class _Recusa(Exception):
    """Levantada dentro do `with conectar`: o sqlite desfaz o que a função já tinha feito (inclusive criar o mês)."""


def _tabelas(conn, semente: bool = True) -> None:
    """Cria as tabelas do orçamento. `semente` grava as categorias 50/30/20 da primeira vez; a prévia do extrato não grava."""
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
        CREATE TABLE IF NOT EXISTS orc_regras (id INTEGER PRIMARY KEY AUTOINCREMENT, contem TEXT NOT NULL, categoria_id INTEGER NOT NULL,
            ordem INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orc_importados (hash TEXT PRIMARY KEY, tipo TEXT NOT NULL, item_id INTEGER NOT NULL, criado_em TEXT NOT NULL);
    """)
    if not semente:
        return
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
        regras = _regras(conn)
    renda = round(base + sum(r["valor"] for r in rendas), 2)
    for c in cats:
        c["limite"] = round(renda * c["pct"] / 100, 2)
        c["gasto"] = round(c["gasto"], 2)
        c["saldo"] = round(c["limite"] - c["gasto"], 2)
    gasto = round(sum(d["valor"] for d in despesas), 2)
    return {"ok": True, "mes": mm, "renda_base": base, "rendas": rendas, "renda": renda, "gasto": gasto, "sobra": round(renda - gasto, 2),
            "pct_total": round(sum(c["pct"] for c in cats), 2), "categorias": cats, "despesas": despesas, "regras": regras}


# ------------------------------------------------------------------ regras de categoria e importação do extrato
def _regras(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT r.id, r.contem, r.categoria_id, c.nome AS categoria FROM orc_regras r JOIN orc_categorias c ON c.id = r.categoria_id "
        "WHERE c.arquivada = 0 ORDER BY r.ordem, r.id")]


def _casa(regras: list[dict], descricao: str) -> int | None:
    """A primeira regra cujo texto aparece na descrição (sem diferenciar maiúsculas e acentos)."""
    from extrato_b3 import _norm
    d = _norm(descricao)
    return next((r["categoria_id"] for r in regras if _norm(r["contem"]) and _norm(r["contem"]) in d), None)


def salvar_regras(regras: list, db_path: str | None = None) -> dict:
    """Troca a lista inteira de regras: [{contem, categoria_id}], na ordem em que valem."""
    linhas = []
    for r in regras or []:
        t = str(r.get("contem") or "").strip()
        try:
            cid = int(r.get("categoria_id"))
        except (TypeError, ValueError):
            return {"ok": False, "erro": f"Escolha a categoria da regra \"{t or '?'}\"."}
        if len(t) < 2:
            return {"ok": False, "erro": "O texto de cada regra precisa ter pelo menos 2 letras."}
        linhas.append((t[:80], cid))
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            ativas = {r[0] for r in conn.execute("SELECT id FROM orc_categorias WHERE arquivada = 0")}
            if any(cid not in ativas for _, cid in linhas):
                raise _Recusa("Uma regra aponta para uma categoria que não existe mais.")
            conn.execute("DELETE FROM orc_regras")
            conn.executemany("INSERT INTO orc_regras (contem, categoria_id, ordem) VALUES (?, ?, ?)", [(t, c, i) for i, (t, c) in enumerate(linhas)])
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, "regras": len(linhas)}


def ler_extrato(arquivo_b64: str, db_path: str | None = None) -> dict:
    """Prévia do extrato: cada linha com a categoria que a regra sugere e se já foi importada antes. Não grava lançamento
    (só garante que as tabelas do orçamento existem)."""
    import extrato_banco
    try:
        linhas = extrato_banco.ler_base64(arquivo_b64)
    except ValueError as ex:
        return {"ok": False, "erro": str(ex)}
    with conectar(db_path) as conn:
        _tabelas(conn, semente=False)
        regras = _regras(conn)
        ja = {r[0] for r in conn.execute(f"SELECT hash FROM orc_importados WHERE hash IN ({','.join('?' * len(linhas))})", [x["hash"] for x in linhas])}
    for x in linhas:
        x["ja_importada"] = x["hash"] in ja
        x["categoria_id"] = _casa(regras, x["descricao"]) if x["valor"] < 0 else None
    linhas.sort(key=lambda x: x["data"], reverse=True)
    return {"ok": True, "linhas": linhas}


def importar(linhas: list, db_path: str | None = None) -> dict:
    """Grava as linhas escolhidas na prévia: saída vira despesa na categoria escolhida, entrada vira renda extra.
    Tudo ou nada; linha já importada antes é pulada."""
    itens = []
    for x in linhas or []:
        d, t = _dia(str(x.get("data") or "")), str(x.get("descricao") or "").strip()[:120]
        try:
            v = round(float(x.get("valor")), 2)
            if v != v or abs(v) == float("inf"):
                raise ValueError
        except (TypeError, ValueError):
            return {"ok": False, "erro": "Linha do extrato com valor inválido. Leia o arquivo de novo."}
        h = str(x.get("hash") or "")
        if not d or not t or not v or not re.fullmatch(r"[0-9a-f]{20}", h):
            return {"ok": False, "erro": "Linha do extrato incompleta. Leia o arquivo de novo."}
        try:
            cid = int(x.get("categoria_id")) if v < 0 else None
        except (TypeError, ValueError):
            cid = None   # sem categoria: só é erro se a linha ainda não foi importada (conferido dentro da transação)
        itens.append((d, t, v, h, cid))
    if not itens:
        return {"ok": False, "erro": "Marque pelo menos uma linha do extrato."}
    novos = {"despesas": 0, "rendas": 0, "puladas": 0}
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            for d, t, v, h, cid in itens:
                if conn.execute("SELECT 1 FROM orc_importados WHERE hash = ?", (h,)).fetchone():
                    novos["puladas"] += 1
                    continue
                if v < 0 and cid is None:
                    raise _Recusa(f"Escolha a categoria de \"{t}\" ({d[8:10]}/{d[5:7]}) ou desmarque a linha.")
                _garantir_mes(conn, d[:7])
                if v < 0:
                    if not conn.execute("SELECT 1 FROM orc_alocacao WHERE mes = ? AND categoria_id = ?", (d[:7], cid)).fetchone():
                        raise _Recusa(f"A categoria de \"{t}\" não faz parte do orçamento de {d[5:7]}/{d[:4]}. Nada foi importado.")
                    item = conn.execute("INSERT INTO orc_despesas (mes, data, categoria_id, valor, descricao, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                                        (d[:7], d, cid, -v, t, agora_iso())).lastrowid
                    tipo = "despesa"
                    novos["despesas"] += 1
                else:
                    item = conn.execute("INSERT INTO orc_rendas (mes, data, descricao, valor, criado_em) VALUES (?, ?, ?, ?, ?)",
                                        (d[:7], d, t, v, agora_iso())).lastrowid
                    tipo = "renda"
                    novos["rendas"] += 1
                conn.execute("INSERT INTO orc_importados (hash, tipo, item_id, criado_em) VALUES (?, ?, ?, ?)", (h, tipo, item, agora_iso()))
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, **novos}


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
        # linha que veio do extrato: apagar libera a marca, e importar o extrato de novo a traz de volta (para corrigir a categoria)
        conn.execute("DELETE FROM orc_importados WHERE tipo = ? AND item_id = ?", (tabela, int(item_id)))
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
