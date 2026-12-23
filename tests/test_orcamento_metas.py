import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

HOJE = date.today().isoformat()


def soma(mes, n):
    a, m = divmod(int(mes[:4]) * 12 + int(mes[5:7]) - 1 + n, 12)
    return f"{a:04d}-{m + 1:02d}"


class TestMetas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": os.path.join(self.tmp.name, "p.db"),
                                                "CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.tmp.name, "b.db")})
        self.env.start()
        from db import init_db
        init_db(popular_exemplos=False)
        import orcamento as O
        O.salvar_renda(HOJE[:7], "5000")
        self.inv = O.mes(HOJE[:7])["categorias"][2]["id"]

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def meta(self, mid):
        import orcamento as O
        return next(m for m in O.mes(HOJE[:7])["metas"] if m["id"] == mid)

    def test_deposito_vira_despesa_retirada_vira_renda_e_a_sobra_fecha(self):
        import orcamento as O
        mid = O.salvar_meta({"nome": "Viagem", "alvo": "3.000"})["id"]
        self.assertTrue(O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "1.000", "categoria_id": self.inv})["ok"])
        self.assertTrue(O.movimentar_meta({"meta_id": mid, "tipo": "retirada", "data": HOJE, "valor": "400"})["ok"])
        m, mes = self.meta(mid), O.mes(HOJE[:7])
        self.assertEqual((m["guardado"], m["falta"]), (600.0, 2400.0))
        self.assertEqual(mes["sobra"], 5000 - 1000 + 400)
        self.assertEqual(mes["categorias"][2]["gasto"], 1000.0)
        self.assertEqual(mes["despesas"][0]["meta_id"], mid)

    def test_nao_retira_mais_do_que_o_guardado(self):
        import orcamento as O
        mid = O.salvar_meta({"nome": "Reserva", "alvo": "1000"})["id"]
        O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "100", "categoria_id": self.inv})
        r = O.movimentar_meta({"meta_id": mid, "tipo": "retirada", "data": HOJE, "valor": "100,01"})
        self.assertFalse(r["ok"])
        self.assertEqual(O.mes(HOJE[:7])["rendas"], [])

    def test_apagar_deposito_pela_lista_tira_da_meta_e_recusa_se_ja_foi_retirado(self):
        import orcamento as O
        mid = O.salvar_meta({"nome": "Carro", "alvo": "500"})["id"]
        O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "300", "categoria_id": self.inv})
        O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "200", "categoria_id": self.inv})
        O.movimentar_meta({"meta_id": mid, "tipo": "retirada", "data": HOJE, "valor": "400"})
        dep300 = next(d for d in O.mes(HOJE[:7])["despesas"] if d["valor"] == 300)
        self.assertFalse(O.apagar("despesa", dep300["id"])["ok"])   # sobraria -200 na meta
        renda = O.mes(HOJE[:7])["rendas"][0]
        self.assertTrue(O.apagar("renda", renda["id"])["ok"])
        self.assertTrue(O.apagar("despesa", dep300["id"])["ok"])
        self.assertEqual(self.meta(mid)["guardado"], 200.0)
        self.assertEqual([d["valor"] for d in O.mes(HOJE[:7])["despesas"]], [200.0])

    def test_por_mes_conta_o_mes_atual_e_arredonda_para_cima(self):
        import orcamento as O
        mid = O.salvar_meta({"nome": "Notebook", "alvo": "1000", "prazo": soma(HOJE[:7], 2)})["id"]
        self.assertEqual(self.meta(mid)["por_mes"], 333.34)   # 3 meses: este e os 2 próximos
        atrasada = O.salvar_meta({"nome": "Antiga", "alvo": "10", "prazo": soma(HOJE[:7], -1)})["id"]
        self.assertTrue(self.meta(atrasada)["atrasada"])
        self.assertIsNone(self.meta(atrasada)["por_mes"])
        self.assertFalse(O.salvar_meta({"nome": "X", "alvo": "10", "prazo": "junho"})["ok"])

    def test_arquivar_some_da_lista_e_deposito_fica_como_despesa(self):
        import orcamento as O
        mid = O.salvar_meta({"nome": "Curso", "alvo": "800"})["id"]
        O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "80", "categoria_id": self.inv})
        self.assertTrue(O.arquivar_meta(mid)["ok"])
        mes = O.mes(HOJE[:7])
        self.assertEqual(mes["metas"], [])
        self.assertEqual(mes["gasto"], 80.0)
        self.assertFalse(O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "1", "categoria_id": self.inv})["ok"])

    def test_editar_deposito_e_retirada_pela_lista_acerta_a_meta(self):
        import orcamento as O
        mid = O.salvar_meta({"nome": "Viagem", "alvo": "1000"})["id"]
        O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "100", "categoria_id": self.inv})
        O.movimentar_meta({"meta_id": mid, "tipo": "retirada", "data": HOJE, "valor": "30"})
        m = O.mes(HOJE[:7])
        dep, ret = m["despesas"][0]["id"], m["rendas"][0]["id"]
        self.assertTrue(O.lancar_despesa(HOJE, "150", self.inv, "depósito", despesa_id=dep)["ok"])
        self.assertTrue(O.lancar_renda_extra(HOJE, "retirada", "50", renda_id=ret)["ok"])
        self.assertEqual(O.mes(HOJE[:7])["metas"][0]["guardado"], 100.0)
        self.assertFalse(O.lancar_despesa(HOJE, "40", self.inv, "depósito", despesa_id=dep)["ok"])   # menos do que já foi retirado
        m = O.mes(HOJE[:7])
        self.assertEqual((m["metas"][0]["guardado"], m["despesas"][0]["valor"]), (100.0, 150.0))

    def test_recusa_entrada_invalida_sem_gravar(self):
        import orcamento as O
        mid = O.salvar_meta({"nome": "Casa", "alvo": "100"})["id"]
        self.assertFalse(O.salvar_meta({"nome": "Grande", "alvo": "1e308", "prazo": soma(HOJE[:7], 3)})["ok"])
        self.assertFalse(O.salvar_meta({"nome": "Lixo", "alvo": "10", "prazo": "2027-06lixo"})["ok"])
        self.assertFalse(O.movimentar_meta({"meta_id": f"{mid}.9", "tipo": "deposito", "data": HOJE, "valor": "1", "categoria_id": self.inv})["ok"])
        self.assertFalse(O.movimentar_meta({"meta_id": 10 ** 20, "tipo": "deposito", "data": HOJE, "valor": "1", "categoria_id": self.inv})["ok"])
        self.assertFalse(O.movimentar_meta({"meta_id": mid, "tipo": "deposito", "data": HOJE, "valor": "1", "categoria_id": 10 ** 20})["ok"])
        self.assertFalse(O.apagar_movimento(10 ** 20)["ok"])
        self.assertFalse(O.salvar_meta({"nome": "Enorme", "alvo": 10 ** 309})["ok"])
        self.assertFalse(O.movimentar_meta({"meta_id": mid, "tipo": "retirada", "data": HOJE, "valor": 10 ** 309})["ok"])
        self.assertFalse(O.salvar_meta({"id": 0, "nome": "Zero", "alvo": "5"})["ok"])
        self.assertEqual([m["nome"] for m in O.mes(HOJE[:7])["metas"]], ["Casa"])
        self.assertEqual(O.mes(HOJE[:7])["despesas"], [])


if __name__ == "__main__":
    unittest.main()
