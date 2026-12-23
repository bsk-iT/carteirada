"""Tesouro Direto a mercado: quanto o título vale se você vender hoje, pelo preço público do Tesouro Nacional.

Na curva (a taxa que você contratou) é o que o título paga se você levar até o vencimento. A mercado é o que o Tesouro
paga se você vender antes: num IPCA+ ou Prefixado, juro do mercado subiu, o título vale menos; juro caiu, vale mais.
O patrimônio da carteira usa o valor a mercado, porque é o dinheiro que existe hoje. A curva continua na tela.

Fonte: "Preços e taxas dos títulos ofertados pelo Tesouro Direto", Tesouro Transparente (dados abertos, sem chave,
atualizado a cada dia útil com o fechamento da manhã). Uma linha por título por dia, desde 2002.
- PU Compra Manhã: o preço que o investidor paga para comprar naquele dia;
- PU Venda Manhã: o preço que o Tesouro paga quando o investidor vende (resgate antecipado).

Quantos títulos a pessoa tem sai do que ela aplicou e de quando: R$ aplicados ÷ PU de compra do dia da aplicação,
somando os aportes e tirando os resgates (R$ resgatados ÷ PU de venda do dia). Assim funciona igual para quem
cadastrou "1 × R$ 15.000" e para quem cadastrou "2,35 títulos × PU pago".

Título que paga juros no caminho cai de preço no dia do pagamento. O que já foi pago entra no resultado, não no patrimônio:
o dinheiro saiu do título e foi para a conta da corretora.
"""
from __future__ import annotations

import bisect
import csv
import io
import re
import urllib.error
import urllib.request
from datetime import date

from db import conectar, agora_iso

URL = ("https://www.tesourotransparente.gov.br/ckan/dataset/df56aa42-484a-4a59-8184-7676580c81e3/resource/"
       "796d2059-14e9-44e3-80c9-2d9e30b405c1/download/PrecoTaxaTesouroDireto.csv")
FONTE = "Tesouro Transparente (preço de resgate do Tesouro Direto)"

IPCA_P, IPCA_J = "Tesouro IPCA+", "Tesouro IPCA+ com Juros Semestrais"
PRE_P, PRE_J = "Tesouro Prefixado", "Tesouro Prefixado com Juros Semestrais"
SELIC, IGPM, RENDA, EDUCA = "Tesouro Selic", "Tesouro IGPM+ com Juros Semestrais", "Tesouro Renda+ Aposentadoria Extra", "Tesouro Educa+"


def _tabela(c) -> None:
    c.execute("""CREATE TABLE IF NOT EXISTS tesouro_precos (
                     tipo TEXT NOT NULL, vencimento TEXT NOT NULL, data TEXT NOT NULL,
                     taxa_compra REAL, taxa_venda REAL, pu_compra REAL, pu_venda REAL,
                     PRIMARY KEY (tipo, vencimento, data))""")


def eh_tesouro(ativo: dict) -> bool:
    if ativo.get("titulo") and not ativo["titulo"].startswith("tesouro:"):   # "BB TESOURO SELIC FIF" é fundo, não título
        return False
    return (ativo.get("classe") == "renda_fixa"
            and (str(ativo.get("titulo") or "").startswith("tesouro:") or "TESOURO" in str(ativo.get("ticker") or "").upper() or "TESOURO" in str(ativo.get("nome") or "").upper()))


def tem_tesouro_na_carteira(db_path: str | None = None) -> bool:
    with conectar(db_path) as c:
        return c.execute("SELECT 1 FROM ativos WHERE classe = 'renda_fixa' AND (UPPER(ticker) LIKE '%TESOURO%' "
                         "OR UPPER(nome) LIKE '%TESOURO%') LIMIT 1").fetchone() is not None


def _iso(br: str) -> str:
    d, m, a = br.strip().split("/")
    return f"{a}-{m}-{d}"


def _num(v: str):
    v = (v or "").strip()
    return float(v.replace(".", "").replace(",", ".")) if v else None


def gravar_csv(texto: str, db_path: str | None = None) -> int:
    """Troca a tabela inteira pelo arquivo novo (o Tesouro às vezes corrige dias passados)."""
    leitor = csv.reader(io.StringIO(texto), delimiter=";")
    cab = [h.strip().lower() for h in next(leitor)]
    i = {k: cab.index(k) for k in ("tipo titulo", "data vencimento", "data base", "taxa compra manha", "taxa venda manha",
                                    "pu compra manha", "pu venda manha")}
    linhas = []
    for ln in leitor:
        if len(ln) < len(cab) or not ln[i["tipo titulo"]].strip():
            continue
        try:
            linhas.append((ln[i["tipo titulo"]].strip(), _iso(ln[i["data vencimento"]]), _iso(ln[i["data base"]]),
                           _num(ln[i["taxa compra manha"]]), _num(ln[i["taxa venda manha"]]),
                           _num(ln[i["pu compra manha"]]), _num(ln[i["pu venda manha"]])))
        except (ValueError, IndexError):
            continue
    if not linhas:
        raise ValueError("arquivo do Tesouro sem linhas de preço")
    with conectar(db_path) as c:
        _tabela(c)
        c.execute("DELETE FROM tesouro_precos")
        c.executemany("INSERT OR REPLACE INTO tesouro_precos VALUES (?, ?, ?, ?, ?, ?, ?)", linhas)
    return len(linhas)


def sincronizar(db_path: str | None = None, forcar: bool = False) -> dict:
    """Baixa o arquivo público só se ele mudou desde a última vez (If-Modified-Since) e só se há Tesouro na carteira."""
    if not forcar and not tem_tesouro_na_carteira(db_path):
        return {"ok": True, "pulado": "sem Tesouro na carteira"}
    with conectar(db_path) as c:
        _tabela(c)
        r = c.execute("SELECT valor FROM config WHERE chave = 'tesouro_precos_modificado'").fetchone()
        vazio = c.execute("SELECT 1 FROM tesouro_precos LIMIT 1").fetchone() is None
    cab = {"User-Agent": "Mozilla/5.0 (Carteirada)"}
    if r and not vazio and not forcar:
        cab["If-Modified-Since"] = r["valor"]
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers=cab), timeout=120) as resp:
            texto = resp.read().decode("utf-8", errors="replace")
            modificado = resp.headers.get("Last-Modified") or ""
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return {"ok": True, "sem_mudanca": True}
        raise
    n = gravar_csv(texto, db_path)
    with conectar(db_path) as c:
        c.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('tesouro_precos_modificado', ?)", (modificado,))
        c.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('tesouro_precos_em', ?)", (agora_iso(),))
    return {"ok": True, "linhas": n}


def _tipo(nome: str, indexador: str) -> list[str]:
    """Família do título pelo nome que a pessoa escreveu e pelo indexador. Sem dizer "juros semestrais", é o Principal
    (o mais comprado na pessoa física); a tela mostra qual título foi usado para ela conferir."""
    n, idx = (nome or "").upper(), (indexador or "").upper()
    juros = "SEMESTR" in n or "NTN-F" in n or ("NTN-B" in n and "PRINCIPAL" not in n)
    if "RENDA+" in n or "APOSENTADORIA" in n:
        return [RENDA]
    if "EDUCA" in n:
        return [EDUCA]
    if "IGPM" in n or "IGP-M" in n:
        return [IGPM]
    if "SELIC" in n or idx == "SELIC":
        return [SELIC]
    if "IPCA" in n or idx == "IPCA":
        return [IPCA_J] if juros else [IPCA_P]
    if "PREFIX" in n or "LTN" in n or juros or idx == "PRE":
        return [PRE_J] if juros else [PRE_P]
    return []


def achar_titulo(ativo: dict, db_path: str | None = None) -> tuple[str, str] | None:
    """(tipo, vencimento) do título do Tesouro Direto que corresponde à aplicação."""
    titulo = str(ativo.get("titulo") or "")
    if titulo.startswith("tesouro:"):   # escolhido na lista: não depende do nome
        import titulos_publicos
        chave = titulos_publicos._chave(titulo[8:])
        with conectar(db_path) as c:
            _tabela(c)
            tem = chave and c.execute("SELECT 1 FROM tesouro_precos WHERE tipo = ? AND vencimento = ? LIMIT 1", chave).fetchone()
        return chave if tem else None
    tipos = _tipo(ativo.get("nome") or ativo.get("ticker") or "", ativo.get("indexador") or "")
    if not tipos:
        return None
    from renda_fixa import _parse_date
    d = _parse_date(ativo.get("data_vencimento"))
    venc = d.isoformat() if d else ""
    with conectar(db_path) as c:
        _tabela(c)
        for t in tipos:
            vs = [r[0] for r in c.execute("SELECT DISTINCT vencimento FROM tesouro_precos WHERE tipo = ?", (t,))]
            if venc in vs:
                return t, venc
            # vencimento digitado aproximado (01/01/2035) ou só o ano no nome ("Tesouro IPCA+ 2035"): vale se o ano é único
            ano = venc[:4] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", venc) else ""
            if not ano:
                m = re.search(r"\b(20\d{2})\b", f"{ativo.get('nome') or ''} {ativo.get('ticker') or ''}")
                ano = m.group(1) if m else ""
            do_ano = [v for v in vs if v[:4] == ano]
            if len(do_ano) == 1:
                return t, do_ano[0]
    return None


def vencimento(ativo: dict, db_path: str | None = None) -> str:
    """Vencimento ISO da aplicação, ou "". No Tesouro, o oficial do título reconhecido vale mais que o digitado."""
    from renda_fixa import _parse_date
    titulo = achar_titulo(ativo, db_path) if eh_tesouro(ativo) else None
    d = _parse_date(ativo.get("data_vencimento"))
    return titulo[1] if titulo else d.isoformat() if d else ""


DIAS_SEM_PRECO = 10   # o arquivo para poucos dias antes do vencimento (7 no máximo, fora um título de 2013); mais que isso é buraco


def _br(dia: str) -> str:
    return f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}"


def avaliador(ativo: dict, tranches: list[tuple[str, float]], db_path: str | None = None):
    """Lê os preços uma vez e devolve a função dia -> valor a mercado naquele dia. O patrimônio de hoje e o gráfico do
    passado usam esta mesma conta: com duas contas diferentes, o último ponto do gráfico daria um salto que não houve.
    tranches: [(data ISO, valor em R$)], positivo = aplicação/aporte, negativo = resgate."""
    tit = achar_titulo(ativo, db_path)
    if not tit:
        with conectar(db_path) as c:
            _tabela(c)
            vazio = c.execute("SELECT 1 FROM tesouro_precos LIMIT 1").fetchone() is None
        motivo = ("Os preços do Tesouro ainda não chegaram." if vazio else
                  "Não achei esse título no Tesouro Direto: confira o nome (ex.: Tesouro IPCA+ 2035) e o vencimento.")
        return lambda dia: {"motivo": motivo}
    import titulos_publicos as tp
    tipo, venc = tit
    rotulo = f"{tipo} {_br(venc)}"
    with conectar(db_path) as c:
        linhas = c.execute("SELECT data, pu_compra, pu_venda, taxa_venda FROM tesouro_precos WHERE tipo = ? AND vencimento = ? "
                           "ORDER BY data", (tipo, venc)).fetchall()
    compra = [(r[0], float(r[1])) for r in linhas if r[1] and r[1] > 0]
    venda = [(r[0], float(r[2]), r[3]) for r in linhas if r[2] and r[2] > 0]
    dias_compra, dias_venda = [x[0] for x in compra], [x[0] for x in venda]
    lotes, erro = [], ""   # (dia, títulos comprados ou vendidos)
    for dia, valor in tranches:
        dia = str(dia or "")[:10]
        if not dia:
            erro = "Falta a data da aplicação: com ela dá para saber quantos títulos você comprou."
            break
        tabela, dias = (compra, dias_compra) if valor > 0 else (venda, dias_venda)
        i = bisect.bisect_right(dias, dia) - 1
        if i < 0:
            erro = f"Sem preço do {rotulo} em {_br(dia)}."
            break
        lotes.append((dia, valor / tabela[i][1]))
    primeiro = min((d for d, _ in lotes), default="")
    datas = tp.datas_de_pagamento(tipo, venc, venda[0][0], venda[-1][0]) if lotes and venda and not erro else []
    niveis = tp._niveis("IGP-M" if tipo == IGPM else "IPCA") if datas and tipo != PRE_J else {}
    # (dia, R$ por título, preço já sem esse pagamento); R$ None = falta o índice de inflação
    pagos = [(d, tp._pagamento(tipo, venc, d, niveis), venda[bisect.bisect_left(dias_venda, d)][1]) for d in datas]

    def no_dia(dia: date) -> dict:
        d = dia.isoformat()
        if erro:
            return {"motivo": erro, "titulo": rotulo}
        i = bisect.bisect_right(dias_venda, d) - 1
        if i < 0:
            return {"motivo": f"Sem preço de venda do {rotulo}.", "titulo": rotulo}
        data_preco, pu, taxa = venda[i]
        vencido = venc <= d
        if vencido and (date.fromisoformat(venc) - date.fromisoformat(data_preco)).days > DIAS_SEM_PRECO:
            return {"motivo": f"{rotulo} já venceu: o Tesouro pagou o valor na conta.", "titulo": rotulo, "vencido": True}
        titulos = sum(q for x, q in lotes if x <= d)
        if titulos <= 0:
            return {"motivo": "Os resgates passam do que foi aplicado: confira os lançamentos.", "titulo": rotulo}
        juros, fator, falta = 0.0, 1.0, ""
        for x, v, sem_juros in pagos:
            if x > data_preco:   # o preço ainda é de antes do pagamento, com os juros dentro
                break
            if v is None:
                falta = falta or (x if x > primeiro else "")
                continue
            fator *= 1 + v / sem_juros
            juros += v * max(0.0, sum(q for y, q in lotes if y < x))   # quem compra no dia do pagamento já paga o preço sem os juros
        return {"valor_mercado": round(titulos * pu, 2), "titulos": round(titulos, 4), "pu_venda": pu, "data_preco": data_preco,
                "titulo": rotulo, "taxa_mercado_aa": float(taxa) if taxa is not None and not vencido else None, "fonte": FONTE,
                "vencido": vencido, "vencimento": venc, "paga_juros": tipo in (PRE_J, IPCA_J, IGPM, RENDA, EDUCA),
                "juros_rs": round(juros, 2),
                "cota": pu * fator,   # preço com os juros reinvestidos: mede a rentabilidade sem depender de quando a pessoa comprou
                "juros_aviso": f"Falta a inflação para calcular o pagamento de {_br(falta)}." if falta else ""}
    return no_dia


def valor_a_mercado(ativo: dict, tranches: list[tuple[str, float]], db_path: str | None = None,
                    hoje: date | None = None) -> dict:
    """Devolve {"valor_mercado", "titulos", "pu_venda", "data_preco", "titulo", "juros_rs"...} ou {"motivo"} quando não dá para calcular."""
    return avaliador(ativo, tranches, db_path)(hoje or date.today())


# ------------------------------------------------------------------ cadastro pela lista
INDEXADOR = {SELIC: "SELIC", IPCA_P: "IPCA", IPCA_J: "IPCA", RENDA: "IPCA", EDUCA: "IPCA", PRE_P: "PRE", PRE_J: "PRE", IGPM: "IGPM"}


def cadastrar(id_: str, data: str, valor, db_path: str | None = None) -> dict:
    """Põe na carteira um título escolhido na lista. Nome, taxa e vencimento vêm do Tesouro; a pessoa só diz quando e quanto.
    Quem já tem o título faz um novo aporte nele."""
    import titulos_publicos as tp
    chave = tp._chave(str(id_ or "").strip().upper())
    if not chave or chave[0] not in INDEXADOR:
        return {"ok": False, "erro": "Escolha um título da lista."}
    try:
        v = float(str(valor).replace(",", "."))
    except ValueError:
        v = 0.0
    if not 0 < v < 1e12:
        return {"ok": False, "erro": "Informe quanto você aplicou, em reais."}
    dia = str(data or "").strip()[:10]
    try:
        if date.fromisoformat(dia) > date.today():
            return {"ok": False, "erro": "A data da aplicação está no futuro."}
    except ValueError:
        return {"ok": False, "erro": "Informe a data em que você aplicou: é dela que sai a quantidade de títulos."}
    tipo, venc = chave
    nome = tp._nome(tipo, venc)
    if venc <= dia:
        return {"ok": False, "erro": f"O {nome} venceu em {_br(venc)}: não dava para aplicar nele em {_br(dia)}."}
    serie = (tp._precos() or {}).get(chave)
    if not serie:
        return {"ok": False, "erro": f"O Tesouro não mandou os preços do {nome} agora. Tente de novo em alguns minutos."}
    linha = next((x for x in reversed(serie) if x[0] <= dia), None)   # fim de semana e feriado: o dia útil anterior
    if not linha or not linha[3] or (date.fromisoformat(dia) - date.fromisoformat(linha[0])).days > DIAS_SEM_PRECO:
        return {"ok": False, "erro": f"O {nome} não estava à venda em {_br(dia)}. Confira a data e o título."}
    out = {"ok": True, "nome": nome, "titulos": round(v / linha[3], 4), "pu": linha[3], "dia_preco": linha[0], "taxa_texto": tp._texto(tipo, linha[1])}
    titulo = f"tesouro:{tp.SIGLA[tipo]}-{venc.replace('-', '')}"
    with conectar(db_path) as c:
        # preços deste título já: a rotina baixa o arquivo inteiro em seguida, e até lá a tela mostraria valor sem mercado
        _tabela(c)
        c.executemany("INSERT OR IGNORE INTO tesouro_precos VALUES (?, ?, ?, ?, ?, ?, ?)", [(tipo, venc, *x) for x in serie])
        posicoes = [dict(r) for r in c.execute("SELECT * FROM ativos WHERE classe = 'renda_fixa' AND COALESCE(exemplo, 0) = 0")]
    ja = next((a for a in posicoes if eh_tesouro(a) and achar_titulo(a, db_path) == chave), None)   # inclui o cadastrado antes, pelo nome
    if not ja:
        with conectar(db_path) as c:
            tk = f"{tp.SIGLA[tipo]}-{nome[-4:]}"
            if c.execute("SELECT 1 FROM ativos WHERE UPPER(ticker) = ?", (tk,)).fetchone():
                tk = f"TESOURO-{tp.SIGLA[tipo]}-{nome[-4:]}"   # o código é livre: a pessoa pode já ter usado este
            cupom = {PRE_J: 10.0, IPCA_J: 6.0, IGPM: 12.0 if venc == "2031-01-01" else 6.0}.get(tipo, 0.0)
            c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, indexador, taxa_anual, exemplo, criado_em, "
                      "data_aplicacao, data_vencimento, cupom_anual, frequencia_cupom, titulo) "
                      "VALUES (?, ?, 'renda_fixa', 'Tesouro Direto', 1, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
                      (tk, nome, v, INDEXADOR[tipo], linha[1] or 0.0, agora_iso(), dia, venc, cupom, 2 if cupom else 0, titulo))
    if ja:
        from lancamentos import movimentar_renda_fixa
        r = movimentar_renda_fixa(ja["id"], "aporte", v, dia, db_path=db_path)
        return {**out, "ticker": r["ticker"], "aplicado": r["aplicado"], "somou_titulo": True} if r.get("ok") else r
    return {**out, "ticker": tk}
