"""Empresas listadas pelos arquivos abertos da CVM: balanços desde 2010, cadastro e fundos que têm o papel.

Os balanços vêm de DFP (ano) e ITR (trimestre), sempre do exercício próprio de cada documento, nunca da coluna de
comparação. Só as tabelas usadas são lidas de dentro do zip remoto. Ficam em `companhias.db`, ao lado da memória da bolsa,
porque um exercício de todas as empresas pesa demais para ser relido a cada página.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import threading
import time
import zipfile
import zlib
from datetime import date, timedelta
from statistics import median

import bolsa_historica as bh
import demonstracoes
import etf_cvm
import fii_cvm

URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/{doc}/DADOS/{baixo}_cia_aberta_{ano}.zip"
PRIMEIRO_ANO = 2010
ANOS_ITR = 5
RELER_DIAS = 7                # o ano corrente e o anterior recebem entregas e reapresentações o tempo todo
DIAS_SIGILO = 92              # fundo pode esconder a carteira por 90 dias: só vale mês já aberto
MAXIMO_FUNDOS = 100
TABELAS = {"BPA": "BPA", "BPP": "BPP", "DRE": "DRE", "DFC_MI": "DFC", "DFC_MD": "DFC", "DVA": "DVA"}
NOME_TABELA = {"DRE": "Resultado", "BPA": "Ativo", "BPP": "Passivo e patrimônio", "DFC": "Fluxo de caixa", "DVA": "Valor adicionado"}
_FINANCEIRO = re.compile(r"intermedia[cç][aã]o financeira|seguradora", re.I)
_SEGURADORA_NO_PLANO_COMUM = {"02149205000169"}   # Porto Seguro; o setor da CVM não serve de regra porque junta corretoras
# medidas que o plano de contas de banco e seguradora não sustenta
SEM_SENTIDO_FINANCEIRO = ("margem_liquida", "margem_ebit", "margem_bruta", "roic", "ebit_ev", "div_pl", "liquidez_corrente", "ev_ebitda", "fcf")

_TRAVA = threading.Lock()
_ESTADO: dict = {"rodando": False}


def _banco() -> sqlite3.Connection:
    c = sqlite3.connect(os.path.join(os.path.dirname(bh.caminho_banco()), "companhias.db"), timeout=30)
    c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS arquivo (nome TEXT PRIMARY KEY, lido_em REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS periodo (cnpj TEXT, doc TEXT, ref TEXT, dados BLOB NOT NULL, PRIMARY KEY (cnpj, doc, ref));
        CREATE TABLE IF NOT EXISTS posse (chave TEXT, cnpj TEXT, nome TEXT, valor REAL, patrimonio REAL, PRIMARY KEY (chave, cnpj));
    """)
    return c


def _abrir(url: str) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BufferedReader(etf_cvm._Remoto(url), 1 << 20))


# ------------------------------------------------------------------ leitura dos arquivos
def _ler_tabela(zf: zipfile.ZipFile, nome: str, cnpjs: set[str], pular: set, out: dict, tabela: str, base: str) -> None:
    """Junta em out[(cnpj, ref)][versao][tabela][inicio] as contas do exercício corrente das empresas pedidas."""
    if nome not in zf.namelist():
        return
    linhas = zf.read(nome).decode("latin1").splitlines()
    col = {k: i for i, k in enumerate(linhas[0].split(";"))}
    fim, ini, entrega = col["DT_FIM_EXERC"], col.get("DT_INI_EXERC"), col.get("DT_REFER")
    for bruta in linhas[1:]:
        cnpj = re.sub(r"\D", "", bruta[:18])
        if cnpj not in cnpjs:
            continue
        x = bruta.split(";")
        if len(x) != len(col) or x[col["MOEDA"]] != "REAL":
            continue
        ref, destino = x[fim], tabela
        if not x[col["ORDEM_EXERC"]].startswith("ÚLT"):
            # dos meses de comparação só interessam os nove do ano anterior: reapresentados, dão o 4º trimestre na base do DFP
            if ini is None or not x[entrega].endswith("-09-30") or not x[ini].endswith("-01-01") or ref != f"{int(x[entrega][:4]) - 1}-09-30":
                continue
            ref, destino = x[entrega], tabela + "_ANTES"
        if (cnpj, ref) in pular:
            continue
        conta, valor = x[col["CD_CONTA"]], float(x[col["VL_CONTA"]] or 0)
        if x[col["ESCALA_MOEDA"]] == "MIL" and not conta.startswith("3.99"):   # lucro por ação já vem em reais
            valor *= 1000
        versao = out.setdefault((cnpj, ref), {}).setdefault(int(x[col["VERSAO"]] or 1), {"base": base})
        versao.setdefault(destino, {}).setdefault(x[ini] if ini is not None else "", []).append([conta, x[col["DS_CONTA"]].strip(), valor])


def _ler_arquivo(doc: str, ano: int, cnpjs: set[str]) -> int:
    baixo = doc.lower()
    achados: dict = {}
    with _abrir(URL.format(doc=doc, baixo=baixo, ano=ano)) as zf:
        for base in ("con", "ind"):   # o individual só serve a quem não publica consolidado naquele período
            if base == "ind":   # a TIM entrega o consolidado em branco quando não consolida ninguém
                for k in [k for k, versoes in achados.items() if not any(v for t in ("BPA", "DRE") for r in versoes[max(versoes)].get(t, {}).values() for _, _, v in r)]:
                    del achados[k]
            pular = set(achados)
            for sufixo, tabela in TABELAS.items():
                _ler_tabela(zf, f"{baixo}_cia_aberta_{sufixo}_{base}_{ano}.csv", cnpjs, pular, achados, tabela, base)
    linhas = []
    for (cnpj, ref), versoes in achados.items():
        v = max(versoes)
        dados = zlib.compress(json.dumps({"versao": v, **versoes[v]}, ensure_ascii=False).encode())
        linhas.append((cnpj, doc, ref, dados))
    if not linhas:
        raise ValueError(f"{doc} {ano} sem empresas")
    c = _banco()
    try:
        with c:
            c.executemany("INSERT OR REPLACE INTO periodo VALUES (?,?,?,?)", linhas)
            c.execute("INSERT OR REPLACE INTO arquivo VALUES (?,?)", (f"{doc}{ano}", time.time()))
    finally:
        c.close()
    return len(linhas)


def _faltam() -> list[tuple[str, int]]:
    """Arquivos por ler, do mais útil ao menos: exercícios recentes, trimestres recentes e depois o passado."""
    hoje = date.today().year
    todos = [("DFP", a) for a in range(hoje, hoje - 4, -1)] + [("ITR", a) for a in range(hoje, hoje - ANOS_ITR, -1)]
    todos += [("DFP", a) for a in range(hoje - 4, PRIMEIRO_ANO - 1, -1)]
    c = _banco()
    try:
        lidos = dict(c.execute("SELECT nome, lido_em FROM arquivo"))
    finally:
        c.close()
    return [(d, a) for d, a in todos if etf_cvm._tentar(f"cia:{d}{a}") and
            (f"{d}{a}" not in lidos or (a >= hoje - 1 and time.time() - lidos[f"{d}{a}"] > RELER_DIAS * 86400))]


def _trabalhar() -> None:
    try:
        cnpjs = set(demonstracoes.mapa_ticker_cnpj().values())
        if not cnpjs:
            return
        for doc, ano in _faltam():
            try:
                _ler_arquivo(doc, ano, cnpjs)
            except Exception:  # ainda não publicado ou CVM fora do ar: tenta de novo depois
                etf_cvm._FALHOU[f"cia:{doc}{ano}"] = time.time()
        if _mes_aberto() and etf_cvm._tentar("posse"):
            try:
                _ler_posse(_mes_aberto())
            except Exception:
                etf_cvm._FALHOU["posse"] = time.time()
    finally:
        with _TRAVA:
            _ESTADO["rodando"] = False


def preparar(esperar: bool = False) -> bool:
    """Lê em segundo plano o que falta. Devolve se ainda há leitura em andamento."""
    with _TRAVA:
        if not _ESTADO["rodando"]:
            if not _faltam() and not _mes_aberto():
                return False
            _ESTADO["rodando"] = True
            fio = _ESTADO["fio"] = threading.Thread(target=_trabalhar, name="companhias-cvm", daemon=True)
            fio.start()
    if esperar:
        _ESTADO["fio"].join()
    return _ESTADO["rodando"]


# ------------------------------------------------------------------ indicadores
def _por_nome(contas: list, padrao: str, nivel: int | None = None, dentro: str = ""):
    return next((v for cd, ds, v in contas if (nivel is None or cd.count(".") == nivel) and cd.startswith(dentro) and re.search(padrao, ds, re.I)), None)


def _campos(tabelas: dict[str, list]) -> dict:
    """Contas que a tela usa, achadas pelo nome oficial: cada setor tem um plano de contas."""
    vals, nomes = {}, {}
    for contas in tabelas.values():
        for cd, ds, v in contas:
            vals.setdefault(cd, v)
            nomes.setdefault(cd, ds)
    if not vals:
        return {}
    c = demonstracoes.contas_padrao(vals, nomes)
    bpp, dva, dre = tabelas.get("BPP") or [], tabelas.get("DVA") or [], tabelas.get("DRE") or []
    cd_pl = next((cd for cd, ds, _ in bpp if cd.count(".") == 1 and re.match(r"patrim[oô]nio l[ií]quido", ds, re.I)), None)
    minoritarios = _por_nome(bpp, r"n[aã]o[ -]controlador", 2, cd_pl + ".") if cd_pl else None
    if c["receita"] is None:   # holding e seguradora com 3.01 zerada: sem receita não há lucro bruto
        c["lucro_bruto"] = None
    distrib = next((cd for cd, ds, _ in dva if cd.count(".") == 1 and re.match(r"distribui[cç][aã]o do valor adicionado", ds, re.I)), None)
    parte = lambda p: _por_nome(dva, p, 2, distrib + ".") if distrib else None  # noqa: E731
    proprios = next((cd for cd, ds, _ in dva if distrib and cd.startswith(distrib + ".") and cd.count(".") == 2 and re.search("capitais pr[oó]prios", ds, re.I)), None)
    declarados = [v for cd, ds, v in dva if proprios and cd.startswith(proprios + ".") and cd.count(".") == 3
                  and re.match(r"juros sobre o capital pr[oó]prio|dividendos", ds, re.I)]
    return {k: c.get(k) for k in ("receita", "lucro_bruto", "ebit", "lucro_liquido", "lucro_total", "ativo_total", "ativo_circulante", "passivo_circulante",
                                  "patrimonio_liquido", "caixa", "divida_total", "fco", "capex")} | {
        "fci": vals.get("6.02"), "fcf": vals.get("6.03"),
        # há minoritários no patrimônio, mas a empresa não disse quanto do lucro é deles
        "sem_divisao": bool(minoritarios) and not c["lucro_dividido"], "minoritarios": bool(minoritarios), "lucro_dividido": c["lucro_dividido"],
        "pl_controladores": c["patrimonio_liquido"] - (minoritarios or 0) if c["patrimonio_liquido"] is not None else None,
        "valor_adicionado": _por_nome(dva, r"^valor adicionado total a distribuir", 1), "dva_pessoal": parte(r"^pessoal"),
        "dva_impostos": parte(r"^impostos"), "dva_terceiros": parte(r"capitais de terceiros"), "dva_proprios": parte(r"capitais pr[oó]prios"),
        "declarados": sum(declarados) if declarados else None,
        "lpa_on": _por_nome(dre, r"^ON\b", 3, "3.99.01"), "lpa_pn": _por_nome(dre, r"^PN", 3, "3.99.01")}


FLUXOS = ("receita", "lucro_bruto", "ebit", "lucro_liquido", "lucro_total", "fco", "capex", "fci", "fcf", "valor_adicionado", "dva_pessoal", "dva_impostos",
          "dva_terceiros", "dva_proprios", "declarados")


def _razao(a, b, vezes=100, casas=2):
    return round(a / b * vezes, casas) if a is not None and b else None


def _derivar(x: dict, financeiro: bool, lucro_12m: float | None, total: bool = False) -> dict:
    """Razões do período. ROE e ROA usam lucro de 12 meses; ROE é do acionista da empresa, sem a parte dos minoritários.

    `total`: o lucro inclui os minoritários, porque a empresa não separou; o patrimônio do ROE então também inclui.
    """
    margem = None if financeiro else x["receita"] if x["receita"] and x["receita"] > 0 else None
    pl = x["patrimonio_liquido" if total else "pl_controladores"]
    pl = pl if pl and pl > 0 else None
    va = x["valor_adicionado"] if x["valor_adicionado"] and x["valor_adicionado"] > 0 else None
    passivo = x["ativo_total"] - x["patrimonio_liquido"] if x["ativo_total"] is not None and x["patrimonio_liquido"] is not None else None
    return {**x, "roe_total": total, "margem_bruta": _razao(x["lucro_bruto"], margem), "margem_ebit": _razao(x["ebit"], margem), "margem_liquida": _razao(x["lucro_liquido"], margem),
            "roe": _razao(lucro_12m, pl), "roa": _razao(lucro_12m, x["ativo_total"]),
            "liquidez_corrente": None if financeiro else _razao(x["ativo_circulante"], x["passivo_circulante"], 1), "endividamento": _razao(passivo, x["ativo_total"]),
            "conversao": _razao(x["fco"], x["lucro_liquido"], 1) if x["lucro_liquido"] and x["lucro_liquido"] > 0 and not financeiro else None,
            "payout": _razao(x["declarados"], x["lucro_liquido"]) if x["lucro_liquido"] and x["lucro_liquido"] > 0 else None,
            **{f"parcela_{k}": _razao(x[f"dva_{k}"], va) for k in ("pessoal", "impostos", "terceiros", "proprios")}}


def _tabelas(d: dict, tri: bool = False, antes: bool = False) -> dict[str, list]:
    """Uma lista de contas por tabela. Fluxo de trimestre tem dois recortes: o ano até ali (padrão) e o trimestre isolado.

    `antes`: os mesmos meses do ano anterior, como a empresa os reapresenta neste documento.
    """
    out = {}
    for t in ("BPA", "BPP", "DRE", "DFC", "DVA"):
        recortes = d.get(t + "_ANTES" if antes else t) or {}
        if recortes:
            out[t] = recortes[max(recortes) if tri else min(recortes)]
    return out


def _periodos(cnpj: str) -> list[tuple[str, str, dict]]:
    c = _banco()
    try:
        return [(doc, ref, json.loads(zlib.decompress(b))) for doc, ref, b in
                c.execute("SELECT doc, ref, dados FROM periodo WHERE cnpj = ? ORDER BY ref", (cnpj,))]
    finally:
        c.close()


def _meses_entre(ini: str, fim: str) -> int:
    return (int(fim[:4]) - int(ini[:4])) * 12 + int(fim[5:7]) - int(ini[5:7]) + 1


def _inicio(d: dict) -> str:
    return min(d.get("DRE") or d.get("DFC") or {"": 0})


def _lpa(x: dict, ticker: str) -> float | None:
    unit = demonstracoes.acoes_por_papel(ticker)
    if unit > 1:   # preferencial pode ganhar mais que ordinária: a unit soma cada uma pela sua quantidade
        on = demonstracoes.ordinarias_na_unit(ticker)
        v = on * x["lpa_on"] + (unit - on) * x["lpa_pn"] if x["lpa_on"] and x["lpa_pn"] else None
    else:
        v = (x["lpa_on"] if ticker.endswith("3") else x["lpa_pn"]) or x["lpa_on"] or x["lpa_pn"]
    if not v or (x["lucro_liquido"] or 0) * v < 0:   # sinal contrário ao do lucro é erro de preenchimento
        return None
    if x["lucro_liquido"] and demonstracoes.por_mil_acoes(x["lucro_liquido"], x["lucro_liquido"] * unit / v, x["patrimonio_liquido"]):
        v /= 1000
    return round(v, 4)


def _sem_erro_de_escala(linhas: list[dict]) -> None:
    """Lucro por ação muito fora da série da própria empresa é erro de escala no documento. Esse valor não é mostrado."""
    vistos = [abs(x["lpa"]) for x in linhas if x["lpa"]]
    if len(vistos) >= 3:
        meio = median(vistos)
        for x in linhas:
            if x["lpa"] and abs(x["lpa"]) > 200 * meio:
                x["lpa"] = None


def series(cnpj: str, ticker: str) -> dict:
    """Indicadores por exercício e por trimestre isolado."""
    todos = _periodos(cnpj)
    recente = next((d for _, _, d in reversed(todos) if d.get("DRE")), {})
    dre = _tabelas(recente).get("DRE") or []
    primeira = next((ds for cd, ds, _ in dre if cd == "3.01"), "")
    financeiro = cnpj in _SEGURADORA_NO_PLANO_COMUM or bool(_FINANCEIRO.search(primeira))
    anos, tris, acumulados = [], [], {}
    reapresentados = {(next(iter(d["DRE_ANTES"])), f"{int(ref[:4]) - 1}{ref[4:]}"): _campos(_tabelas(d, antes=True))
                      for doc, ref, d in todos if doc == "ITR" and d.get("DRE_ANTES")}
    for doc, ref, d in todos:
        ini = _inicio(d)
        acum = _campos(_tabelas(d))
        if not acum or not ini:
            continue
        chave = {"ref": ref, "base": d["base"], "versao": d["versao"]}
        if doc == "DFP":
            if _meses_entre(ini, ref) == 12:
                anos.append({**chave, "rotulo": ref[:4] if ref[5:7] == "12" else f"{ref[5:7]}/{ref[:4]}", "lpa": _lpa(acum, ticker),
                             **_derivar(acum, financeiro, acum["lucro_liquido"], acum["sem_divisao"])})
        else:
            acumulados[(ini, ref)] = acum
        a, m = int(ref[:4]), int(ref[5:7]) - 2
        antes = date(a - (m < 1), m + 12 * (m < 1), 1) - timedelta(days=1)   # fim do trimestre anterior
        n, base = _meses_entre(ini, ref), None
        if n == 3:
            isolado = dict(acum)
        else:
            base = acumulados.get((ini, antes.isoformat()))
            novo = reapresentados.get((ini, antes.isoformat())) if doc == "DFP" else None
            if novo and (novo["receita"] or novo["lucro_total"]):   # a coluna de comparação também pode vir em branco (TIM)
                base = {**novo, "sem_divisao": acum["minoritarios"] and not novo["lucro_dividido"]}
            if doc == "DFP" and base and (acum["receita"] or 0) < (base["receita"] or 0):
                base = None   # DFP e ITR em bases diferentes: a diferença não é um trimestre
            isolado = {**acum, **{k: acum[k] - base[k] if base and acum[k] is not None and base[k] is not None else None for k in FLUXOS}}
            isolado.update(lpa_on=None, lpa_pn=None)
            if base and (acum["sem_divisao"] or base["sem_divisao"]):   # só subtrai lucro medido do mesmo jeito
                isolado.update(sem_divisao=True, lucro_liquido=isolado["lucro_total"])
            if doc == "ITR" and len(d.get("DRE") or {}) > 1:   # a DRE do ITR já traz o trimestre isolado
                proprio = _campos({"DRE": _tabelas(d, tri=True)["DRE"]})
                isolado.update({k: proprio[k] for k in ("receita", "lucro_bruto", "ebit", "lucro_liquido", "lucro_total", "lucro_dividido", "lpa_on", "lpa_pn")})
                isolado["sem_divisao"] = acum["minoritarios"] and not proprio["lucro_dividido"]
        if doc == "ITR" or base:
            tris.append({**chave, "doc": doc, "rotulo": f"{(int(ref[5:7]) + 2) // 3}T{ref[2:4]}", "derivado": doc == "DFP", "campos": isolado})
    for i, t in enumerate(tris):
        x = t.pop("campos")
        janela = [*tris[max(0, i - 3):i], x]
        total = any(y["sem_divisao"] for y in janela)
        quatro = [y["lucro_total" if total else "lucro_liquido"] for y in janela]
        seguidos = i >= 3 and _meses_entre(tris[i - 3]["ref"], t["ref"]) == 10
        t.update(lpa=_lpa(x, ticker), **_derivar(x, financeiro, sum(quatro) if seguidos and None not in quatro else None, total))
    _sem_erro_de_escala(anos)
    _sem_erro_de_escala(tris)
    return {"anos": anos, "trimestres": tris, "financeiro": financeiro, "nome_receita": primeira}


def _cnpj(ticker: str) -> str | None:
    return demonstracoes.mapa_ticker_cnpj().get(ticker)


def financeiro(ticker: str) -> bool:
    """Banco, financeira ou seguradora, pelo plano de contas entregue à CVM. Só consulta o que já está no computador."""
    try:
        cnpj = _cnpj(ticker)
        if cnpj in _SEGURADORA_NO_PLANO_COMUM:
            return True
        c = _banco()
        try:
            for (b,) in c.execute("SELECT dados FROM periodo WHERE cnpj = ? ORDER BY ref DESC", (cnpj or "",)):
                dre = _tabelas(json.loads(zlib.decompress(b))).get("DRE")
                if dre:
                    return bool(_FINANCEIRO.search(next((ds for cd, ds, _ in dre if cd == "3.01"), "")))
        finally:
            c.close()
    except Exception:
        pass
    return False


def anuais(ticker: str) -> dict:
    """{ano: indicadores} dos exercícios já lidos que terminam em dezembro, os trimestres e se o plano de contas é financeiro."""
    try:
        cnpj = _cnpj(ticker)
        s = series(cnpj, ticker) if cnpj else {"anos": [], "trimestres": [], "financeiro": False}
    except Exception:
        return {"anos": {}, "trimestres": [], "financeiro": False}
    return {"anos": {int(x["ref"][:4]): x for x in s["anos"] if x["ref"][5:7] == "12"}, "trimestres": s["trimestres"], "financeiro": s["financeiro"]}


def balancos(ticker: str) -> dict:
    cnpj = _cnpj(ticker)
    if not cnpj:
        return {"ok": False, "erro": f"O cadastro da CVM não liga {ticker} a uma empresa que publica balanço aqui."}
    lendo = preparar()
    s = series(cnpj, ticker)
    if not s["anos"] and not s["trimestres"]:
        return {"ok": False, "lendo": lendo, "erro": "Lendo os balanços na CVM." if lendo else f"A CVM não tem balanço de {ticker} nos arquivos lidos."}
    mult = demonstracoes.acoes_por_papel(ticker)
    return {"ok": True, "ticker": ticker, "cnpj": cnpj, "lendo": lendo, **s, "por_unit": mult if mult > 1 else None,
            "documentos": [{"doc": doc, "ref": ref} for doc, ref, _ in reversed(_periodos(cnpj))]}


def demonstrativo(ticker: str, doc: str, ref: str) -> dict:
    """As cinco demonstrações de um documento, conta por conta, como a empresa entregou."""
    cnpj = _cnpj(ticker)
    c = _banco()
    try:
        r = c.execute("SELECT dados FROM periodo WHERE cnpj = ? AND doc = ? AND ref = ?", (cnpj, doc, ref)).fetchone()
    finally:
        c.close()
    if not r:
        return {"ok": False, "erro": "Esse documento não está entre os lidos."}
    d = json.loads(zlib.decompress(r[0]))
    out = []
    for t, nome in NOME_TABELA.items():
        for ini in sorted(d.get(t) or {}, reverse=True):
            contas = [[cd, ds, v] for cd, ds, v in d[t][ini] if v]
            if contas:
                n = _meses_entre(ini, ref) if ini else 0
                out.append({"id": f"{t}{n}", "nome": nome + (f" · {n} meses" if n else ""), "inicio": ini, "contas": contas})
    return {"ok": True, "doc": doc, "ref": ref, "base": d["base"], "versao": d["versao"], "tabelas": out}


# ------------------------------------------------------------------ cadastro
def empresa(ticker: str) -> dict:
    """Cadastro da companhia no formulário cadastral (FCA) e quantidade de ações do último DFP."""
    cnpj = _cnpj(ticker)
    if not cnpj:
        return {"ok": False, "erro": f"O cadastro da CVM não tem {ticker}."}
    pasta = os.path.join(demonstracoes.BASE_DIR, "data", "cvm_cache")
    out: dict = {"ok": True, "ticker": ticker, "cnpj": cnpj, "isin": fii_cvm.isin_do_ticker(ticker)}

    def ultima(tabela: str, vale=lambda x: True) -> dict:
        for ano in (date.today().year, date.today().year - 1):
            try:
                with zipfile.ZipFile(os.path.join(pasta, f"fca_cia_aberta_{ano}.zip")) as zf:
                    linhas = csv.DictReader(io.StringIO(zf.read(f"fca_cia_aberta_{tabela}_{ano}.csv").decode("latin1")), delimiter=";")
                    achadas = [x for x in linhas if re.sub(r"\D", "", x.get("CNPJ_Companhia") or "") == cnpj and vale(x)]
            except (OSError, KeyError, zipfile.BadZipFile):
                continue
            if achadas:
                return max(achadas, key=lambda x: (int(x.get("Versao") or 1), x.get("Data_Inicio_Atuacao_Auditor") or ""))
        return {}
    g = ultima("geral")
    v = ultima("valor_mobiliario", lambda x: (x.get("Codigo_Negociacao") or "").strip().upper() == ticker)
    out.update(nome=g.get("Nome_Empresarial"), codigo_cvm=g.get("Codigo_CVM"), setor=g.get("Setor_Atividade"), atividade=g.get("Descricao_Atividade"),
               constituicao=g.get("Data_Constituicao"), registro=g.get("Data_Registro_CVM"), situacao=g.get("Situacao_Registro_CVM"),
               controle=g.get("Especie_Controle_Acionario"), site=g.get("Pagina_Web"), papel=v.get("Valor_Mobiliario"),
               segmento=v.get("Segmento"), listagem=v.get("Data_Inicio_Listagem"), composicao=v.get("Composicao_BDR_Unit"),
               auditor=ultima("auditor").get("Auditor"), escriturador=ultima("escriturador").get("Escriturador"), referencia=g.get("Data_Referencia"))
    try:
        from db import conectar
        with conectar() as c:
            r = c.execute("SELECT acoes_emitidas, lucro_liquido, periodo FROM demonstracoes WHERE UPPER(ticker) = ? AND tipo_periodo = 'anual' AND acoes_emitidas > 0 "
                          "ORDER BY periodo DESC LIMIT 1", (ticker,)).fetchone()
        if r:
            mil = 1000 if demonstracoes.por_mil_acoes(r["lucro_liquido"], r["acoes_emitidas"]) else 1
            out.update(acoes=r["acoes_emitidas"] * mil, acoes_ano=r["periodo"])
    except sqlite3.Error:
        pass
    return out


# ------------------------------------------------------------------ quem tem na carteira
POSSE = "POSS3"   # muda quando a leitura passa a guardar mais coisa: a tabela antiga é relida


DEBENTURE = "DEB:"


def _mes_aberto() -> str | None:
    """Mês mais novo cuja carteira já saiu do sigilo, se ainda não foi lido."""
    fim = (date.today() - timedelta(days=DIAS_SIGILO)).replace(day=1) - timedelta(days=1)
    c = _banco()
    try:
        return None if c.execute("SELECT 1 FROM arquivo WHERE nome = ?", (f"{POSSE}{fim:%Y%m}",)).fetchone() else f"{fim:%Y%m}"
    finally:
        c.close()


def _ler_posse(am: str) -> None:
    """Posição de cada fundo em ações e debêntures (pelo código) e em cotas de FII, Fiagro e FI-Infra (pelo CNPJ do fundo comprado)."""
    for tipo in ("FIAGRO", "FI-INFRA"):   # a CVM não marca estes dois no tipo do ativo: quem diz é a lista da B3
        etf_cvm.completar_cnpjs(tipo)
    listados = {x["cnpj"] for x in etf_cvm.fundos_b3().values() if x["tipo"] in ("FIAGRO", "FI-INFRA") and x.get("cnpj")}
    soma: dict = {}
    nomes, pl = {}, {}
    with _abrir(etf_cvm.URL_CDA.format(am=am)) as zf:
        for nome, chave_em in ((f"cda_fi_BLC_4_{am}.csv", "CD_ATIVO"), (f"cda_fi_BLC_2_{am}.csv", "CNPJ_FUNDO_CLASSE_COTA")):
            for x in etf_cvm._linhas(zf.read(nome)):
                if chave_em == "CD_ATIVO":
                    # obrigação, termo e opção não são posse; ação emprestada continua sendo do fundo
                    debenture = x["TP_APLIC"].startswith("Debêntures")
                    if not debenture and not x["TP_APLIC"].startswith(("Ações", "Certificado ou recibo", "Brazilian Depository")):
                        continue
                    chave = (x["CD_ATIVO"] or "").strip().upper()
                    if debenture and chave:   # AAJR11 pode ser debênture ou papel da bolsa
                        chave = DEBENTURE + chave
                else:
                    chave = fii_cvm._digitos(x[chave_em])
                    if x.get("TP_ATIVO") != "FI Imobiliário" and chave not in listados:
                        continue
                valor = etf_cvm._n(x["VL_MERC_POS_FINAL"])
                if chave and valor > 0:
                    f = fii_cvm._digitos(x["CNPJ_FUNDO_CLASSE"])
                    soma[(chave, f)] = soma.get((chave, f), 0) + valor
                    nomes[f] = " ".join(x["DENOM_SOCIAL"].split())
        for x in etf_cvm._linhas(zf.read(f"cda_fi_PL_{am}.csv")):
            pl[fii_cvm._digitos(x["CNPJ_FUNDO_CLASSE"])] = etf_cvm._n(x["VL_PATRIM_LIQ"])
    if not soma:
        raise ValueError("mês sem posições")
    c = _banco()
    try:
        with c:
            c.execute("DELETE FROM posse")
            c.executemany("INSERT INTO posse VALUES (?,?,?,?,?)", [(k, f, nomes[f], v, pl.get(f)) for (k, f), v in soma.items()])
            c.execute("DELETE FROM arquivo WHERE nome LIKE 'POSS%'")
            c.execute("INSERT INTO arquivo VALUES (?,?)", (f"{POSSE}{am}", time.time()))
    finally:
        c.close()


def _etfs_com(codigo: str, cnpj: str | None) -> dict:
    if codigo.startswith(DEBENTURE):
        codigo = codigo.removeprefix(DEBENTURE)
        return etfs_com(lambda p: p["tipo"] == "Debêntures" and p["nome"] == codigo, codigo)
    return etfs_com(lambda p: codigo == p["codigo"] or bool(cnpj and cnpj == p["chave"]), codigo, cnpj)


def etfs_com(vale, *trechos: str | None) -> dict:
    """ETFs brasileiros com posição que `vale` aceita, no mês mais novo já guardado da carteira da CVM.
    `trechos`: a carteira que não contém nenhum deles no texto nem é aberta."""
    por_cnpj = {x["cnpj"]: (s + "11", x["nome"]) for s, x in etf_cvm.fundos_b3().items() if x["tipo"].startswith("ETF") and x.get("cnpj")}
    for am in reversed(etf_cvm._meses()):
        mes = etf_cvm._mes(am)
        if not mes:
            continue
        out = []
        for c, bruto in mes.items():
            if c not in por_cnpj or not any(x and x in bruto for x in trechos):
                continue
            f = json.loads(bruto)
            v = sum(p["valor"] for p in etf_cvm._posicoes(f) if vale(p))
            if v > 0 and f["pl"]:
                out.append({"ticker": por_cnpj[c][0], "nome": por_cnpj[c][1], "valor": v, "pct": round(v / f["pl"] * 100, 2)})
        return {"mes": f"{am[:4]}-{am[4:]}", "itens": sorted(out, key=lambda x: -x["pct"])}
    return {"mes": None, "itens": []}


def quem_tem(ticker: str) -> dict:
    """Fundos e ETFs com posição direta no papel. Fundo que investe por meio de outro fundo não entra."""
    cnpj = None
    isin = None if ticker.startswith(DEBENTURE) else fii_cvm.isin_do_ticker(ticker)
    regs = fii_cvm.registros(ticker, isin, baixar=False) if isin else []
    if regs:
        cnpj = fii_cvm._digitos(regs[-1].get("cnpj"))
    elif (etf_cvm.fundo_b3(ticker) or {}).get("classe") in ("fiagro", "fi_infra"):
        cnpj = etf_cvm.cnpj(ticker)
    lendo = preparar()
    chave = cnpj or ticker
    c = _banco()
    try:
        mes = c.execute("SELECT nome FROM arquivo WHERE nome LIKE ?", (POSSE + "%",)).fetchone()
        total, valor = c.execute("SELECT COUNT(*), SUM(valor) FROM posse WHERE chave = ?", (chave,)).fetchone()
        linhas = c.execute("SELECT cnpj, nome, valor, patrimonio FROM posse WHERE chave = ? AND patrimonio > 0 ORDER BY valor / patrimonio DESC LIMIT ?",
                           (chave, MAXIMO_FUNDOS)).fetchall()
    finally:
        c.close()
    if etf_cvm.fundos_b3(baixar=True):
        etf_cvm.completar_cnpjs()
    return {"ok": True, "ticker": ticker, "lendo": lendo and not mes, "mes": f"{mes[0][5:9]}-{mes[0][9:]}" if mes else None, "total": total, "valor": valor,
            "fundos": [{"cnpj": f, "nome": n, "valor": v, "pct": round(v / p * 100, 2)} for f, n, v, p in linhas], "etfs": _etfs_com(ticker, cnpj)}
