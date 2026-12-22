"""Debêntures: leitura do SND e da ANBIMA, calote, PU errado, retorno e lista."""
import datetime
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import acao_cvm
import debentures as db
import etf_cvm

HOJE = datetime.date.today()
FUTURO = (HOJE + datetime.timedelta(days=1500)).isoformat()


def papel(cod, **k):
    return {"codigo": cod, "emissor": f"EMPRESA {cod}", "cnpj": "1", "isin": None, "indice": "DI", "mult": 100.0, "taxa": 1.5, "isenta": False, "venc": FUTURO,
            "emitida": "2024-01-02", "inicio": "2024-01-02", "quantidade": 1000, "padrao": True, "fiduciario": None, **k}


def anb(correcao="DI + 1,5%", taxa=1.0, pu=1010.0, pct_par=101.0):
    return {"correcao": correcao, "compra": None, "venda": None, "taxa": taxa, "min": None, "max": None, "pu": pu, "pct_par": pct_par, "duration": 500.0}


def montar(cad, pus=(), eventos=(), agenda=(), negocios=(), anbima=None):
    return db.montar({p["codigo"]: p for p in cad}, list(pus), list(eventos), list(agenda), list(negocios), (HOJE.isoformat(), anbima or {}))


class Leitura(unittest.TestCase):
    def test_numeros_e_datas_do_snd(self):
        self.assertEqual([db._num(x) for x in ("1.045,139121", "0", "-", "ND", "Não Calculável", "")], [1045.139121, 0.0, None, None, None, None])
        self.assertEqual([db._data(x) for x in ("2/4/2026", "", "31/12/2026 ")], ["2026-04-02", None, "2026-12-31"])

    def test_resposta_sem_cabecalho_e_falha_e_nao_lista_vazia(self):
        with self.assertRaises(ValueError):
            db.ler_pu("<html>manutenção</html>")
        self.assertEqual(db.ler_pu("PU Histórico\n\nData do PU\tAtivo\tValor Nominal\tJuros\tPrêmio\tPreço Unitário\tCritério de Cálculo\tSituação\t\nValores expressos em reais.\n"), [])

    def test_anbima(self):
        t = db.ler_anbima("Código@Nome@Venc@Índice@C@V@I@D@Min@Max@PU@Par@Duration@R@N\r\nAALM12@AURA (*)@02/10/2030@DI + 1,6%@0,99@0,73@0,8582@0,03@0,82@0,89@1045,171692@101,4029@480,08@35@\r\n"
                          "TEPA23@X@15/03/2032@PREFIXADO 18,5067%@--@--@--@--@--@--@N/D@N/D@N/D@@\r\n")
        self.assertEqual((t["AALM12"]["taxa"], t["AALM12"]["pu"], t["AALM12"]["duration"]), (0.8582, 1045.171692, 480.08))
        self.assertIsNone(t["TEPA23"]["taxa"])

    def test_cadastro_deixa_de_fora_vencida_excluida_e_sem_quantidade(self):
        cab = ["Codigo do Ativo", "Empresa", "Serie", "Emissao", "Situacao", "ISIN", "Registro CVM da Emissao", "Data de Emissao", " Data de Vencimento", "Data do Inicio da Rentabilidade", "Garantia/Especie",
               "Classe", "Quantidade Emitida", "Quantidade em Mercado", "Valor Nominal na Emissao", "indice", "Criterio de Calculo", "Percentual Multiplicador/Rentabilidade", "Tipo de Amortizacao",
               "Juros Criterio Novo - Taxa", "Banco Mandatario", "Agente Fiduciario", "Coordenador Lider", "CNPJ", "Deb. Incent. (Lei 12.431)", "Resgate Antecipado"]

        def ln(cod, sit="Registrado", venc="02/10/2030", qtd="000001000000", mult="114.65", taxa="1,6"):
            return "\t".join([cod + "    ", "EMPRESA  X", "UNI", "002", sit, "BR", "-", "02/10/2024", venc, "18/10/2024", "Real", "Simples", "1000000", qtd, "1000", "DI", "Padrão - SND", mult, "-", taxa, "B", "F", "C", "123", "S", "S"])
        t = "\n".join(["aviso", "\t".join(cab), ln("AAAA11"), ln("BBBB11", sit="Excluído"), ln("CCCC11", venc="01/01/2020"), ln("DDDD11", qtd="000000000000"), ln("EEEE11", mult="-", taxa="-")])
        out = db.ler_cadastro(t, "2026-12-22")
        self.assertEqual(sorted(out), ["AAAA11", "EEEE11"])
        a = out["AAAA11"]
        self.assertEqual((a["emissor"], a["mult"], a["taxa"], a["quantidade"], a["vne"], a["isenta"], a["venc"]), ("EMPRESA X", 114.65, 1.6, 1000000, 1000.0, True, "2030-10-02"))
        self.assertEqual((out["EEEE11"]["mult"], out["EEEE11"]["taxa"]), (None, None))

    def test_remuneracao_por_extenso(self):
        f = db._remuneracao
        self.assertEqual([f("DI", 100, 1.6), f("DI", 114.65, None), f("DI", 107, 0.5), f("IPCA", None, 8.1869), f("PRÉ", None, 13.47), f("DI", 100, None), f("IPCA", None, None)],
                         ["DI + 1,6%", "114,65% do DI", "107% do DI + 0,5%", "IPCA + 8,1869%", "13,47% ao ano", "", ""])


class Montagem(unittest.TestCase):
    def test_falha_de_pagamento_so_vale_depois_do_ultimo_liquidado(self):
        ruim, bom = "INADIMPLENTE: PU NAO LANCADO", "LIQUIDADO"
        self.assertIsNone(db.falhas([("2026-01-05", "Juros", 0.0, ruim), ("2026-02-05", "Juros", 8.0, bom)]))
        self.assertEqual(db.falhas([("2026-01-05", "Juros", 8.0, bom), ("2026-02-05", "Juros", 0.0, ruim), ("2026-02-05", "Amortização", 0.0, ruim), ("2026-03-05", "Juros", 0.0, ruim)]),
                         {"desde": "2026-02-05", "ultima": "2026-03-05", "vezes": 2, "alerta": True})
        self.assertTrue(db.falhas([("2026-03-16", "Juros", 33.6, ruim)])["alerta"])    # valor lançado e não pago
        self.assertFalse(db.falhas([("2026-04-15", "Juros", 0.0, ruim)])["alerta"])   # nada foi lançado: pode ser carência
        self.assertIsNone(db.falhas([]))

    def test_papel_fora_do_padrao_nao_mostra_principal_como_valor_na_curva(self):
        p = montar([papel("A1111", padrao=False)], pus=[("A1111", HOJE.isoformat(), 970.0, 0.0, 970.0, False)])["A1111"]
        self.assertEqual((p["pu"], p["vna"], p["estoque"]), (None, 970.0, 970000.0))

    def test_falha_nao_confunde_juro_somado_ao_principal(self):
        ev = db.ler_eventos("Data\tAtivo\tTipo de Evento\tPU   de Evento\t Situação\tLiquidação\t\n15/12/2026\tA1111\tincorporacao de juros\t130,86\tRegistrado\tINADIMPLENTE: PU NAO LANCADO\t\n"
                            "14/12/2026\tB1111\tJuros\t0\tRegistrado\tINADIMPLENTE: PU NAO LANCADO\t\n")
        p = montar([papel("A1111"), papel("B1111")], eventos=ev)
        self.assertIsNone(p["A1111"]["falha"])
        self.assertEqual(p["B1111"]["falha"], {"desde": "2026-12-14", "ultima": "2026-12-14", "vezes": 1, "alerta": False})

    def test_pu_errado_do_snd_da_lugar_ao_da_anbima(self):
        d = HOJE.isoformat()
        p = montar([papel("V1111"), papel("W1111"), papel("X1111")], pus=[(c, d, 500.0, 5.0, 555.0, True) for c in ("V1111", "W1111", "X1111")],
                   negocios=[("V1111", d, 10, 1, 1080, 1080.0, 1080, 194.7), ("W1111", d, 10, 1, 830, 830.0, 830, 149.5), ("X1111", d, 10, 1, 550, 550.0, 550, 99.1)],
                   anbima={"V1111": anb(pu=1077.0, pct_par=100.36), "X1111": anb(pu=549.0, pct_par=98.9)})
        self.assertFalse(p["V1111"]["confere"])
        self.assertAlmostEqual(p["V1111"]["pct"], 100.64, places=2)
        self.assertIsNone(p["V1111"]["vna"])
        self.assertEqual((p["W1111"]["confere"], p["W1111"]["pu"], p["W1111"]["pct"]), (False, None, None))   # sem ANBIMA para dizer o certo: some
        self.assertEqual((p["X1111"]["confere"], p["X1111"]["pu"], p["X1111"]["pct"]), (True, 555.0, 99.1))

    def test_taxa_de_hoje_por_extenso_e_fora_da_ordem_quando_e_percentual_do_di(self):
        p = montar([papel("A1111"), papel("B1111"), papel("C1111"), papel("D1111")],
                   anbima={"A1111": anb("DI + 1,6%", -0.12), "B1111": anb("112% do DI", 108.19), "C1111": anb("PREFIXADO 14,15%", 18.559), "D1111": anb("IPCA + 6,1%", None)})
        self.assertEqual([x["taxa_hoje_texto"] for x in p.values()], ["DI − 0,12%", "108,19% do DI", "18,56% ao ano", None])
        self.assertEqual((p["A1111"]["taxa_hoje"], p["B1111"]["taxa_hoje"]), (-0.12, None))
        self.assertEqual(p["C1111"]["remuneracao"], "14,15% ao ano")

    def test_ausencia_nao_vira_zero(self):
        p = montar([papel("A1111", taxa=None)])["A1111"]
        self.assertEqual([p[k] for k in ("pu", "estoque", "pct", "volume30", "taxa_hoje", "proximo", "remuneracao")], [None] * 7)

    def test_taxa_que_falta_no_cadastro_vem_da_agenda(self):
        ag = [("A1111", "2027-06-15", "Juros", 2.4), ("A1111", "2027-06-15", "Amortização", 0.77), ("A1111", "2027-12-15", "Juros", 2.4)]
        p = montar([papel("A1111", taxa=None)], agenda=ag)["A1111"]
        self.assertEqual((p["remuneracao"], p["proximo"]), ("DI + 2,4%", {"data": "2027-06-15", "eventos": ["Juros", "Amortização"]}))


class Retorno(unittest.TestCase):
    H = {"pu": [("2026-01-01", 1000, 0, 1000.0, True), ("2026-01-02", 1000, 10, 1010.0, True), ("2026-01-05", 800, 0, 800.0, True), ("2026-01-06", 800, 8, 808.0, True)],
         "eventos": [("2026-01-05", "Amortização", 200.0, "LIQUIDADO"), ("2026-01-05", "Juros", 20.1, "LIQUIDADO")],
         "negocios": [("2026-01-02", 1, 1, 0, 990.0, 0, 98.0), ("2026-01-06", 1, 1, 0, 800.0, 0, 99.0)]}

    def test_amortizacao_devolve_principal_e_nao_e_perda(self):
        s = db.series(self.H)
        self.assertAlmostEqual(s["curva"]["a"][-1], 1010 / 1000 * (1020.1 / 1010) * 1.01, places=6)
        self.assertAlmostEqual(s["mercado"]["a"][-1], (800 + 220.1) / 990, places=6)
        self.assertFalse(s["curva"]["refeito"])

    def test_falha_e_juro_incorporado_nao_sao_dinheiro(self):
        ev = [("2026-01-05", "Juros", 20.0, "INADIMPLENTE: PU NAO LANCADO"), ("2026-01-05", db.INCORPORADO, 50.0, "AGUARDANDO"), ("2026-01-06", "Juros", 3.0, "LIQUIDADO")]
        self.assertEqual(db._pagos(ev), ({"2026-01-06": 3.0}, set()))

    def test_nao_liquidado_nao_conta_em_dobro_nem_como_certo(self):
        refeito = [("2026-05-15", "Amortização", 205.6, "NÃO LIQUIDADO"), ("2026-05-18", "Amortização", 209.8, "LIQUIDADO")]
        self.assertEqual(db._pagos(refeito), ({"2026-05-15": 209.8}, set()))   # o preço cai na data original
        somado = [("2026-05-15", "Amortização", 178.0, "NÃO LIQUIDADO"), ("2026-05-15", "Juros", 27.6, "NÃO LIQUIDADO"), ("2026-05-18", "Outro pagamento", 209.8, "LIQUIDADO")]
        self.assertEqual(db._pagos(somado), ({"2026-05-15": 209.8}, set()))
        self.assertEqual(db._pagos([("2026-05-15", "Juros", 20.0, "NÃO LIQUIDADO"), ("2026-06-01", "Juros", None, "LIQUIDADO")]), ({}, {"2026-05-15", "2026-06-01"}))
        h = {**self.H, "eventos": [("2026-01-05", "Juros", 1.0, "NÃO LIQUIDADO")], "negocios": [(f"2026-01-{d:02d}", 1, 1, 0, x, 0, 99.0) for d, x in ((2, 100.0), (6, 100.5), (7, 101.0))]}
        m = db.series(h, confere=False)["mercado"]
        self.assertEqual((m["t"], m["refeito"]), (["2026-01-06", "2026-01-07"], True))

    def test_presenca_de_papel_novo_e_desconhecida_e_nao_zero(self):
        dia = lambda n: (HOJE - datetime.timedelta(days=n)).isoformat()  # noqa: E731
        neg = [(dia(k), 1, 1, 0, 1.0, 0, 99.0) for k in range(20, 0, -1)]
        self.assertIsNone(db._presenca({"pu": [(dia(25), 1, 0, 1.0, True)], "negocios": neg}))
        self.assertIsNone(db._presenca({"pu": [], "negocios": []}))
        self.assertGreater(db._presenca({"pu": [], "negocios": [(dia(k), 1, 1, 0, 1.0, 0, 99.0) for k in range(300, 0, -1) if (HOJE - datetime.timedelta(days=k)).weekday() < 5]}), 0.9)

    def test_pu_refeito_recomeca_a_conta_nas_duas_series(self):
        h = {"pu": [(f"2026-01-{d:02d}", 1000, 0, x, True) for d, x in ((1, 1000.0), (2, 1001.0), (5, 1.0), (6, 1.001), (7, 1.002))], "eventos": [],
             "negocios": [("2026-01-02", 1, 1, 0, 999.0, 0, 99.0), ("2026-01-06", 1, 1, 0, 0.99, 0, 99.0), ("2026-01-07", 1, 1, 0, 1.0, 0, 99.0)]}
        s = db.series(h)
        self.assertEqual((s["curva"]["t"][0], s["curva"]["refeito"]), ("2026-01-05", True))
        self.assertEqual((s["mercado"]["t"][0], s["mercado"]["refeito"]), ("2026-01-06", True))

    def test_pu_que_nao_confere_ou_fora_do_padrao_nao_tem_retorno_na_curva(self):
        self.assertIsNone(db.series(self.H, confere=False)["curva"])
        self.assertIsNone(db.series({**self.H, "pu": [(*x[:4], False) for x in self.H["pu"]]})["curva"])
        self.assertIsNotNone(db.series(self.H, confere=False)["mercado"])


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for p in (mock.patch.object(db, "_pasta", lambda: d.name), mock.patch.dict(db._MEMO, clear=True), mock.patch.dict(etf_cvm._FALHOU, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        db._ATUALIZANDO.clear()

    def usar(self, papeis, **k):
        db._MEMO["base"] = {"lido_em": time.time(), "tentou_em": time.time(), "faltou": [], "anbima_data": None, "papeis": papeis, **k}

    def test_lista_filtra_ordena_e_poe_ausente_no_fim(self):
        d = HOJE.isoformat()
        neg = [(c, d, 10, 1, 1, v, 1, 99.0) for c, v in (("A1111", 5.0), ("B1111", 9.0), ("C1111", 7.0))]
        self.usar(montar([papel("A1111", emissor="Água S/A"), papel("B1111", indice="IPCA", isenta=True), papel("C1111"), papel("D1111"), papel("E1111", venc="2020-01-01")], negocios=neg,
                         anbima={"A1111": anb(taxa=2.0), "C1111": anb(taxa=1.0)}))
        cod = lambda **k: [x["codigo"] for x in db.lista(**k)["itens"]]  # noqa: E731
        self.assertEqual(cod(), ["B1111", "C1111", "A1111"])
        self.assertEqual(cod(ordem="taxa_hoje", desc=False), ["C1111", "A1111", "B1111"])
        self.assertEqual((cod(q="agua"), cod(isenta="sim"), cod(isenta="nao", indice="DI"), cod(prazo="ate2"), cod(q="100%_")), (["A1111"], ["B1111"], ["C1111", "A1111"], [], []))
        self.assertEqual(len(cod(todos=True)), 4)   # a vencida não volta
        self.assertEqual((db.lista(pagina=99)["pagina"], cod(ordem="__class__")), (1, ["B1111", "C1111", "A1111"]))

    def test_leitura_capenga_nao_troca_a_completa(self):
        velha = time.time() - 6 * 86400
        self.usar({"A1111": 1}, lido_em=velha, tentou_em=velha)
        agora = {"lido_em": time.time(), "tentou_em": time.time(), "faltou": ["negócios"], "anbima_data": None, "papeis": {}}
        with mock.patch.object(db, "_atualizar_base", return_value=agora):
            db._renovar()
        b = db._MEMO["base"]
        self.assertEqual((b["papeis"], b["lido_em"], db._vencida(b)), ({"A1111": 1}, velha, False))   # a data continua a da leitura completa
        with mock.patch.object(db, "_atualizar_base", return_value={**agora, "faltou": []}):
            db._renovar()
        self.assertEqual(db._MEMO["base"]["papeis"], {})

    def test_snd_fora_do_ar_e_dito_na_tela(self):
        with mock.patch.object(db, "_baixar", side_effect=OSError("fora")):
            self.assertIn("não respondeu", db.lista()["erro"])
            self.assertFalse(db.ficha("AALM12")["ok"])
        self.assertEqual([db.ficha(x)["erro"] for x in ("", "../../x", "<b>")], ["Código inválido."] * 3)

    def test_historico_guardado_vale_sem_rede(self):
        db._guardar("p_A1111.json.gz", {"lido_em": 0, "pu": [], "eventos": [], "agenda": [], "negocios": []})
        with mock.patch.object(db, "_baixar", side_effect=OSError("fora")):
            self.assertEqual(db._historico("A1111", "2024-01-01")["lido_em"], 0)

    def test_analise_recusa_papel_pouco_negociado(self):
        self.usar({"A1111": {**papel("A1111"), "confere": True}})
        db._guardar("p_A1111.json.gz", {"lido_em": time.time(), **Retorno.H, "agenda": []})
        import fii_analise
        self.assertIn("menos de 60%", fii_analise.analise("DEB-A1111")["erro"])


class QuemTem(unittest.TestCase):
    def test_debenture_nao_se_mistura_com_papel_da_bolsa_de_mesmo_codigo(self):
        f = {"pl": 1000.0, "linhas": [{"t": "Debêntures", "c": "ABCD11", "e": "ABCD11", "v": 50}, {"t": "Ações", "c": "ABCD11", "v": 300}]}
        import json
        with mock.patch.object(etf_cvm, "fundos_b3", return_value={"XPTO": {"cnpj": "9", "nome": "ETF X", "tipo": "ETF"}}), \
                mock.patch.object(etf_cvm, "_meses", return_value=["202611"]), mock.patch.object(etf_cvm, "_mes", return_value={"9": json.dumps(f)}):
            self.assertEqual([acao_cvm._etfs_com(k, None)["itens"][0]["pct"] for k in ("DEB:ABCD11", "ABCD11")], [5.0, 30.0])


if __name__ == "__main__":
    unittest.main()
