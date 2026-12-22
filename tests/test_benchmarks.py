"""Índices de referência: conversão, guarda e falha de fonte. Nenhum teste toca a rede nem o banco real."""
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import benchmarks as B  # noqa: E402
import bolsa_historica as bh  # noqa: E402


class TestBenchmarks(unittest.TestCase):
    def setUp(self):
        self.banco = os.path.join(tempfile.mkdtemp(), "b.db")
        p = mock.patch.object(bh, "caminho_banco", return_value=self.banco)
        p.start()
        self.addCleanup(p.stop)
        B._FALHA.clear()

    def test_ano_vazio_no_meio_nao_vira_serie_furada(self):
        ano = date.today().year
        anos = {a: [(a * 10000 + 102, 100.0)] for a in range(2010, ano + 1)}
        anos[ano - 2] = []
        with mock.patch.object(B, "_b3_ano", side_effect=lambda i, a: anos[a]), mock.patch.object(B.time, "sleep"):
            d = B.serie("IFIX")
            self.assertFalse(d["ok"])
            self.assertIn(str(ano - 2), d["erro"])
            B._FALHA.clear()
            anos[ano - 2] = [((ano - 2) * 10000 + 102, 100.0)]
            anos[ano] = []   # nos primeiros dias de janeiro o ano corrente ainda está vazio: passa
            d = B.serie("IFIX")
        self.assertTrue(d["ok"], d)
        self.assertEqual(len(d["t"]), ano - 2010)

    def test_fonte_fora_do_ar_usa_o_guardado_e_avisa(self):
        with mock.patch.object(B, "_anbima", return_value=[(20240102, 10.0), (20240103, 11.0)]):
            self.assertEqual(B.serie("IMAB")["v"], [10.0, 11.0])
        with mock.patch.object(B, "_vencido", return_value=True), mock.patch.object(B, "_anbima", side_effect=OSError("sem rede")):
            d = B.serie("IMAB")
        self.assertTrue(d["ok"])
        self.assertEqual(d["ate"], "2024-01-03")
        self.assertIn("sem rede", d["aviso"])

    def test_indice_em_dolar_vira_real(self):
        dolar = [(20240102, 5.0), (20240104, 6.0)]
        # 03/01 sem PTAX usa a do dia 02; antes da primeira PTAX não há conversão
        self.assertEqual(B._em_reais([(20240101, 10.0), (20240103, 10.0), (20240104, 10.0)], dolar), [(20240103, 50.0), (20240104, 60.0)])
        self.assertEqual(B._em_reais([(20240101, 2.0)], dolar + [(20240201, 7.0)], mensal=True), [(20240102, 10.0), (20240104, 12.0)])

    def test_ipca_vale_ate_o_fim_do_mes_e_recorte_traz_a_base(self):
        conn = bh.conectar()
        with conn:
            conn.executemany("INSERT INTO indicador VALUES ('ipca', ?, 1.0)", [(20240101,), (20240201,), (20240301,)])
        conn.close()
        d = B.serie("IPCA", desde="2024-02-15")
        self.assertEqual(d["ate"], "2024-03-31")
        self.assertEqual(d["t"], ["2024-02-01", "2024-03-01"])
        self.assertAlmostEqual(d["v"][1] / d["v"][0], 1.01, places=5)
        self.assertFalse(B.serie("OURO")["ok"])


if __name__ == "__main__":
    unittest.main()
