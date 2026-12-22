"""Composição trimestral CVM: fixture sintética em cache temporário, sem rede.

Cobre o contrato composicao(ticker, trimestre): sucesso com pesos sobre o
total financeiro (não sobre o PL), retrocesso de trimestre, série desde
2016 (esquema antigo CNPJ_Fundo), PL/vacância ausentes como null (nunca
zero) e erros legíveis.
"""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

raiz = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(raiz), str(raiz / "src")]

import fii_composicao as fc  # noqa: E402
import fii_cvm  # noqa: E402

ISIN = "BRHGLGCTF004"
CNPJ = "11.728.688/0001-47"
GERAL = "CNPJ_Fundo_Classe;Data_Referencia;Versao;Data_Entrega;Nome_Fundo_Classe;Codigo_ISIN;Segmento_Atuacao"
ATIVO = "CNPJ_Fundo_Classe;Data_Referencia;Versao;Tipo;Emissor;CNPJ_Emissor;Emissao;Serie;Codigo_Acao;Nome_Ativo;Data_Vencimento;Quantidade;Valor"
IMOVEL = "CNPJ_Fundo_Classe;Data_Referencia;Versao;Classe;Nome_Imovel;Endereco;Area;Numero_Unidades;Percentual_Vacancia;Percentual_Inadimplencia;Percentual_Receitas_FII"
INQUILINO = "CNPJ_Fundo_Classe;Data_Referencia;Versao;Nome_Imovel;Setor_Atuacao;Percentual_Receita_Imovel;Percentual_Receitas_FII"


def _zip(ano, tabelas: dict[str, list[str]], pasta, antigo=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for nome, linhas in tabelas.items():
            zf.writestr(nome, "\n".join(linhas).encode("latin1"))
    (pasta / f"inf_trimestral_fii_{ano}.zip").write_bytes(buf.getvalue())


def _l(cnpj, ref, versao, *campos):
    return ";".join([cnpj, ref, str(versao), *campos])


class Composicao(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.cache = Path(self.pasta.name)
        p = mock.patch.object(fc, "CACHE", str(self.cache))
        p.start()
        self.addCleanup(p.stop)
        fc._SERIE_CACHE.clear()
        self.addCleanup(fc._SERIE_CACHE.clear)

        def isin(tk):
            return ISIN if (tk or "").upper() == "HGLG11" else None

        self.regs = {ISIN: [{"cnpj": CNPJ, "patrimonio": 4000.0, "data": "2026-09-01",
                             "nome": "FUNDO MENSAL", "segmento": "Logística", "tipo": "FII"}]}
        for patch in [
            mock.patch.object(fii_cvm, "isin_do_ticker", isin),
            mock.patch.object(fii_cvm, "indice", lambda baixar=True: self.regs),
            mock.patch.object(fii_cvm, "_baixar", lambda url, dest, idade: False),
        ]:
            patch.start()
            self.addCleanup(patch.stop)
        self._montar_zips(vac2="0,20")

    def _montar_zips(self, vac2):
        _zip(2026, {
            "inf_trimestral_fii_geral_2026.csv": [GERAL,
                _l(CNPJ, "2026-06-30", 1, "2026-08-10", "FUNDO TESTE CVM", ISIN, "Logística"),
                _l(CNPJ, "2026-09-30", 2, "2026-11-13", "FUNDO TESTE CVM", ISIN, "Logística")],
            "inf_trimestral_fii_ativo_2026.csv": [ATIVO,
                _l(CNPJ, "2026-06-30", 1, "FII", "XP LOG FII", "", "", "", "", "", "", "100", "500"),
                _l(CNPJ, "2026-09-30", 0, "FII", "VELHO", "", "", "", "", "", "", "1", "9999"),
                _l(CNPJ, "2026-09-30", 1, "Ações de Sociedades", "SPE Y LTDA", "", "", "", "", "", "", "1", "600,00"),
                _l(CNPJ, "2026-09-30", 1, "FII", "XP LOG FII", "", "", "", "", "", "", "10", "300.00"),
                _l(CNPJ, "2026-09-30", 1, "CRI/CRA", "OPEA SECURITIZADORA", "", "147", "1", "", "", "2030-01-01", "38,4", "100")],
            "inf_trimestral_fii_imovel_2026.csv": [IMOVEL,
                _l(CNPJ, "2026-09-30", 1, "Imóveis para renda acabados", "Galpão 1", "Rua A, 100", "100", "2", "0,10", "0", "0,50"),
                _l(CNPJ, "2026-09-30", 1, "Imóveis para renda acabados", "Galpão 2", "Rua B, 200", "300", "1", vac2, "", "0,25")],
            "inf_trimestral_fii_imovel_renda_acabado_inquilino_2026.csv": [INQUILINO,
                _l(CNPJ, "2026-09-30", 1, "Galpão 1", "E-commerce", "0,50", "0,20"),
                _l(CNPJ, "2026-09-30", 1, "Galpão 2", "E-commerce", "0,50", "0,10"),
                _l(CNPJ, "2026-09-30", 1, "Galpão 2", "Logística", "0,50", "0,10")],
        }, self.cache)
        _zip(2016, {
            "inf_trimestral_fii_geral_2016.csv": [
                "CNPJ_Fundo;Data_Referencia;Versao;Data_Entrega;Nome_Fundo;Codigo_ISIN;Segmento_Atuacao",
                _l(CNPJ, "2016-12-31", 1, "2017-02-01", "FUNDO ANTIGO", ISIN, "Logística")],
            "inf_trimestral_fii_ativo_2016.csv": [
                "CNPJ_Fundo;Data_Referencia;Versao;Tipo;Emissor;CNPJ_Emissor;Emissao;Serie;Codigo_Acao;Nome_Ativo;Data_Vencimento;Quantidade;Valor",
                _l(CNPJ, "2016-12-31", 1, "FII", "FUNDO ANTIGO COTAS", "", "", "", "", "", "", "5", "200")],
            "inf_trimestral_fii_imovel_2016.csv": [
                "CNPJ_Fundo;Data_Referencia;Versao;Classe;Nome_Imovel;Endereco;Area;Numero_Unidades;Percentual_Vacancia;Percentual_Inadimplencia;Percentual_Receitas_FII",
                _l(CNPJ, "2016-12-31", 1, "Imóveis para renda acabados", "Galpão 0", "Rua C", "50", "1", "0", "0", "1")],
            "inf_trimestral_fii_imovel_renda_acabado_inquilino_2016.csv": [
                "CNPJ_Fundo;Data_Referencia;Versao;Nome_Imovel;Setor_Atuacao;Percentual_Receita_Imovel;Percentual_Receitas_FII",
                _l(CNPJ, "2016-12-31", 1, "Galpão 0", "Logística", "1", "1")],
        }, self.cache)

    def test_sucesso_padrao(self):
        r = fc.composicao("HGLG11")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["rotulo"], "3T2026")
        self.assertEqual(r["versao"], 2)
        self.assertEqual(r["nome"], "FUNDO TESTE CVM")
        self.assertEqual(r["patrimonio_liquido"], 4000.0)
        self.assertEqual([k["chave"] for k in r["kpis"]],
                         ["patrimonio_liquido", "carteira_financeira", "financeiro_sobre_pl",
                          "posicoes", "imoveis", "vacancia_ponderada"])
        kpi = {k["chave"]: k["valor"] for k in r["kpis"]}
        self.assertEqual(kpi["carteira_financeira"], 1000.0)  # versão 0 (9999) ignorada
        self.assertEqual(kpi["financeiro_sobre_pl"], 25.0)
        self.assertEqual(kpi["vacancia_ponderada"], 17.5)
        fin = r["financeiro"]
        self.assertEqual(fin["total"], 1000.0)
        self.assertEqual([(t["tipo"], t["peso_financeiro_pct"], t["peso_pl_pct"]) for t in fin["tipos"]],
                         [("Ações de Sociedades", 60.0, 15.0), ("FII", 30.0, 7.5), ("CRI/CRA", 10.0, 2.5)])
        self.assertEqual(fin["posicoes"][0]["papel"], "SPE Y LTDA")
        cri = fin["posicoes"][-1]
        self.assertIn("emissão 147", cri["papel"])
        self.assertIn("série 1", cri["papel"])
        self.assertEqual(cri["quantidade"], 38.4)
        self.assertEqual(cri["vencimento"], "2030-01-01")
        im = r["imoveis"]
        self.assertEqual((im["total"], im["area_total_m2"], im["unidades"]), (2, 400, 3))
        self.assertEqual(im["vacancia_simples_pct"], 15.0)
        self.assertEqual(im["vacancia_maxima_pct"], 20.0)
        self.assertEqual(im["inadimplencia_ponderada_area_pct"], 0.0)
        self.assertEqual(im["com_inadimplencia"], 1)  # ausente não vira zero nem entra na conta
        self.assertEqual(r["setores"], [
            {"setor": "E-commerce", "contratos": 2, "receita_pct": 30.0},
            {"setor": "Logística", "contratos": 1, "receita_pct": 10.0}])
        self.assertEqual([p["trimestre"] for p in r["serie"]["pontos"]],
                         ["2016-12-31", "2026-06-30", "2026-09-30"])
        self.assertTrue(any("Série parcial" in a for a in r["avisos"]))

    def test_retrocede_trimestre(self):
        r = fc.composicao("HGLG11", "2027T1")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["retrocedeu"])
        self.assertEqual(r["rotulo"], "3T2026")
        r2 = fc.composicao("HGLG11", "2T2026")
        self.assertEqual(r2["rotulo"], "2T2026")
        self.assertEqual(r2["financeiro"]["total"], 500.0)
        r3 = fc.composicao("HGLG11", "2016-12-31")  # esquema antigo CNPJ_Fundo
        self.assertEqual(r3["rotulo"], "4T2016")
        self.assertEqual(r3["financeiro"]["total"], 200.0)

    def test_erros_legiveis(self):
        self.assertIn("ticker", fc.composicao("")["erro"])
        self.assertFalse(fc.composicao("XXXX11")["ok"])
        self.assertIn("sem ISIN", fc.composicao("XXXX11")["erro"])
        self.assertIn("inválido", fc.composicao("HGLG11", "banana")["erro"])
        self.assertIn("inválido", fc.composicao("HGLG11", "2015T1")["erro"])
        self.assertIn("Sem informe", fc.composicao("HGLG11", "2016T1")["erro"])

    def test_sem_pl_e_vacancia_ausente(self):
        self.regs[ISIN][0]["patrimonio"] = None
        self._montar_zips(vac2="")
        fc._SERIE_CACHE.clear()
        r = fc.composicao("HGLG11")
        self.assertTrue(r["ok"], r)
        self.assertIsNone(r["patrimonio_liquido"])
        kpi = {k["chave"]: k["valor"] for k in r["kpis"]}
        self.assertIsNone(kpi["financeiro_sobre_pl"])
        self.assertIsNone(r["financeiro"]["posicoes"][0]["peso_pl_pct"])
        self.assertEqual(r["imoveis"]["com_vacancia"], 1)
        self.assertEqual(r["imoveis"]["vacancia_ponderada_area_pct"], 10.0)
        self.assertIsNone(r["imoveis"]["lista"][1]["vacancia_pct"])
        self.assertTrue(any("Patrimônio líquido não localizado" in a for a in r["avisos"]))

    def test_sem_cnpj_e_zip_corrompido(self):
        # Sem CNPJ no mensal e sem ZIP trimestral em cache para o fallback por ISIN.
        for f in self.cache.glob("inf_trimestral_fii_*.zip"):
            f.unlink()
        self.regs = {}
        r = fc.composicao("HGLG11")
        self.assertFalse(r["ok"])
        self.assertIn("não publicou o ISIN", r["erro"])

        self.regs = {ISIN: [{"cnpj": CNPJ, "patrimonio": 1.0, "data": "2026-09-01",
                             "nome": "X", "segmento": "Y", "tipo": "FII"}]}
        (self.cache / "inf_trimestral_fii_2026.zip").write_bytes(b"XXXX nao e zip")
        fc._SERIE_CACHE.clear()
        r = fc.composicao("HGLG11")
        self.assertFalse(r["ok"])
        self.assertIn("não publicou informe trimestral", r["erro"])

    def test_numero_fracao_com_tres_casas(self):
        # Regressão real (HGLG11): 0.245 é fração 24,5%, não milhar pt-BR.
        self.assertEqual(fc._n("0.245"), 0.245)
        self.assertEqual(fc._pct("0.245"), 24.5)
        self.assertEqual(fc._n("238662261,7"), 238662261.7)
        self.assertIsNone(fc._n(""))
        self.assertIsNone(fc._pct(""))


if __name__ == "__main__":
    unittest.main()
