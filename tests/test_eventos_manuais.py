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

    def test_incorporacao_com_custo_informado(self):
        import eventos_manuais as E
        import imposto
        import lancamentos as L
        r = E.lancar({"tipo": "incorporacao", "ticker": "IRDM11", "ticker_novo": "IRIM11", "data": EVENTO, "quantidade": "100",
                      "quantidade_nova": "50", "custo": "6.500,00"})
        self.assertTrue(r["ok"], r)
        self.assertIsNone(self._pos("IRDM11"))
        self.assertEqual(self._pos("IRIM11"), (50, 130.0))
        conta = imposto.processar(imposto._movimentos_completos())
        self.assertEqual(conta["vendas"], [])   # a diferença de R$ 1.500 não vira prejuízo
        self.assertTrue(any("8000.00" in a and "6500.00" in a for a in conta["avisos"]), conta["avisos"])
        self.assertTrue(L.apagar(r["ids"][1])["ok"])
        self.assertEqual(self._pos("IRDM11"), (100, 80.0))
        for ruim in ("0", "-5", "abc"):
            self.assertFalse(E.incorporar("IRDM11", "IRIM11", EVENTO, 100, 50, custo=ruim)["ok"])

    def test_custo_informado_nao_se_mistura_com_outra_conversao_do_dia(self):
        import eventos_manuais as E
        from dividendos import registrar_movimentacao
        registrar_movimentacao("KNRI11", COMPRA, "compra", 10, 200)
        self.assertTrue(E.incorporar("IRDM11", "IRIM11", EVENTO, 100, 50, custo=6500)["ok"])
        registrar_movimentacao("KNRI11", EVENTO, "incorporacao_saida", 10)   # como o extrato da B3 grava
        registrar_movimentacao("KNRX11", EVENTO, "incorporacao_entrada", 20)
        import lancamentos as L
        self.assertEqual(L._posicao_livro("IRIM11")["custo"], 6500)
        self.assertEqual(L._posicao_livro("KNRX11")["custo"], 2000)

    def test_incorporacao_leva_a_corretora(self):
        import eventos_manuais as E
        from dividendos import registrar_movimentacao
        registrar_movimentacao("KNRI11", COMPRA, "compra", 10, 150, instituicao="Clear")
        registrar_movimentacao("KNRI11", COMPRA, "compra", 10, 150, instituicao="XP")
        registrar_movimentacao("KNRI11", (date.fromisoformat(COMPRA) + timedelta(days=1)).isoformat(), "desdobramento", 2)
        registrar_movimentacao("KNRI11", EVENTO, "venda", 20, 75, instituicao="XP")
        registrar_movimentacao("HGLG11", COMPRA, "compra", 10, 150, instituicao="XP")
        registrar_movimentacao("HGLG11", COMPRA, "compra", 5, 150, instituicao="Clear")
        registrar_movimentacao("HGLG11", EVENTO, "venda", 10, 150, instituicao="XP")
        self.assertTrue(E.incorporar("KNRI11", "KNRX11", (date.fromisoformat(EVENTO) + timedelta(days=1)).isoformat(), 20, 10)["ok"])
        c = E.corretoras_por_papel()
        self.assertEqual((c["KNRX11"], c["HGLG11"]), (["CLEAR"], ["CLEAR"]))

    def test_provento_manual_errado_aparece_e_pode_ser_apagado(self):
        import dividendos as D
        antes = (date.today() - timedelta(days=90)).isoformat()
        def prov(tk, dia, **k):
            return D.registrar_provento(tk, "rendimento_fii", 1.0, data_com=dia, data_pagamento=dia, status="PAGO", **k)["id"]
        certo, cedo, alheio, auto = prov("IRDM11", EVENTO), prov("IRDM11", antes), prov("XXXX11", EVENTO), prov("IRDM11", EVENTO, fonte="B3", parcela=2)
        d = D.dashboard_dividendos()
        sit = {x["id"]: (x["situacao"], x["manual"], x["liquido"]) for x in d["lancamentos"]}
        self.assertEqual(sit, {certo: ("pago", True, 100.0), cedo: ("nao_conta", True, 0.0), alheio: ("nao_conta", True, 0.0), auto: ("pago", False, 100.0)})
        self.assertEqual(d["indicadores"]["acumulados"], 200.0)
        self.assertTrue(D.apagar_provento_manual(cedo)["ok"])
        self.assertFalse(D.apagar_provento_manual(auto)["ok"])
        self.assertNotIn(cedo, [x["id"] for x in D.dashboard_dividendos()["lancamentos"]])

    def test_rotulo_so_fala_de_fiagro_para_quem_tem(self):
        from classes_carteira import rotulo_fii
        from db import conectar
        with conectar() as c:
            c.execute("INSERT OR REPLACE INTO mercado_ativos (ticker, classe, primeira_coleta_em, atualizado_em) VALUES ('VGIA11', 'fiagro', '', '')")
        self.assertEqual([rotulo_fii(t) for t in (["IRDM11"], ["VGIA11"], ["IRDM11", "vgia11"], [])], ["FIIs", "Fiagros", "FIIs e Fiagros", "FIIs e Fiagros"])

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
