"""Balanços da CVM: trimestre isolado, plano de contas de banco, lucro dos controladores e posse dos fundos."""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import acao_cvm as ac  # noqa: E402
import demonstracoes as dm  # noqa: E402
import etf_cvm  # noqa: E402
import fii_cvm  # noqa: E402

CNPJ = "11222333000144"
FMT = "11.222.333/0001-44"
CAB = "CNPJ_CIA;DT_REFER;VERSAO;MOEDA;ESCALA_MOEDA;ORDEM_EXERC;DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA"
CAB_BP = CAB.replace("DT_INI_EXERC;", "")


def conta(ini, fim, cd, ds, v, versao=1, ordem="ÚLTIMO"):
    return f"{FMT};{fim};{versao};REAL;MIL;{ordem};{ini + ';' if ini else ''}{fim};{cd};{ds};{v}"


def dre(ini, fim, receita, lucro, controladora=None, versao=1, nome="Receita de Venda de Bens e/ou Serviços", lpa=1.5):
    ctrl = lucro if controladora is None else controladora
    return [conta(ini, fim, "3.01", nome, receita, versao), conta(ini, fim, "3.11", "Lucro/Prejuízo Consolidado do Período", lucro, versao),
            conta(ini, fim, "3.11.01", "Atribuído a Sócios da Empresa Controladora", ctrl, versao),
            conta(ini, fim, "3.11.02", "Atribuído a Sócios Não Controladores", lucro - ctrl if ctrl else 0, versao),
            conta(ini, fim, "3.99.01.01", "ON", lpa, versao), conta(ini, fim, "3.99.01.02", "PN", lpa * 1.1, versao)]


def bpp(fim, pl, minoritario=0):
    return [conta("", fim, "2", "Passivo Total", 1000), conta("", fim, "2.03", "Patrimônio Líquido Consolidado", pl),
            conta("", fim, "2.03.09", "Participação dos Acionistas Não Controladores", minoritario)]


def pacote(doc, ano, tabelas):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for t, linhas in tabelas.items():
            z.writestr(f"{doc.lower()}_cia_aberta_{t}_{ano}.csv", "\n".join([CAB_BP if t.startswith("BP") else CAB, *linhas]).encode("latin1"))
    b.seek(0)
    return zipfile.ZipFile(b)


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        for p in (mock.patch.dict(os.environ, {"CARTEIRADA_BOLSA_DB_PATH": os.path.join(pasta.name, "b.db"), "CARTEIRADA_DB_PATH": os.path.join(pasta.name, "p.db")}),
                  mock.patch.object(dm, "mapa_ticker_cnpj", lambda: {"TEST3": CNPJ}), mock.patch.object(dm, "acoes_por_papel", lambda t: 3 if t.endswith("11") else 1),
                  mock.patch.object(dm, "ordinarias_na_unit", lambda t: 1),
                  mock.patch.object(fii_cvm, "CACHE", pasta.name), mock.patch.dict(etf_cvm._MEMO, clear=True),
                  mock.patch("urllib.request.urlopen", side_effect=OSError("sem rede"))):
            p.start()
            self.addCleanup(p.stop)

    def ler(self, doc, ano, tabelas):
        with mock.patch.object(ac, "_abrir", return_value=pacote(doc, ano, tabelas)):
            ac._ler_arquivo(doc, ano, {CNPJ})

    def ano_completo(self):
        i = "2025-01-01"
        self.ler("ITR", 2025, {
            "DRE_con": dre(i, "2025-03-31", 100, 10) + dre(i, "2025-06-30", 220, 24) + dre("2025-04-01", "2025-06-30", 120, 14)
            + dre(i, "2025-09-30", 330, 36) + dre("2025-07-01", "2025-09-30", 110, 12),
            "DFC_MI_con": [conta(i, f, "6.01", "Caixa Líquido Atividades Operacionais", v) for f, v in (("2025-03-31", 5), ("2025-06-30", 25), ("2025-09-30", 40))],
            "BPP_con": bpp("2025-09-30", 400)})
        self.ler("DFP", 2025, {"DRE_con": dre(i, "2025-12-31", 460, 50), "BPP_con": bpp("2025-12-31", 500, 100),
                               "DFC_MI_con": [conta(i, "2025-12-31", "6.01", "Caixa Líquido Atividades Operacionais", 70)],
                               "DVA_con": [conta(i, "2025-12-31", "7.08", "Distribuição do Valor Adicionado", 200), conta(i, "2025-12-31", "7.08.04", "Remuneração de Capitais Próprios", 50),
                                           conta(i, "2025-12-31", "7.08.04.01", "Juros sobre o Capital Próprio", 15), conta(i, "2025-12-31", "7.08.04.02", "Dividendos", 10),
                                           conta(i, "2025-12-31", "7.08.04.03", "Lucros Retidos / Prejuízo do Período", 25)]})


class TestSeries(Base):
    def test_trimestres_isolados_somam_o_ano(self):
        self.ano_completo()
        s = ac.series(CNPJ, "TEST3")
        t = s["trimestres"]
        self.assertEqual([x["rotulo"] for x in t], ["1T25", "2T25", "3T25", "4T25"])
        self.assertEqual([x["receita"] for x in t], [100e3, 120e3, 110e3, 130e3])
        self.assertEqual([x["fco"] for x in t], [5e3, 20e3, 15e3, 30e3])
        self.assertTrue(t[-1]["derivado"])
        self.assertIsNone(t[-1]["lpa"])   # lucro por ação do 4º trimestre não é uma subtração
        self.assertEqual((t[2]["roe"], t[3]["roe"]), (None, 12.5))   # 12 meses só com quatro trimestres seguidos

    def test_roe_e_payout_sao_do_acionista_da_empresa(self):
        self.ano_completo()
        a = ac.series(CNPJ, "TEST3")["anos"][0]
        self.assertEqual((a["pl_controladores"], a["roe"], a["declarados"], a["payout"]), (400e3, 12.5, 25e3, 50.0))
        self.assertEqual((a["lpa"], ac.series(CNPJ, "TEST11")["anos"][0]["lpa"]), (1.5, 4.8))   # unit = 1 ON + 2 PN

    def test_trimestre_sem_o_anterior_fica_sem_caixa(self):
        i = "2025-01-01"
        self.ler("ITR", 2025, {"DRE_con": dre(i, "2025-06-30", 220, 24) + dre("2025-04-01", "2025-06-30", 120, 14),
                               "DFC_MI_con": [conta(i, "2025-06-30", "6.01", "Caixa Líquido Atividades Operacionais", 25)]})
        x = ac.series(CNPJ, "TEST3")["trimestres"][0]
        self.assertEqual((x["receita"], x["fco"]), (120e3, None))

    def test_reapresentacao_vale_e_individual_so_sem_consolidado(self):
        i, f = "2024-01-01", "2024-12-31"
        self.ler("DFP", 2024, {"DRE_con": dre(i, f, 100, 10) + dre(i, f, 90, 8, versao=2) + [conta(i, f, "3.01", "Receita", 1, 2, "PENÚLTIMO")], "DRE_ind": dre(i, f, 50, 5)})
        a = ac.series(CNPJ, "TEST3")["anos"][0]
        self.assertEqual((a["receita"], a["versao"], a["base"]), (90e3, 2, "con"))

    def test_consolidado_em_branco_usa_o_individual(self):
        i, f = "2024-01-01", "2024-12-31"
        self.ler("DFP", 2024, {"DRE_con": dre(i, f, 0, 0, lpa=0), "DRE_ind": dre(i, f, 50, 5)})
        a = ac.series(CNPJ, "TEST3")["anos"][0]
        self.assertEqual((a["receita"], a["base"]), (50e3, "ind"))

    def test_quarto_trimestre_usa_os_nove_meses_reapresentados(self):
        i, p = "2024-01-01", "2025-01-01"
        antes = [x.replace(f"{FMT};2024-09-30;", f"{FMT};2025-09-30;", 1).replace(";ÚLTIMO;", ";PENÚLTIMO;") for x in dre(i, "2024-09-30", 60, 6)]
        self.ler("ITR", 2024, {"DRE_con": dre(i, "2024-09-30", 150, 15)})   # antes de separar o negócio
        self.ler("DFP", 2024, {"DRE_con": dre(i, "2024-12-31", 90, 10)})     # já sem ele: 90 − 150 daria receita negativa
        q4 = lambda: next((t["receita"] for t in ac.series(CNPJ, "TEST3")["trimestres"] if t["rotulo"] == "4T24"), None)
        self.assertIsNone(q4())
        self.ler("ITR", 2025, {"DRE_con": dre(p, "2025-09-30", 70, 7) + antes})
        self.assertEqual(q4(), 30e3)

    def test_banco_nao_tem_margem(self):
        f = "2025-12-31"
        self.ler("DFP", 2025, {"DRE_con": dre("2025-01-01", f, 100, 10, nome="Receitas da Intermediação Financeira"),
                               "BPA_con": [conta("", f, "1.01", "Ativo Circulante", 30)], "BPP_con": [conta("", f, "2.01", "Passivo Circulante", 20)]})
        s = ac.series(CNPJ, "TEST3")
        self.assertTrue(s["financeiro"])
        self.assertIsNone(s["anos"][0]["margem_liquida"])
        self.assertEqual((s["anos"][0]["ativo_circulante"], s["anos"][0]["liquidez_corrente"]), (30e3, None))
        self.assertEqual(s["anos"][0]["lucro_liquido"], 10e3)

    def test_lucro_por_acao_mil_vezes_maior_nao_aparece(self):
        for ano, v in ((2021, 2.1), (2022, 2780), (2023, 2.5), (2024, 2.6)):
            self.ler("DFP", ano, {"DRE_con": dre(f"{ano}-01-01", f"{ano}-12-31", 100, 10, lpa=v)})
        self.assertEqual([x["lpa"] for x in ac.series(CNPJ, "TEST3")["anos"]], [2.1, None, 2.5, 2.6])


    def test_lucro_sem_divisao_dos_minoritarios_nao_se_mistura(self):
        i = "2025-01-01"
        self.ler("ITR", 2025, {"DRE_con": dre(i, "2025-03-31", 100, 10, 8) + dre(i, "2025-06-30", 200, 20, 16) + dre("2025-04-01", "2025-06-30", 100, 10, 8)
                               + dre(i, "2025-09-30", 300, 30, 24) + dre("2025-07-01", "2025-09-30", 100, 10, 8),
                               "BPP_con": [x for f in ("2025-03-31", "2025-06-30", "2025-09-30") for x in bpp(f, 500, 100)]})
        self.ler("DFP", 2025, {"DRE_con": dre(i, "2025-12-31", 400, 40, 0), "BPP_con": bpp("2025-12-31", 500, 100)})
        s = ac.series(CNPJ, "TEST3")
        q = s["trimestres"][3]
        self.assertEqual((q["lucro_liquido"], q["sem_divisao"], q["roe"]), (10e3, True, 8.0))   # total menos total, sobre o patrimônio total
        self.assertEqual((s["anos"][0]["roe"], s["trimestres"][2]["lucro_liquido"]), (8.0, 8e3))
        self.ler("ITR", 2025, {"DRE_con": dre(i, "2025-06-30", 200, 20, 16) + dre("2025-04-01", "2025-06-30", 100, 10, 0), "BPP_con": bpp("2025-06-30", 500, 100)})
        self.assertTrue(next(x for x in ac.series(CNPJ, "TEST3")["trimestres"] if x["rotulo"] == "2T25")["sem_divisao"])   # só o trimestre isolado veio sem divisão

    def test_primeiro_exercicio_de_tres_meses_nao_derruba(self):
        self.ler("DFP", 2025, {"DRE_con": dre("2025-10-01", "2025-12-31", 100, 10)})
        self.assertEqual(ac.series(CNPJ, "TEST3")["anos"], [])

    def test_lucro_declarado_por_mil_acoes_volta_para_uma_acao(self):
        self.ler("DFP", 2024, {"DRE_con": dre("2024-01-01", "2024-12-31", 9_000_000, 2_000_000, lpa=1735)})
        self.assertEqual(ac.series(CNPJ, "TEST3")["anos"][0]["lpa"], 1.735)
        self.assertTrue(dm.por_mil_acoes(12.9e9, 7_471_200))
        self.assertFalse(dm.por_mil_acoes(12.9e9, 7_471_200_000))
        self.assertFalse(dm.por_mil_acoes(50e6, 100_000))   # empresa pequena com poucas ações é possível
        self.assertTrue(dm.por_mil_acoes(497e6, 1_340_000, 5.5e9))   # Assaí: lucro menor que 1 bilhão, patrimônio de R$ 4 mil por ação


class TestLucroControladora(unittest.TestCase):
    NOMES = {"3.11": "Lucro/Prejuízo Consolidado do Período", "3.11.01": "Atribuído a Sócios da Empresa Controladora", "3.11.02": "Atribuído a Sócios Não Controladores"}

    def lucro(self, total, ctrl, mino):
        return dm.contas_padrao({"3.11": total, "3.11.01": ctrl, "3.11.02": mino}, self.NOMES)["lucro_liquido"]

    def test_divisao_zerada_nao_vira_lucro_zero(self):
        self.assertEqual(self.lucro(100, 0, 0), 100)
        self.assertEqual(self.lucro(100, 70, 30), 70)
        self.assertEqual(self.lucro(100, 0, 100), 0)
        aos = {**self.NOMES, "3.11.01": "Atribuído aos Sócios da Empresa Controladora", "3.11.02": "Atribuído aos Sócios não Controladores"}
        self.assertEqual(dm.contas_padrao({"3.11": 100, "3.11.01": 70, "3.11.02": 30}, aos)["lucro_liquido"], 70)   # texto dos bancos


class TestContas(unittest.TestCase):
    def test_capex_so_com_bens(self):
        nomes = {"6.01": "Caixa das Operações", "6.02": "Caixa de Investimento", "6.02.01": "Aquisição de imobilizado", "6.02.02": "Aplicações financeiras",
                 "6.02.03": "Venda de imobilizado", "6.02.04": "Adições ao ativo contratual (concessão)", "6.02.04.01": "Ativo contratual"}
        vals = {"6.01": 100, "6.02": 500, "6.02.01": -30, "6.02.02": 540, "6.02.03": 10, "6.02.04": -20, "6.02.04.01": -20}
        self.assertEqual(dm.contas_padrao(vals, nomes)["capex"], -50)
        self.assertIsNone(dm.contas_padrao({"6.02": -80, "6.02.02": -80}, nomes)["capex"])   # não separou: não inventa

    def test_divida_fora_da_linha_padrao(self):
        nomes = {"2.01.04": "Empréstimos e Financiamentos", "2.01.04.01": "Empréstimos e Financiamentos", "2.02.02.02.07": "Empréstimos, financiamentos e debêntures"}
        c = dm.contas_padrao({"2.01.04": 0, "2.01.04.01": 0, "2.02.02.02.07": 6549}, nomes)
        self.assertEqual((c["divida_total"], c["divida_lp"]), (6549, 6549))
        self.assertEqual(dm.contas_padrao({"2.01.04": 10, "2.01.04.01": 10}, nomes)["divida_total"], 10)
        nomes.update({"2.02.02.02.08": "Debêntures", "2.02.02.02.09": "Financiamentos"})
        nomes["2.02.01"] = "Empréstimos e Financiamentos"
        c = dm.contas_padrao({"2.01.04": 100, "2.02.01": 0, "2.02.02.02.08": 300, "2.02.02.02.09": 600}, nomes)
        self.assertEqual((c["divida_total"], c["divida_lp"]), (1000, 900))

    def test_patrimonio_do_acionista_sem_minoritarios(self):
        c = dm.contas_padrao({"2.03": 100, "2.03.09": 80}, {"2.03": "Patrimônio Líquido Consolidado", "2.03.09": "Participação dos Acionistas Não Controladores"})
        self.assertEqual((c["patrimonio_liquido"], c["pl_controladores"]), (100, 20))


class TestPosse(Base):
    def test_soma_acao_emprestada_e_ignora_obrigacao(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("cda_fi_BLC_4_202608.csv", ("CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_APLIC;VL_MERC_POS_FINAL;CD_ATIVO\n1;FUNDO A;Ações;60;TEST3\n1;FUNDO A;Ações e outros TVM cedidos em empréstimo;40;TEST3\n"
                       "1;FUNDO A;Obrigações por ações e outros TVM recebidos em empréstimo;500;TEST3\n2;FUNDO B;Ações;10;TEST3\n").encode("latin1"))
            z.writestr("cda_fi_BLC_2_202608.csv", "CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_ATIVO;VL_MERC_POS_FINAL;CNPJ_FUNDO_CLASSE_COTA\n2;FUNDO B;FI Imobiliário;5;99\n".encode("latin1"))
            z.writestr("cda_fi_PL_202608.csv", "CNPJ_FUNDO_CLASSE;VL_PATRIM_LIQ\n1;1000\n2;20\n")
        b.seek(0)
        with mock.patch.object(ac, "_abrir", return_value=zipfile.ZipFile(b)):
            ac._ler_posse("202608")
        with mock.patch.object(ac, "preparar", return_value=False):
            d = ac.quem_tem("TEST3")
        self.assertEqual((d["mes"], d["total"], d["valor"]), ("2026-08", 2, 110))
        self.assertEqual([(x["nome"], x["pct"]) for x in d["fundos"]], [("FUNDO B", 50.0), ("FUNDO A", 10.0)])


if __name__ == "__main__":
    unittest.main()
