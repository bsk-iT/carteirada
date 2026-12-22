"""Analise de FII: contrato publico sobre precos sinteticos e benchmarks falsos controlados.

CDI/IPCA/IFIX/IBOV entram por seams de `fii_analise`, entao nenhum teste toca os bancos
reais nem a rede. O caso HGLG11 real e prova manual avulsa, fora desta suite.
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("CARTEIRADA_DB_PATH", os.path.join(tempfile.mkdtemp(), "t.db"))
os.environ.setdefault("CARTEIRADA_BOLSA_DB_PATH", os.path.join(tempfile.mkdtemp(), "b.db"))

import fii_analise as F  # noqa: E402


def dias_uteis(n: int, comeco: date = date(2015, 1, 5)) -> list[str]:
    out, d = [], comeco
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        # 2600 pregoes (~10 anos): c sobe 20%/ano, a sobe 30%/ano (deterministico)
        self.datas = dias_uteis(2600)
        n = len(self.datas)
        self.c = [100.0 * 1.20 ** (i / 252) for i in range(n)]
        self.a = [100.0 * 1.30 ** (i / 252) for i in range(n)]
        self.total_desde = self.datas[504]  # 2 anos depois do primeiro pregao
        self.pagina = {"ok": True, "t": self.datas, "c": self.c, "a": self.a,
                       "total_desde": self.total_desde, "fonte": "sintetica",
                       "avisos_memoria": []}
        self.cdi = [(int(d.replace("-", "")), 0.04) for d in self.datas]
        meses, vistos = [], set()
        for d in self.datas:
            if d[:7] not in vistos:
                vistos.add(d[:7])
                meses.append((int(d[:4] + d[5:7] + "01"), 0.40))
        self.ipca = meses
        self.ifix_ini = self.datas[1008]  # IFIX sintetico so comeca 4 anos depois
        self.ifix = [(d, 1000.0 * 1.08 ** (i / 252)) for i, d in enumerate(self.datas) if d >= self.ifix_ini]

        p = mock.patch.object(F, "_precos_pagina", return_value=self.pagina)
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(F, "_linhas_indicador",
                               side_effect=lambda s, de, ate: list(self.cdi if s == "cdi" else self.ipca))
        p2.start()
        self.addCleanup(p2.stop)
        p3 = mock.patch.object(F, "_linhas_preco_indice",
                               side_effect=lambda nome, ini, fim: list(self.ifix) if nome == "IFIX" else [])
        p3.start()
        self.addCleanup(p3.stop)


class TestContrato(Base):
    def test_ok_basico_respeita_total_desde(self):
        r = F.analise("hglg11", indice="CDI")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["ticker"], "HGLG11")
        self.assertEqual(r["periodo"]["total_desde"], self.total_desde)
        self.assertEqual(r["periodo"]["inicio"], self.total_desde)  # antes disso nao entra no total
        self.assertEqual(r["periodo"]["preco_inicio"], self.datas[0])
        self.assertLess(r["preco"]["retorno_pct"], r["total"]["retorno_acumulado_pct"])
        self.assertAlmostEqual(r["preco"]["retorno_comparavel_pct"], 100 * (self.c[-1] / self.c[504] - 1), delta=0.01)
        self.assertTrue(any("comparável a partir de" in x for x in r["lacunas"]))

    def test_preco_antigo_arredondado_para_zero_sai_da_analise(self):
        self.pagina["c"] = [0.0] * 300 + self.c[300:]
        self.pagina["a"] = [0.0] * 300 + self.a[300:]
        r = F.analise("PETR4", indice="CDI")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["periodo"]["preco_inicio"], self.datas[300])
        self.assertTrue(any("abaixo de R$ 0,01" in x for x in r["lacunas"]))
        self.pagina["c"] = self.pagina["a"] = [0.001, 0.009] * (len(self.datas) // 2)
        self.assertIn("sem precisão", F.analise("PETR4", indice="CDI")["erro"])

    def test_desde_depois_do_total_desde(self):
        r = F.analise("HGLG11", "CDI", desde=self.datas[1512])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["periodo"]["inicio"], self.datas[1512])

    def test_valor_1000_e_real_desconta_ipca(self):
        r = F.analise("HGLG11", "IPCA")
        self.assertTrue(r["ok"], r)
        esperado = 1000.0 * self.a[-1] / self.a[504]
        self.assertAlmostEqual(r["valor_1000"], esperado, places=1)
        self.assertIsNotNone(r["real"])
        self.assertGreater(r["real"]["ipca_acumulado_pct"], 0)
        self.assertLess(r["real"]["retorno_real_pct"], r["total"]["retorno_acumulado_pct"])

    def test_retorno_total_none_falha_sem_fake(self):
        self.pagina["total_desde"] = None
        r = F.analise("HGLG11")
        self.assertFalse(r["ok"])
        self.assertIn("não têm com valor", r["erro"])

    def test_sem_pagina_falha_explicando(self):
        with mock.patch.object(F, "_precos_pagina", return_value=None):
            r = F.analise("XXXX11")
        self.assertFalse(r["ok"])
        self.assertIn("memória local", r["erro"])

    def test_validacoes(self):
        self.assertFalse(F.analise("HGLG11", indice="OURO")["ok"])
        self.assertFalse(F.analise("HGLG11", desde="21/12/2026")["ok"])
        self.assertFalse(F.analise("HGLG11", desde="2024-01-01", ate="2023-01-01")["ok"])
        self.assertFalse(F.analise("@@")["ok"])

    def test_janela_curta_falha(self):
        curta = {"ok": True, "t": self.datas[:40], "c": self.c[:40], "a": self.a[:40],
                 "total_desde": self.datas[35], "fonte": "sintetica", "avisos_memoria": []}
        with mock.patch.object(F, "_precos_pagina", return_value=curta):
            r = F.analise("HGLG11")
        self.assertFalse(r["ok"])
        self.assertIn("30", r["erro"])


class TestBenchmarksELacunas(Base):
    def test_ibov_indisponivel_com_motivo_e_ifix_janela_comum(self):
        r = F.analise("HGLG11", "IFIX")
        self.assertTrue(r["ok"], r)
        comp = {c["nome"]: c for c in r["comparativo"]}
        self.assertTrue(comp["CDI"]["disponivel"])
        self.assertTrue(comp["IPCA"]["disponivel"])
        self.assertTrue(comp["IFIX"]["disponivel"])
        self.assertEqual(comp["IFIX"]["inicio"], self.ifix_ini)
        self.assertIn("janela comum", " ".join(r["lacunas"]))
        self.assertFalse(comp["IBOV"]["disponivel"])
        self.assertIn("IBOV", comp["IBOV"]["motivo"])
        # ativo na janela comum do IFIX: retorno confere com a serie total no recorte
        a_ini = self.a[self.datas.index(self.ifix_ini)]
        self.assertAlmostEqual(comp["IFIX"]["ativo_na_janela"]["retorno_acumulado_pct"],
                               (self.a[-1] / a_ini - 1) * 100, places=1)

    def test_selecionado_indisponivel_nao_derruba_analise(self):
        r = F.analise("HGLG11", "IBOV")
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["correlacao"]["disponivel"])
        self.assertEqual(r["vitorias_mensais"]["meses"], 0)
        self.assertIsNone(r["janelas_moveis"][0]["pct_vitorias"])

    def test_janelas_e_vitorias_fundo_melhor_que_cdi(self):
        r = F.analise("HGLG11", "CDI")
        self.assertTrue(r["ok"], r)
        j1 = r["janelas_moveis"][0]
        self.assertEqual(j1["horizonte"], "1a")
        self.assertGreater(j1["n_janelas"], 0)
        self.assertEqual(j1["pct_vitorias"], 100.0)
        self.assertAlmostEqual(j1["p50_pct"], (1.30 - 1) * 100, delta=2.5)  # ano de calendario tem ~261 pregoes aqui
        j15 = r["janelas_moveis"][-1]
        self.assertEqual(j15["n_janelas"], 0)
        self.assertIsNone(j15["p50_pct"])
        self.assertEqual(r["vitorias_mensais"]["pct_vitorias"], 100.0)

    def test_indice_do_catalogo_entra_no_comparativo_e_na_matriz(self):
        serie = [(d, 500.0 * 1.05 ** (i / 252) * (1.01 if i % 40 < 20 else 1.0)) for i, d in enumerate(self.datas)]
        with mock.patch.object(F, "_linhas_preco_indice", side_effect=lambda nome, ini, fim: serie if nome == "IMAB" else []):
            r = F.analise("HGLG11", "IMAB")
        self.assertTrue(r["ok"], r)
        self.assertEqual([c["nome"] for c in r["comparativo"]], ["HGLG11", "CDI", "IPCA", "IFIX", "IBOV", "IMAB"])
        self.assertEqual(r["matriz"]["nomes"], ["HGLG11", "CDI", "IPCA", "IMA-B"])
        self.assertEqual(r["matriz"]["valores"][3][3], 1.0)
        fundo = r["comparativo"][0]
        self.assertLess(fundo["retorno_real_pct"], fundo["retorno_acumulado_pct"])
        self.assertIsNotNone(fundo["pior_ano_pct"])

    def test_indice_um_pregao_atrasado_nao_esvazia_o_mapa(self):
        serie = [(d, 100.0 * 1.0003 ** i) for i, d in enumerate(self.datas)]
        def mapa(linhas, nome="IMAB"):
            with mock.patch.object(F, "_linhas_preco_indice", side_effect=lambda n, ini, fim: linhas if n == nome else []):
                return F.analise("HGLG11", nome)["mapa_mensal"][0]
        atrasado = mapa(serie[:-1])
        self.assertIsNotNone(atrasado["indice_ano_pct"])
        self.assertIsNotNone(atrasado["indice_acumulado_pct"])
        self.assertIsNone(mapa(serie[:-10])["indice_acumulado_pct"])       # atraso longo continua vazio
        self.assertIsNone(mapa(serie[:-1], "CPI")["indice_acumulado_pct"])  # inflação sem o mês não vira zero

    def test_mapa_mensal_e_acumulacao(self):
        r = F.analise("HGLG11", "CDI")
        self.assertTrue(r["ok"], r)
        anos = [m["ano"] for m in r["mapa_mensal"]]
        self.assertEqual(anos, sorted(anos, reverse=True))
        self.assertEqual(r["diaria"]["nominal"][0], 100.0)
        self.assertAlmostEqual(r["diaria"]["nominal"][-1], r["valor_1000"] / 10.0, places=1)
        self.assertEqual({len(v) for v in r["diaria"].values()}, {r["periodo"]["pregoes_total"]})
        cdi = next(c for c in r["comparativo"] if c["nome"] == "CDI")
        self.assertAlmostEqual(r["mapa_mensal"][0]["indice_acumulado_pct"], cdi["retorno_acumulado_pct"], places=1)
        meses = {m["mes"]: m for m in r["mapa_mensal"][0]["meses"]}
        self.assertEqual(len(meses), 12)

    def test_correlacao_fluxo_constante_sem_divisao_por_zero(self):
        r = F.analise("HGLG11", "CDI")
        self.assertTrue(r["ok"], r)
        # retorno diario do fundo sintetico e constante: correlacao indefinida -> None, nao crash
        self.assertIsNone(r["correlacao"]["corr_diaria"])
        self.assertGreaterEqual(r["correlacao"]["n_diario"], 30)


class TestHelpers(unittest.TestCase):
    def test_ulcer_caso_simples(self):
        # desvios do pico: 0, 50, 0 -> sqrt((0+2500+0)/3)
        self.assertAlmostEqual(F._ulcer([100.0, 50.0, 100.0]), (2500.0 / 3) ** 0.5, places=1)

    def test_percentil_interpolado(self):
        self.assertAlmostEqual(F._percentil([0.0, 10.0], 50), 5.0)
        self.assertIsNone(F._percentil([], 95))

    def test_drawdown_recuperacao(self):
        datas = ["2024-01-02", "2024-01-03", "2024-01-04"]
        dd = F._drawdown(datas, [100.0, 50.0, 100.0])
        self.assertEqual(dd["pico"], "2024-01-02")
        self.assertEqual(dd["max_drawdown_pct"], -50.0)
        self.assertTrue(dd["recuperado"])
        self.assertEqual(dd["recuperacao"], "2024-01-04")
        self.assertEqual(dd["dias_de_recuperacao"], 2)


if __name__ == "__main__":
    unittest.main()
