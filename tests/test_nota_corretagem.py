import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

DIA = (date.today() - timedelta(days=10)).isoformat()


class TestRateio(unittest.TestCase):
    def test_proporcional_ao_valor_e_soma_exata(self):
        from nota_corretagem import ratear
        partes = ratear([3850.0, 1000.0, 150.0], 12.47)
        self.assertAlmostEqual(sum(partes), 12.47, places=9)
        self.assertEqual(partes[1:], [2.49, 0.37])   # truncadas; o centavo que sobra vai para a maior linha
        self.assertEqual(partes[0], 9.61)

    def test_muitas_linhas_iguais_nunca_ficam_negativas(self):
        from nota_corretagem import ratear
        partes = ratear([100.0] * 10, 0.06)
        self.assertTrue(all(p >= 0 for p in partes))
        self.assertAlmostEqual(sum(partes), 0.06, places=9)

    def test_taxa_zero_zera_os_custos(self):
        from nota_corretagem import ratear
        self.assertEqual(ratear([10.0, 20.0], 0), [0.0, 0.0])


class TestNota(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": os.path.join(self.tmp.name, "p.db"),
                                                "CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.tmp.name, "b.db")})
        self.env.start()
        from db import init_db
        init_db(popular_exemplos=False)
        import lancamentos as L
        self.petr = L.lancar("PETR4", "compra", DIA, 100, 38.5, corretora="XP")["id"]
        self.vale = L.lancar("VALE3", "compra", DIA, 10, 60, corretora="")["id"]   # veio do extrato sem corretora
        self.itub = L.lancar("ITUB4", "compra", DIA, 10, 30, corretora="Rico")["id"]

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _mov(self, mid):
        from db import conectar
        with conectar() as c:
            return dict(c.execute("SELECT custos, instituicao FROM movimentacoes WHERE id = ?", (mid,)).fetchone())

    def test_lista_so_a_corretora_e_as_sem_corretora(self):
        import nota_corretagem as N
        ids = {m["id"] for m in N.operacoes_do_dia(DIA, "XP")["operacoes"]}
        self.assertEqual(ids, {self.petr, self.vale})

    def test_simular_nao_grava(self):
        import nota_corretagem as N
        r = N.salvar(DIA, "XP", "4,50", existentes=[self.petr, self.vale], simular=True, liquido="-4.454,50")
        self.assertTrue(r["ok"])
        self.assertEqual(r["diferenca_liquido"], 0.0)
        self.assertEqual(self._mov(self.petr)["custos"], 0)

    def test_grava_rateio_preenche_corretora_e_lanca_linha_nova(self):
        import nota_corretagem as N
        from db import conectar
        r = N.salvar(DIA, "XP", "10", existentes=[self.petr, self.vale],
                     novas=[{"ticker": "BBAS3", "tipo": "compra", "quantidade": "50", "preco": "27,50"}])
        self.assertTrue(r["ok"], r)
        nova = r["novas"][0]
        self.assertAlmostEqual(self._mov(self.petr)["custos"] + self._mov(self.vale)["custos"] + self._mov(nova["id"])["custos"], 10.0)
        self.assertEqual(self._mov(self.vale)["instituicao"], "XP")
        self.assertEqual(self._mov(nova["id"])["instituicao"], "XP")
        with conectar() as c:
            self.assertEqual(c.execute("SELECT quantidade FROM ativos WHERE ticker = 'BBAS3'").fetchone()[0], 50)

    def test_venda_acima_da_posicao_nao_grava_nada(self):
        import nota_corretagem as N
        from db import conectar
        with conectar() as c:
            antes = c.execute("SELECT COUNT(*) FROM movimentacoes").fetchone()[0]
        r = N.salvar(DIA, "XP", "5", existentes=[self.petr],
                     novas=[{"ticker": "BBAS3", "tipo": "compra", "quantidade": 10, "preco": 20},
                            {"ticker": "PETR4", "tipo": "venda", "quantidade": 500, "preco": 40}])
        self.assertFalse(r["ok"])
        with conectar() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM movimentacoes").fetchone()[0], antes)
        self.assertEqual(self._mov(self.petr)["custos"], 0)

    def test_taxa_de_operacao_ja_lancada_entra_no_preco_medio(self):
        import nota_corretagem as N
        from db import conectar
        self.assertTrue(N.salvar(DIA, "XP", "10", existentes=[self.petr])["ok"])
        with conectar() as c:
            self.assertAlmostEqual(c.execute("SELECT preco_medio FROM ativos WHERE ticker = 'PETR4'").fetchone()[0], 38.6)

    def test_venda_invalida_nao_apaga_posicao_que_ja_estava_na_carteira(self):
        import nota_corretagem as N
        from db import conectar
        with conectar() as c:   # posição digitada à mão, sem histórico no livro
            c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, exemplo, criado_em) VALUES ('WEGE3','WEG','acao_br','Bens',50,40,0,?)", (DIA + "T00:00:00",))
        r = N.salvar(DIA, "XP", "5", novas=[{"ticker": "WEGE3", "tipo": "compra", "quantidade": 10, "preco": 45},
                                            {"ticker": "WEGE3", "tipo": "venda", "quantidade": 500, "preco": 46}])
        self.assertFalse(r["ok"])
        with conectar() as c:
            self.assertEqual(c.execute("SELECT quantidade FROM ativos WHERE ticker = 'WEGE3'").fetchone()[0], 50)

    def test_recusa_operacao_de_outra_corretora(self):
        import nota_corretagem as N
        r = N.salvar(DIA, "XP", "5", existentes=[self.itub])
        self.assertFalse(r["ok"])
        self.assertIn("RICO", r["erro"])


class TestAvisoDoImposto(unittest.TestCase):
    def test_opcao_sem_taxa_nao_entra_no_contador_da_nota(self):
        import imposto
        base = {"instituicao": "XP", "custos": 0, "opcao": ""}
        movs = [
            dict(base, id=1, ticker="PETR4", data="2026-03-02", tipo="compra", quantidade=100, preco_unitario=30.0, valor_total=3000.0),
            dict(base, id=2, ticker="PETR4", data="2026-03-10", tipo="venda", quantidade=100, preco_unitario=32.0, valor_total=3200.0),
            # negócio com opção vem da tabela própria com id negativo: a nota de corretagem do app não chega nele
            dict(base, id=-1000000001, ticker="PETRC350", data="2026-03-05", tipo="compra", quantidade=100, preco_unitario=1.0,
                 valor_total=100.0, vencimento="2026-03-20"),
        ]
        r = imposto.apurar(2026, movs=movs, hoje=date(2026, 12, 21))
        self.assertEqual(r["sem_custos"], 2)


if __name__ == "__main__":
    unittest.main()
