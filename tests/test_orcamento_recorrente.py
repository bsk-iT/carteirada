import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

HOJE = date.today().isoformat()[:7]


def soma(mes, n):
    a, m = divmod(int(mes[:4]) * 12 + int(mes[5:7]) - 1 + n, 12)
    return f"{a:04d}-{m + 1:02d}"


class TestRecorrente(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": os.path.join(self.tmp.name, "p.db"),
                                                "CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.tmp.name, "b.db")})
        self.env.start()
        from db import init_db
        init_db(popular_exemplos=False)
        import orcamento as O
        self.cid = O.mes("2026-01")["categorias"][1]["id"]

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_parcelado_divide_o_total_e_poe_os_centavos_na_primeira(self):
        import orcamento as O
        r = O.lancar_parcelado("2026-01-31", "1.000,00", 3, self.cid, "Notebook")
        self.assertTrue(r["ok"], r)
        fev = O.mes("2026-02")["despesas"]
        self.assertEqual([(d["descricao"], d["valor"], d["data"]) for d in fev], [("Notebook (2/3)", 333.33, "2026-02-28")])
        self.assertEqual(O.mes("2026-01")["despesas"][0]["valor"], 333.34)
        self.assertEqual(O.apagar_parcelas(fev[0]["id"])["apagadas"], 2)
        self.assertEqual(O.mes("2026-03")["despesas"], [])
        self.assertEqual(len(O.mes("2026-01")["despesas"]), 1)

    def test_assinatura_cobra_no_passo_ate_o_mes_atual_e_apagada_nao_volta(self):
        import orcamento as O
        ini = soma(HOJE, -6)
        r = O.salvar_assinatura({"nome": "Streaming", "valor": "39,90", "categoria_id": self.cid, "frequencia": "trimestral", "dia": 10, "inicio": ini})
        self.assertTrue(r["ok"], r)
        cobrou = [m for m in (soma(ini, i) for i in range(7)) if any(d["descricao"] == "Streaming" for d in O.mes(m)["despesas"])]
        self.assertEqual(cobrou, [ini, soma(ini, 3), soma(ini, 6)])
        self.assertEqual(O.mes(soma(HOJE, 3))["despesas"], [])   # mês futuro não ganha despesa antes da hora
        d = next(x for x in O.mes(ini)["despesas"] if x["descricao"] == "Streaming")
        O.apagar("despesa", d["id"])
        self.assertEqual(O.mes(ini)["despesas"], [])
        self.assertAlmostEqual(O.mes(HOJE)["recorrente_mes"], 13.3)

    def test_cancelada_nao_cobra_depois(self):
        import orcamento as O
        r = O.salvar_assinatura({"nome": "Academia", "valor": 100, "categoria_id": self.cid, "frequencia": "mensal", "dia": 5, "inicio": soma(HOJE, -1)})
        self.assertTrue(O.cancelar_assinatura(r["id"])["ok"])
        a = O.mes(HOJE)["assinaturas"][0]
        self.assertEqual(a["fim"], HOJE)
        self.assertFalse(O.mes(soma(HOJE, 1))["assinaturas"][0]["ativa"])

    def test_editar_nao_cria_cobranca_em_mes_que_ja_passou(self):
        import orcamento as O
        ini = soma(HOJE, -5)
        r = O.salvar_assinatura({"nome": "Seguro", "valor": 20, "categoria_id": self.cid, "frequencia": "anual", "dia": 1, "inicio": ini})
        O.salvar_assinatura({"id": r["id"], "nome": "Seguro", "valor": 70, "categoria_id": self.cid, "frequencia": "mensal", "dia": 1, "inicio": ini})
        cobrancas = [(m, d["valor"]) for m in (soma(ini, i) for i in range(6)) for d in O.mes(m)["despesas"] if d["descricao"] == "Seguro"]
        self.assertEqual(cobrancas, [(ini, 20.0)])
        self.assertEqual(O.mes(HOJE)["assinaturas"][0]["proxima"], soma(HOJE, 1))
        # segunda edição devolvendo o início antigo também não volta no tempo
        O.salvar_assinatura({"id": r["id"], "nome": "Seguro", "valor": 80, "categoria_id": self.cid, "frequencia": "mensal", "dia": 1, "inicio": ini})
        self.assertEqual(sum(d["valor"] for m in (soma(ini, i) for i in range(6)) for d in O.mes(m)["despesas"] if d["descricao"] == "Seguro"), 20.0)

    def test_assinatura_que_ainda_nao_comecou_nao_conta_no_mes(self):
        import orcamento as O
        O.salvar_assinatura({"nome": "Futuro", "valor": 15, "categoria_id": self.cid, "frequencia": "mensal", "dia": 1, "inicio": soma(HOJE, 2)})
        self.assertEqual(O.mes(HOJE)["recorrente_mes"], 0)

    def test_parcelas_e_dia_precisam_ser_inteiros(self):
        import orcamento as O
        self.assertFalse(O.lancar_parcelado("2026-01-10", 100, 2.9, self.cid, "x")["ok"])
        self.assertFalse(O.salvar_assinatura({"nome": "x", "valor": 1, "categoria_id": self.cid, "frequencia": "mensal", "dia": 0, "inicio": HOJE})["ok"])


if __name__ == "__main__":
    unittest.main()
