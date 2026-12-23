"""Orçamento pessoal do mês: renda, categorias com porcentagem (50/30/20 de saída) e despesas.

Cada mês guarda a própria divisão em porcentagem (`orc_alocacao`): mudar as categorias num mês não reescreve os meses
que já passaram. Mês novo herda a renda base e a divisão do mês anterior mais recente.
"""
from __future__ import annotations

import json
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
        CREATE TABLE IF NOT EXISTS orc_parcelas (despesa_id INTEGER PRIMARY KEY, grupo TEXT NOT NULL, numero INTEGER NOT NULL, total INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS orc_assinaturas (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, valor REAL NOT NULL,
            categoria_id INTEGER NOT NULL, frequencia TEXT NOT NULL, dia INTEGER NOT NULL, inicio TEXT NOT NULL, fim TEXT, criado_em TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orc_assinatura_lanc (assinatura_id INTEGER NOT NULL, mes TEXT NOT NULL, despesa_id INTEGER,
            PRIMARY KEY (assinatura_id, mes));
        CREATE TABLE IF NOT EXISTS orc_metas (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, alvo REAL NOT NULL, prazo TEXT,
            arquivada INTEGER NOT NULL DEFAULT 0, criado_em TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orc_meta_mov (id INTEGER PRIMARY KEY AUTOINCREMENT, meta_id INTEGER NOT NULL, data TEXT NOT NULL,
            valor REAL NOT NULL, despesa_id INTEGER, renda_id INTEGER, criado_em TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS orc_meta_mov_meta ON orc_meta_mov (meta_id);
        CREATE TABLE IF NOT EXISTS orc_tags (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL UNIQUE COLLATE NOCASE);
        CREATE TABLE IF NOT EXISTS orc_despesa_tags (despesa_id INTEGER NOT NULL, tag_id INTEGER NOT NULL, PRIMARY KEY (despesa_id, tag_id));
        CREATE INDEX IF NOT EXISTS orc_despesa_tags_tag ON orc_despesa_tags (tag_id);
        CREATE TABLE IF NOT EXISTS orc_filtros (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, filtro TEXT NOT NULL, criado_em TEXT NOT NULL);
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


def _inteiro(v) -> int:
    """Inteiro digitado: "6" ou 6 vale; 2.9, "2,9", vazio e verdadeiro/falso não."""
    if isinstance(v, bool):
        raise ValueError
    if isinstance(v, int):
        return v
    t = str(v if v is not None else "").strip()
    if not re.fullmatch(r"\d+", t):
        raise ValueError
    return int(t)


def _valor(v) -> float:
    from dividendos import numero_digitado
    return round(numero_digitado(v), 2)


def _garantir_mes(conn, mes: str) -> None:
    """Mês novo herda a renda base e a divisão do mês anterior mais recente. Sem mês anterior (o primeiro, ou um mês
    antes de todos), começa na divisão inicial, que não muda: editar março não reescreve um fevereiro aberto depois."""
    if conn.execute("SELECT 1 FROM orc_meses WHERE mes = ?", (mes,)).fetchone():
        return
    ant = conn.execute("SELECT mes, renda_base FROM orc_meses WHERE mes < ? ORDER BY mes DESC LIMIT 1", (mes,)).fetchone()
    # OR IGNORE: duas telas abrindo o mesmo mês ao mesmo tempo; só quem criou o mês copia a divisão
    if not conn.execute("INSERT OR IGNORE INTO orc_meses (mes, renda_base) VALUES (?, ?)", (mes, float(ant["renda_base"]) if ant else 0.0)).rowcount:
        return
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
        pendentes = _cobrar_assinaturas(conn, mm)
        base = float(conn.execute("SELECT renda_base FROM orc_meses WHERE mes = ?", (mm,)).fetchone()[0])
        rendas = [dict(r) for r in conn.execute("SELECT id, data, descricao, valor FROM orc_rendas WHERE mes = ? ORDER BY data, id", (mm,))]
        cats = [dict(r) for r in conn.execute(
            "SELECT c.id, c.nome, a.pct, COALESCE((SELECT SUM(valor) FROM orc_despesas d WHERE d.mes = ? AND d.categoria_id = c.id), 0) AS gasto "
            "FROM orc_alocacao a JOIN orc_categorias c ON c.id = a.categoria_id WHERE a.mes = ? ORDER BY c.ordem, c.id", (mm, mm))]
        despesas = [dict(r) for r in conn.execute(
            "SELECT d.id, d.data, d.valor, d.descricao, d.categoria_id, c.nome AS categoria, p.numero AS parcela, p.total AS parcelas, "
            "(SELECT COUNT(*) FROM orc_parcelas q WHERE q.grupo = p.grupo AND q.numero > p.numero) AS proximas, "
            "(SELECT assinatura_id FROM orc_assinatura_lanc l WHERE l.despesa_id = d.id) AS assinatura_id, "
            f"(SELECT meta_id FROM orc_meta_mov v WHERE v.despesa_id = d.id) AS meta_id, {_TAGS_SQL} FROM orc_despesas d "
            "LEFT JOIN orc_categorias c ON c.id = d.categoria_id LEFT JOIN orc_parcelas p ON p.despesa_id = d.id "
            "WHERE d.mes = ? ORDER BY d.data DESC, d.id DESC", (mm,))]
        for x in despesas:
            x["tags"] = sorted((x["tags"] or "").split())
        regras = _regras(conn)
        assinaturas = _assinaturas(conn, mm)
        metas = _metas(conn)
        cid_aporte = _categoria_aporte(conn)
        feitos, fora = _aportes(conn, mm)
        nome_aporte = conn.execute("SELECT nome FROM orc_categorias WHERE id = ?", (cid_aporte,)).fetchone() if cid_aporte else None
        opcoes_aporte = [dict(r) for r in conn.execute("SELECT id, nome FROM orc_categorias WHERE arquivada = 0 ORDER BY ordem, id")]
    renda = round(base + sum(r["valor"] for r in rendas), 2)
    for c in cats:
        c["limite"] = round(renda * c["pct"] / 100, 2)
        c["gasto"] = round(c["gasto"], 2)
        c["saldo"] = round(c["limite"] - c["gasto"], 2)
    gasto = round(sum(d["valor"] for d in despesas), 2)
    aporte = None
    if cid_aporte:
        # categoria fora da divisão deste mês (criada depois): nada planejado aqui
        planejado = next((c["limite"] for c in cats if c["id"] == cid_aporte), 0.0)
        feito = round(feitos.get(mm, 0.0), 2)
        aporte = {"categoria_id": cid_aporte, "categoria": nome_aporte[0], "planejado": planejado, "feito": feito,
                  "falta": round(planejado - feito, 2), "fora": fora.get(mm, 0)}
    return {"ok": True, "mes": mm, "aporte": aporte, "categorias_aporte": opcoes_aporte, "renda_base": base, "rendas": rendas, "renda": renda, "gasto": gasto, "sobra": round(renda - gasto, 2),
            "pct_total": round(sum(c["pct"] for c in cats), 2), "categorias": cats, "despesas": despesas, "regras": regras,
            "assinaturas": assinaturas, "recorrente_mes": round(sum(a["por_mes"] for a in assinaturas if a["ativa"]), 2),
            "assinaturas_sem_categoria": pendentes, "metas": metas}


# ------------------------------------------------------------------ tags, busca e filtros salvos
_TAGS_SQL = ("(SELECT group_concat(t.nome, ' ') FROM orc_despesa_tags dt JOIN orc_tags t ON t.id = dt.tag_id "
             "WHERE dt.despesa_id = d.id) AS tags")
FILTRO_CAMPOS = ("q", "de", "ate", "categoria", "tag", "min", "max", "tipo")


def _norm(t: str) -> str:
    """Minúsculas e sem acento: "Açaí" acha "acai". Tira só os acentos: "東京" continua "東京"."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", t or "") if not unicodedata.combining(c)).lower()


def _ler_tags(v) -> list[str]:
    """"#Viagem, casa" -> ["viagem", "casa"]: sem #, minúsculas, só letras, números, _ e -, até 10 de 30 letras."""
    txt = " ".join(map(str, v)) if isinstance(v, list) else str(v or "")
    out: list[str] = []
    for p in re.split(r"[\s,;]+", txt):
        p = re.sub(r"[^\w-]", "", p.strip().lstrip("#").lower())[:30]
        if p and p not in out:
            out.append(p)
    return out[:10]


def _gravar_tags(conn, despesa_id: int, tags: list[str]) -> None:
    conn.execute("DELETE FROM orc_despesa_tags WHERE despesa_id = ?", (despesa_id,))
    for t in tags:
        conn.execute("INSERT OR IGNORE INTO orc_tags (nome) VALUES (?)", (t,))
        tid = conn.execute("SELECT id FROM orc_tags WHERE nome = ?", (t,)).fetchone()[0]
        conn.execute("INSERT OR IGNORE INTO orc_despesa_tags (despesa_id, tag_id) VALUES (?, ?)", (despesa_id, tid))


def salvar_tags(despesa_id, tags, db_path: str | None = None) -> dict:
    """Troca as tags da despesa pelas informadas ("" tira todas; sem o campo, não mexe em nada)."""
    did = _id(despesa_id)
    if not did:
        return {"ok": False, "erro": "Não encontrei essa despesa."}
    if tags is None:
        return {"ok": False, "erro": "Envie as tags (vazio tira todas)."}
    lista = _ler_tags(tags)
    with conectar(db_path) as conn:
        _tabelas(conn)
        if not conn.execute("SELECT 1 FROM orc_despesas WHERE id = ?", (did,)).fetchone():
            return {"ok": False, "erro": "Não encontrei essa despesa."}
        _gravar_tags(conn, did, lista)
    return {"ok": True, "tags": lista}


def _filtro_limpo(f: dict) -> dict:
    return {k: str(f.get(k)).strip()[:100] for k in FILTRO_CAMPOS if f.get(k) not in (None, "")}


def buscar(f: dict, db_path: str | None = None) -> dict:
    """Despesas e entradas (renda extra) de todos os meses. `q`: palavras que precisam aparecer na descrição ou nas
    tags (sem acento, sem maiúscula); "#viagem" no texto vale como tag. Filtros: período (de/ate, meses), categoria,
    tag, valor mínimo/máximo e tipo. Categoria ou tag deixam só despesas: entrada não tem nenhuma das duas."""
    f = _filtro_limpo(f or {})
    meses = {}
    for k in ("de", "ate"):
        if k in f:
            meses[k] = _mes(f[k]) if re.fullmatch(r"[0-9]{4}-[0-9]{2}", f[k]) else None
            if not meses[k]:
                return {"ok": False, "erro": "O período usa meses, como 2026-03."}
    cat = None
    if "categoria" in f:
        cat = _id(f["categoria"])
        if not cat:
            return {"ok": False, "erro": "Essa categoria não existe."}
    lim = {}
    for k in ("min", "max"):
        if k in f:
            try:
                lim[k] = _valor(f[k])
            except (ValueError, TypeError, OverflowError):
                return {"ok": False, "erro": "Informe o valor em reais."}
    palavras = f.get("q", "").split()
    tags = _ler_tags([p for p in palavras if p.startswith("#")] + [f.get("tag", "")])
    textos = [_norm(p) for p in palavras if not p.startswith("#")]
    tipo = f.get("tipo") if f.get("tipo") in ("despesas", "entradas") else "todos"
    so_desp = bool(cat or tags)
    onde, args = [], []
    if "de" in meses:
        onde.append("mes >= ?"); args.append(meses["de"])
    if "ate" in meses:
        onde.append("mes <= ?"); args.append(meses["ate"])
    if "min" in lim:
        onde.append("valor >= ?"); args.append(lim["min"])
    if "max" in lim:
        onde.append("valor <= ?"); args.append(lim["max"])
    with conectar(db_path) as conn:
        _tabelas(conn, semente=False)
        itens = []
        if tipo != "entradas":
            w = onde + (["d.categoria_id = ?"] if cat else [])
            for r in conn.execute(
                    f"SELECT d.id, d.mes, d.data, d.valor, d.descricao, d.categoria_id, c.nome AS categoria, {_TAGS_SQL} FROM orc_despesas d "
                    f"LEFT JOIN orc_categorias c ON c.id = d.categoria_id {'WHERE ' + ' AND '.join(w) if w else ''}",
                    args + ([cat] if cat else [])):
                x = dict(r, tipo="despesa", tags=sorted((r["tags"] or "").split()))
                tn = [_norm(t) for t in x["tags"]]   # "#saude" acha a tag "saúde"
                if all(_norm(t) in tn for t in tags) and all(p in _norm(x["descricao"]) + " " + " ".join(tn) for p in textos):
                    itens.append(x)
        if tipo != "despesas" and not so_desp:
            for r in conn.execute(f"SELECT id, mes, data, valor, descricao FROM orc_rendas {'WHERE ' + ' AND '.join(onde) if onde else ''}", args):
                if all(p in _norm(r["descricao"]) for p in textos):
                    itens.append(dict(r, tipo="entrada", categoria=None, tags=[]))
        em_uso = [r[0] for r in conn.execute(
            "SELECT t.nome FROM orc_tags t WHERE EXISTS (SELECT 1 FROM orc_despesa_tags dt JOIN orc_despesas d ON d.id = dt.despesa_id "
            "WHERE dt.tag_id = t.id) ORDER BY t.nome")]
        cats = [dict(r) for r in conn.execute("SELECT id, nome FROM orc_categorias WHERE arquivada = 0 ORDER BY ordem, id")]
        filtros = [{"id": r["id"], "nome": r["nome"], "filtro": json.loads(r["filtro"])}
                   for r in conn.execute("SELECT id, nome, filtro FROM orc_filtros ORDER BY nome COLLATE NOCASE, id")]
    itens.sort(key=lambda x: (x["data"], x["id"]), reverse=True)
    por_tag: dict[str, list] = {}
    for x in itens:
        for t in x["tags"]:
            s = por_tag.setdefault(t, [0.0, 0])
            s[0] += x["valor"]; s[1] += 1
    desp = [x for x in itens if x["tipo"] == "despesa"]
    MAX = 300   # a soma conta tudo; a lista mostra as mais recentes
    return {"ok": True, "filtro": f, "total": len(itens), "mostrando": min(len(itens), MAX), "itens": itens[:MAX],
            "despesas": round(sum(x["valor"] for x in desp), 2), "entradas": round(sum(x["valor"] for x in itens if x["tipo"] == "entrada"), 2),
            "por_tag": sorted(({"tag": t, "total": round(v, 2), "n": n} for t, (v, n) in por_tag.items()), key=lambda y: -y["total"]),
            "tags": em_uso, "categorias": cats, "filtros": filtros}


def salvar_filtro(nome, filtro, db_path: str | None = None) -> dict:
    n = str(nome or "").strip()[:40]
    f = _filtro_limpo(filtro if isinstance(filtro, dict) else {})
    if not n:
        return {"ok": False, "erro": "Dê um nome ao filtro."}
    if not f:
        return {"ok": False, "erro": "Escreva algo na busca ou escolha um filtro antes de salvar."}
    teste = buscar(f, db_path)   # filtro que a busca recusa não pode virar botão que só dá erro
    if not teste["ok"]:
        return teste
    with conectar(db_path) as conn:
        _tabelas(conn)
        fid = conn.execute("INSERT INTO orc_filtros (nome, filtro, criado_em) VALUES (?, ?, ?)",
                           (n, json.dumps(f, ensure_ascii=False), agora_iso())).lastrowid
    return {"ok": True, "id": fid}


def apagar_filtro(filtro_id, db_path: str | None = None) -> dict:
    fid = _id(filtro_id)
    with conectar(db_path) as conn:
        _tabelas(conn)
        n = conn.execute("DELETE FROM orc_filtros WHERE id = ?", (fid,)).rowcount if fid else 0
    return {"ok": True} if n else {"ok": False, "erro": "Esse filtro já tinha sido apagado."}


# ------------------------------------------------------------------ ponte com a carteira
CHAVE_APORTE = "orc_aporte_categoria"   # id da categoria do aporte; "0" = nenhuma, escolhida pela pessoa


def _categoria_aporte(conn) -> int | None:
    """A categoria escolhida; sem escolha, a primeira ativa com "invest" no nome (Investimento, Investimentos...)."""
    import unicodedata
    row = conn.execute("SELECT valor FROM config WHERE chave = ?", (CHAVE_APORTE,)).fetchone()
    if row is not None:
        cid = _id(row[0])
        return cid if cid and conn.execute("SELECT 1 FROM orc_categorias WHERE id = ? AND arquivada = 0", (cid,)).fetchone() else None
    for c in conn.execute("SELECT id, nome FROM orc_categorias WHERE arquivada = 0 ORDER BY ordem, id"):
        if "invest" in unicodedata.normalize("NFKD", c["nome"]).encode("ascii", "ignore").decode().lower():
            return c["id"]
    return None


def _aportes(conn, prefixo: str) -> tuple[dict[str, float], dict[str, int]]:
    """Compras menos vendas lançadas na carteira, por mês, com os custos da nota (a compra custa mais, a venda rende
    menos). Fica de fora a posição inicial (já estava na carteira, não é aporte do mês) e operação em outra moeda,
    que é contada por mês em `fora` para a tela avisar."""
    from lancamentos import OBS_INICIAL
    feito: dict[str, float] = {}
    fora: dict[str, int] = {}
    for r in conn.execute(
            "SELECT substr(data, 1, 7) AS m, tipo, valor_total, COALESCE(custos, 0) AS custos, COALESCE(NULLIF(moeda, ''), 'BRL') AS moeda "
            "FROM movimentacoes WHERE data LIKE ? AND tipo IN ('compra', 'venda') AND substr(COALESCE(observacao, ''), 1, ?) <> ?",
            (prefixo + "%", len(OBS_INICIAL), OBS_INICIAL)):
        if r["moeda"].upper() != "BRL":
            fora[r["m"]] = fora.get(r["m"], 0) + 1
            continue
        v = float(r["valor_total"]) + float(r["custos"]) if r["tipo"] == "compra" else -(float(r["valor_total"]) - float(r["custos"]))
        feito[r["m"]] = feito.get(r["m"], 0.0) + v
    return feito, fora


def salvar_aporte(categoria_id, db_path: str | None = None) -> dict:
    """Escolhe a categoria do aporte na carteira. 0 = nenhuma (a ponte some da tela); só o 0 explícito desliga:
    um corpo vazio não pode apagar a escolha."""
    nenhuma = str(categoria_id if categoria_id is not None else "").strip() == "0"
    cid = None if nenhuma else _id(categoria_id)
    if not nenhuma and not cid:
        return {"ok": False, "erro": "Escolha a categoria do aporte, ou Nenhuma."}
    with conectar(db_path) as conn:
        _tabelas(conn)
        if cid and not conn.execute("SELECT 1 FROM orc_categorias WHERE id = ? AND arquivada = 0", (cid,)).fetchone():
            return {"ok": False, "erro": "Essa categoria não existe mais."}
        conn.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                     (CHAVE_APORTE, str(cid or 0)))
    return {"ok": True}


def ano(a: str | None = None, db_path: str | None = None) -> dict:
    """Os 12 meses do ano: renda, gasto e economia (sobra + depósitos em metas − retiradas), e o orçado × real por
    categoria. Só lê: não abre mês nem cobra assinatura. Os totais param no mês atual: um mês futuro aberto para ver
    parcelas já herdou a renda base e inflaria a renda do ano."""
    aa = (a or "").strip() or date.today().isoformat()[:4]
    if not re.fullmatch(r"[0-9]{4}", aa) or aa < "1900":   # \d aceitaria "２０２５", que o mês recusa
        return {"ok": False, "erro": "Ano inválido."}
    atual, chave = date.today().isoformat()[:7], aa + "-%"
    with conectar(db_path) as conn:
        _tabelas(conn, semente=False)
        base = {r[0]: float(r[1]) for r in conn.execute("SELECT mes, renda_base FROM orc_meses WHERE mes LIKE ?", (chave,))}
        extra = {r[0]: float(r[1]) for r in conn.execute("SELECT mes, SUM(valor) FROM orc_rendas WHERE mes LIKE ? GROUP BY mes", (chave,))}
        guardado = {r[0]: float(r[1]) for r in conn.execute(
            "SELECT substr(data, 1, 7), SUM(valor) FROM orc_meta_mov WHERE data LIKE ? GROUP BY 1", (chave,))}
        gasto_cat: dict[str, dict[int, float]] = {}
        for r in conn.execute("SELECT mes, categoria_id, SUM(valor) FROM orc_despesas WHERE mes LIKE ? GROUP BY mes, categoria_id", (chave,)):
            gasto_cat.setdefault(r[0], {})[r[1]] = float(r[2])
        aloc: dict[str, dict[int, float]] = {}
        for r in conn.execute("SELECT mes, categoria_id, pct FROM orc_alocacao WHERE mes LIKE ?", (chave,)):
            aloc.setdefault(r[0], {})[r[1]] = float(r[2])
        cats = {r["id"]: dict(r) for r in conn.execute("SELECT id, nome, ordem FROM orc_categorias")}
        cid_aporte = _categoria_aporte(conn)
        feitos, fora = _aportes(conn, aa + "-")
    meses, orcado, real = [], {}, {}
    for i in range(1, 13):
        m = f"{aa}-{i:02d}"
        renda = round(base.get(m, 0.0) + extra.get(m, 0.0), 2)
        gasto = round(sum(gasto_cat.get(m, {}).values()), 2)
        metas = round(guardado.get(m, 0.0), 2)
        futuro = m > atual
        meses.append({"mes": m, "renda": renda, "gasto": gasto, "metas": metas, "economia": round(renda - gasto + metas, 2),
                      "aportado": round(feitos.get(m, 0.0), 2),
                      "futuro": futuro, "vazio": m not in base and not extra.get(m) and m not in gasto_cat and not guardado.get(m)})
        if futuro:
            continue
        for cid, p in aloc.get(m, {}).items():   # arredonda por mês, como o limite que a tela do mês mostra
            orcado[cid] = orcado.get(cid, 0.0) + round(renda * p / 100, 2)
        for cid, v in gasto_cat.get(m, {}).items():
            real[cid] = real.get(cid, 0.0) + v
    categorias = []
    for cid in sorted(set(orcado) | set(real), key=lambda c: (cats.get(c, {}).get("ordem", 1e9), c)):
        o, g = round(orcado.get(cid, 0.0), 2), round(real.get(cid, 0.0), 2)
        if not o and not g:   # mês aberto sem renda nem despesa: "sobrou R$ 0,00" não diz nada
            continue
        categorias.append({"id": cid, "nome": cats.get(cid, {}).get("nome") or "Sem categoria", "orcado": o, "real": g,
                           "diferenca": round(o - g, 2), "pct_usado": round(g / o * 100, 1) if o > 0 else None})
    conta = [x for x in meses if not x["futuro"]]
    renda, gasto, metas = (round(sum(x[k] for x in conta), 2) for k in ("renda", "gasto", "metas"))
    economia = round(renda - gasto + metas, 2)
    aporte = None
    if cid_aporte:
        aporte = {"categoria_id": cid_aporte, "categoria": cats[cid_aporte]["nome"], "planejado": round(orcado.get(cid_aporte, 0.0), 2),
                  "feito": round(sum(x["aportado"] for x in conta), 2), "fora": sum(fora.get(x["mes"], 0) for x in conta)}
    return {"ok": True, "ano": aa, "ate": conta[-1]["mes"] if conta else None, "meses": meses, "renda": renda, "gasto": gasto,
            "metas": metas, "economia": economia, "pct_economia": round(economia / renda * 100, 1) if renda > 0 else None,
            "categorias": categorias, "aporte": aporte}


# ------------------------------------------------------------------ compras parceladas
def _dia_no_mes(mes: str, dia: int) -> str:
    import calendar
    a, m = int(mes[:4]), int(mes[5:7])
    return f"{mes}-{min(dia, calendar.monthrange(a, m)[1]):02d}"


def _soma_meses(mes: str, n: int) -> str:
    a, m = divmod(int(mes[:4]) * 12 + int(mes[5:7]) - 1 + n, 12)
    return f"{a:04d}-{m + 1:02d}"


def lancar_parcelado(data: str, valor_total, parcelas, categoria_id, descricao: str, tags=None, db_path: str | None = None) -> dict:
    """Uma compra em N vezes vira N despesas, uma por mês a partir da data, com "(1/N)" na descrição. O total é
    dividido em parcelas iguais; os centavos que sobram ficam na primeira."""
    import uuid
    d, t = _dia(data), (descricao or "").strip()[:100]
    try:
        v, cid, n = _valor(valor_total), int(categoria_id), _inteiro(parcelas)
    except (ValueError, TypeError):
        return {"ok": False, "erro": "Informe o valor total, a categoria e o número de parcelas."}
    if not d or not t or v <= 0:
        return {"ok": False, "erro": "Informe data, descrição e um valor maior que zero."}
    if not 2 <= n <= 72:
        return {"ok": False, "erro": "O parcelamento vai de 2 a 72 vezes."}
    centavos = round(v * 100)
    if centavos < n:
        return {"ok": False, "erro": "O valor é pequeno demais para dividir nessas parcelas."}
    cada = centavos // n
    valores = [(cada + centavos - cada * n) / 100] + [cada / 100] * (n - 1)
    grupo, ids = uuid.uuid4().hex[:16], []
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            for i, val in enumerate(valores):
                mes = _soma_meses(d[:7], i)
                _garantir_mes(conn, mes)
                if not conn.execute("SELECT 1 FROM orc_alocacao WHERE mes = ? AND categoria_id = ?", (mes, cid)).fetchone():
                    raise _Recusa(f"A categoria não faz parte do orçamento de {mes[5:7]}/{mes[:4]}, mês da parcela {i + 1}. Nada foi lançado.")
                did = conn.execute("INSERT INTO orc_despesas (mes, data, categoria_id, valor, descricao, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                                   (mes, _dia_no_mes(mes, int(d[8:10])), cid, val, f"{t} ({i + 1}/{n})", agora_iso())).lastrowid
                conn.execute("INSERT INTO orc_parcelas (despesa_id, grupo, numero, total) VALUES (?, ?, ?, ?)", (did, grupo, i + 1, n))
                _gravar_tags(conn, did, _ler_tags(tags))
                ids.append(did)
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, "ids": ids, "mes": d[:7], "parcelas": n, "valor_parcela": valores[-1]}


def apagar_parcelas(despesa_id: int, db_path: str | None = None) -> dict:
    """Apaga a parcela e as próximas da mesma compra (as anteriores, já pagas, ficam)."""
    with conectar(db_path) as conn:
        _tabelas(conn)
        p = conn.execute("SELECT grupo, numero FROM orc_parcelas WHERE despesa_id = ?", (int(despesa_id),)).fetchone()
        if not p:
            return {"ok": False, "erro": "Essa despesa não é parcela de uma compra."}
        ids = [r[0] for r in conn.execute("SELECT despesa_id FROM orc_parcelas WHERE grupo = ? AND numero >= ?", (p["grupo"], p["numero"]))]
        conn.executemany("DELETE FROM orc_despesas WHERE id = ?", [(i,) for i in ids])
        conn.executemany("DELETE FROM orc_parcelas WHERE despesa_id = ?", [(i,) for i in ids])
        conn.executemany("DELETE FROM orc_despesa_tags WHERE despesa_id = ?", [(i,) for i in ids])
    return {"ok": True, "apagadas": len(ids)}


# ------------------------------------------------------------------ assinaturas recorrentes
PASSO = {"mensal": 1, "trimestral": 3, "anual": 12}


def _cobra_em(a, mes: str) -> bool:
    """A assinatura cobra nesse mês: depois do início, até o mês do cancelamento, no passo da frequência."""
    if mes < a["inicio"] or (a["fim"] and mes > a["fim"]):
        return False
    meses = (int(mes[:4]) * 12 + int(mes[5:7])) - (int(a["inicio"][:4]) * 12 + int(a["inicio"][5:7]))
    return meses % PASSO.get(a["frequencia"], 1) == 0


def _cobrar_assinaturas(conn, mes: str) -> list[str]:
    """Lança a cobrança das assinaturas no mês aberto, só até o mês atual (mês futuro não tem despesa antes da hora).
    Cobrança já lançada (ou apagada pela pessoa) não volta. Devolve as que não entraram porque a categoria não faz
    parte do orçamento desse mês."""
    if mes > date.today().isoformat()[:7]:
        return []
    return [a["nome"] for a in conn.execute("SELECT * FROM orc_assinaturas WHERE inicio <= ? AND (fim IS NULL OR fim >= ?)", (mes, mes)).fetchall()
            if _cobrar_uma(conn, a, mes) is False]


def _cobrar_uma(conn, a, mes: str) -> bool | None:
    """Lança a cobrança de uma assinatura num mês. None: não cobra nesse mês ou já foi lançada; False: a categoria não
    faz parte do orçamento do mês (não marca, para entrar quando a categoria voltar); True: lançou."""
    if not _cobra_em(a, mes) or conn.execute("SELECT 1 FROM orc_assinatura_lanc WHERE assinatura_id = ? AND mes = ?", (a["id"], mes)).fetchone():
        return None
    if not conn.execute("SELECT 1 FROM orc_alocacao WHERE mes = ? AND categoria_id = ?", (mes, a["categoria_id"])).fetchone():
        return False
    # reserva a competência antes de lançar: duas aberturas do mesmo mês ao mesmo tempo não cobram duas vezes
    if not conn.execute("INSERT OR IGNORE INTO orc_assinatura_lanc (assinatura_id, mes) VALUES (?, ?)", (a["id"], mes)).rowcount:
        return None
    did = conn.execute("INSERT INTO orc_despesas (mes, data, categoria_id, valor, descricao, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                       (mes, _dia_no_mes(mes, a["dia"]), a["categoria_id"], a["valor"], a["nome"], agora_iso())).lastrowid
    conn.execute("UPDATE orc_assinatura_lanc SET despesa_id = ? WHERE assinatura_id = ? AND mes = ?", (did, a["id"], mes))
    return True


def _cobrar_passado(conn, a) -> None:
    """Lança, com as condições de hoje, todas as cobranças devidas até o mês atual. Roda antes de editar: assim a edição
    só vale daqui para a frente, mesmo nos meses que a pessoa ainda não tinha aberto."""
    atual = date.today().isoformat()[:7]
    m = a["inicio"]
    while m <= atual and (not a["fim"] or m <= a["fim"]):
        _garantir_mes(conn, m)
        _cobrar_uma(conn, a, m)
        m = _soma_meses(m, PASSO.get(a["frequencia"], 1))


def _assinaturas(conn, mes: str) -> list[dict]:
    out = []
    for a in conn.execute("SELECT s.*, c.nome AS categoria FROM orc_assinaturas s LEFT JOIN orc_categorias c ON c.id = s.categoria_id "
                          "ORDER BY s.fim IS NOT NULL, s.nome").fetchall():
        x = dict(a)
        x["ativa"] = x["inicio"] <= mes and (not x["fim"] or x["fim"] >= mes)
        x["por_mes"] = round(x["valor"] / PASSO.get(x["frequencia"], 1), 2)
        ja = {r[0] for r in conn.execute("SELECT mes FROM orc_assinatura_lanc WHERE assinatura_id = ?", (x["id"],))}
        x["proxima"] = None
        if not x["fim"] or x["fim"] >= mes:   # anda pela frequência a partir do início até a primeira competência livre
            passo, m = PASSO.get(x["frequencia"], 1), x["inicio"]
            while (m < mes or m in ja) and (not x["fim"] or m <= x["fim"]):
                m = _soma_meses(m, passo)
            x["proxima"] = m if not x["fim"] or m <= x["fim"] else None
        out.append(x)
    return out


def salvar_assinatura(dados: dict, db_path: str | None = None) -> dict:
    """Cria ou edita. Editar muda as próximas cobranças; as já lançadas ficam como foram."""
    nome = str(dados.get("nome") or "").strip()[:80]
    freq = str(dados.get("frequencia") or "mensal")
    inicio = _mes(str(dados.get("inicio") or ""))
    try:
        v, cid = _valor(dados.get("valor")), int(dados.get("categoria_id"))
        dia = _inteiro(dados.get("dia")) if dados.get("dia") not in (None, "") else 1
    except (ValueError, TypeError):
        return {"ok": False, "erro": "Informe o valor, a categoria e o dia da cobrança."}
    if not nome or v <= 0 or freq not in PASSO or not inicio or not 1 <= dia <= 31:
        return {"ok": False, "erro": "Informe nome, valor maior que zero, frequência, mês de início e um dia de 1 a 31."}
    aid = dados.get("id")
    with conectar(db_path) as conn:
        _tabelas(conn)
        if not conn.execute("SELECT 1 FROM orc_categorias WHERE id = ? AND arquivada = 0", (cid,)).fetchone():
            return {"ok": False, "erro": "Escolha uma categoria do orçamento."}
        if str(aid or "").isdigit():
            antiga = conn.execute("SELECT * FROM orc_assinaturas WHERE id = ?", (int(aid),)).fetchone()
            if not antiga:
                return {"ok": False, "erro": "Essa assinatura não existe mais."}
            _cobrar_passado(conn, antiga)   # o que já venceu fica com as condições antigas
            atual = date.today().isoformat()[:7]
            ja_cobrou = antiga["inicio"] <= atual or conn.execute("SELECT 1 FROM orc_assinatura_lanc WHERE assinatura_id = ?", (int(aid),)).fetchone()
            if ja_cobrou and (freq != antiga["frequencia"] or inicio != antiga["inicio"]):
                # mudar o ritmo de uma assinatura que já cobra recomeça no mês que vem: não cria cobrança em mês que já passou
                inicio = max(inicio, _soma_meses(atual, 1))
            conn.execute("UPDATE orc_assinaturas SET nome = ?, valor = ?, categoria_id = ?, frequencia = ?, dia = ?, inicio = ? WHERE id = ?",
                         (nome, v, cid, freq, dia, inicio, int(aid)))
            aid = int(aid)
        else:
            aid = conn.execute("INSERT INTO orc_assinaturas (nome, valor, categoria_id, frequencia, dia, inicio, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (nome, v, cid, freq, dia, inicio, agora_iso())).lastrowid
    return {"ok": True, "id": aid}


def cancelar_assinatura(assinatura_id: int, db_path: str | None = None) -> dict:
    """Cancela a partir do mês que vem: a cobrança deste mês, se houver, fica."""
    with conectar(db_path) as conn:
        _tabelas(conn)
        n = conn.execute("UPDATE orc_assinaturas SET fim = ? WHERE id = ? AND fim IS NULL", (date.today().isoformat()[:7], int(assinatura_id))).rowcount
    return {"ok": True} if n else {"ok": False, "erro": "Essa assinatura já estava cancelada ou não existe."}


# ------------------------------------------------------------------ metas de economia
def _brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


VALOR_MAX = 1_000_000_000.0   # acima disso é erro de digitação, e a conta por mês estouraria o float


def _id(v) -> int | None:
    """Id que veio da tela: inteiro positivo que cabe no sqlite; "1.9", texto e números gigantes não."""
    try:
        n = _inteiro(v)
    except ValueError:
        return None
    return n if 0 < n < 2 ** 63 else None


def _metas(conn) -> list[dict]:
    """Metas ativas com o guardado (depósitos menos retiradas) e, com prazo, quanto guardar por mês até lá."""
    import math
    atual = date.today().isoformat()[:7]
    out = []
    for m in conn.execute("SELECT id, nome, alvo, prazo FROM orc_metas WHERE arquivada = 0 ORDER BY prazo IS NULL, prazo, id").fetchall():
        x = dict(m)
        x["movimentos"] = [dict(r) for r in conn.execute(
            "SELECT id, data, valor FROM orc_meta_mov WHERE meta_id = ? ORDER BY data DESC, id DESC", (x["id"],))]
        x["guardado"] = round(sum(r["valor"] for r in x["movimentos"]), 2)
        x["falta"] = round(max(0.0, x["alvo"] - x["guardado"]), 2)
        x["atrasada"] = bool(x["prazo"] and x["falta"] > 0 and x["prazo"] < atual)
        x["por_mes"] = None
        if x["prazo"] and x["falta"] > 0 and not x["atrasada"]:   # conta o mês atual: o prazo é o último mês para guardar
            meses = (int(x["prazo"][:4]) - int(atual[:4])) * 12 + int(x["prazo"][5:7]) - int(atual[5:7]) + 1
            x["por_mes"] = math.ceil(round(x["falta"] * 100 / meses, 6)) / 100   # para cima: guardar isso todo mês chega lá
        out.append(x)
    return out


def salvar_meta(dados: dict, db_path: str | None = None) -> dict:
    """Cria ou edita nome, valor-alvo e prazo (mês, opcional). Os depósitos já feitos não mudam."""
    nome = str(dados.get("nome") or "").strip()[:80]
    prazo_txt = str(dados.get("prazo") or "").strip()
    prazo = _mes(prazo_txt) if re.fullmatch(r"\d{4}-\d{2}", prazo_txt) else None
    try:
        alvo = _valor(dados.get("alvo"))
    except (ValueError, TypeError, OverflowError):
        return {"ok": False, "erro": "Informe o valor da meta em reais."}
    if not nome or not 0 < alvo <= VALOR_MAX:
        return {"ok": False, "erro": "Informe o nome e um valor maior que zero, até R$ 1 bilhão."}
    if prazo_txt and not prazo:
        return {"ok": False, "erro": "O prazo precisa ser um mês, como 2027-06."}
    tem_id = str(dados.get("id") if dados.get("id") is not None else "").strip() != ""
    mid = _id(dados.get("id")) if tem_id else None
    if tem_id and not mid:
        return {"ok": False, "erro": "Essa meta não existe mais."}
    with conectar(db_path) as conn:
        _tabelas(conn)
        if mid:
            if not conn.execute("UPDATE orc_metas SET nome = ?, alvo = ?, prazo = ? WHERE id = ? AND arquivada = 0",
                                (nome, alvo, prazo, mid)).rowcount:
                return {"ok": False, "erro": "Essa meta não existe mais."}
            return {"ok": True, "id": mid}
        mid = conn.execute("INSERT INTO orc_metas (nome, alvo, prazo, criado_em) VALUES (?, ?, ?, ?)", (nome, alvo, prazo, agora_iso())).lastrowid
    return {"ok": True, "id": mid}


def arquivar_meta(meta_id: int, db_path: str | None = None) -> dict:
    """Tira a meta da lista. Os depósitos continuam como despesas nos meses deles."""
    mid = _id(meta_id)
    if not mid:
        return {"ok": False, "erro": "Essa meta já tinha saído da lista ou não existe."}
    with conectar(db_path) as conn:
        _tabelas(conn)
        n = conn.execute("UPDATE orc_metas SET arquivada = 1 WHERE id = ? AND arquivada = 0", (mid,)).rowcount
    return {"ok": True} if n else {"ok": False, "erro": "Essa meta já tinha saído da lista ou não existe."}


def _imediato(conn) -> None:
    """Trava a escrita até o fim: o guardado lido para retirar ou apagar não muda até gravar (duas telas juntas não passam
    do guardado). `_tabelas` pode ter deixado a semente das categorias numa transação aberta: ela vai junto antes."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def _guardado(conn, meta_id: int) -> float:
    return round(float(conn.execute("SELECT COALESCE(SUM(valor), 0) FROM orc_meta_mov WHERE meta_id = ?", (meta_id,)).fetchone()[0]), 2)


def movimentar_meta(dados: dict, db_path: str | None = None) -> dict:
    """Depósito vira despesa na categoria escolhida (sai da sobra do mês); retirada vira renda extra (volta para a sobra),
    para o dinheiro gasto depois de retirado não ser descontado duas vezes."""
    tipo, d, mid = dados.get("tipo"), _dia(str(dados.get("data") or "")), _id(dados.get("meta_id"))
    try:
        v = _valor(dados.get("valor"))
    except (ValueError, TypeError, OverflowError):
        return {"ok": False, "erro": "Informe o valor em reais."}
    if not mid:
        return {"ok": False, "erro": "Essa meta não existe mais."}
    if tipo not in ("deposito", "retirada") or not d or not 0 < v <= VALOR_MAX:
        return {"ok": False, "erro": "Informe a data e um valor maior que zero, até R$ 1 bilhão."}
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            _imediato(conn)
            meta = conn.execute("SELECT nome FROM orc_metas WHERE id = ? AND arquivada = 0", (mid,)).fetchone()
            if not meta:
                raise _Recusa("Essa meta não existe mais.")
            _garantir_mes(conn, d[:7])
            despesa_id = renda_id = None
            if tipo == "deposito":
                cid = _id(dados.get("categoria_id"))
                if not cid or not conn.execute("SELECT 1 FROM orc_alocacao WHERE mes = ? AND categoria_id = ?", (d[:7], cid)).fetchone():
                    raise _Recusa("Escolha uma categoria que faz parte do orçamento desse mês.")
                despesa_id = conn.execute("INSERT INTO orc_despesas (mes, data, categoria_id, valor, descricao, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                                          (d[:7], d, cid, v, f"Meta: {meta['nome']}", agora_iso())).lastrowid
            else:
                saldo = _guardado(conn, mid)
                if v > saldo + 0.004:
                    raise _Recusa(f"A meta tem {_brl(saldo)} guardados: não dá para retirar {_brl(v)}.")
                renda_id = conn.execute("INSERT INTO orc_rendas (mes, data, descricao, valor, criado_em) VALUES (?, ?, ?, ?, ?)",
                                        (d[:7], d, f"Retirada da meta: {meta['nome']}", v, agora_iso())).lastrowid
            conn.execute("INSERT INTO orc_meta_mov (meta_id, data, valor, despesa_id, renda_id, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                         (mid, d, v if tipo == "deposito" else -v, despesa_id, renda_id, agora_iso()))
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, "mes": d[:7]}


def _tirar_movimento(conn, coluna: str, item_id: int) -> bool:
    """Apaga o movimento da meta e o lançamento dele no orçamento. Recusa se o guardado ficaria negativo
    (apagar um depósito que já foi retirado)."""
    mv = conn.execute(f"SELECT * FROM orc_meta_mov WHERE {coluna} = ?", (item_id,)).fetchone()
    if not mv:
        return False
    if _guardado(conn, mv["meta_id"]) - mv["valor"] < -0.004:
        raise _Recusa("Esse depósito já foi retirado da meta. Apague a retirada antes.")
    conn.execute("DELETE FROM orc_meta_mov WHERE id = ?", (mv["id"],))
    if mv["despesa_id"]:
        conn.execute("DELETE FROM orc_despesas WHERE id = ?", (mv["despesa_id"],))
        conn.execute("DELETE FROM orc_despesa_tags WHERE despesa_id = ?", (mv["despesa_id"],))
    if mv["renda_id"]:
        conn.execute("DELETE FROM orc_rendas WHERE id = ?", (mv["renda_id"],))
    return True


def apagar_movimento(mov_id: int, db_path: str | None = None) -> dict:
    if not _id(mov_id):
        return {"ok": False, "erro": "Não encontrei esse movimento."}
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            _imediato(conn)
            tirou = _tirar_movimento(conn, "id", _id(mov_id))
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True} if tirou else {"ok": False, "erro": "Não encontrei esse movimento."}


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


def _corrigir_movimento(conn, coluna: str, item_id: int, data: str, valor: float) -> None:
    """Depósito ou retirada corrigido pela lista do orçamento: a meta acompanha. Recusa se o guardado ficaria negativo."""
    mv = conn.execute(f"SELECT * FROM orc_meta_mov WHERE {coluna} = ?", (item_id,)).fetchone()
    if not mv:
        return
    novo = valor if coluna == "despesa_id" else -valor
    if _guardado(conn, mv["meta_id"]) - mv["valor"] + novo < -0.004:
        raise _Recusa("Com esse valor, a meta ficaria com mais retiradas do que depósitos.")
    conn.execute("UPDATE orc_meta_mov SET data = ?, valor = ? WHERE id = ?", (data, novo, mv["id"]))


def lancar_renda_extra(data: str, descricao: str, valor, renda_id=None, db_path: str | None = None) -> dict:
    """Lança a renda extra ou, com `renda_id`, corrige a que já existe."""
    d, t = _dia(data), (descricao or "").strip()
    try:
        v = _valor(valor)
    except ValueError:
        return {"ok": False, "erro": "O valor precisa ser em reais, como 350,00."}
    if not d or not t or v <= 0:
        return {"ok": False, "erro": "Informe data, descrição e um valor maior que zero."}
    novo, rid = renda_id is None, _id(renda_id)
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            _imediato(conn)
            _garantir_mes(conn, d[:7])
            if novo:
                rid = conn.execute("INSERT INTO orc_rendas (mes, data, descricao, valor, criado_em) VALUES (?, ?, ?, ?, ?)", (d[:7], d, t, v, agora_iso())).lastrowid
            elif not rid or not conn.execute("UPDATE orc_rendas SET mes = ?, data = ?, descricao = ?, valor = ? WHERE id = ?", (d[:7], d, t, v, rid)).rowcount:
                raise _Recusa("Não encontrei essa renda.")
            else:
                _corrigir_movimento(conn, "renda_id", rid, d, v)
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, "id": rid, "mes": d[:7], "data": d, "descricao": t, "valor": v}


def lancar_despesa(data: str, valor, categoria_id, descricao: str, tags=None, despesa_id=None, db_path: str | None = None) -> dict:
    """Lança a despesa ou, com `despesa_id`, corrige a que já existe. Numa compra parcelada, corrige só aquela parcela."""
    d, t = _dia(data), (descricao or "").strip()
    try:
        v, cid = _valor(valor), int(categoria_id)
    except (ValueError, TypeError):
        return {"ok": False, "erro": "Informe o valor em reais e a categoria."}
    if not d or not t or v <= 0:
        return {"ok": False, "erro": "Informe data, descrição e um valor maior que zero."}
    novo, did = despesa_id is None, _id(despesa_id)
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            _imediato(conn)
            _garantir_mes(conn, d[:7])
            if not conn.execute("SELECT 1 FROM orc_alocacao WHERE mes = ? AND categoria_id = ?", (d[:7], cid)).fetchone():
                raise _Recusa("Essa categoria não faz parte do orçamento desse mês.")
            if novo:
                did = conn.execute("INSERT INTO orc_despesas (mes, data, categoria_id, valor, descricao, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                                   (d[:7], d, cid, v, t, agora_iso())).lastrowid
            elif not did or not conn.execute("UPDATE orc_despesas SET mes = ?, data = ?, categoria_id = ?, valor = ?, descricao = ? WHERE id = ?",
                                             (d[:7], d, cid, v, t, did)).rowcount:
                raise _Recusa("Não encontrei essa despesa.")
            else:
                _corrigir_movimento(conn, "despesa_id", did, d, v)
            if novo or tags is not None:
                _gravar_tags(conn, did, _ler_tags(tags))
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
    return {"ok": True, "id": did, "mes": d[:7]}


def apagar(tabela: str, item_id: int, db_path: str | None = None) -> dict:
    t = {"despesa": "orc_despesas", "renda": "orc_rendas"}.get(tabela)
    if not t:
        return {"ok": False, "erro": "Item inválido."}
    try:
        with conectar(db_path) as conn:
            _tabelas(conn)
            _imediato(conn)
            # depósito ou retirada de meta: sai da meta junto, senão o guardado mostraria dinheiro que o orçamento já não tem
            tirou = _tirar_movimento(conn, "despesa_id" if tabela == "despesa" else "renda_id", int(item_id))
            n = tirou or conn.execute(f"DELETE FROM {t} WHERE id = ?", (int(item_id),)).rowcount
            # linha que veio do extrato: apagar libera a marca, e importar o extrato de novo a traz de volta (para corrigir a categoria)
            conn.execute("DELETE FROM orc_importados WHERE tipo = ? AND item_id = ?", (tabela, int(item_id)))
            if tabela == "despesa":   # a cobrança de assinatura apagada não volta: o registro em orc_assinatura_lanc fica
                conn.execute("DELETE FROM orc_parcelas WHERE despesa_id = ?", (int(item_id),))
                conn.execute("DELETE FROM orc_despesa_tags WHERE despesa_id = ?", (int(item_id),))
    except _Recusa as ex:
        return {"ok": False, "erro": str(ex)}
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
    _imediato(conn)   # um depósito de meta ou despesa gravado no meio não fica numa categoria que acabou de sair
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
