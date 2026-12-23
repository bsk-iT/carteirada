import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))


class TestOrcamento(unittest.TestCase):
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

    def test_mes_novo_comeca_no_50_30_20(self):
        import orcamento as O
        m = O.mes("2026-03")
        self.assertEqual([(c["nome"], c["pct"]) for c in m["categorias"]], [("Despesas fixas", 50), ("Lazer", 30), ("Investimento", 20)])

    def test_limite_gasto_e_saldo_seguem_a_renda_do_mes(self):
        import orcamento as O
        O.salvar_renda("2026-03", "5.000,00")
        O.lancar_renda_extra("2026-03-10", "freela", "1.000")   # ponto de milhar, como a pessoa digita
        fixas = O.mes("2026-03")["categorias"][0]["id"]
        O.lancar_despesa("2026-03-05", "1.200,50", fixas, "aluguel")
        m = O.mes("2026-03")
        self.assertEqual(m["renda"], 6000.0)
        c = m["categorias"][0]
        self.assertEqual((c["limite"], c["gasto"], c["saldo"]), (3000.0, 1200.5, 1799.5))
        self.assertEqual(m["sobra"], 4799.5)

    def test_mes_seguinte_herda_renda_e_divisao_sem_reescrever_o_anterior(self):
        import orcamento as O
        O.salvar_renda("2026-03", 4000)
        cats = O.mes("2026-03")["categorias"]
        r = O.salvar_categorias("2026-04", [{"id": cats[0]["id"], "nome": "Fixas", "pct": 60}, {"id": cats[1]["id"], "nome": "Lazer", "pct": 20},
                                            {"id": cats[2]["id"], "nome": "Investimento", "pct": 20}])
        self.assertTrue(r["ok"], r)
        self.assertEqual(O.mes("2026-04")["renda_base"], 4000)
        self.assertEqual([c["pct"] for c in O.mes("2026-03")["categorias"]], [50, 30, 20])
        self.assertEqual([c["pct"] for c in O.mes("2026-05")["categorias"]], [60, 20, 20])

    def test_nao_passa_de_100_e_nao_tira_categoria_com_despesa(self):
        import orcamento as O
        cats = O.mes("2026-03")["categorias"]
        self.assertFalse(O.salvar_categorias("2026-03", [{"id": c["id"], "nome": c["nome"], "pct": 50} for c in cats])["ok"])
        O.lancar_despesa("2026-03-02", 30, cats[1]["id"], "cinema")
        r = O.salvar_categorias("2026-03", [{"id": cats[0]["id"], "nome": "Despesas fixas", "pct": 70}, {"id": cats[2]["id"], "nome": "Investimento", "pct": 30}])
        self.assertFalse(r["ok"])
        self.assertEqual([c["nome"] for c in O.mes("2026-03")["categorias"]], ["Despesas fixas", "Lazer", "Investimento"])
        self.assertEqual(O.mes("2026-03")["categorias"][0]["pct"], 50)

    def test_recusa_nao_cria_o_mes_nem_congela_a_renda(self):
        import orcamento as O
        from db import conectar
        O.salvar_renda("2026-03", 4000)
        self.assertFalse(O.lancar_despesa("2026-05-02", 10, 999999, "x")["ok"])
        O.salvar_renda("2026-04", 5000)
        self.assertEqual(O.mes("2026-05")["renda_base"], 5000)   # maio herda de abril, não de antes da recusa

    def test_data_compacta_cai_no_mes_certo(self):
        import orcamento as O
        cid = O.mes("2025-04")["categorias"][0]["id"]
        self.assertEqual(O.lancar_despesa("20250401", 10, cid, "x")["mes"], "2025-04")

    def test_categoria_arquivada_depois_continua_no_mes_de_antes(self):
        import orcamento as O
        O.mes("2026-01")
        cats = O.mes("2026-03")["categorias"]
        self.assertTrue(O.salvar_categorias("2026-03", [{"id": cats[0]["id"], "nome": "Despesas fixas", "pct": 80}, {"id": cats[2]["id"], "nome": "Investimento", "pct": 20}])["ok"])
        self.assertEqual(len(O.mes("2026-02")["categorias"]), 3)

    def test_mesmo_id_duas_vezes_e_recusado(self):
        import orcamento as O
        c = O.mes("2026-03")["categorias"][0]
        self.assertFalse(O.salvar_categorias("2026-03", [{"id": c["id"], "nome": "A", "pct": 50}, {"id": "0" + str(c["id"]), "nome": "B", "pct": 50}])["ok"])

    def test_mes_aberto_antes_de_todos_comeca_na_divisao_inicial(self):
        import orcamento as O
        cats = O.mes("2026-03")["categorias"]
        O.salvar_categorias("2026-03", [{"id": cats[0]["id"], "nome": "Despesas fixas", "pct": 80}, {"id": cats[1]["id"], "nome": "Lazer", "pct": 20}])
        self.assertEqual([c["pct"] for c in O.mes("2026-02")["categorias"]], [50, 30, 20])

    def test_ano_soma_meses_conta_metas_na_economia_e_compara_orcado(self):
        import orcamento as O
        O.salvar_renda("2025-03", 5000)
        fixas, lazer, inv = (c["id"] for c in O.mes("2025-03")["categorias"])
        O.lancar_despesa("2025-03-05", 2000, fixas, "aluguel")
        O.lancar_despesa("2025-04-05", 1800, lazer, "viagem")
        meta = O.salvar_meta({"nome": "Reserva", "alvo": 1000})["id"]
        O.movimentar_meta({"tipo": "deposito", "data": "2025-04-10", "meta_id": meta, "valor": 500, "categoria_id": inv})
        O.movimentar_meta({"tipo": "retirada", "data": "2025-05-10", "meta_id": meta, "valor": 100})
        a = O.ano("2025")
        self.assertEqual([(x["renda"], x["gasto"], x["economia"]) for x in a["meses"][2:5]],
                         [(5000, 2000, 3000), (5000, 2300, 3200), (5100, 0, 5000)])   # retirada volta como renda, mas não é economia nova
        self.assertTrue(a["meses"][0]["vazio"] and a["meses"][5]["vazio"])
        self.assertEqual((a["renda"], a["gasto"], a["metas"], a["economia"]), (15100, 4300, 400, 11200))
        self.assertEqual([(c["orcado"], c["real"], c["diferenca"]) for c in a["categorias"]],
                         [(7550, 2000, 5550), (4530, 1800, 2730), (3020, 500, 2520)])

    def test_ano_nao_conta_mes_futuro_nem_cria_mes(self):
        import orcamento as O
        O.salvar_renda("2099-01", 3000)
        a = O.ano("2099")
        self.assertTrue(a["meses"][0]["futuro"] and not a["meses"][0]["vazio"])
        self.assertEqual((a["renda"], a["categorias"], a["ate"]), (0, [], None))
        self.assertTrue(O.ano("2099")["meses"][1]["vazio"])   # ler o ano não abriu fevereiro
        self.assertFalse(O.ano("20x5")["ok"])
        self.assertFalse(O.ano("２０２５")["ok"])

    def _mov(self, data, tipo, valor, custos=0.0, moeda="BRL", obs=""):
        from db import conectar
        with conectar() as conn:
            conn.execute("INSERT INTO movimentacoes (ticker, data, tipo, quantidade, preco_unitario, valor_total, moeda, observacao, custos, criado_em) "
                         "VALUES ('PETR4', ?, ?, 1, ?, ?, ?, ?, ?, '2026-01-01')", (data, tipo, valor, valor, moeda, obs, custos))

    def test_aporte_compara_investimento_com_compras_menos_vendas(self):
        import orcamento as O
        from lancamentos import OBS_INICIAL
        O.salvar_renda("2025-03", 5000)
        self._mov("2025-03-03", "compra", 1000, custos=2.5)
        self._mov("2025-03-10", "venda", 300, custos=1)
        self._mov("2025-03-01", "compra", 50000, obs=OBS_INICIAL)   # já estava na carteira: não é aporte
        self._mov("2025-03-12", "compra", 200, moeda="USD")
        self._mov("2025-04-02", "compra", 400)
        a = O.mes("2025-03")["aporte"]
        self.assertEqual((a["categoria"], a["planejado"], a["feito"], a["falta"], a["fora"]), ("Investimento", 1000, 703.5, 296.5, 1))
        ano = O.ano("2025")
        self.assertEqual([x["aportado"] for x in ano["meses"][2:4]], [703.5, 400])
        self.assertEqual((ano["aporte"]["planejado"], ano["aporte"]["feito"]), (1000, 1103.5))   # abril sem orçamento: nada planejado

    def test_aporte_escolhido_ou_desligado(self):
        import orcamento as O
        lazer = O.mes("2025-03")["categorias"][1]["id"]
        self.assertTrue(O.salvar_aporte(lazer)["ok"])
        self.assertEqual(O.mes("2025-03")["aporte"]["categoria"], "Lazer")
        self.assertTrue(O.salvar_aporte("0")["ok"])
        self.assertIsNone(O.mes("2025-03")["aporte"])   # desligou: não volta para o padrão "invest"
        self.assertFalse(O.salvar_aporte(None)["ok"])   # corpo vazio não desliga nem troca
        self.assertFalse(O.salvar_aporte(999)["ok"])
        self.assertFalse(O.salvar_aporte("1.5")["ok"])

    def test_busca_por_texto_sem_acento_tag_e_periodo(self):
        import orcamento as O
        fixas, lazer, _ = (c["id"] for c in O.mes("2025-03")["categorias"])
        a = O.lancar_despesa("2025-03-05", 120, fixas, "Açaí na praia", tags="#Viagem, praia #viagem")["id"]
        O.lancar_despesa("2025-04-05", 80, lazer, "Cinema", tags="#viagem")
        O.lancar_despesa("2025-04-06", 50, lazer, "Mercado")
        O.lancar_renda_extra("2025-04-10", "Venda do açaí", 30)
        self.assertEqual(O.mes("2025-03")["despesas"][0]["tags"], ["praia", "viagem"])   # # some, maiúscula e repetida também
        r = O.buscar({"q": "acai"})
        self.assertEqual(([x["tipo"] for x in r["itens"]], r["despesas"], r["entradas"]), (["entrada", "despesa"], 120, 30))
        r = O.buscar({"q": "#viagem"})
        self.assertEqual((r["total"], r["despesas"], r["por_tag"][0]), (2, 200, {"tag": "viagem", "total": 200, "n": 2}))
        self.assertEqual(O.buscar({"tag": "viagem", "de": "2025-04", "ate": "2025-04"})["total"], 1)
        self.assertEqual(O.buscar({"categoria": lazer, "max": "60"})["itens"][0]["descricao"], "Mercado")
        self.assertFalse(O.buscar({"de": "2025-4"})["ok"])
        O.apagar("despesa", a)
        self.assertEqual(O.buscar({"q": "#praia"})["total"], 0)
        self.assertNotIn("praia", O.buscar({})["tags"])
        O.lancar_despesa("2025-03-07", 40, fixas, "Farmácia", tags="#Saúde")
        self.assertEqual(O.buscar({"q": "#saude"})["total"], 1)
        self.assertEqual(O.buscar({"q": "東京"})["total"], 0)

    def test_tags_editadas_e_filtro_salvo(self):
        import orcamento as O
        fixas = O.mes("2025-03")["categorias"][0]["id"]
        d = O.lancar_despesa("2025-03-05", 10, fixas, "Luz")["id"]
        self.assertEqual(O.salvar_tags(d, "#casa conta")["tags"], ["casa", "conta"])
        self.assertEqual(O.salvar_tags(d, "")["tags"], [])
        self.assertFalse(O.salvar_tags(999, "x")["ok"])
        O.salvar_tags(d, "#casa")
        self.assertFalse(O.salvar_tags(d, None)["ok"])   # corpo sem o campo não apaga as tags
        self.assertEqual(O.mes("2025-03")["despesas"][0]["tags"], ["casa"])
        self.assertFalse(O.salvar_filtro("Vazio", {})["ok"])
        self.assertFalse(O.salvar_filtro("Ruim", {"de": "abc"})["ok"])
        fid = O.salvar_filtro("Luz do ano", {"q": "luz", "de": "2025-01", "lixo": "x"})["id"]
        f = O.buscar({})["filtros"][0]
        self.assertEqual((f["nome"], f["filtro"]), ("Luz do ano", {"q": "luz", "de": "2025-01"}))
        self.assertEqual(O.buscar(f["filtro"])["total"], 1)
        self.assertTrue(O.apagar_filtro(fid)["ok"])
        self.assertFalse(O.apagar_filtro(fid)["ok"])

    def test_editar_despesa_muda_de_mes_e_mantem_o_que_nao_veio(self):
        import orcamento as O
        c1, c2 = [c["id"] for c in O.mes("2026-03")["categorias"]][:2]
        i = O.lancar_despesa("2026-03-05", "100", c1, "mercado", tags="#casa")["id"]
        self.assertEqual(O.lancar_despesa("2026-04-06", "1.250,40", c2, "mercado grande", despesa_id=str(i))["id"], i)
        self.assertEqual(O.mes("2026-03")["despesas"], [])
        d, = O.mes("2026-04")["despesas"]
        self.assertEqual((d["id"], d["data"], d["valor"], d["categoria_id"], d["descricao"], d["tags"]), (i, "2026-04-06", 1250.4, c2, "mercado grande", ["casa"]))
        O.lancar_despesa("2026-04-06", "10", c2, "mercado", tags="", despesa_id=i)
        self.assertEqual(O.mes("2026-04")["despesas"][0]["tags"], [])
        # correção recusada não muda nem vira lançamento novo
        for ruim in ({"despesa_id": 999}, {"despesa_id": 0}, {"despesa_id": ""}, {"despesa_id": "x"}, {"despesa_id": i, "valor": "0"}, {"despesa_id": i, "categoria_id": 999}):
            v = {"valor": "5", "categoria_id": c1, **ruim}
            self.assertFalse(O.lancar_despesa("2026-04-07", v["valor"], v["categoria_id"], "x", despesa_id=v["despesa_id"])["ok"], ruim)
        self.assertEqual([(x["id"], x["valor"]) for x in O.mes("2026-04")["despesas"]], [(i, 10.0)])

    def test_editar_renda_extra(self):
        import orcamento as O
        i = O.lancar_renda_extra("2026-03-10", "freela", "800")["id"]
        self.assertTrue(O.lancar_renda_extra("2026-04-01", "freela site", "950,50", renda_id=i)["ok"])
        self.assertEqual(O.mes("2026-03")["rendas"], [])
        self.assertEqual(O.mes("2026-04")["rendas"], [{"id": i, "data": "2026-04-01", "descricao": "freela site", "valor": 950.5}])
        for ruim in (999, 0, "", "x"):
            self.assertFalse(O.lancar_renda_extra("2026-04-01", "x", "1", renda_id=ruim)["ok"], ruim)
        self.assertEqual(len(O.mes("2026-04")["rendas"]), 1)

    def test_numero_que_chega_como_numero_nao_vira_milhar(self):
        from dividendos import numero_digitado
        self.assertEqual(numero_digitado(0.125), 0.125)
        self.assertEqual(numero_digitado("1.000"), 1000.0)
        self.assertEqual(numero_digitado("1,5"), 1.5)
        with self.assertRaises(ValueError):
            numero_digitado(float("nan"))


if __name__ == "__main__":
    unittest.main()
