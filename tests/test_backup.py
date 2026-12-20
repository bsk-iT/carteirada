import base64
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

DIA = (date.today() - timedelta(days=3)).isoformat()


class TestBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "p.db")
        self.env = mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": self.db,
                                                "CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.tmp.name, "b.db")})
        self.env.start()
        from db import init_db
        init_db(popular_exemplos=False)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _tickers(self):
        from db import conectar
        with conectar() as c:
            return sorted(r[0] for r in c.execute("SELECT ticker FROM movimentacoes"))

    def test_restaurar_volta_ao_backup_e_guarda_a_carteira_atual(self):
        import backup
        import lancamentos as L
        L.lancar("PETR4", "compra", DIA, 10, 30)
        dados, nome = backup.exportar()
        self.assertTrue(nome.endswith(".db"))
        L.lancar("VALE3", "compra", DIA, 5, 60)
        r = backup.restaurar(base64.b64encode(dados).decode())
        self.assertTrue(r["ok"], r)
        self.assertEqual(self._tickers(), ["PETR4"])
        guardado = os.path.join(self.tmp.name, "backups", r["guardado"])
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(guardado)) as c:
            self.assertEqual(sorted(x[0] for x in c.execute("SELECT ticker FROM movimentacoes")), ["PETR4", "VALE3"])

    def test_recusa_arquivo_que_nao_e_carteira(self):
        import backup
        import lancamentos as L
        L.lancar("PETR4", "compra", DIA, 10, 30)
        self.assertFalse(backup.restaurar(base64.b64encode(b"PETR4,2026-01-01,compra").decode())["ok"])
        import sqlite3
        from contextlib import closing
        outro = os.path.join(self.tmp.name, "outro.db")
        with closing(sqlite3.connect(outro)) as c:
            c.execute("CREATE TABLE x (a)")
            c.commit()
        with open(outro, "rb") as f:
            r = backup.restaurar(base64.b64encode(f.read()).decode())
        self.assertFalse(r["ok"])
        self.assertEqual(self._tickers(), ["PETR4"])
        self.assertFalse(os.path.isdir(os.path.join(self.tmp.name, "backups")))

    def test_backup_de_outro_pc_nao_finge_chave_de_ia_no_cofre(self):
        import backup
        from db import get_config, set_config
        set_config("ai_key_onde", "cofre")
        dados, _ = backup.exportar()
        with mock.patch("cenarios.chave_ia", return_value=""):
            self.assertTrue(backup.restaurar(base64.b64encode(dados).decode())["ok"])
        self.assertEqual(get_config("ai_key_onde", ""), "")


if __name__ == "__main__":
    unittest.main()
