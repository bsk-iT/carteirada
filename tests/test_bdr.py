"""BDR: ligação com o papel de origem, paridade, desdobramentos conferidos e índices na escala certa. Sem rede."""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import bdr  # noqa: E402

DOLAR = 5.0


def br(codigo, nome, preco, repr_, acoes=None, ramo="Software"):
    return {"name": codigo, "description": f"{nome} Shs Unsponsored Brazilian Depositary Receipt Repr {repr_} Sh", "close": preco,
            "total_shares_outstanding_fundamental": acoes, "industry": ramo}


def us(codigo, nome, preco, acoes=None, ramo="Software", tipo="stock", pl=20.0):
    return {**dict.fromkeys(bdr._COLS_US), "name": codigo, "simbolo": f"NYSE:{codigo}", "description": nome, "exchange": "NYSE", "close": preco,
            "total_shares_outstanding_fundamental": acoes, "industry": ramo, "sector": "Technology Services", "type": tipo, "currency": "USD",
            "price_earnings_ttm": pl}


# vinte pares simples: é deles que sai o dólar do pregão
BASE = [(br(f"X{i:02d}A34", f"Empresa{i}", 100 * 0.1 * DOLAR, 0.1), us(f"X{i}", f"Empresa{i} Inc.", 100)) for i in range(20)]


def casar(brs, uss):
    return bdr.casar([b for b, _ in BASE] + brs, [u for _, u in BASE] + uss)


class TestOrigem(unittest.TestCase):
    def test_paridade_confirmada_pelo_preco(self):
        x = casar([br("AAPL34", "Apple Inc.", 300 / 20 * DOLAR, 0.05)], [us("AAPL", "Apple Inc.", 300)])["AAPL34"]
        self.assertEqual((x["codigo"], round(1 / x["paridade"]), x["dolar"], x["pl"]), ("AAPL", 20, DOLAR, 20.0))

    def test_descricao_velha_perde_para_as_quantidades(self):
        """AURA33: a descrição diz 1 para 1, mas há 3 BDRs por ação."""
        x = casar([br("AURA33", "Aura Minerals Inc", 60 / 3 * DOLAR, 1, acoes=300)], [us("AUGO", "Aura Minerals Inc.", 60, acoes=100)])["AURA33"]
        self.assertEqual(round(1 / x["paridade"], 6), 3)

    def test_preco_que_nao_confirma_deixa_sem_paridade(self):
        x = casar([br("BYND34", "Beyond Meat", 50, 1)], [us("BYND", "Beyond Meat, Inc.", 1)])["BYND34"]
        self.assertIsNone(x["paridade"])

    def test_adr_conta_acoes_dentro_do_recibo(self):
        """TSMC34: cada ADR são 5 ações; 0,625 ação por BDR é 1/8 do ADR negociado lá fora."""
        x = casar([br("TSMC34", "Taiwan Semiconductor", 320 / 8 * DOLAR, 0.625)], [us("TSM", "Taiwan Semiconductor Sponsored ADR", 320, tipo="dr")])["TSMC34"]
        self.assertEqual(round(1 / x["paridade"], 6), 8)

    def test_classe_da_acao_sai_do_preco(self):
        m = casar([br("GOGL34", "Alphabet Inc.", 300 / 12 * DOLAR, 1 / 12)], [us("GOOG", "Alphabet Inc. Class C", 400), us("GOOGL", "Alphabet Inc. Class A", 300)])
        self.assertEqual(m["GOGL34"]["codigo"], "GOOGL")

    def test_duas_classes_sem_preco_nao_escolhe_uma(self):
        m = casar([br("GOGL34", "Alphabet Inc.", None, 1 / 12)], [us("GOOG", "Alphabet Inc. Class C", 400), us("GOOGL", "Alphabet Inc. Class A", 300)])
        self.assertNotIn("GOGL34", m)

    def test_nome_parecido_sem_preco_igual_nao_casa(self):
        self.assertNotIn("DELT34", casar([br("DELT34", "Delta Air Lines", 100, 1)], [us("DLTR", "Delta Air Freight", 77)]))

    def test_etf_nao_casa_com_empresa(self):
        self.assertNotIn("GOLD39", casar([br("GOLD39", "Gold", 100 * DOLAR, 1)], [us("GOLD", "Gold Inc.", 100)]))

    def test_sem_amostra_para_o_dolar_nao_afirma_nada(self):
        self.assertEqual(bdr.casar([br("AAPL34", "Apple", 75, 0.05)], [us("AAPL", "Apple", 300)]), {})


class TestDesdobramentos(unittest.TestCase):
    def setUp(self):
        d0 = date(2024, 1, 1)
        self.dias = [(d0 + timedelta(days=i)).isoformat() for i in range(60)]
        self.fora = {d: 100.0 + i % 3 for i, d in enumerate(self.dias)}

    def bdr_com(self, fator, dia=30):
        return [(d, self.fora[d] * (1 / fator if i >= dia else 1)) for i, d in enumerate(self.dias)]

    def test_acha_o_que_o_yahoo_perdeu(self):
        e, = bdr.achar_desdobramentos(self.bdr_com(10), self.fora, [])
        self.assertEqual((e["tipo"], e["fator"], e["data_ex"]), ("desdobramento", 10, 20240131))

    def test_agrupamento(self):
        e, = bdr.achar_desdobramentos(self.bdr_com(1 / 4), self.fora, [])
        self.assertEqual((e["tipo"], e["fator"]), ("grupamento", 0.25))

    def test_descarta_o_inventado_e_mantem_o_certo(self):
        ev = {"tipo": "desdobramento", "data_ex": 20240131, "fator": 2.0}
        self.assertEqual(bdr.achar_desdobramentos([(d, self.fora[d]) for d in self.dias], self.fora, [ev]), [])
        so_um, = bdr.achar_desdobramentos(self.bdr_com(2), self.fora, [{**ev, "data_ex": 20240120}])   # vale a data em que o preço mudou
        self.assertEqual((so_um["data_ex"], so_um["fator"]), (20240131, 2.0))
        self.assertEqual(bdr.achar_desdobramentos(self.bdr_com(2)[:5], self.fora, [ev]), [ev])   # sem pregão dos dois lados, fica como veio

    def test_preco_vence_a_proporcao_errada_do_yahoo(self):
        e, = bdr.achar_desdobramentos(self.bdr_com(3), self.fora, [{"tipo": "desdobramento", "data_ex": 20240131, "fator": 2.0}])
        self.assertEqual(e["fator"], 3)

    def test_proporcao_confirmada_pela_origem_vence_o_yahoo(self):
        yahoo = {"tipo": "desdobramento", "data_ex": 20240131, "fator": 9.0}
        for origem in ([(self.dias[30], 10.0)], []):   # 9 contra 10 é diferença demais para ser arredondamento
            e, = bdr.achar_desdobramentos(self.bdr_com(10), self.fora, [yahoo], origem)
            self.assertEqual(e["fator"], 10)
        e, = bdr.achar_desdobramentos(self.bdr_com(80), self.fora, [{**yahoo, "fator": 78.5}])
        self.assertEqual(e["fator"], 78.5)

    def test_cinco_para_quatro_so_com_a_origem_confirmando(self):
        e, = bdr.achar_desdobramentos(self.bdr_com(1.25), self.fora, [], [(self.dias[28], 1.25)])
        self.assertEqual((e["fator"], e["data_ex"]), (1.25, 20240131))
        self.assertEqual(bdr.achar_desdobramentos(self.bdr_com(1.25), self.fora, []), [])

    def test_dolar_que_mudou_com_o_papel_parado_nao_vira_evento(self):
        px = [x for i, x in enumerate(self.bdr_com(1 / 1.5)) if i < 10 or i >= 40]
        px = [(d, self.fora[d] * (1.5 if d >= self.dias[40] else 1)) for d, _ in px]
        self.assertEqual(bdr.achar_desdobramentos(px, self.fora, []), [])

    def test_queda_da_propria_empresa_nao_e_desdobramento(self):
        fora = {d: v * (0.5 if i >= 30 else 1) for i, (d, v) in enumerate(self.fora.items())}
        self.assertEqual(bdr.achar_desdobramentos(list(fora.items()), fora, []), [])

    def test_preco_errado_de_um_dia_nao_vira_evento(self):
        px = [(d, v * (3 if i == 30 else 1)) for i, (d, v) in enumerate(self.fora.items())]
        self.assertEqual(bdr.achar_desdobramentos(px, self.fora, []), [])

    def test_cisao_usa_o_fator_da_origem(self):
        e, = bdr.achar_desdobramentos(self.bdr_com(1.973), self.fora, [], [(self.dias[29], 1.973)])
        self.assertEqual(e["fator"], 1.973)


class TestEscala(unittest.TestCase):
    def test_balanco_em_dolar_vira_reais_sem_mudar_os_indices(self):
        from demonstracoes import _bdr_em_reais
        o = {"dolar": 5.0, "preco_bdr": 75.0}
        ttm = {"moeda": "USD", "receita": 1000.0, "lucro_liquido": 100.0, "acoes_emitidas": 10.0, "ate": "x"}
        with patch.object(bdr, "origem", return_value=o):
            t, e = _bdr_em_reais("AAPL34", ttm, {"close": 300.0, "lpa": 10.0, "pl": 30.0, "roe": 15.0}, 75.0)
            self.assertEqual((t["moeda"], t["receita"], e["close"], e["pl"], e["roe"]), ("BRL", 5000.0, 75.0, 30.0, 15.0))
            self.assertAlmostEqual(e["close"] / e["lpa"], 30.0)
            self.assertAlmostEqual(t["acoes_emitidas"] * e["lpa"], t["lucro_liquido"])
        with patch.object(bdr, "origem", return_value=None):   # número antigo por BDR, na proporção errada, não volta
            self.assertEqual(_bdr_em_reais("AAPL34", {**ttm, "moeda": "BRL"}, {"close": 75.0}, 75.0), (None, {}))

    def test_historico_usa_o_preco_de_origem_no_p_l(self):
        import ativo_historico as h
        fund = {"ok": True, "moeda": "USD", "fonte": "x", "trimestres": [], "anos": [
            {**dict.fromkeys(h.CAMPOS_ANO), "ano": 2024, "receita": 100.0, "lucro": 20.0, "lpa": 10.0, "dpa": 2.0},
            {**dict.fromkeys(h.CAMPOS_ANO), "ano": 2025, "receita": 110.0, "lucro": 22.0, "lpa": 11.0, "dpa": 0.002}]}
        # o ano sem preço lá fora também é conferido, contra o último preço
        fund["anos"].insert(0, {**dict.fromkeys(h.CAMPOS_ANO), "ano": 2023, "receita": 90.0, "lucro": 18.0, "lpa": 9.0, "dpa": 0.001})
        fora = {"ok": True, "t": ["2024-12-30", "2025-12-30"], "c": [300.0, 330.0], "a": [300.0, 330.0], "proventos": [("2025-05-01", 2.2)]}
        aqui = {"ok": True, "t": ["2024-12-30", "2025-12-30"], "c": [75.0, 80.0], "a": [75.0, 80.0], "proventos": [], "fonte": "B3"}
        with patch.object(h, "fundamentos", return_value=fund), patch.object(h, "precos_da_origem", return_value=fora), \
                patch.object(h, "precos", return_value=aqui), patch.object(bdr, "garantir_proventos"), \
                patch.object(h, "_proventos_memoria", return_value=[]), patch.object(h, "_proventos_tabela", return_value=[]):
            x = h.historico_ativo("AAPL34")
        self.assertEqual(x["moeda"], "USD")
        self.assertEqual([(a["pl"], a["payout"]) for a in x["anos"]], [(None, None), (30.0, 20.0), (30.0, 20.0)])   # 2025 veio dividido por mil


class TestArmadilha(unittest.TestCase):
    def test_usa_os_exercicios_da_empresa_de_origem(self):
        import ativo_historico as h
        from db import init_db
        from dividendos import detectar_dividend_trap
        anos = [{"ano": a, "receita": 100.0 + a, "lucro": 20.0, "ativo_total": 300.0, "divida_bruta": 50.0} for a in (2023, 2024, 2025)]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t, patch.dict(os.environ, {"CARTEIRADA_DB_PATH": os.path.join(t, "x.db")}):
            init_db(popular_exemplos=False)
            with patch.object(h, "fundamentos", return_value={"ok": True, "anos": anos}):
                com = detectar_dividend_trap("AAPL34", classe="bdr")
            with patch.object(h, "fundamentos", return_value={"ok": False}):
                sem = detectar_dividend_trap("AAPL34", classe="bdr")
        curto = lambda r: any("2 exercícios" in x for x in r["evidencias_risco"])  # noqa: E731
        self.assertEqual((curto(com), curto(sem)), (False, True))


    def test_quem_nao_distribui_nao_e_acusado_de_pagar_demais(self):
        from dividendos import detectar_dividend_trap
        r = detectar_dividend_trap("AMZO34", classe="bdr", dados_override={"fcf": -5.0, "div_pagos": 0.0, "anos_historico": 5})
        self.assertFalse(any("Caixa Livre" in x for x in r["evidencias_risco"]))


class TestMapa(unittest.TestCase):
    def test_quem_tem_o_mapa_antigo_nao_espera_a_varredura(self):
        with patch.object(bdr, "_mapa_guardado", return_value=({"X": {}}, 99.0)), patch.object(bdr, "_varrer") as varrer:
            with bdr._BAIXANDO:
                self.assertEqual(bdr.mapa(baixar=True), {"X": {}})
            varrer.assert_not_called()


class TestTipos(unittest.TestCase):
    def test_lentes_nao_avaliam_bdr_de_etf(self):
        from lobos_v2 import cruzar_lentes_empresa
        self.assertEqual(cruzar_lentes_empresa("BIVB39", classe="bdr")["metodologias"], {})

    def test_codigo_diz_o_programa(self):
        self.assertTrue(bdr.eh_bdr("AAPL34") and bdr.eh_bdr("AURA33") and bdr.de_etf("BIVB39"))
        self.assertFalse(bdr.eh_bdr("PETR4") or bdr.eh_bdr("BOVA11") or bdr.eh_bdr("TEST36") or bdr.de_etf("AAPL34"))

    def test_setor_vem_da_empresa_e_nao_da_raiz(self):
        from identidade import identificar_ativo
        o = {"setor": "Finance", "ramo": "Major Banks", "emissor": "jpmorgan chase", "nome": "JPMorgan Chase & Co.", "pais": "United States"}
        with patch.object(bdr, "origem", return_value=o):
            x = identificar_ativo("JPMC34", classe="bdr")
            self.assertEqual((x["setor_id"], x["eh_financeiro"], x["emissor_id"]), ("bancos", 1, "BDR_jpmorgan chase"))
        with patch.object(bdr, "origem", return_value={**o, "setor": "Retail Trade", "ramo": "Food Retail"}):
            self.assertEqual(bdr.setor_id("WALM34"), "varejo_consumo")

    def test_bdr_de_etf_nao_passa_pelos_lobos(self):
        from radar_inteligente import _avaliar_selos_lobos_rapido
        s = _avaliar_selos_lobos_rapido({"ticker": "BIVB39", "classe": "bdr", "dy_pct": 1.0, "margem_bazin_pct": -100.0})
        self.assertEqual((s["bazin"], s["barsi"], s["graham"]), (None, None, None))


if __name__ == "__main__":
    unittest.main()
