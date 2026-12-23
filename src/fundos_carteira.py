"""Fundos de investimento na carteira: cotas x cota diária da CVM (a base é a de src/fundos.py).

Cada aplicação e resgate fica em `movimentacoes` com data e valor em reais; as cotas e o custo saem dali, pela cota oficial do
dia. O resgate tira o custo na proporção das cotas, então o resultado do que ficou não muda.

Come-cotas: no fim de maio e de novembro o imposto de muitos fundos é cobrado em cotas, e a CVM não publica quanto saiu de cada
pessoa. O app avisa, e a pessoa informa as cotas do extrato (movimento `cotas`), que valem daquele dia em diante. O mesmo
lançamento acerta fundo que converte a aplicação dias depois do pedido.

Na tabela `ativos` o fundo é gravado como `renda_fixa` com `titulo = 'fundos:<CNPJ>'`: é o cadastro por valor, sem código na bolsa,
que as rotinas de cotação, proventos e extrato já pulam. Na consolidação ele vira a classe `fundo`.
"""
from __future__ import annotations

import bisect
import calendar
import os
import re
from datetime import date

import fundos
from db import agora_iso, conectar

PREFIXO = "fundos:"
FONTE = "CVM (cota diária do fundo)"
SEM_BASE = "As cotas deste fundo não estão no computador. Baixe a base da CVM em Mercado, Fundos."
FOLGA_DIAS = 10   # sem cota a menos que isso da data pedida, o fundo não existia ou não informou


def eh_fundo(ativo) -> bool:
    return str(ativo["titulo"] or "").startswith(PREFIXO) if "titulo" in ativo.keys() else False


def _br(dia: str) -> str:
    return f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}"


def _numero(v) -> float:
    try:
        n = float(str(v).replace(",", "."))
    except ValueError:
        return 0.0
    return n if 0 < n < 1e12 else 0.0


def _cadastro(chave: str) -> dict | None:
    if not os.path.exists(fundos.caminho_banco()):
        return None
    conn = fundos.conectar()
    try:
        r = conn.execute("SELECT c.nome, c.classe, c.tipo, c.previdencia, r.pagou FROM cadastro c LEFT JOIN resumo r ON r.chave = c.chave WHERE c.chave = ?",
                         (chave,)).fetchone()
    finally:
        conn.close()
    return dict(r) if r else None


# ------------------------------------------------------------------ cotas e custo
def _movimentos(ativo, db_path=None) -> list[dict]:
    """Lançamentos desta posição em ordem. Os de uma posição anterior do mesmo fundo, já encerrada, ficam de fora."""
    tk = ativo["ticker"].upper()
    with conectar(db_path) as c:
        movs = [dict(r) for r in c.execute(
            "SELECT id, data, tipo, quantidade, preco_unitario FROM movimentacoes WHERE UPPER(ticker) = ? AND tipo IN ('aporte', 'resgate', 'cotas') "
            "AND criado_em >= ? AND id > (SELECT COALESCE(MAX(id), 0) FROM movimentacoes WHERE UPPER(ticker) = ? AND observacao = 'resgate total')",
            (tk, ativo["criado_em"] or "", tk))]
    return sorted(movs, key=lambda m: (m["data"], m["id"]))   # no mesmo dia, as cotas do extrato contam só o que já estava lançado


def _cota(dias: list[str], cotas: list[float], dia: str) -> tuple[str, float]:
    """Cota que converte o pedido feito em `dia`: a do dia ou do próximo dia útil; se a CVM ainda não publicou, a última."""
    i = min(bisect.bisect_left(dias, dia), len(dias) - 1)
    return dias[i], cotas[i]


def _estados(movs: list[dict], dias: list[str], cotas: list[float]) -> list[tuple[str, float, float]]:
    """(dia, cotas, custo) depois de cada lançamento."""
    q = custo = 0.0
    out = []
    for m in movs:
        if m["tipo"] == "cotas":
            q = float(m["quantidade"])
        else:
            n = float(m["quantidade"]) * float(m["preco_unitario"]) / _cota(dias, cotas, m["data"])[1]
            if m["tipo"] == "aporte":
                q, custo = q + n, custo + float(m["quantidade"]) * float(m["preco_unitario"])
            else:
                custo *= max(0.0, 1 - n / q) if q > 0 else 0.0
                q = max(0.0, q - n)
        out.append((m["data"], q, custo))
    return out


def _resgate_sem_saldo(movs: list[dict], dias: list[str], cotas: list[float]) -> tuple[dict, float] | None:
    """Primeiro resgate que não cabe no saldo do momento, e quanto havia em reais."""
    antes = 0.0
    for m, (_, q, _custo) in zip(movs, _estados(movs, dias, cotas)):
        if m["tipo"] == "resgate" and q <= 1e-9:
            return m, antes * _cota(dias, cotas, m["data"])[1]
        antes = q
    return None


def _em(estados: list, dia: str) -> tuple[float, float]:
    i = bisect.bisect_right([e[0] for e in estados], dia) - 1
    return estados[i][1:] if i >= 0 else (0.0, 0.0)


def posicao_em(ativo, dia: str, db_path=None) -> tuple[float, float] | None:
    """(cotas, custo) no fim do dia, ou None sem as cotas da CVM no computador."""
    dias, cotas = fundos.serie(ativo["titulo"][len(PREFIXO):])
    return _em(_estados(_movimentos(ativo, db_path), dias, cotas), dia) if dias else None


def _come_cotas_ate(dia: str) -> str:
    """Último come-cotas até o dia: último dia útil de maio ou de novembro."""
    from renda_fixa import dia_util
    ano = int(dia[:4])
    for a, m in ((ano, 11), (ano, 5), (ano - 1, 11)):
        d = calendar.monthrange(a, m)[1]
        while not dia_util(date(a, m, d)):
            d -= 1
        if date(a, m, d).isoformat() <= dia:
            return date(a, m, d).isoformat()
    return ""


def tem_come_cotas(nome: str, setor: str, previdencia) -> bool:
    """Fundo de ações, previdência e infraestrutura incentivada só pagam imposto no resgate."""
    return not previdencia and setor not in ("Ações", "Ações no exterior", "FMP-FGTS") and not re.search(r"\bINFRA|INCENTIVAD", fundos._sem_acento(nome))


def avaliador(ativo, db_path=None):
    """Lê as cotas uma vez e devolve a função dia -> valor da posição. O patrimônio de hoje e o gráfico usam a mesma conta."""
    chave = ativo["titulo"][len(PREFIXO):]
    dias, cotas = fundos.serie(chave)
    if not dias:
        return lambda dia: {"motivo": SEM_BASE}
    cad = _cadastro(chave) or {}
    movs = _movimentos(ativo, db_path)
    estados = _estados(movs, dias, cotas)
    come = tem_come_cotas(ativo["nome"], ativo["setor"], cad.get("previdencia"))

    def no_dia(dia: date) -> dict:
        d = dia.isoformat()
        q, custo = _em(estados, d)
        if q <= 0:
            return {"motivo": "Os resgates passam do que foi aplicado: confira os lançamentos."}
        i = max(0, bisect.bisect_right(dias, d) - 1)
        avisos = []
        if (dia - date.fromisoformat(dias[i])).days > fundos.DIAS_SEM_COTA:
            avisos.append(f"Sem cota nova desde {_br(dias[i])}. Atualize a base em Mercado, Fundos; se continuar assim, o fundo pode ter sido encerrado.")
        if cad.get("pagou"):
            avisos.append("Este fundo paga rendimento na sua conta, e a CVM não publica todos os valores: o resultado real pode ser maior.")
        cc = _come_cotas_ate(dias[i]) if come else ""
        if cc and not any(m["tipo"] == "cotas" and m["data"] >= cc for m in movs):
            q_cc, custo_cc = _em(estados, cc)
            if q_cc > 0 and _cota(dias, cotas, cc)[1] > custo_cc / q_cc:   # sem ganho não há imposto
                avisos.append(f"O come-cotas de {_br(cc)} pode ter reduzido suas cotas. Confira o extrato e use Acertar cotas.")
        return {"valor_mercado": round(q * cotas[i], 2), "titulos": round(q, 8), "cota": cotas[i], "data_preco": dias[i], "aplicado": round(custo, 2),
                "fonte": FONTE, "avisos": avisos}
    return no_dia


# ------------------------------------------------------------------ lançamentos
def _sem_cota_no_dia(dias: list[str], cotas: list[float], dia: str) -> str:
    achada = _cota(dias, cotas, dia)[0]
    if abs((date.fromisoformat(achada) - date.fromisoformat(dia)).days) <= (FOLGA_DIAS if achada >= dia else fundos.DIAS_SEM_COTA):
        return ""
    if dia < dias[0]:
        return f"As cotas deste fundo começam em {_br(dias[0])}. Se você aplicou antes disso, informe também as cotas que aparecem no extrato."
    return f"Este fundo não tem cota perto de {_br(dia)}. Confira a data ou atualize a base em Mercado, Fundos."


def _dia_valido(data: str) -> tuple[str, str]:
    try:
        dia = date.fromisoformat(str(data or "").strip()[:10])
    except ValueError:
        return "", "Informe a data: é dela que sai o valor da cota."
    return dia.isoformat(), "A data está no futuro." if dia > date.today() else ""


def _codigo(nome: str, chave: str, c) -> str:
    """Código curto para a tela, tirado do nome: "BB RENDA FIXA LP HIGH FIF" -> BB-RENDA-FIXA-LP."""
    limpo = re.split(r"\s+(?=(?:FI|FIF|FIC|CIC|FUNDO|CLASSE|SUBCLASSE)\b)", fundos._sem_acento(nome))[0]
    tk = ""
    for palavra in re.findall(r"[A-Z0-9]+", limpo):
        if tk and len(tk) + len(palavra) > 17:
            break
        tk = f"{tk}-{palavra}" if tk else palavra[:18]
    if "-" not in tk:   # uma palavra só pode ser igual a um código da bolsa
        tk = f"FUNDO-{tk}"
    usado = lambda t: c.execute("SELECT 1 FROM ativos WHERE UPPER(ticker) = ?", (t,)).fetchone()  # noqa: E731
    return tk if not usado(tk) else next(t for t in (f"{tk}-{chave[8:14]}", *(f"{tk}-{i}" for i in range(2, 999))) if not usado(t))


def cadastrar(chave: str, data: str, valor, cotas_extrato="", db_path=None) -> dict:
    """Põe na carteira um fundo escolhido na busca. Quem já tem o fundo faz uma nova aplicação nele."""
    from dividendos import registrar_movimentacao
    chave = str(chave or "").strip().upper()
    cad = _cadastro(chave) if fundos.ID.fullmatch(chave) else None
    if not cad:
        return {"ok": False, "erro": "Escolha um fundo da lista."}
    v = _numero(valor)
    if not v:
        return {"ok": False, "erro": "Informe quanto você aplicou, em reais."}
    tem_cotas = str(cotas_extrato or "").strip() != ""
    n = _numero(cotas_extrato) if tem_cotas else 0.0
    if tem_cotas and not n:
        return {"ok": False, "erro": "As cotas do extrato precisam ser um número maior que zero."}
    dia, erro = _dia_valido(data)
    if erro:
        return {"ok": False, "erro": erro}
    dias, cotas = fundos.serie(chave)
    if not dias:
        return {"ok": False, "erro": SEM_BASE}
    erro = "" if tem_cotas else _sem_cota_no_dia(dias, cotas, dia)
    if erro:
        return {"ok": False, "erro": erro}
    dia_cota, cota = _cota(dias, cotas, dia)
    out = {"ok": True, "nome": cad["nome"], "cota": cota, "dia_cota": dia_cota, "provisoria": dia_cota < dia}
    with conectar(db_path) as c:
        ja = c.execute("SELECT id, ticker FROM ativos WHERE titulo = ? AND COALESCE(exemplo, 0) = 0", (PREFIXO + chave,)).fetchone()
        if not ja:
            tk = _codigo(cad["nome"], chave, c)
            setor = (cad["classe"] or "Fundo") + (" no exterior" if cad["classe"] == "Ações" and "EXTERIOR" in fundos._sem_acento(cad["tipo"]) else "")
            aid = c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, exemplo, criado_em, data_aplicacao, titulo) "
                            "VALUES (?, ?, 'renda_fixa', ?, 1, ?, 0, ?, ?, ?)", (tk, cad["nome"], setor, v, agora_iso(), dia, PREFIXO + chave)).lastrowid
    if ja:
        aid, tk = ja["id"], ja["ticker"]
    registrar_movimentacao(tk, dia, "aporte", 1, v, db_path=db_path)
    if tem_cotas:
        registrar_movimentacao(tk, date.today().isoformat(), "cotas", n, 0, db_path=db_path)
    r = refazer(aid, db_path)
    return {**out, "ticker": tk, "cotas": n or round(v / cota, 8), "total": bool(tem_cotas), "somou_fundo": bool(ja), "aplicado": r["aplicado"]}


def movimentar(ativo, tipo: str, valor, data: str = "", total: bool = False, db_path=None) -> dict:
    """Aplicar mais, resgatar ou acertar as cotas pelo extrato (`tipo` = cotas, `valor` = quantidade de cotas)."""
    from dividendos import registrar_movimentacao
    from lancamentos import RESGATE_TOTAL, _num
    tk = ativo["ticker"]
    v = _numero(valor)
    if tipo not in ("aporte", "resgate", "cotas"):
        return {"ok": False, "erro": "Escolha aplicar, resgatar ou acertar as cotas."}
    if not v:
        return {"ok": False, "erro": "Informe as cotas do extrato." if tipo == "cotas" else "Informe o valor em reais."}
    dia, erro = _dia_valido(data or date.today().isoformat())
    if erro:
        return {"ok": False, "erro": erro}
    movs = _movimentos(ativo, db_path)
    if tipo != "aporte" and movs and dia < movs[0]["data"]:
        return {"ok": False, "erro": f"A primeira aplicação neste fundo é de {_br(movs[0]['data'])}. Confira a data."}
    if tipo == "resgate" and total and movs and dia < movs[-1]["data"]:
        return {"ok": False, "erro": f"Há um lançamento neste fundo em {_br(movs[-1]['data'])}, depois dessa data. Confira a data ou apague o lançamento."}
    if tipo == "resgate" and total:
        with conectar(db_path) as c:
            c.execute("DELETE FROM ativos WHERE id = ?", (ativo["id"],))
        registrar_movimentacao(tk, dia, "resgate", 1, v, observacao=RESGATE_TOTAL, db_path=db_path)
        return {"ok": True, "ticker": tk, "aplicado": 0.0, "zerou": True}
    dias, cotas = fundos.serie(ativo["titulo"][len(PREFIXO):])
    if not dias:
        return {"ok": False, "erro": SEM_BASE}
    if tipo != "cotas":
        erro = _sem_cota_no_dia(dias, cotas, dia)
        if erro:
            return {"ok": False, "erro": erro}
    novo = {"id": float("inf"), "data": dia, "tipo": tipo, "quantidade": v if tipo == "cotas" else 1, "preco_unitario": v}
    falta = _resgate_sem_saldo(sorted([*movs, novo], key=lambda m: (m["data"], m["id"])), dias, cotas)
    if falta and falta[0] is novo:
        return {"ok": False, "erro": f"Suas cotas valiam R$ {_num(round(falta[1], 2))} em {_br(dia)}. Se você resgatou tudo, marque \"Resgatei tudo\"."}
    if falta:
        return {"ok": False, "erro": f"Com esse lançamento faltariam cotas para o resgate de {_br(falta[0]['data'])}. Confira o valor e a data."}
    registrar_movimentacao(tk, dia, tipo, v if tipo == "cotas" else 1, 0 if tipo == "cotas" else v, db_path=db_path)
    return {"ok": True, "ticker": tk, "aplicado": refazer(ativo["id"], db_path)["aplicado"], "zerou": False}


def refazer(ativo_id: int, db_path=None) -> dict:
    """Custo da posição refeito pelos lançamentos. Sem nenhum, ela sai da carteira."""
    with conectar(db_path) as c:
        a = c.execute("SELECT * FROM ativos WHERE id = ?", (ativo_id,)).fetchone()
    custo = 0.0
    movs = _movimentos(a, db_path)
    pos = posicao_em(a, "9999", db_path) if movs else None
    with conectar(db_path) as c:
        if not any(m["tipo"] == "aporte" for m in movs):
            c.execute("DELETE FROM ativos WHERE id = ?", (ativo_id,))
        elif pos or not any(m["tipo"] == "resgate" for m in movs):   # sem as cotas da CVM e sem resgate, o custo é a soma do que foi aplicado
            custo = round(pos[1] if pos else sum(m["quantidade"] * m["preco_unitario"] for m in movs if m["tipo"] == "aporte"), 2)
            c.execute("UPDATE ativos SET preco_medio = ?, data_aplicacao = ? WHERE id = ?", (custo, movs[0]["data"], ativo_id))
    from lancamentos import _invalidar
    _invalidar()
    return {"aplicado": custo}


def lancamento_apagado(ticker: str, db_path=None) -> None:
    with conectar(db_path) as c:
        a = c.execute("SELECT id FROM ativos WHERE UPPER(ticker) = ? AND titulo LIKE 'fundos:%'", (ticker.upper(),)).fetchone()
    if a:
        refazer(a["id"], db_path)


def sincronizar(db_path=None) -> dict:
    """Busca as cotas novas na CVM se há fundo na carteira e a base já foi aceita na tela Fundos."""
    with conectar(db_path) as c:
        if not c.execute("SELECT 1 FROM ativos WHERE titulo LIKE 'fundos:%' LIMIT 1").fetchone():
            return {"ok": True, "pulado": "sem fundo na carteira"}
    est = fundos.estado()
    if est.get("desde") and (est["vencido"] or not est["completo"]):
        fundos.iniciar()
    return {"ok": True}


def bem(ativo, ano: int) -> dict | None:
    """Linha de Bens e Direitos: custo das cotas em 31/12 (grupo 07, fundos)."""
    atual, anterior = (posicao_em(ativo, f"{a}-12-31") for a in (ano, ano - 1))
    if atual is None:   # sem a base no computador: o último custo calculado
        atual, anterior = (((0.0, float(ativo["preco_medio"] or 0)) if (ativo["data_aplicacao"] or "") <= f"{a}-12-31" else (0.0, 0.0)) for a in (ano, ano - 1))
    if not atual[1] and not anterior[1]:
        return None
    chave = ativo["titulo"][len(PREFIXO):]
    if ativo["setor"] in ("Ações", "Ações no exterior", "FMP-FGTS"):
        g = ("07", "04", "Fundos de Investimento em Ações e Fundos Mútuos de Privatização - FGTS")
    elif tem_come_cotas(ativo["nome"], ativo["setor"], (_cadastro(chave) or {}).get("previdencia")):
        g = ("07", "01", "Fundos de Investimento sujeitos à tributação periódica (come-cotas)")
    else:
        g = ("07", "11", "Fundos de Investimento sem tributação periódica")
    c = chave[:14]
    return {"ticker": ativo["ticker"], "tipo": "fundo", "grupo": g[0], "codigo": g[1], "codigo_nome": g[2],
            "cnpj": f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}", "quantidade": round(atual[0], 8),
            "situacao_anterior": round(anterior[1], 2), "situacao_atual": round(atual[1], 2),
            "discriminacao": f"{ativo['nome']}. Valor aplicado (custo). Use o valor do informe do banco ou da corretora: o come-cotas muda o custo declarado."}
