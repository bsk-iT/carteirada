"""Busca do topo fora da bolsa: nunca espera a rede, acha pelo jeito que a pessoa escreve e não cai com fonte fora do ar."""
import os
import sqlite3
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import busca_geral as bg

FUNDOS = {"total": 0, "itens": []}


class Busca(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(bg._LIDOS, clear=True), mock.patch.dict(bg._FALHOU, clear=True), mock.patch.object(bg, "_LENDO", set()),
                  mock.patch("fundos.lista", side_effect=lambda *a, **k: FUNDOS)):
            p.start()
            self.addCleanup(p.stop)

    def dados(self, **grupos):
        for g in bg.LEITORES:
            bg._LIDOS[g] = (time.time(), grupos.get(g, []))

    def achar(self, q):
        return {g["aba"]: [x["id"] for x in g["itens"]] for g in bg.buscar(q)["grupos"]}

    def test_tesouro_pelo_nome_pelo_ano_e_pela_sigla_da_corretora(self):
        with mock.patch("titulos_publicos._agora", return_value={("Tesouro IPCA+", "2035-05-15"): {}, ("Tesouro IPCA+ com Juros Semestrais", "2035-05-15"): {},
                                                                 ("Tesouro Selic", "2031-03-01"): {}, ("Tesouro Selic", "2020-03-01"): {}}):
            self.dados(tesouro=bg._tesouro())
        self.assertEqual(self.achar("ipca+ 2035"), {"tesouro": ["IPCA-20350515", "IPCAJ-20350515"]})
        self.assertEqual(self.achar("LFT"), {"tesouro": ["SELIC-20310301"]})   # o vencido fica de fora
        self.assertEqual(self.achar("ntn-b"), {"tesouro": ["IPCA-20350515", "IPCAJ-20350515"]})

    def test_codigo_exato_vem_primeiro_e_antes_da_bolsa(self):
        self.dados(cripto=[bg._item("wrapped-bitcoin", "WBTC", "Wrapped Bitcoin", ""), bg._item("bitcoin-cash", "BCH", "Bitcoin Cash", ""), bg._item("bitcoin", "BTC", "Bitcoin", "")])
        g = bg.buscar("bitcoin")["grupos"][0]
        self.assertEqual((g["itens"][0]["id"], g["forte"], g["total"]), ("bitcoin", True, 3))
        self.assertFalse(bg.buscar("bitc")["grupos"][0]["forte"])
        self.assertNotIn("palavras", g["itens"][0])

    def test_cnpj_com_pontuacao(self):
        self.dados(debentures=[bg._item("PETR26", "PETR26", "Petrobras", "", "33000167000101")])
        self.assertEqual(self.achar("33.000.167/0001-01"), {"debentures": ["PETR26"]})

    def test_nao_espera_a_fonte_e_avisa_que_esta_lendo(self):
        solta = threading.Event()
        self.addCleanup(solta.set)
        lento = lambda: solta.wait(5) and [bg._item("x", "XPTO", "Xpto", "")]  # noqa: E731
        with mock.patch.dict(bg.LEITORES, {"tesouro": lento}, clear=True):
            t = time.time()
            r = bg.buscar("xpto")
            self.assertLess(time.time() - t, 1)
            self.assertEqual((r["grupos"], r["preparando"]), ([], True))
            solta.set()
            for _ in range(100):
                r = bg.buscar("xpto")
                if r["grupos"]:
                    break
                time.sleep(0.02)
            self.assertEqual((r["grupos"][0]["itens"][0]["id"], r["preparando"]), ("x", False))

    def test_fonte_fora_do_ar_nao_derruba_as_outras_nem_repete_o_pedido(self):
        chamadas = []

        def cai():
            chamadas.append(1)
            raise OSError("sem rede")
        with mock.patch.dict(bg.LEITORES, {"tesouro": cai, "cripto": lambda: []}, clear=True):
            bg._LIDOS["cripto"] = (time.time(), [bg._item("bitcoin", "BTC", "Bitcoin", "")])
            bg.buscar("btc")
            for _ in range(100):
                if "tesouro" in bg._FALHOU:
                    break
                time.sleep(0.02)
            r = bg.buscar("btc")
        self.assertEqual((len(chamadas), r["preparando"], r["grupos"][0]["aba"]), (1, False, "cripto"))

    def test_banco_de_fundos_ocupado_nao_derruba_as_outras(self):
        self.dados(debentures=[bg._item("PETR26", "PETR26", "Petrobras", "")])
        with mock.patch("fundos.lista", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertEqual(self.achar("petrobras"), {"debentures": ["PETR26"]})

    def test_credito_pelo_ano_e_pelo_cnpj(self):
        p = {"cod": "26C1", "tipo": "CRI", "nome": "Galpões", "securitizadora": "Sec", "cnpj": "12345678000190", "venc": "2036-03-24", "volume30": None}
        with mock.patch("credito._base", return_value={"26C1": p}), mock.patch("credito.caminho_banco", return_value=__file__):
            self.dados(credito=bg._credito())
        for q in ("cri 2036", "12.345.678/0001-90", "galpoes", "26c1"):
            self.assertEqual(self.achar(q), {"credito": ["26C1"]}, q)

    def test_texto_curto_ou_so_simbolos_nao_busca(self):
        for q in ("", "a", "+", "%%"):
            self.assertEqual(bg.buscar(q)["grupos"], [])


if __name__ == "__main__":
    unittest.main()
