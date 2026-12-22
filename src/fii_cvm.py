"""Dados oficiais de FII e Fiagro pelo informe mensal da CVM (Dados Abertos), ligados ao ticker pelo ISIN.

Valor patrimonial da cota, patrimônio, cotas, cotistas e segmento declarado.
(Taxa de administração e DY do informe ficam de fora: FII e Fiagro usam unidades diferentes no arquivo.) Junto com preço e
proventos da memória da B3, vira a lente própria de fundo (P/VP, constância, patrimônio crescendo ou encolhendo).
O ticker só é ligado ao fundo pelo ISIN oficial; sem ISIN na CVM o dado fica indisponível, nunca adivinhado.
Quando mais de um fundo declara o mesmo ISIN (erro de preenchimento comum), o CNPJ que a B3 publica desempata.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import time
import urllib.request
import zipfile
from datetime import date

from db import BASE_DIR

CACHE = os.path.join(BASE_DIR, "data", "cvm_cache")
URL_FII = "https://dados.cvm.gov.br/dados/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_{ano}.zip"
URL_FIAGRO = "https://dados.cvm.gov.br/dados/FIAGRO/DOC/INF_MENSAL/DADOS/inf_mensal_fiagro_{am}.zip"
URL_B3 = "https://sistemaswebb3-listados.b3.com.br/fundsListedProxy/Search/{metodo}/{pedido}"
IDADE_MAX_DIAS = 7
FIAGRO_DESDE = (2025, 5)   # primeiro informe próprio; antes o Fiagro entregava o de FII
_CACHE: dict = {}
_B3_FALHOU: dict[str, float] = {}


def _sem_acento(txt: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(txt or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).upper()


def _baixar(url: str, destino: str, idade_max_dias: float | None) -> bool:
    if os.path.isfile(destino) and os.path.getsize(destino) > 1000:
        if idade_max_dias is None or time.time() - os.path.getmtime(destino) < idade_max_dias * 86400:
            return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
        if raw[:2] != b"PK":
            return os.path.isfile(destino)
        tmp = destino + ".parcial"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, destino)
        return True
    except Exception:
        return os.path.isfile(destino)


def _n(v) -> float | None:
    try:
        x = float(str(v).replace(",", "."))
        return x
    except (TypeError, ValueError):
        return None


def _csv(zf: zipfile.ZipFile, nome: str):
    if nome not in zf.namelist():
        return []
    with zf.open(nome) as fh:
        return list(csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"))


def _digitos(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


_IMOVEIS = ("Direitos_Bens_Imoveis", "Acoes_Sociedades_Atividades_FII", "Cotas_Sociedades_Atividades_FII", "FIP")
_OBRAS = ("Terrenos", "Imoveis_Renda_Construcao", "Imoveis_Venda_Construcao")


def classificar_fii(carteira: dict | None, patrimonio: float | None, segmento: str | None) -> dict | None:
    """Tipo do FII pelo critério da ANBIMA (acima de 2/3 do patrimônio) aplicado à carteira do informe mensal da CVM.

    Regras e Procedimentos ANBIMA, arts. 29 e 30: tijolo, papel ou multiestratégia, com subtipo e segmento.
    A ANBIMA classifica pelo objetivo do regulamento; aqui a conta é sobre a carteira declarada, por isso é "calculado".
    Quem tem mais de 2/3 em cotas de outros FIIs fica como "Fundos": o informe não diz se eles têm imóvel ou papel."""
    if not carteira or not patrimonio or patrimonio <= 0:
        return None
    parte = lambda *ks: sum(_n(carteira.get(k)) or 0.0 for k in ks) / patrimonio  # noqa: E731
    imoveis, fundos = parte(*_IMOVEIS), parte("FII")
    credito = parte("Total_Investido") - imoveis - fundos
    corte = 2 / 3
    subtipo = None
    if imoveis > corte:
        tipo = "Tijolo"
        renda, obras = parte("Imoveis_Renda_Acabados"), parte(*_OBRAS)
        # imóvel dentro de sociedade não diz se está pronto ou em obra: sem maioria clara, fica sem subtipo
        subtipo = "Renda" if renda > corte else "Desenvolvimento" if obras > corte else None
    elif credito > corte:
        tipo, subtipo = "Papel", "CRI" if parte("CRI", "CRI_CRA") > corte else "Híbrido"
    elif fundos > corte:
        tipo = "Fundos"
    elif credito + fundos > corte and imoveis + fundos <= corte:
        tipo, subtipo = "Papel", "Híbrido"
    else:
        tipo = "Multiestratégia"
    # pela ANBIMA, segmento de imóvel não se aplica a fundo de papel
    seg = None if tipo == "Papel" else (segmento or "").strip() or None
    return {"tipo": tipo, "subtipo": subtipo, "segmento": seg,
            "imoveis_pct": round(imoveis * 100, 1), "fundos_pct": round(fundos * 100, 1), "credito_pct": round(credito * 100, 1),
            "rotulo": " · ".join(x for x in (tipo, seg or subtipo) if x)}


def _ler_fii(zp: str, ano: int, por_isin: dict) -> None:
    with zipfile.ZipFile(zp) as zf:
        geral = _csv(zf, f"inf_mensal_fii_geral_{ano}.csv")
        comp = _csv(zf, f"inf_mensal_fii_complemento_{ano}.csv")
        ativo = _csv(zf, f"inf_mensal_fii_ativo_passivo_{ano}.csv")
    carteiras: dict = {}
    for a in ativo:
        k = (a["CNPJ_Fundo_Classe"], a["Data_Referencia"])
        if k not in carteiras or int(a.get("Versao") or 1) >= int(carteiras[k].get("Versao") or 1):
            carteiras[k] = a
    info = {}
    for g in geral:
        k = (g["CNPJ_Fundo_Classe"], g["Data_Referencia"])
        if k not in info or int(g.get("Versao") or 1) >= int(info[k].get("Versao") or 1):
            info[k] = g
    melhor = {}
    for c in comp:
        k = (c["CNPJ_Fundo_Classe"], c["Data_Referencia"])
        if k not in melhor or int(c.get("Versao") or 1) >= int(melhor[k].get("Versao") or 1):
            melhor[k] = c
    for k, c in melhor.items():
        g = info.get(k) or {}
        isin = (g.get("Codigo_ISIN") or "").strip().upper()
        if not isin:
            continue
        por_isin.setdefault(isin, []).append({
            "tipo": "FII",
            "data": k[1],
            "cnpj": k[0],
            "nome": g.get("Nome_Fundo_Classe"),
            "segmento": g.get("Segmento_Atuacao"),
            "mandato": g.get("Mandato"),
            "gestao": g.get("Tipo_Gestao"),
            "administrador": g.get("Nome_Administrador"),
            "administrador_cnpj": g.get("CNPJ_Administrador"),
            "administrador_site": g.get("Site"),
            "administrador_email": g.get("Email"),
            "inicio": g.get("Data_Funcionamento"),
            "publico_alvo": g.get("Publico_Alvo"),
            "prazo": g.get("Prazo_Duracao"),
            "exercicio": g.get("Encerramento_Exercicio_Social"),
            "vp_cota": _n(c.get("Valor_Patrimonial_Cotas")),
            "patrimonio": _n(c.get("Patrimonio_Liquido")),
            "cotas": _n(c.get("Cotas_Emitidas")),
            "cotistas": _n(c.get("Total_Numero_Cotistas")),
            "classificacao": classificar_fii(carteiras.get(k), _n(c.get("Patrimonio_Liquido")), g.get("Segmento_Atuacao")),
        })


_CREDITO_AGRO = ("Titulos_Securitizacao", "Valor_Titulos_Credito", "Titulos_Divida_Corporativa", "Ativos_Financeiros_Emissao_IF", "Demais_Direitos_Creditorios")


def classificar_fiagro(c: dict, anexo: str | None) -> dict:
    """Tipo do Fiagro pela carteira declarada, com o mesmo corte de dois terços que a ANBIMA usa para FII.

    A ANBIMA não tem essa divisão para Fiagro: o rótulo é conta do app. Sem carteira que chegue a um terço do patrimônio
    (fundo novo ou só com valores a receber), fica só o anexo da Resolução CVM 175 que o fundo declara seguir."""
    pl = _n(c.get("Patrimonio_Liquido"))
    vazio = {"tipo": "Fiagro", "subtipo": anexo, "segmento": None, "rotulo": anexo or ""}
    if not pl or pl <= 0:
        return vazio
    parte = lambda *ks: sum(_n(c.get(k)) or 0.0 for k in ks) / pl  # noqa: E731
    terras, fundos, credito = parte("Imoveis_Rurais"), parte("Cotas_Fundos_Investimento"), parte(*_CREDITO_AGRO)
    empresas = parte("Participacoes_Societarias", "Titulos_Participacoes_Societarias")
    if terras + fundos + credito + empresas < 1 / 3:
        return vazio
    corte = 2 / 3
    tipo = ("Terras" if terras > corte else "Participações" if empresas > corte else "Fundos" if fundos > corte
            else "Crédito" if credito > corte or (credito > fundos and credito + fundos > corte) else "Multiestratégia")
    return {"tipo": tipo, "subtipo": anexo, "segmento": None, "rotulo": tipo, "terras_pct": round(terras * 100, 1),
            "credito_pct": round(credito * 100, 1), "fundos_pct": round(fundos * 100, 1), "empresas_pct": round(empresas * 100, 1)}


def linhas_fiagro(zp: str, am: str) -> tuple[list[dict], set[str]]:
    """(última versão de cada fundo no mês, CNPJs com mais de uma subclasse com cotas)."""
    with zipfile.ZipFile(zp) as zf:
        melhor: dict[str, dict] = {}
        for c in _csv(zf, f"inf_mensal_fiagro_{am}.csv"):
            k = _digitos(c.get("CNPJ_Classe"))
            if k not in melhor or (_n(c.get("Versao")) or 1) >= (_n(melhor[k].get("Versao")) or 1):
                melhor[k] = c
        cotas: dict[str, set] = {}
        for s in _csv(zf, f"inf_mensal_fiagro_subclasse_{am}.csv"):
            if (_n(s.get("Numero_Cotas")) or 0) > 0:
                cotas.setdefault(_digitos(s.get("CNPJ_Classe")), set()).add(s.get("Nome_Subclasse"))
    return list(melhor.values()), {k for k, v in cotas.items() if len(v) > 1}


def _ler_fiagro(zp: str, am: str, por_isin: dict) -> None:
    linhas, varias = linhas_fiagro(zp, am)
    for c in linhas:
        # há Fiagro que não declara ISIN (AAGR11, BRFT11): fica guardado pelo CNPJ, que é como a B3 o liga ao código
        isin = (c.get("Codigo_ISIN") or "").strip().upper() or "CNPJ" + _digitos(c.get("CNPJ_Classe"))
        # o Fiagro segue também o anexo da categoria em que mais investe (Resolução CVM 175, Anexo VI, art. 2º)
        anexos = set(re.findall(r"\b(II|III|IV)\b", (c.get("Regra_Anexo") or "").upper()))
        regra = {"II": "Direitos creditórios", "III": "Imobiliário", "IV": "Participações"}[anexos.pop()] if len(anexos) == 1 else None
        # com mais de uma subclasse, ou uma cota só para o fundo inteiro, o valor declarado não é o da cota que negocia na bolsa
        vp = None if _digitos(c.get("CNPJ_Classe")) in varias or (_n(c.get("Cotas_Emitidas")) or 0) <= 1 else _n(c.get("Valor_Patrimonial_Cotas"))
        por_isin.setdefault(isin, []).append({
            "tipo": "Fiagro",
            "classificacao": classificar_fiagro(c, regra),
            "data": c.get("Data_Referencia"),
            "cnpj": c.get("CNPJ_Classe"),
            "nome": c.get("Nome_Classe"),
            "segmento": "Agronegócio",
            "administrador": c.get("Nome_Administrador"),
            "administrador_cnpj": c.get("CNPJ_Administrador"),
            "administrador_site": c.get("Site"),
            "administrador_email": c.get("Email_Administrador"),
            "gestor": c.get("Nome_Gestor"),
            "inicio": c.get("Data_Registro"),
            "publico_alvo": c.get("Publico_Alvo"),
            "exercicio": c.get("Encerramento_Exercicio_Social"),
            "dy_mes": _n(c.get("Dividend_Yield_Mes")),
            "vp_cota": vp or None,
            "patrimonio": _n(c.get("Patrimonio_Liquido")),
            "cotas": _n(c.get("Cotas_Emitidas")),
            "cotistas": _n(c.get("Numero_Cotistas")),
        })


def indice(baixar: bool = True) -> dict[str, list[dict]]:
    """ISIN -> registros mensais (do mais velho ao mais novo): FII dos últimos ~2 anos, Fiagro desde o primeiro informe próprio.

    baixar=False lê só os zips já em cache (busca/ficha sem rede).
    """
    os.makedirs(CACHE, exist_ok=True)
    hoje = date.today()
    arquivos = []

    def _tem(zp: str, url: str, idade) -> bool:
        return _baixar(url, zp, idade) if baixar else (os.path.isfile(zp) and os.path.getsize(zp) > 1000)

    for ano in (hoje.year - 1, hoje.year):
        zp = os.path.join(CACHE, f"inf_mensal_fii_{ano}.zip")
        if _tem(zp, URL_FII.format(ano=ano), None if ano < hoje.year else IDADE_MAX_DIAS):
            arquivos.append(("fii", str(ano), zp))
    for i in range(1, (hoje.year - FIAGRO_DESDE[0]) * 12 + hoje.month - FIAGRO_DESDE[1] + 1):  # o do mês corrente ainda não existe
        a, m = divmod(hoje.year * 12 + hoje.month - 1 - i, 12)
        am = f"{a}{m + 1:02d}"
        zp = os.path.join(CACHE, f"inf_mensal_fiagro_{am}.zip")
        if _tem(zp, URL_FIAGRO.format(am=am), None if i > 2 else IDADE_MAX_DIAS):
            arquivos.append(("fiagro", am, zp))
    chave = [(z, os.path.getmtime(z)) for _, _, z in arquivos]
    if _CACHE.get("chave") == chave:
        return _CACHE["indice"]
    por_isin: dict[str, list[dict]] = {}
    for tipo, ref, zp in arquivos:
        try:
            if tipo == "fii":
                _ler_fii(zp, int(ref), por_isin)
            else:
                _ler_fiagro(zp, ref, por_isin)
        except Exception:
            continue
    for v in por_isin.values():
        v.sort(key=lambda r: (r["data"] or "", r["tipo"]))   # no mês em que entregou os dois informes, o de Fiagro fica por último e vale
    _CACHE.update(chave=chave, indice=por_isin)
    return por_isin


def _pedir_b3(metodo: str, pedido: dict) -> dict:
    url = URL_B3.format(metodo=metodo, pedido=base64.b64encode(json.dumps(pedido).encode()).decode())
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def cnpj_b3(ticker: str, baixar: bool = True) -> str | None:
    """CNPJ do fundo listado, publicado pela B3 e guardado em cache (o CNPJ de um código não muda)."""
    sigla = (ticker or "").strip().upper()[:4]
    arq = os.path.join(CACHE, "b3_cnpj_fundos.json")
    try:
        with open(arq, encoding="utf-8") as fh:
            guardado = json.load(fh)
    except (OSError, ValueError):
        guardado = {}
    if sigla in guardado or not baixar or time.time() - _B3_FALHOU.get(sigla, 0) < 600:
        return guardado.get(sigla)
    try:
        lista = _pedir_b3("GetListFunds", {"language": "pt-br", "typeFund": "FII", "pageNumber": 1, "pageSize": 20, "keyword": sigla})
        fundo = next(x for x in lista.get("results") or [] if x.get("acronym") == sigla)
        d = _pedir_b3("GetDetailFund", {"language": "pt-br", "idFNET": fundo["id"], "idCEM": sigla, "typeFund": "FII"})
        cnpj = _digitos(d.get("cnpj"))
        if len(cnpj) != 14:
            raise ValueError("B3 sem CNPJ")
        os.makedirs(CACHE, exist_ok=True)
        with open(arq + ".parcial", "w", encoding="utf-8") as fh:
            json.dump({**guardado, sigla: cnpj}, fh)
        os.replace(arq + ".parcial", arq)
        return cnpj
    except Exception:  # B3 fora do ar ou fundo deslistado: tenta de novo daqui a 10 minutos
        _B3_FALHOU[sigla] = time.time()
        return None


def _cnpj_fiagro(ticker: str, baixar: bool) -> str | None:
    import etf_cvm
    f = etf_cvm.fundo_b3(ticker)
    if not f or f["classe"] != "fiagro":
        return None
    return f.get("cnpj") or (etf_cvm.cnpj(ticker) if baixar else None)


def _do_cnpj(todos: dict, cnpj: str) -> list[dict]:
    if _CACHE.get("por_cnpj_de") is not todos:
        por: dict[str, list] = {}
        for v in todos.values():
            for r in v:
                por.setdefault(_digitos(r.get("cnpj")), []).append(r)
        for v in por.values():
            v.sort(key=lambda r: (r["data"] or "", r["tipo"]))
        _CACHE.update(por_cnpj_de=todos, por_cnpj=por)
    return _CACHE["por_cnpj"].get(cnpj, [])


def registros(ticker: str, isin: str | None, baixar: bool = True) -> list[dict]:
    """Informes mensais só do fundo dono do ticker. ISIN declarado por mais de um CNPJ sem desempate da B3 volta vazio.

    Fiagro é ligado pelo CNPJ que a B3 publica: KNCA11 declara à CVM um ISIN que não é o da bolsa, e VHFA11 trocou o dele."""
    todos = indice(baixar=baixar)
    dono = _cnpj_fiagro(ticker, baixar)
    if dono:   # sem informe deste CNPJ, o ISIN levaria ao fundo de outro
        return _do_cnpj(todos, dono)
    regs = todos.get(isin or "") or []
    if len({_digitos(r.get("cnpj")) for r in regs}) < 2:
        return regs
    dono = cnpj_b3(ticker, baixar)
    return [r for r in regs if _digitos(r.get("cnpj")) == dono] if dono else []


def confirmar_donos() -> None:
    """Pergunta à B3 o CNPJ dos papéis cujo ISIN mais de um fundo declarou. Roda na sincronização, que já usa a rede."""
    import bolsa_historica as bh
    if not os.path.isfile(bh.caminho_banco()):
        return
    disputados = {i for i, regs in indice(baixar=False).items() if len({_digitos(r.get("cnpj")) for r in regs}) > 1}
    conn = bh.conectar()
    try:
        tks = [t for t, i in conn.execute("SELECT ticker, isin FROM ticker_isin") if i in disputados]
    finally:
        conn.close()
    for t in tks:
        cnpj_b3(t)


def classificacoes(tickers) -> dict[str, dict]:
    """Classificação de vários FIIs e Fiagros de uma vez, só com o que já está no computador."""
    import bolsa_historica as bh
    tks = {str(t).upper() for t in tickers}
    if not tks or not os.path.isfile(bh.caminho_banco()):
        return {}
    conn = bh.conectar()
    try:
        isins = {t: i for t, i in conn.execute("SELECT ticker, isin FROM ticker_isin ORDER BY ultimo") if t in tks}
    finally:
        conn.close()
    out = {}
    for t, i in isins.items():
        regs = registros(t, i, baixar=False)
        if regs and regs[-1].get("classificacao"):
            out[t] = regs[-1]["classificacao"]
    return out


def registro_b3(ticker: str) -> dict | None:
    """Consulta local sem cache negativo: a sincronização pode cadastrar o papel durante a sessão."""
    import sqlite3
    import bolsa_historica as bh
    tk = (ticker or "").strip().upper()
    if not tk:
        return None
    if not os.path.isfile(bh.caminho_banco()):
        return None
    reg = None
    try:
        conn = bh.conectar()
        try:
            r = conn.execute(
                "SELECT nome, especificacao, codbdi, isin FROM ativo_b3 WHERE ticker = ?", (tk,)
            ).fetchone()
            risin = conn.execute(
                "SELECT isin FROM ticker_isin WHERE ticker = ? ORDER BY ultimo DESC LIMIT 1", (tk,)
            ).fetchone()
        finally:
            conn.close()
        if r or risin:
            reg = {
                "nome": (r["nome"] or "").strip() if r else None,
                "especificacao": (r["especificacao"] or "").strip().upper() if r else None,
                "codbdi": str(r["codbdi"] or "").strip() if r and r["codbdi"] else None,
                "isin": ((risin[0] if risin else None) or (r["isin"] if r else None) or "").strip().upper() or None,
            }
    except sqlite3.OperationalError:
        return None
    return reg


def classe_pelo_local(ticker: str) -> dict:
    """Classe do papel só com evidência local (sem rede), sem chutar pelo final 11 nem pelo CTF isolado.

    Retorna {ticker, classe, subtipo, nome, isin, codbdi, confirmado_cota, fonte}.
    classe: fii/fiagro/etf/fi_infra/fip/bdr/acao_br quando a evidência decide; "pendente" quando o papel está
    confirmado como cota de fundo (ISIN CTF ou codbdi 14 da B3) mas nada confiável diz qual fundo é;
    None quando não há evidência local nenhuma.
    """
    tk = (ticker or "").strip().upper()
    out = {"ticker": tk, "classe": None, "subtipo": None, "nome": None, "isin": None,
           "codbdi": None, "confirmado_cota": False, "fonte": None}
    if not tk:
        return out
    reg = registro_b3(tk) or {}
    out.update(isin=reg.get("isin"), codbdi=reg.get("codbdi"), nome=reg.get("nome") or None)
    isin = out["isin"]
    nome_b3 = _sem_acento(out["nome"])
    espec = (reg.get("especificacao") or "").upper()
    codbdi = out["codbdi"] or ""

    def _decide(classe: str, subtipo: str, fonte: str, nome: str | None = None) -> dict:
        out.update(classe=classe, subtipo=subtipo, fonte=fonte, confirmado_cota=True)
        if nome:
            out["nome"] = nome
        return out

    # 1) Informe mensal da CVM já em cache: ISIN presente = FII ou Fiagro, sem margem para chute.
    if isin and (isin[6:9] == "CTF" or codbdi in ("12", "13", "14")):
        try:
            regs = indice(baixar=False).get(isin) or []
        except Exception:
            regs = []
        if regs:
            ult = (registros(tk, isin, baixar=False) or [{**regs[-1], "nome": None}])[-1]
            if (ult.get("tipo") or "").lower() == "fiagro":
                return _decide("fiagro", "FIAGRO", "Informe mensal Fiagro da CVM (cache local)", ult.get("nome"))
            return _decide("fii", "FII", f"Informe mensal {ult.get('tipo') or 'FII'} da CVM (cache local)", ult.get("nome"))

    # 2) Lista de fundos da B3 já em cache: o COTAHIST põe ETF, FI-Infra e FIP no mesmo código, e omite ETF de renda fixa.
    from etf_cvm import fundo_b3
    listado = fundo_b3(tk)
    if listado:
        return _decide(listado["classe"], listado["classe"].upper().replace("_", "-"), "Lista de fundos da B3", out["nome"] or listado["nome"])

    # 2.1) Código de distribuição da B3 no COTAHIST: é a bolsa que separa o que negocia.
    if codbdi == "12":
        return _decide("fii", "FII", "B3 (codbdi 12)")
    if codbdi == "13":
        return _decide("fiagro", "FIAGRO", "B3 (codbdi 13)")
    if codbdi == "14" and (espec.startswith("CI") or (isin and isin[6:9] == "CTF")):
        eh_agro = "FIAGRO" in nome_b3 or "CADEIAS PRODUTIVAS" in nome_b3 or "AGROINDUSTRIAL" in nome_b3
        if nome_b3.startswith("FII ") or ("IMOBILIARIO" in nome_b3 and not eh_agro):
            return _decide("fii", "FII", "B3 (codbdi 14, nome do papel)")
        if eh_agro:
            return _decide("fiagro", "FIAGRO", "B3 (codbdi 14, nome do papel)")
        if ("ETF" in nome_b3 or "FUNDO DE INDICE" in nome_b3 or nome_b3.startswith(("ISHARES", "IT NOW", "TREND", "TRD ", "INVESTO"))):
            return _decide("etf", "ETF", "B3 (codbdi 14, nome do papel)")
        if ("INFRA" in nome_b3 or "INCENTIVAD" in nome_b3) and "FIP" not in nome_b3 and "PARTICIPA" not in nome_b3:
            return _decide("fi_infra", "FI-INFRA", "B3 (codbdi 14, nome do papel)")
    if codbdi in ("34", "35", "36"):
        out.update(classe="bdr", subtipo="BDR", fonte="B3 (codbdi 34/35/36)")
        return out
    if codbdi in ("02", "05", "06", "07", "08"):
        if espec.startswith("UNT"):
            out.update(classe="acao_br", subtipo="UNIT", fonte="B3 (especificação UNT)")
            return out
        if espec.startswith("DR"):
            out.update(classe="bdr", subtipo="BDR", fonte="B3 (especificação DR)")
            return out
        if espec.startswith("ON"):
            out.update(classe="acao_br", subtipo="ON", fonte="B3 (especificação ON)")
            return out
        if espec.startswith("PN"):
            out.update(classe="acao_br", subtipo="PN", fonte="B3 (especificação PN)")
            return out

    # 3) Registro curado local por raiz (só tickers B3 de fundo, sufixo 11): setor de FII/ETF do cadastro decide.
    # O sufixo só limita a consulta; quem decide é o registro curado da raiz, nunca o final do ticker.
    if tk.endswith("11") and re.fullmatch(r"[A-Z]{4}\d{1,2}", tk):
        try:
            from identidade import identificar_ativo
            ident = identificar_ativo(tk, classe="acao_br")
            if ident.get("fonte_classificacao") == "registro_canonico_cvm_b3":
                sid, companhia = ident.get("setor_id") or "", ident.get("companhia") or ""
                if sid == "fii_tijolo":
                    return _decide("fii", "FII", "Registro curado local", companhia)
                if sid == "fii_papel_credito":
                    if "FIAGRO" in companhia.upper():
                        return _decide("fiagro", "FIAGRO", "Registro curado local", companhia)
                    return _decide("fii", "FII", "Registro curado local", companhia)
                if sid == "etf_indice":
                    return _decide("etf", "ETF", "Registro curado local", companhia)
        except Exception:
            pass

    # 4) CTF isolado (meio do ISIN) só confirma cota de fundo; sem o item 1/2/3, não diz qual fundo.
    if (isin and isin[6:9] == "CTF") or (codbdi == "14" and espec.startswith("CI")):
        return _decide("pendente", "PENDENTE", "B3: cota de fundo sem tipo confiável")

    # 5) Unit pela composição oficial na CVM (ações por papel > 1).
    if tk.endswith("11"):
        try:
            from demonstracoes import acoes_por_papel
            if acoes_por_papel(tk) > 1:
                out.update(classe="acao_br", subtipo="UNIT", fonte="Composição CVM da unit")
                return out
        except Exception:
            pass
    return out


def isin_do_ticker(ticker: str) -> str | None:
    try:
        import bolsa_historica as bh
        conn = bh.conectar()
        try:
            r = conn.execute("SELECT isin FROM ticker_isin WHERE ticker = ? ORDER BY ultimo DESC LIMIT 1", (ticker.strip().upper(),)).fetchone()
        finally:
            conn.close()
        return r[0] if r else None
    except Exception:
        return None


def dados_fundo(ticker: str, baixar: bool = True) -> dict:
    """Último informe do fundo + variação do valor patrimonial da cota em 12 meses.

    baixar=False lê só os zips já em cache (quem decide classe na busca não pode ir à rede).
    """
    import etf_cvm
    listado = etf_cvm.fundo_b3(ticker) or {}
    if listado.get("classe") == "fi_infra":
        import fi_infra
        return fi_infra.dados(ticker, baixar)
    isin = isin_do_ticker(ticker)
    if not isin:
        return {"ok": False, "motivo": "Papel sem ISIN na memória da B3."}
    todos = indice(baixar=baixar).get(isin, [])
    do_fundo = registros(ticker, isin, baixar)
    regs = [r for r in do_fundo if r.get("vp_cota")]
    if do_fundo and do_fundo[-1]["tipo"] == "Fiagro" and not do_fundo[-1].get("vp_cota"):
        return {"ok": False, "isin": isin, **do_fundo[-1], "nome": listado.get("nome") or do_fundo[-1].get("nome"),
                "motivo": "O informe da CVM não traz valor patrimonial da cota negociada na bolsa: o fundo tem mais de uma subclasse ou declara o patrimônio como uma cota só. Por isso não há P/VP."}
    if todos and not regs and len({_digitos(r.get("cnpj")) for r in todos}) > 1:
        return {"ok": False, "isin": isin,
                "motivo": "Mais de um fundo declarou este código à CVM e a B3 não confirmou o CNPJ do papel. Sem a confirmação, os dados ficam de fora."}
    if not regs:
        return {"ok": False, "isin": isin,
                "motivo": "A CVM não publicou o ISIN deste fundo no informe mensal, então não dá para ligar o papel ao fundo com segurança."}
    ult = regs[-1]
    alvo = f"{int(ult['data'][:4]) - 1}{ult['data'][4:]}"
    antes = next((r for r in reversed(regs) if r["data"] <= alvo), None)
    var_vp = (ult["vp_cota"] / antes["vp_cota"] - 1) * 100 if antes and antes["vp_cota"] else None
    if var_vp is not None and not -50 < var_vp < 100 and ult.get("patrimonio") and antes.get("patrimonio") and 0.6 < ult["patrimonio"] / antes["patrimonio"] < 1.6:
        var_vp = None   # a cota mudou muito e o patrimônio não: foi desdobramento ou grupamento de cotas, não ganho nem perda
    if ult["tipo"] == "Fiagro" and listado.get("nome"):
        ult = {**ult, "nome": listado["nome"]}   # a CVM abrevia o nome até ficar ilegível ("CLASSE Ú. D. C. D. V. C. F.")
    return {"ok": True, "isin": isin, **ult, "vp_cota_12m_antes": antes["vp_cota"] if antes else None,
            "data_12m_antes": antes["data"] if antes else None, "variacao_vp_12m_pct": round(var_vp, 2) if var_vp is not None else None,
            "fonte": f"Informe mensal {ult['tipo']} da CVM ({ult['data'][:7]})"}
