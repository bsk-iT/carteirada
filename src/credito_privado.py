"""Debêntures, CRI e CRA na carteira: quantidade de papéis x preço de hoje, com juros e amortizações recebidos.

A pessoa informa quantos papéis comprou, quando e quanto pagou. O preço da debênture é o de referência da ANBIMA; sem ele, o do
último negócio; sem negócio recente, o valor na curva do SND. O do CRI e do CRA é o do último negócio na B3 ou, sem negócio
recente, o valor do informe que a securitizadora entrega à CVM. A tela diz qual foi usado e de que dia ele é.

Juros entram no resultado, não no saldo. A amortização devolve parte do principal: baixa o custo na mesma proporção, e o que
passar disso é ganho. No vencimento ou no resgate antecipado o papel para no último valor até a pessoa lançar o resgate.

Aqui nada espera a internet: vale o que src/debentures.py e src/credito.py já guardaram no computador, e a rotina `credito_privado` renova.
"""
from __future__ import annotations

import bisect
import calendar
import re
from datetime import date

import credito
import debentures
import fii_cvm
from db import agora_iso, conectar
from fundos_carteira import _br, _dia_valido, _numero
from lancamentos import _invalidar, _num, encerrar, movimentos_da_aplicacao

DEBENTURE, CERTIFICADO = "debentures:", "credito:"
INCENTIVADA = "Debênture incentivada"   # o texto decide a isenção de IR e o código em Bens e Direitos
INDEXADOR = {"DI": "CDI", "CDI": "CDI", "IPCA": "IPCA", "PRÉ": "PRE", "Prefixado": "PRE", "IGP-M": "IGPM"}
FIM = ("Vencimento", "Resgate Total Antecipado")
DIAS_ANBIMA, DIAS_NEGOCIO, DIAS_CURVA = 10, 30, 15   # até quantos dias cada preço vale antes de passar ao próximo
DIAS_NEGOCIO_CERTIFICADO, DIAS_INFORME = 90, 100     # CRI e CRA negociam pouco, e o informe chega um ou dois meses depois
JURO_MAX = 0.20            # juro de um mês acima disso é erro de preenchimento do informe


def eh_credito_privado(ativo) -> bool:
    return str(ativo["titulo"] or "").startswith((DEBENTURE, CERTIFICADO)) if "titulo" in ativo.keys() else False


# ------------------------------------------------------------------ o que há guardado do papel
class _Papel:
    """Preços e pagamentos de um papel, prontos para perguntar por dia. Quem herda preenche os campos."""
    cadastro: dict
    fim: str                      # vencimento ou resgate antecipado; "9999" = não se sabe
    pagos: dict[str, float]       # dia -> R$ por papel
    amortizacao: dict[str, tuple[float, float | None]]   # dia -> (R$ por papel, parte do principal)
    series: list[tuple[list[tuple[str, float]], int, str]]   # (preços por dia, validade em dias, fonte), na ordem de preferência
    taxa_hoje: str | None = None

    def avisos(self, dia: str, primeiro: str, fonte: str) -> list[str]:
        raise NotImplementedError

    def preco(self, dia: str) -> tuple[str, float, str] | None:
        """(dia do preço, preço, de onde veio) valendo em `dia`."""
        if dia >= self.fim:
            dia = date.fromordinal(date.fromisoformat(self.fim).toordinal() - 1).isoformat()
        ultimo = max((d for d in self.pagos if d <= dia), default="")   # preço de antes do pagamento ainda tem os juros dentro
        achados = []
        for serie, prazo, fonte in self.series:
            i = bisect.bisect_right(serie, dia, key=lambda x: x[0]) - 1
            if i < 0:
                continue
            d, px = serie[i]
            if d >= ultimo and (date.fromisoformat(dia) - date.fromisoformat(d)).days <= prazo:
                return d, px, fonte
            achados.append((d, px, fonte))
        return max(achados, default=None)


class _Debenture(_Papel):
    def __init__(self, cod: str, vencimento: str = ""):
        b = debentures._MEMO.get("base") or debentures._abrir("base.json.gz") or {}
        if b:
            debentures._MEMO["base"] = b
        p, h = (b.get("papeis") or {}).get(cod) or {}, debentures._abrir(f"p_{cod}.json.gz")
        self.cadastro, self.sem_historico, self.fora_da_base = p, not h, bool(b) and not p
        self.taxa_hoje = p.get("taxa_hoje_texto")
        eventos = h["eventos"] if h else []
        fins = [d for d, ev, _, sit in eventos if ev in FIM and not debentures.sem_pagamento(ev, sit)]
        self.fim = min([*fins, p.get("venc") or vencimento or "9999"])
        pagos, duvida = debentures._pagos(eventos)
        self.pagos = {d: v for d, v in sorted(pagos.items()) if d < self.fim}   # o pagamento final é o resgate, que a pessoa lança
        self.duvida = sorted(d for d in duvida if d < self.fim)
        amortizado, _ = debentures._pagos([e for e in eventos if e[1].startswith("Amortiza")])   # só a que foi paga baixa o custo
        nominal = {d: vn for d, vn, *_ in h["pu"]} if h else {}
        # parte do principal devolvida no dia; o valor nominal do dia já vem sem ela. Sem o nominal, vai o valor em reais
        self.amortizacao = {d: (min(v, self.pagos[d]), v / (nominal[d] + v) if nominal.get(d) is not None and nominal[d] + v > 0 else None)
                            for d, v in amortizado.items() if d in self.pagos}
        a, n = p.get("anbima") or {}, p.get("negocio")
        anbima = [(a["data"], a["pu"])] if a.get("pu") and a.get("data") else []
        negocios = [(d, medio) for d, _, _, _, medio, _, pct in h["negocios"] if medio and (pct or 0) <= debentures.PCT_MAX] if h else [(n["data"], n["preco"])] if n else []
        if h and p.get("confere", True) and p.get("padrao", True):
            curva = [(d, pu) for d, _, _, pu, padrao in h["pu"] if pu and padrao]
        else:
            curva = [(p["pu_data"], p["pu"])] if p.get("pu") else []
        self.series = [(anbima, DIAS_ANBIMA, "ANBIMA"), (negocios, DIAS_NEGOCIO, "último negócio"), (curva, DIAS_CURVA, "curva do SND")]

    def avisos(self, dia: str, primeiro: str, fonte: str) -> list[str]:
        out, falha = [], self.cadastro.get("falha")
        if falha and falha["alerta"]:
            out.append(f"O SND registra pagamento em atraso desde {_br(falha['desde'])}. Confira com a corretora.")
        if self.sem_historico:
            out.append("Os juros já pagos ainda não chegaram do SND: o resultado está sem eles.")
        incerto = [x for x in self.duvida if primeiro < x <= dia]
        if incerto:
            out.append(f"O SND não confirma o pagamento de {_br(incerto[-1])}, que ficou fora do resultado. Confira no extrato.")
        if self.fora_da_base and dia < self.fim:
            out.append("Este papel saiu da lista de debêntures em mercado: pode ter sido resgatado pela empresa.")
        return out


class _Certificado(_Papel):
    """CRI ou CRA. O informe da CVM traz os pagamentos por mês, sem o dia: contam no começo do mês, então quem compra no meio dele só
    passa a receber no seguinte."""

    def __init__(self, cod: str, vencimento: str = ""):
        p, negocios = credito.guardado(cod)
        self.cadastro = p
        self.fim = p.get("venc") or vencimento or "9999"
        meses = [m for m in reversed(credito._pagamentos(p, negocios)) if f"{m['mes']}-01" < self.fim] if p else []
        self.desde = meses[0]["mes"] if meses else ""
        self.pagos, self.amortizacao, self.duvida, informe = {}, {}, [], []
        for m in meses:
            d, juros, amort = f"{m['mes']}-01", m["juros"] or 0.0, m["amortizacao"] or 0.0
            ano, mes = int(d[:4]), int(d[5:7])
            if juros < 0 or amort < 0 or juros > JURO_MAX * (m["valor"] + amort):
                self.duvida.append(m["mes"])   # nem o valor desse mês serve de preço
                continue
            informe.append((f"{m['mes']}-{calendar.monthrange(ano, mes)[1]}", m["valor"]))
            if juros + amort:
                self.pagos[d] = juros + amort
                if amort:
                    self.amortizacao[d] = (amort, amort / (m["valor"] + amort))
        self.series = [([(x["data"], x["medio"]) for x in reversed(negocios)], DIAS_NEGOCIO_CERTIFICADO, "último negócio"), (informe, DIAS_INFORME, "informe da CVM")]

    def avisos(self, dia: str, primeiro: str, fonte: str) -> list[str]:
        out, mes_br = [], lambda m: f"{m[5:7]}/{m[:4]}"
        if self.cadastro.get("atraso"):
            out.append("A securitizadora informa pagamento em atraso. Confira com a corretora.")
        if fonte == "informe da CVM":
            out.append("Sem negócio recente: este é o valor informado à CVM, e o de venda pode ser bem diferente.")
        if not self.desde:
            out.append("O informe da CVM deste papel não dá para ler com segurança: o resultado está sem os juros.")
        elif primeiro[:7] < self.desde and (self.cadastro.get("emitida") or "")[:7] < self.desde:
            out.append(f"Os pagamentos guardados começam em {mes_br(self.desde)}: os anteriores ficaram fora do resultado.")
        incerto = [m for m in self.duvida if primeiro[:7] < m <= dia[:7]]
        if incerto:
            out.append(f"O pagamento de {mes_br(incerto[-1])} no informe da CVM parece errado e ficou fora do resultado. Confira no extrato.")
        return out


def _papel(ativo) -> _Papel:
    titulo, venc = ativo["titulo"], ativo["data_vencimento"] or ""
    return _Debenture(titulo[len(DEBENTURE):], venc) if titulo.startswith(DEBENTURE) else _Certificado(titulo[len(CERTIFICADO):], venc)


# ------------------------------------------------------------------ posição
def _posicao(movs: list[dict], papel: _Papel, dia: str, pago_ate: str | None = None) -> dict:
    """Quantidade, custo e juros recebidos no fim do dia. Quem compra no dia do pagamento não o recebe."""
    q = custo = juros = 0.0
    menor = 0.0
    pago_ate = pago_ate or dia
    passos = [(m["data"], 1, m) for m in movs if m["data"] <= dia] + [(d, 0, v) for d, v in papel.pagos.items() if d <= pago_ate]
    for d, eh_mov, x in sorted(passos, key=lambda p: p[:2]):
        if not eh_mov:
            caixa, (em_reais, fracao) = x * q, papel.amortizacao.get(d, (0.0, 0.0))
            baixa = custo * fracao if fracao is not None else min(custo, em_reais * q)
            custo -= baixa
            juros += caixa - baixa
        elif x["tipo"] == "aporte":
            q, custo = q + x["quantidade"], custo + x["quantidade"] * x["preco_unitario"]
        else:
            fica = max(0.0, 1 - x["quantidade"] / q) if q > 0 else 0.0
            custo, juros = custo * fica, juros * fica   # o resultado é dos papéis que ficaram, como na venda de ações
            q -= x["quantidade"]
            menor = min(menor, q)
    return {"quantidade": q, "custo": custo, "juros": juros, "menor": menor}


def avaliador(ativo, db_path=None):
    """Lê o papel uma vez e devolve a função dia -> valor da posição. O patrimônio de hoje e o gráfico usam a mesma conta."""
    papel = _papel(ativo)
    movs = movimentos_da_aplicacao(ativo, db_path)
    primeiro = movs[0]["data"] if movs else ""
    fator, fatores = 1.0, []   # preço com os pagamentos reinvestidos: mede a rentabilidade sem depender de quando a pessoa comprou
    for d, v in papel.pagos.items():
        px = papel.preco(d)
        fator *= 1 + v / px[1] if px else 1.0
        fatores.append((d, fator))

    def no_dia(dia: date) -> dict:
        d = dia.isoformat()
        if movs and not _posicao(movs, papel, d)["quantidade"]:   # vendeu tudo e recomprou depois
            return {"valor_mercado": 0.0}
        px = papel.preco(d)
        if not px:
            return {"motivo": "Ainda não há preço deste papel no computador. O app busca sozinho; enquanto isso, vale a taxa contratada."}
        data_preco, preco, fonte = px
        pos = _posicao(movs, papel, d, min(d, data_preco) if any(data_preco < x <= d for x in papel.pagos) else d)
        if pos["quantidade"] < 0:
            return {"motivo": "Os resgates passam do que foi comprado: confira os lançamentos."}
        avisos = papel.avisos(d, primeiro, fonte)
        if d < papel.fim and fonte != "informe da CVM" and (dia - date.fromisoformat(data_preco)).days > DIAS_NEGOCIO:
            avisos.append(f"O último preço é de {_br(data_preco)}: o valor de venda pode ser bem diferente.")
        i = bisect.bisect_right(fatores, data_preco, key=lambda x: x[0]) - 1
        return {"valor_mercado": round(pos["quantidade"] * preco, 2), "titulos": pos["quantidade"], "pu_venda": preco, "data_preco": data_preco, "fonte": fonte,
                "cota": preco * (fatores[i][1] if i >= 0 else 1.0), "aplicado": round(pos["custo"], 2), "juros_rs": round(pos["juros"], 2),
                "taxa_hoje": papel.taxa_hoje if fonte == "ANBIMA" else None, "avisos": avisos}
    return no_dia


def fim(ativo) -> str:
    """Vencimento, ou o dia em que a empresa resgatou o papel antes."""
    f = _papel(ativo).fim
    return "" if f == "9999" else f


def tranches(ativo, aplicado: float, db_path=None) -> list[tuple[str, float]]:
    """Compras por data, na proporção do que ainda está aplicado: a idade de cada uma decide o imposto."""
    compras = [(m["data"], m["quantidade"] * m["preco_unitario"]) for m in movimentos_da_aplicacao(ativo, db_path) if m["tipo"] == "aporte"]
    total = sum(v for _, v in compras)
    return [(d, v * aplicado / total) for d, v in compras] if total > 0 else [(ativo["data_aplicacao"] or "", aplicado)]


# ------------------------------------------------------------------ lançamentos
def _quantidade(v) -> float:
    n = _numero(v)
    return n if n == int(n) else 0.0


def _preco_estranho(papel: _Papel, dia: str, unitario: float) -> str:
    px = papel.preco(dia)
    if not px or 0.6 <= unitario / px[1] <= 1.6:
        return ""
    return (f"Isso dá R$ {_num(round(unitario, 2))} por papel, e ele valia perto de R$ {_num(round(px[1], 2))} em {_br(px[0])}. "
            "Confira se o valor é o total da compra e se a quantidade está certa.")


def _taxa_do_texto(taxa: str | None, indexador: str) -> float:
    """O número que vai no campo da renda fixa: "100% DI + 1,3%" -> 1,3; "110% do CDI" -> 110; "11.50% a.a. + IPCA" -> 11,5."""
    numeros = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", taxa or "")]
    menores = [x for x in numeros if x < 40]
    return menores[0] if menores else numeros[0] if numeros and indexador == "CDI" else 0.0


def _escolhido(classe: str, cod: str) -> dict | None:
    """Cadastro do papel que a pessoa escolheu na lista, no mesmo formato para os três."""
    if classe == "debenture":
        p = debentures._papel(cod) if debentures.CODIGO.fullmatch(cod) else None
        if not p:
            return None
        debentures._historico(cod, min(x for x in (p["emitida"], p["inicio"], p["venc"]) if x))   # pagamentos e preços; sem resposta, a rotina tenta de novo
        return {"titulo": DEBENTURE + cod, "nome": f"{p['emissor']} {p['remuneracao'] or ''}".strip(), "setor": INCENTIVADA if p["isenta"] else "Debênture",
                "indexador": INDEXADOR.get(p["indice"] or "", ""), "taxa": (p["mult"] if p["mult"] and p["mult"] != 100 else p["taxa"]) or 0.0,   # 110 = 110% do CDI; 1,6 = CDI + 1,6
                "emitida": p["emitida"], "venc": p["venc"], "papel": _Debenture(cod)}
    p = credito.guardado(cod)[0] if credito.CODIGO.fullmatch(cod) else None
    if not p:
        return None
    idx = INDEXADOR.get(p.get("indice") or "", "")
    return {"titulo": CERTIFICADO + cod, "nome": " · ".join(x for x in (p.get("nome") or p.get("securitizadora"), p.get("taxa")) if x) or cod, "setor": p["tipo"], "indexador": idx,
            "taxa": _taxa_do_texto(p.get("taxa"), idx), "emitida": p.get("emitida"), "venc": p.get("venc") or "", "papel": _Certificado(cod)}


def cadastrar(classe: str, cod: str, data: str, quantidade, valor, db_path=None) -> dict:
    """Põe na carteira um papel escolhido na busca (`classe`: debenture ou credito). Quem já o tem faz uma nova compra dele."""
    from dividendos import registrar_movimentacao
    cod = str(cod or "").strip().upper()
    n, v = _quantidade(quantidade), _numero(valor)
    dia, erro = _dia_valido(data)
    if not cod:
        return {"ok": False, "erro": "Escolha um papel da lista."}
    if not n:
        return {"ok": False, "erro": "Informe quantos papéis você comprou, em número inteiro."}
    if not v:
        return {"ok": False, "erro": "Informe quanto você pagou no total, em reais."}
    if erro:
        return {"ok": False, "erro": erro}
    p = _escolhido(classe, cod)
    if not p:
        return {"ok": False, "erro": "Escolha um papel da lista."}
    papel = p["papel"]
    if p["emitida"] and dia < p["emitida"]:
        return {"ok": False, "erro": f"{cod} foi emitido em {_br(p['emitida'])}. Confira a data."}
    if dia >= papel.fim:
        return {"ok": False, "erro": f"{cod} venceu ou foi resgatado pela empresa em {_br(papel.fim)}: não dá para comprar depois disso."}
    with conectar(db_path) as c:
        ja = c.execute("SELECT id, ticker FROM ativos WHERE titulo = ? AND COALESCE(exemplo, 0) = 0", (p["titulo"],)).fetchone()
        if ja:
            aid, tk = ja["id"], ja["ticker"]
        else:
            tk = cod if not c.execute("SELECT 1 FROM ativos WHERE UPPER(ticker) = ?", (cod,)).fetchone() else f"{'DEB' if classe == 'debenture' else p['setor']}-{cod}"
            aid = c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, indexador, taxa_anual, exemplo, criado_em, data_aplicacao, "
                            "data_vencimento, titulo) VALUES (?, ?, 'renda_fixa', ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)",
                            (tk, p["nome"], p["setor"], n, v / n, p["indexador"], p["taxa"], agora_iso(), dia, p["venc"], p["titulo"])).lastrowid
    registrar_movimentacao(tk, dia, "aporte", n, v / n, db_path=db_path)
    r = refazer(aid, db_path)
    return {"ok": True, "ticker": tk, "nome": p["nome"], "papeis": n, "unitario": v / n, "somou": bool(ja), "aplicado": r["aplicado"],
            "aviso": _preco_estranho(papel, dia, v / n)}


def movimentar(ativo, tipo: str, valor, data: str = "", total: bool = False, db_path=None, quantidade=None) -> dict:
    """Comprar mais ou vender (o resgate pela empresa é uma venda). `valor` é o total em reais."""
    from dividendos import registrar_movimentacao
    if tipo not in ("aporte", "resgate"):
        return {"ok": False, "erro": "Escolha comprar ou vender."}
    v = _numero(valor)
    if not v:
        return {"ok": False, "erro": "Informe o valor total em reais."}
    dia, erro = _dia_valido(data or date.today().isoformat())
    if erro:
        return {"ok": False, "erro": erro}
    papel = _papel(ativo)
    movs = movimentos_da_aplicacao(ativo, db_path)
    tem = _posicao(movs, papel, "9999")["quantidade"]
    total = total and tipo == "resgate"
    n = tem if total else _quantidade(quantidade)
    if n <= 0:
        return {"ok": False, "erro": "Informe a quantidade de papéis, em número inteiro."}
    if tipo == "aporte" and dia >= papel.fim:
        return {"ok": False, "erro": f"Este papel venceu ou foi resgatado em {_br(papel.fim)}: não dá para comprar depois disso."}
    emitida = papel.cadastro.get("emitida")
    if tipo == "aporte" and emitida and dia < emitida:
        return {"ok": False, "erro": f"Este papel foi emitido em {_br(emitida)}. Confira a data."}
    novo = {"id": float("inf"), "data": dia, "tipo": tipo, "quantidade": n, "preco_unitario": v / n}
    depois = _posicao(sorted([*movs, novo], key=lambda m: (m["data"], m["id"])), papel, "9999")
    if depois["menor"] < 0:
        return {"ok": False, "erro": f"Você tinha {_num(_posicao(movs, papel, dia)['quantidade'])} papéis em {_br(dia)}. Confira a quantidade, a data e as vendas já lançadas."}
    if not depois["quantidade"] and dia < movs[-1]["data"]:   # a data do encerramento decide em que ano ela sai da declaração
        return {"ok": False, "erro": f"Essa venda zera a posição, mas há um lançamento em {_br(movs[-1]['data'])}, depois dela. Apague-o e lance na ordem das datas."}
    if not depois["quantidade"]:
        return encerrar(ativo, dia, v, n, db_path)
    registrar_movimentacao(ativo["ticker"], dia, tipo, n, v / n, db_path=db_path)
    return {"ok": True, "ticker": ativo["ticker"], "aplicado": refazer(ativo["id"], db_path)["aplicado"], "zerou": False, "aviso": _preco_estranho(papel, dia, v / n)}


def venda_ficaria_sem_papel(ativo, sem_mov: int, db_path=None) -> bool:
    movs = [m for m in movimentos_da_aplicacao(ativo, db_path) if m["id"] != sem_mov]
    pos = _posicao(movs, _papel(ativo), "9999")
    return pos["menor"] < 0 or (not pos["quantidade"] and any(m["tipo"] == "resgate" for m in movs))


def refazer(ativo_id: int, db_path=None) -> dict:
    """Quantidade e custo refeitos pelos lançamentos. Sem nenhuma compra, o papel sai da carteira."""
    with conectar(db_path) as c:
        a = c.execute("SELECT * FROM ativos WHERE id = ?", (ativo_id,)).fetchone()
    movs = movimentos_da_aplicacao(a, db_path)
    pos = _posicao(movs, _papel(a), date.today().isoformat())
    with conectar(db_path) as c:
        if not any(m["tipo"] == "aporte" for m in movs):
            c.execute("DELETE FROM ativos WHERE id = ?", (ativo_id,))
        elif pos["quantidade"] > 0:
            c.execute("UPDATE ativos SET quantidade = ?, preco_medio = ?, data_aplicacao = ? WHERE id = ?",
                      (pos["quantidade"], pos["custo"] / pos["quantidade"], movs[0]["data"], ativo_id))
    _invalidar()
    return {"aplicado": round(pos["custo"], 2)}


def sincronizar(db_path=None) -> dict:
    """Renova preços e pagamentos dos papéis da carteira. Só vai à internet se há papel nela e o guardado venceu."""
    with conectar(db_path) as c:
        titulos = [r[0] for r in c.execute("SELECT DISTINCT titulo FROM ativos WHERE titulo LIKE 'debentures:%' OR titulo LIKE 'credito:%'")]
    if any(t.startswith(CERTIFICADO) for t in titulos):
        est = credito.estado()
        if est.get("aceito") and (est["vencido"] or not est["pronto"]):   # a base é grande: só quem já aceitou na tela de CRI e CRA
            credito.iniciar()
    cods = [t[len(DEBENTURE):] for t in titulos if t.startswith(DEBENTURE)]
    for cod in cods:
        p = debentures._papel(cod)
        if p:
            debentures._historico(cod, min(x for x in (p["emitida"], p["inicio"], p["venc"]) if x))
    if cods:
        import vivo
        vivo.envelhecer()
    return {"ok": True, "papeis": len(titulos)}


def bem(ativo, ano: int) -> dict | None:
    """Linha de Bens e Direitos: custo em 31/12, já sem o principal que a amortização devolveu."""
    import regras_ir
    papel = _papel(ativo)
    ate = min(papel.fim, ativo.get("encerrado_em") or "9999")
    movs = movimentos_da_aplicacao(ativo)
    atual, anterior = (_posicao(movs, papel, f"{a}-12-31") if f"{a}-12-31" < ate else {"quantidade": 0.0, "custo": 0.0} for a in (ano, ano - 1))
    if not atual["custo"] and not anterior["custo"]:
        return None
    g = regras_ir.bens_renda_fixa(ativo["setor"])
    return {"ticker": ativo["ticker"], "tipo": "renda_fixa", "grupo": g[0], "codigo": g[1], "codigo_nome": g[2], "cnpj": f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c := fii_cvm._digitos(papel.cadastro.get("cnpj") or "")) == 14 else "",
            "quantidade": atual["quantidade"], "situacao_anterior": round(anterior["custo"], 2), "situacao_atual": round(atual["custo"], 2),
            "discriminacao": f"{ativo['setor']} {ativo['titulo'].split(':')[1]}, {ativo['nome']}, vencimento em {_br(ativo['data_vencimento'] or '')}. Valor pago (custo), sem o principal já devolvido.",
            "sem_data_aplicacao": False}
