"""Radar e ficha com o mesmo número: balanço da CVM, proventos da B3, preço por ação e regras de cada método."""
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import bolsa_historica as bh  # noqa: E402
import demonstracoes as dm  # noqa: E402
import identidade  # noqa: E402
import radar_inteligente as ri  # noqa: E402


class TestIndicadores(unittest.TestCase):
    def b3(self, oficial, renda, base, classe="acao_br"):
        with mock.patch.object(ri, "_indicadores_da_demonstracao", return_value=oficial), mock.patch("acao_cvm.financeiro", return_value=False), \
                mock.patch("bolsa_ajuste.renda_por_ano", return_value={"cobertura": {"fundamentus": "ok"}, **renda}):
            return ri.indicadores_da_b3("TEST3", classe, 20.0, base)

    def test_teto_de_bazin_usa_a_media_e_o_dy_os_12_meses(self):
        x = self.b3({}, {"dpa_12m": 4.0, "dpa_medio_5a": 1.5}, {"dy_pct": 9.0})
        self.assertEqual((x["dy_pct"], x["preco_teto_bazin"], x["margem_bazin_pct"]), (20.0, 25.0, 20.0))

    def test_cinco_anos_sem_pagar_nao_tem_teto(self):
        from lobos_v2 import avaliar_bazin
        for media, teto in ((0.0, None), (None, 25.0)):
            with self.subTest(media=media):
                x = self.b3({}, {"dpa_12m": 1.5, "dpa_medio_5a": media}, {})
                lente = avaliar_bazin("TEST3", {}, {"preco": 20.0, "dpa_12m": 1.5, "dpa_medio_5a": media})
                self.assertEqual((x["preco_teto_bazin"], lente["preco_teto"] or None), (teto, teto))
                self.assertEqual(lente["status"], "CALCULADO" if teto else "NAO_APLICAVEL")
        for demo, b3 in (({}, {"preco": 20.0, "dpa_12m": 0.0, "dpa_medio_5a": 0.0}), ({}, {"preco": 20.0, "dpa_12m": 0.0, "dpa_medio_5a": None}),
                         ({"extras": {"close": 20.0, "dy_pct": 0.0}}, None)):
            self.assertEqual(avaliar_bazin("TEST3", demo, b3)["status"], "NAO_APLICAVEL")

    def test_prejuizo_apaga_o_p_l_do_terceiro(self):
        x = self.b3({"lpa": -1.0, "vpa": 10.0, "pvp": 2.0}, {}, {"pl": 8.0, "graham_vi": 30.0, "dy_pct": 5.0, "roe": -3097.0, "cresc_lucro_yoy": 123.0})
        self.assertIsNone(x["cresc_lucro_yoy"])
        self.assertEqual((x["pl"], x["graham_vi"], x["graham_margem_pct"], x["pvp"], x["dy_pct"], x["roe"]), (None, None, None, 2.0, 5.0, None))

    def test_margem_de_seguranca_e_sobre_o_valor(self):
        self.assertEqual(ri._margem(40.0, 20.0), 50.0)
        self.assertEqual(ri.indicadores_no_preco({"graham_vi": 40.0}, 20.0, None)["graham_margem_pct"], 50.0)

    def test_barsi_so_setor_perene_e_greenblatt_fora_de_concessao(self):
        base = {"classe": "acao_br", "dy_pct": 9.0, "roic": 20.0, "ebit_ev": 12.0}
        with mock.patch("demonstracoes.setor_cvm", side_effect=lambda t: {"OLEO3": "Petróleo e Gás", "LUZZ3": "Energia Elétrica"}.get(t)):
            oleo = ri._avaliar_selos_lobos_rapido({**base, "ticker": "OLEO3", "setor": "Petróleo e Energia"})
            luz = ri._avaliar_selos_lobos_rapido({**base, "ticker": "LUZZ3", "setor": "Utilidade Pública"})
        self.assertEqual((oleo["barsi"], oleo["greenblatt"]), (False, True))
        self.assertEqual((luz["barsi"], luz["greenblatt"]), (True, None))

    def test_setor_vem_do_cadastro_da_cvm(self):
        with mock.patch("demonstracoes.setor_cvm", return_value="Emp. Adm. Part. - Seguradoras e Corretoras"):
            x = identidade.identificar_ativo("SEGU3", setor_informado="Financeiro")
        self.assertEqual((x["setor_id"], x["eh_financeiro"]), ("seguradoras", 1))


class TestPrecoPorLote(unittest.TestCase):
    def test_importador_guarda_o_fator_e_divide_o_preco(self):
        def linha(tk, fator):
            s = list(" " * 245)
            def por(i, v):
                s[i:i + len(v)] = v
            por(0, "0120261221")
            por(10, "02")
            por(12, tk.ljust(12))
            por(24, "010")
            por(27, "RAIZEN".ljust(12) + "PNA".ljust(10))
            for a in (56, 69, 82, 95, 108):
                por(a, "0000000001230")
            por(147, "00001" + "0" * 17 + "9" + "0" * 17 + "9")
            por(210, f"{fator:07d}")
            por(230, "BRTESTACNPR6")
            return "".join(s)
        import zipfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, \
                mock.patch.dict(os.environ, {"CARTEIRADA_BOLSA_DB_PATH": os.path.join(pasta, "b.db")}), mock.patch.dict(bh._FATORES, {"em": 0.0, "mapa": {}}):
            z = os.path.join(pasta, "d.zip")
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("d.txt", "\n".join([linha("LOTE5", 100), linha("COMU3", 1)]))
            conn = bh.conectar()
            bh.importar_arquivo(z, conn)
            self.assertAlmostEqual(conn.execute("SELECT fechamento FROM pregao WHERE ticker = 'LOTE5'").fetchone()[0], 0.123)
            conn.close()
            self.assertEqual((bh.fator_cotacao("LOTE5"), bh.fator_cotacao("COMU3")), (100, 1))


    def test_cotacao_do_pregao_grava_preco_por_acao(self):
        import coletor
        from db import conectar, init_db
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": os.path.join(pasta, "c.db")}), \
                mock.patch.object(coletor, "em_pregao", return_value=True), mock.patch.object(bh, "fator_cotacao", return_value=100), \
                mock.patch("pregao_ao_vivo.consultar_cotacao", return_value={"ultimo": 12.1, "variacao_pct": 1.0, "data": "2026-12-22", "hora_dado": "11:00:00"}):
            init_db(popular_exemplos=False)
            with conectar() as c:
                c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, criado_em) VALUES ('LOTE5', 'x', 'acao_br', 'x', 1, 1, 'x')")
            coletor.atualizar_cotacoes_pregao()
            with conectar() as c:
                self.assertAlmostEqual(c.execute("SELECT preco_publico FROM cotacoes WHERE ticker = 'LOTE5'").fetchone()[0], 0.121)


class TestVariacaoNoDiaEx(unittest.TestCase):
    def test_provento_sai_do_fechamento_anterior(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(os.environ, {"CARTEIRADA_BOLSA_DB_PATH": os.path.join(pasta, "b.db")}), \
                mock.patch.dict(bh._EX_HOJE, {"em": 0.0, "dia": None, "mapa": {}}), mock.patch("preco.sessao_b3", return_value={"dia": date(2026, 12, 22)}):
            conn = bh.conectar()
            for i, (fonte, valor) in enumerate((("fundamentus", 1.0), ("yahoo_div", 1.01))):
                conn.execute("INSERT INTO evento (ticker, tipo, data_ex, valor, fonte, chave) VALUES ('PAGA3', 'dividendo', 20261222, ?, ?, ?)", (valor, fonte, str(i)))
            conn.execute("INSERT INTO evento (ticker, tipo, data_ex, valor, fonte, chave) VALUES ('JUROS3', 'jcp', 20261222, 1.0, 'fundamentus', 'j')")
            conn.commit()
            conn.close()
            self.assertEqual(bh.variacao_oficial("JUROS3", 20.0, 0.0), 4.3)
            self.assertEqual(bh.variacao_oficial("PAGA3", 20.0, 0.0), 5.26)   # fechou a 20, saiu R$ 1 e segue a 20: subiu
            self.assertEqual(bh.variacao_oficial("NADA3", 20.0, -1.5), -1.5)


class TestCrescimento(unittest.TestCase):
    def test_compara_doze_meses_com_os_doze_anteriores_na_mesma_base_de_acoes(self):
        tri = [{"ticker": "T3", "tipo_periodo": "trimestral", "periodo": f"{a}T{q}", "data_referencia": "", "receita": 100 if a == 2025 else 150,
                "lucro_liquido": 10 if a == 2025 else 20, "acoes_emitidas": 100} for a in (2025, 2026) for q in (1, 2, 3, 4)]
        x = dm._crescimento_12m(tri)
        self.assertEqual((round(x["rev_growth_yoy"], 6), round(x["eps_growth_yoy"], 6)), (50.0, 100.0))
        self.assertEqual(dm._crescimento_12m(tri[1:]), {})


if __name__ == "__main__":
    unittest.main()
