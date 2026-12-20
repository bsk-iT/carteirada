import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

COMPRA = (date.today() - timedelta(days=60)).isoformat()
EVENTO = (date.today() - timedelta(days=20)).isoformat()


class TestEventosManuais(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": os.path.join(self.tmp.name, "p.db"),
                                                "CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.tmp.name, "b.db")})
        self.env.start()
        from db import init_db
        init_db(popular_exemplos=False)
        import lancamentos as L
        self.assertTrue(L.lancar("IRDM11", "compra", COMPRA, 100, 80)["ok"])

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _pos(self, tk):
        from db import conectar
        with conectar() as c:
            r = c.execute("SELECT quantidade, preco_medio FROM ativos WHERE ticker = ?", (tk,)).fetchone()
        return (r[0], round(r[1], 4)) if r else None

    def test_incorporacao_leva_custo_para_o_papel_novo(self):
        import eventos_manuais as E
        r = E.incorporar("IRDM11", "IRIM11", EVENTO, 100, 50)
        self.assertTrue(r["ok"], r)
        self.assertIsNone(self._pos("IRDM11"))
        self.assertEqual(self._pos("IRIM11"), (50, 160.0))   # custo de R$ 8.000 passa inteiro para 50 cotas

    def test_incorporacao_maior_que_a_posicao_nao_grava(self):
        import eventos_manuais as E
        from db import conectar
        r = E.incorporar("IRDM11", "IRIM11", EVENTO, 150, 75)
        self.assertFalse(r["ok"])
        with conectar() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM movimentacoes").fetchone()[0], 1)

    def test_incorporacao_no_dia_da_compra_e_recusada(self):
        import eventos_manuais as E
        import lancamentos as L
        L.lancar("KNRI11", "compra", EVENTO, 10, 150)
        self.assertFalse(E.incorporar("KNRI11", "KNRX11", EVENTO, 10, 10)["ok"])

    def test_apagar_uma_ponta_apaga_a_incorporacao_inteira(self):
        import eventos_manuais as E
        import lancamentos as L
        r = E.incorporar("IRDM11", "IRIM11", EVENTO, 100, 50)
        self.assertTrue(L.apagar(r["ids"][0])["ok"])
        self.assertIsNone(self._pos("IRIM11"))
        self.assertEqual(self._pos("IRDM11"), (100, 80.0))
        self.assertTrue(E.incorporar("IRDM11", "IRIM11", EVENTO, 100, 50)["ok"])   # o dia ficou livre de novo

    def test_amortizacao_abate_o_custo_sem_mudar_quantidade(self):
        import eventos_manuais as E
        r = E.amortizar("IRDM11", EVENTO, "2,50")
        self.assertTrue(r["ok"], r)
        self.assertEqual(self._pos("IRDM11"), (100, 77.5))

    def test_resgate_entra_como_venda(self):
        import eventos_manuais as E
        r = E.resgatar("IRDM11", EVENTO, 100, 85, "fundo liquidado")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["resultado"], 500.0)
        self.assertIsNone(self._pos("IRDM11"))

    def test_anotacao_nao_muda_posicao_e_aparece_na_situacao(self):
        import eventos_manuais as E
        import lancamentos as L
        r = E.anotar("IRDM11", EVENTO, "Gestora trocou da Iridium para a Riza")
        self.assertTrue(r["ok"], r)
        self.assertEqual(self._pos("IRDM11"), (100, 80.0))
        self.assertEqual([a["texto"] for a in L.situacao("IRDM11")["anotacoes"]], ["Gestora trocou da Iridium para a Riza"])
        self.assertTrue(E.apagar_anotacao(r["id"])["ok"])
        self.assertEqual(E.anotacoes("IRDM11"), [])


if __name__ == "__main__":
    unittest.main()
