import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))


class TestCarteiraAvancada(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": os.path.join(self.tmp.name, "p.db"),
                                                "CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.tmp.name, "b.db")})
        self.env.start()
        from db import init_db
        init_db(popular_exemplos=False)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_retorno_do_dia_ignora_compra_venda_e_papel_novo(self):
        from carteira_avancada import _retorno_do_dia
        # A subiu 10% por unidade e dobrou a quantidade; B saiu; C entrou: só os 10% de A contam
        self.assertAlmostEqual(_retorno_do_dia({"A": [10, 100], "B": [5, 50]}, {"A": [20, 220], "C": [1, 10]}), 0.10)
        self.assertIsNone(_retorno_do_dia({"A": [10, 100]}, {"B": [1, 10]}))

    def test_historico_mede_so_dias_com_detalhe_por_papel(self):
        import json
        from carteira_avancada import historico_mensal
        from db import conectar
        with conectar() as c:
            c.execute("INSERT INTO snapshots_patrimonio VALUES ('2026-11-27', 1000, 1000, '{}', 'x')")  # sem detalhe: não mede
            c.execute("INSERT INTO snapshots_patrimonio VALUES ('2026-11-30', 1500, 1000, ?, 'x')", (json.dumps({"posicoes": {"A": [10, 1000]}}),))
            c.execute("INSERT INTO snapshots_patrimonio VALUES ('2026-12-01', 1110, 1100, ?, 'x')", (json.dumps({"posicoes": {"A": [10, 1010], "B": [1, 100]}}),))
        h = historico_mensal()
        self.assertEqual(h["medindo_desde"], "2026-11-30")
        nov, dez = h["meses"]
        self.assertEqual(h["diario"], {"t": ["2026-11-30", "2026-12-01"], "a": [1.0, 1.01]})
        self.assertIsNone(nov["rentabilidade_pct"])          # o salto de 1000 para 1500 não vira ganho
        self.assertAlmostEqual(dez["rentabilidade_pct"], 1.0)  # A: 100 → 101 por unidade; B entrou no dia
        self.assertEqual(h["aportes"][-1]["compras"], 100.0)   # valor aplicado subiu 100

    def test_rentabilidade_pelo_livro_inclui_proventos_e_ignora_aporte(self):
        from carteira_avancada import historico_mensal
        from db import conectar
        datas = [20261130, 20261201, 20261202, 20261203]
        falsa = {"AAAA3": {"ok": True, "datas": datas, "nominal": [10, 10, 11, 11], "ajustado_total": [9, 9.9, 9.9, 9.9],
                           "ajustado_desdobramento": [10, 10, 11, 11]}}
        with conectar() as c:
            c.execute("INSERT INTO movimentacoes (ticker,data,tipo,quantidade,preco_unitario,valor_total,criado_em) VALUES ('AAAA3','2026-11-30','compra',100,10,1000,'x')")
            c.execute("INSERT INTO movimentacoes (ticker,data,tipo,quantidade,preco_unitario,valor_total,criado_em) VALUES ('AAAA3','2026-12-02','compra',100,11,1100,'x')")
        with mock.patch("bolsa_ajuste.serie", side_effect=lambda tk: falsa.get(tk, {"ok": False})):
            h = historico_mensal()
        dez = h["meses"][-1]
        self.assertTrue(h["com_proventos"])
        self.assertAlmostEqual(dez["rentabilidade_pct"], 10.0)        # 9 → 9,9 no ajustado total; o aporte de 02/12 não vira ganho
        self.assertAlmostEqual(dez["rentabilidade_preco_pct"], 10.0)
        self.assertEqual(dez["aplicado"], 2100.0)
        self.assertEqual(dez["patrimonio"], 2200.0)
        self.assertEqual(h["diario"], {"t": ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"], "a": [1.0, 1.1, 1.1, 1.1]})

    def test_patrimonio_diario_so_e_real_quando_o_livro_explica_a_carteira(self):
        from carteira_avancada import patrimonio_diario
        from db import conectar
        falsa = {"ok": True, "datas": [20261130, 20261201, 20261202], "nominal": [10, 10, 11], "ajustado_total": [10, 10, 11], "ajustado_desdobramento": [10, 10, 11]}
        with conectar() as c:
            for dia, q in (("2026-11-30", 100), ("2026-12-02", 50)):
                c.execute("INSERT INTO movimentacoes (ticker,data,tipo,quantidade,preco_unitario,valor_total,criado_em) VALUES ('AAAA3',?,'compra',?,10,?,'x')", (dia, q, q * 10))
        item = {"ticker": "AAAA3", "classe": "acao_br", "quantidade": 150, "valor_atual": 1650, "moeda": "BRL"}
        with mock.patch("bolsa_ajuste.serie", return_value=falsa):
            real = patrimonio_diario([item], {})
            faltando = patrimonio_diario([{**item, "quantidade": 200}], {})
            cdb = {"ticker": "CDB", "classe": "renda_fixa", "quantidade": 1, "investido": 500.0, "valor_atual": 500.0, "indexador": "CDI", "taxa_anual": 100, "data_aplicacao": None}
            sem_data = patrimonio_diario([item, cdb], {})
        self.assertTrue(real["real"])
        self.assertEqual(real["v"], [1000.0, 1000.0, 1650.0])   # as 50 cotas só entram no dia da compra
        self.assertFalse(faltando["real"])
        self.assertFalse(sem_data["real"])   # não dá para saber desde quando o CDB existe
        # BBBB3 só entra na memória no segundo pregão: até lá vale o preço pago, e o dia não fica com a carteira pela metade
        from carteira_avancada import historico_pelo_livro
        movs = [{"ticker": t, "data": "2026-11-30", "tipo": "compra", "quantidade": 10, "preco_unitario": 10.0, "valor_total": 100.0} for t in ("AAAA3", "BBBB3")]
        nova = {k: (v[1:] if isinstance(v, list) else v) for k, v in falsa.items()}
        with mock.patch("bolsa_ajuste.serie", side_effect=lambda tk: falsa if tk == "AAAA3" else nova):
            livro = historico_pelo_livro(movs)
        self.assertEqual((livro["diario"]["v"][0], livro["incompletos"]), (200.0, []))

    def test_venda_sem_a_compra_no_livro_nao_vira_patrimonio_real(self):
        from carteira_avancada import patrimonio_diario
        from db import conectar
        datas = {"ok": True, "datas": [20261130, 20261201], "nominal": [10, 10], "ajustado_total": [10, 10], "ajustado_desdobramento": [10, 10]}
        item = {"ticker": "AAAA3", "classe": "acao_br", "quantidade": 10, "valor_atual": 100, "moeda": "BRL"}
        with mock.patch("bolsa_ajuste.serie", return_value=datas):
            for i, movs in enumerate(([("AAAA3", "2026-11-30", "compra", 10), ("BBBB3", "2026-11-30", "venda", 5)],
                                      [("AAAA3", "2026-11-30", "venda", 5), ("AAAA3", "2026-12-01", "compra", 15)])):   # some ou se acerta depois
                with conectar() as c:
                    c.execute("DELETE FROM movimentacoes")
                    c.executemany("INSERT INTO movimentacoes (ticker,data,tipo,quantidade,preco_unitario,valor_total,criado_em) VALUES (?,?,?,?,10,0,'x')", movs)
                self.assertFalse(patrimonio_diario([item], {})["real"], i)

    def test_ideal_e_criterios_dos_lobos(self):
        from carteira_avancada import definir_ideal, _ideais, _criterios
        definir_ideal("petr4", 12)
        definir_ideal("VALE3", 5)
        self.assertEqual(_ideais(), {"PETR4": 12.0, "VALE3": 5.0})
        definir_ideal("VALE3", None)
        self.assertEqual(_ideais(), {"PETR4": 12.0})
        m = {"graham": {"status": "CALCULADO", "margem_seguranca_pct": 20.0},
             "buffett": {"status": "CALCULADO", "roic_pct": 10.0},
             "piotroski": {"pontos": 7, "avaliados": 9},
             "altman": {"status": "INDISPONIVEL"},
             "greenblatt": {"status": "CALCULADO", "earnings_yield_pct": 20.0},
             "bazin": {"status": "CALCULADO", "margem_teto_pct": -5.0, "preco_teto": 10.0}}
        c = {x["lente"]: x["aprova"] for x in _criterios(m, selic=13.75)}
        self.assertEqual(c, {"Graham": True, "Buffett": False, "Piotroski": True, "Greenblatt": True, "Bazin": False})


if __name__ == "__main__":
    unittest.main()
