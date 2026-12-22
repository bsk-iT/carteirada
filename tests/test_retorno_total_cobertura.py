import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("CARTEIRADA_DB_PATH", os.path.join(tempfile.mkdtemp(), "t.db"))
os.environ.setdefault("CARTEIRADA_BOLSA_DB_PATH", os.path.join(tempfile.mkdtemp(), "b.db"))

import ativo_historico as H  # noqa: E402
import bolsa_ajuste as ba  # noqa: E402
import bolsa_eventos as be  # noqa: E402
import bolsa_historica as bh  # noqa: E402


def ultimos_dias_uteis(n: int) -> list[int]:
    out, d = [], date.today()
    while len(out) < n:
        if d.weekday() < 5:
            out.append(int(d.strftime("%Y%m%d")))
        d -= timedelta(days=1)
    return out[::-1]


def iso(n: int) -> str:
    return ba._d(n)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.tmp.name, "b.db"),
            "CARTEIRADA_DB_PATH": os.path.join(self.tmp.name, "principal.db"),
        })
        self.env.start()
        ba._SERIE_CACHE.clear()
        ba._VERSAO_MEMO.clear()
        self.conn = bh.conectar()
        self.datas = ultimos_dias_uteis(90)

    def tearDown(self):
        self.conn.close()
        self.env.stop()
        ba._SERIE_CACHE.clear()
        ba._VERSAO_MEMO.clear()
        self.tmp.cleanup()

    def papel(self, ticker, precos):
        datas = self.datas
        rows = [(ticker, d, p, p, p, p, p, 10, 1e4, 1e6) for d, p in zip(datas, precos)]
        with self.conn:
            self.conn.executemany("INSERT OR REPLACE INTO pregao VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
            self.conn.executemany("INSERT OR IGNORE INTO calendario VALUES (?)", [(d,) for d in datas])
            self.conn.execute("INSERT OR REPLACE INTO ticker_isin VALUES (?,?,?,?)",
                              (ticker, "BRTESTCTF000", datas[0], datas[-1]))
            self.conn.execute("INSERT OR REPLACE INTO ativo_b3 VALUES (?,?,?,?,?,?,?)",
                              (ticker, ticker, "PN", "02", "BRTESTCTF000", datas[0], datas[-1]))

    def proventos(self, ticker, itens):
        """itens: [(índice do pregão, valor)] em dinheiro, fonte fundamentus."""
        evs = [{"tipo": "rendimento", "data_ex": self.datas[k], "valor": v} for k, v in itens]
        be.gravar_eventos(self.conn, ticker, evs, "fundamentus")
        be.marcar_cobertura(self.conn, ticker, "fundamentus", "ok", len(evs))

    def marcas(self, ticker, indices):
        """Marca ex da B3 fica alguns pregões seguidos a partir da data ex."""
        with self.conn:
            for k in indices:
                for d in self.datas[k:k + 3]:
                    self.conn.execute("INSERT OR REPLACE INTO marca_ex VALUES (?,?,?)", (ticker, d, "ED"))


class TestTotalDesde(Base):
    def test_completa_comeca_no_primeiro_pregao(self):
        self.papel("CMPL11", [100.0] * 90)
        self.proventos("CMPL11", [(20, 1.0), (50, 1.0), (80, 1.0)])
        self.marcas("CMPL11", [20, 50, 80])
        p = ba.precos_para_pagina("CMPL11")
        self.assertEqual(len(p["t"]), 90)
        self.assertEqual(p["total_desde"], p["t"][0])
        self.assertEqual(p["total_desde"], iso(self.datas[0]))
        self.assertLess(p["a"][0], p["c"][0])
        self.assertEqual(p["a"][-1], p["c"][-1])

    def test_marca_fora_da_data_ex_nao_e_lacuna(self):
        # marca que começa depois da data ex (retomada uma semana depois, como PETR4/WEGE3)
        # e marca que só aparece no pregão seguinte ao ex: cobertas pelo provento com valor
        self.papel("OFFS11", [100.0] * 90)
        self.proventos("OFFS11", [(20, 1.0), (50, 1.0), (80, 1.0)])
        with self.conn:
            # 25 = ex de 20 + 7 dias corridos, 30 = + 14 dias; 51 = ex de 50 + 1 pregão
            for k in (20, 25, 30, 51, 52, 53, 80, 81, 82):
                self.conn.execute("INSERT OR REPLACE INTO marca_ex VALUES (?,?,?)", ("OFFS11", self.datas[k], "ED"))
        p = ba.precos_para_pagina("OFFS11")
        self.assertEqual(p["total_desde"], p["t"][0])

    def test_parcial_inicial_base_e_pregao_antes_do_primeiro_ex_com_valor(self):
        self.papel("PRCL11", [100.0] * 90)
        self.proventos("PRCL11", [(40, 1.0), (65, 1.0), (85, 1.0)])
        self.marcas("PRCL11", [5, 20, 40, 65, 85])  # 5 e 20: marca ex sem valor nenhum
        p = ba.precos_para_pagina("PRCL11")
        self.assertEqual(p["t"][0], iso(self.datas[0]))  # série de preço inteira, sem corte
        self.assertEqual(len(p["t"]), 90)
        self.assertEqual(p["total_desde"], iso(self.datas[39]))
        i = p["t"].index(p["total_desde"])
        self.assertGreater(p["a"][-1] / p["a"][i], p["c"][-1] / p["c"][i])

    def test_lacuna_intermediaria_move_a_base(self):
        self.papel("LACU11", [100.0] * 90)
        self.proventos("LACU11", [(10, 1.0), (50, 1.0), (75, 1.0)])
        self.marcas("LACU11", [10, 30, 50, 75])  # 30 sem valor, no meio
        p = ba.precos_para_pagina("LACU11")
        self.assertEqual(p["total_desde"], iso(self.datas[49]))

    def test_sem_valor_depois_da_lacuna_e_null_presente(self):
        self.papel("NLAP11", [100.0] * 90)
        self.proventos("NLAP11", [(10, 1.0)])
        self.marcas("NLAP11", [10, 30, 50])
        p = ba.precos_para_pagina("NLAP11")
        self.assertIn("total_desde", p)
        self.assertIsNone(p["total_desde"])

    def test_so_marcas_sem_nenhum_valor_e_null_presente(self):
        self.papel("SMAR11", [100.0] * 90)
        be.marcar_cobertura(self.conn, "SMAR11", "fundamentus", "ok", 0)
        self.marcas("SMAR11", [10, 30])
        p = ba.precos_para_pagina("SMAR11")
        self.assertIsNotNone(p)
        self.assertIn("total_desde", p)
        self.assertIsNone(p["total_desde"])

    def test_sem_cobertura_de_proventos_segue_none(self):
        self.papel("SCOB11", [100.0] * 90)
        self.marcas("SCOB11", [10])
        self.assertIsNone(ba.precos_para_pagina("SCOB11"))

    def test_nenhum_provento_nem_marca_omite_a_chave(self):
        self.papel("NADA11", [100.0] * 90)
        be.marcar_cobertura(self.conn, "NADA11", "fundamentus", "ok", 0)
        p = ba.precos_para_pagina("NADA11")
        self.assertIsNotNone(p)
        self.assertNotIn("total_desde", p)

    def test_split_com_parcial_inicial(self):
        self.papel("SPLT11", [100.0] * 25 + [50.0] * 65)
        self.proventos("SPLT11", [(15, 2.0), (50, 1.0)])
        be.gravar_eventos(self.conn, "SPLT11",
                          [{"tipo": "desdobramento", "data_ex": self.datas[25], "fator": 2.0}], "yahoo")
        self.marcas("SPLT11", [5, 15, 50])  # 5 sem valor, antes do split
        p = ba.precos_para_pagina("SPLT11")
        self.assertEqual(p["total_desde"], iso(self.datas[14]))
        self.assertAlmostEqual(p["c"][0], 50.0)  # preço inteiro já ajustado pelo split
        self.assertLess(p["a"][0], p["c"][0])
        self.assertEqual(len(p["desdobramentos"]), 1)

    def test_provento_absurdo_ignorado_no_ajuste_vira_lacuna(self):
        self.papel("ABSR11", [100.0] * 90)
        self.proventos("ABSR11", [(10, 95.0), (40, 1.0)])
        self.marcas("ABSR11", [10, 40])
        p = ba.precos_para_pagina("ABSR11")
        self.assertEqual(p["total_desde"], iso(self.datas[39]))


class TestHistoricoPropaga(Base):
    def _historico(self, px):
        f = {"ok": True, "anos": [], "trimestres": [], "trimestre_atual": None}
        with mock.patch.object(H, "fundamentos", return_value=f), \
                mock.patch.object(H, "precos", return_value=px), \
                mock.patch.object(H, "_proventos_memoria", return_value=[]), \
                mock.patch.object(H, "_oficial_cvm", return_value=None):
            return H.historico_ativo("TEST11")

    def test_total_desde_propaga_omite_e_null(self):
        base = {
            "ok": True,
            "t": ["2024-01-02", "2024-06-03", "2024-12-30"],
            "c": [10.0, 12.0, 14.0],
            "a": [9.0, 11.0, 14.0],
            "proventos": [],
            "desdobramentos": [],
            "fonte": "teste",
        }
        for extra, presente, valor in [
                ({"total_desde": "2024-01-02"}, True, "2024-01-02"),
                ({"total_desde": None}, True, None),
                ({}, False, None)]:  # formato Yahoo: a chave não se aplica
            with self.subTest(extra=extra):
                h = self._historico(dict(base, **extra))
                self.assertTrue(h["ok"])
                self.assertEqual(h["precos"]["t"], base["t"])
                if presente:
                    self.assertIn("total_desde", h["precos"])
                    self.assertEqual(h["precos"]["total_desde"], valor)
                else:
                    self.assertNotIn("total_desde", h["precos"])


if __name__ == "__main__":
    unittest.main()
