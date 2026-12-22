"""Carteira mensal de Fiagro pelo informe da CVM.

O informe traz o total por tipo de ativo, não papel por papel. Tipo sem abertura declarada aparece como "sem detalhe",
para a soma fechar com o patrimônio em vez de sumir da tela.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import etf_cvm
import fii_cvm

# grupo na tela -> [(total na CVM, nome quando falta o detalhe, {coluna do detalhe: nome})]
CARTEIRA = (
    ("Crédito", (
        ("Titulos_Securitizacao", "Títulos de securitização sem detalhe", {"CRA": "CRA", "CRI": "CRI", "Outros_Titulos_Securitizacao": "Outros títulos de securitização"}),
        ("Valor_Titulos_Credito", "Títulos de crédito do agro sem detalhe", {"CPR": "CPR", "CDCA": "CDCA", "CDA_WA": "CDA/WA", "Outros_Titulos_Credito_Agronegocio": "Outros títulos do agro"}),
        ("Titulos_Divida_Corporativa", "Dívida de empresas sem detalhe", {"Debentures": "Debêntures", "Notas_Comerciais": "Notas comerciais", "Outros_Titulos_Divida_Corporativa": "Outras dívidas de empresas"}),
        ("Demais_Direitos_Creditorios", "Direitos creditórios", {}),
        ("Ativos_Financeiros", "Ativos financeiros sem detalhe", {"LCA": "LCA", "LCI": "LCI", "Outros_Ativos_Emissao_IF": "Outros títulos de bancos", "Outros_Ativos_Financeiros": "Outros ativos financeiros"}))),
    ("Terras", (("Imoveis_Rurais", "Imóveis rurais", {}),)),
    ("Empresas", (
        ("Participacoes_Societarias", "Participações em empresas", {}),
        ("Titulos_Participacoes_Societarias", "Ações e participações sem detalhe", {"Acoes_Certificados_Deposito": "Ações", "Outros_Titulos_Participacao": "Outros títulos de participação"}))),
    ("Cotas de fundos", (("Cotas_Fundos_Investimento", "Cotas de fundos sem detalhe", {"FIAGRO": "Cotas de Fiagro", "FIDC": "Cotas de FIDC", "FII": "Cotas de FII", "FIF": "Cotas de fundos financeiros", "FIP": "Cotas de FIP", "FIIM": "Cotas de ETF"}),)),
    ("Outros", (("Creditos_Carbono_Agronegocio", "Créditos de carbono", {}), ("Creditos_Descarbonizacao", "Créditos de descarbonização", {}))),
    ("Caixa", (("Total_Necessidades_Liquidez", "Caixa e aplicações de liquidez", {}),)),
    ("A receber", (("Valores_Receber", "Valores a receber", {}),)),
)
PRAZOS = (("Até 6 meses", ("A_Vencer_Ate30Dias", "A_Vencer_31a60Dias", "A_Vencer_61a90Dias", "A_Vencer_91a120Dias", "A_Vencer_121a180Dias")),
          ("6 meses a 1 ano", ("A_Vencer_181a360Dias",)), ("1 a 2 anos", ("A_Vencer_361a720Dias",)), ("2 a 3 anos", ("A_Vencer_721a1080Dias",)),
          ("Mais de 3 anos", ("A_Vencer_Acima1080_Dias",)), ("Vencidos", ("Vencidos",)))


def posicoes(c: dict) -> list[dict]:
    """Uma linha por tipo de ativo, com o que a CVM não detalha em separado e o passivo como valor negativo."""
    v = lambda k: fii_cvm._n(c.get(k)) or 0.0  # noqa: E731
    out = []

    def por(nome, grupo, valor):
        if valor:
            out.append({"nome": nome, "chave": nome, "codigo": None, "tipo": grupo, "vencimento": None, "quantidade": 0.0, "valor": round(valor, 2), "sigilo": None})
    for grupo, totais in CARTEIRA:
        for total, sem_detalhe, detalhe in totais:
            soma = 0.0
            for col, nome in detalhe.items():
                por(nome, grupo, v(col))
                soma += v(col)
            resto = v(total) - soma
            if resto > max(1.0, 0.0005 * abs(v(total))):
                por(sem_detalhe, grupo, resto)
    por("Contas a pagar", "A pagar", -v("Total_Passivo"))
    return sorted(out, key=lambda p: -p["valor"])


def _historico(cnpj: str) -> dict[str, dict]:
    a, m = fii_cvm.FIAGRO_DESDE
    hoje, meses = date.today(), []
    while (a, m) < (hoje.year, hoje.month):
        meses.append(f"{a}{m:02d}")
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)

    def ler(am: str):
        zp = os.path.join(fii_cvm.CACHE, f"inf_mensal_fiagro_{am}.zip")
        try:
            return next((c for c in fii_cvm.linhas_fiagro(zp, am)[0] if fii_cvm._digitos(c.get("CNPJ_Classe")) == cnpj), None)
        except Exception:   # mês ainda não publicado ou arquivo ilegível
            return None
    with ThreadPoolExecutor(4) as ex:
        return {f"{am[:4]}-{am[4:]}": c for am, c in zip(meses, ex.map(ler, meses)) if c and (fii_cvm._n(c.get("Patrimonio_Liquido")) or 0) > 0}


def carteira(ticker: str, mes: str = "") -> dict:
    regs = fii_cvm.registros(ticker, fii_cvm.isin_do_ticker(ticker))
    cnpj = fii_cvm._digitos(regs[-1].get("cnpj")) if regs else etf_cvm.cnpj(ticker)
    hist = _historico(cnpj) if cnpj else {}
    if not hist:
        return {"ok": False, "erro": f"A CVM não publicou informe mensal de Fiagro que dê para ligar a {ticker}."}
    if mes not in hist:
        mes = list(hist)[-1]
    c = hist[mes]
    pl = fii_cvm._n(c["Patrimonio_Liquido"])
    pct = lambda x: round(x / pl * 100, 2)  # noqa: E731
    pos, tipos, serie = posicoes(c), {}, []
    for p in pos:
        p.update(pct=round(p["valor"] / pl * 100, 3), emprestado_pct=0, empresa=None)
        tipos[p["tipo"]] = tipos.get(p["tipo"], 0) + p["valor"]
    for m, x in hist.items():
        t: dict[str, float] = {}
        for p in posicoes(x):
            if p["valor"] > 0:
                t[p["tipo"]] = t.get(p["tipo"], 0) + p["valor"]
        serie.append({"mes": m, "patrimonio": fii_cvm._n(x["Patrimonio_Liquido"]), "tipos": t})
    prazos = [{"prazo": k, "pct": pct(sum(fii_cvm._n(c.get(x)) or 0 for x in cols))} for k, cols in PRAZOS]
    return {"ok": True, "ticker": ticker, "cnpj": cnpj, "mes": mes, "meses": list(hist), "patrimonio": pl, "base": "patrimonio", "agregada": True,
            "aberta_pct": 100.0, "sigilo_ate": None, "ultimo": list(hist)[-1], "ultimo_sigilo_ate": None, "itens": len(pos), "top10_pct": None,
            "emprestado_pct": 0, "so_um_fundo": False, "tipos": [{"tipo": k, "valor": v, "pct": pct(v)} for k, v in sorted(tipos.items(), key=lambda kv: -kv[1])],
            "setores": [], "posicoes": pos, "serie": serie, "prazos": prazos if any(p["pct"] for p in prazos) and tipos.get("Crédito", 0) / pl >= 0.05 else [],   # fundo de terras declara o imóvel como ativo a vencer
            "vencidos_pct": pct(fii_cvm._n(c.get("Vencidos")) or 0), "passivo_pct": pct(fii_cvm._n(c.get("Total_Passivo")) or 0)}
