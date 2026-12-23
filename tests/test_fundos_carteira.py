"""Fundo de investimento na carteira. Os valores esperados saem da conta de quem lê o extrato: reais / cota do dia x cota de hoje."""
import json
import os
from datetime import date, timedelta
from unittest import mock

from tests import test_etf_e_tesouro, test_fundos

import db
import fundos
import fundos_carteira as fc
import lancamentos
from lobos import consolidar_carteira

RF, ACOES, MULTI = "11111111000111", "22222222000122", "33333333000133"
HOJE = date.today()


def dia(n):
    return (HOJE - timedelta(days=n)).isoformat()


class TestFundosNaCarteira(test_etf_e_tesouro.Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"CARTEIRADA_FUNDOS_DB_PATH": self.p + ".fundos"})
        p.start()
        self.addCleanup(p.stop)
        diario = test_fundos.Banco.diario
        fim = HOJE - timedelta(days=3)   # a CVM publica com atraso
        self.series = {RF: diario(fim=fim), ACOES: diario(cota=lambda i: 1 + i / 400, fim=fim), MULTI: diario(fim=fim)}
        test_fundos.Banco.gravar(self, self.series, c1={"nome": "BB TESOURO SELIC FIF RENDA FIXA"},
                                     c2={"nome": "ALFA ACOES GLOBAL FIF", "classe": "Ações", "tipo": "Ações Invest. no Exterior"},
                                     c3={"nome": "BETA FUNDO MULTIMERCADO", "classe": "Multimercado", "tipo": "Multimercados Livre"})
        self.cota = {k: {d[0]: d[1] for d in s} for k, s in self.series.items()}

    def item(self, tk=None):
        itens = consolidar_carteira()["itens"]
        return next((i for i in itens if tk in (None, i["ticker"])), None)

    def test_vale_as_cotas_da_data_pela_cota_de_hoje(self):
        r = fc.cadastrar(RF, dia(400), "1000")
        q = 1000 / self.cota[RF][dia(400)]
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["cotas"], q, places=4)
        it = self.item()
        self.assertEqual((it["classe"], it["classe_rotulo"], it["classe_risco"], it["setor_nome"]), ("fundo", "Fundos de investimento", "renda_fixa", "Fundos de Investimento"))
        self.assertNotEqual(it["emissor_id"], "BR_TESOURO_NACIONAL")   # tem "TESOURO" no nome e não é título público
        self.assertAlmostEqual(it["valor_atual"], q * self.cota[RF][dia(3)], places=1)
        self.assertEqual(it["investido"], 1000)
        self.assertEqual(it["renda_fixa_detalhe"]["mercado"]["data_preco"], dia(3))

    def test_aplicar_mais_soma_na_mesma_posicao(self):
        fc.cadastrar(RF, dia(400), 1000)
        r = fc.cadastrar(RF, dia(100), 500)
        self.assertTrue(r["somou_fundo"])
        itens = consolidar_carteira()["itens"]
        self.assertEqual(len(itens), 1)
        q = 1000 / self.cota[RF][dia(400)] + 500 / self.cota[RF][dia(100)]
        self.assertAlmostEqual(itens[0]["valor_atual"], q * self.cota[RF][dia(3)], places=1)
        self.assertEqual(itens[0]["investido"], 1500)

    def test_resgate_leva_o_custo_na_proporcao_das_cotas(self):
        fc.cadastrar(ACOES, dia(700), 1000)
        aid = self.item()["id"]
        antes = self.item()
        self.assertGreater(antes["valor_atual"], 2000)
        metade = 1000 / self.cota[ACOES][dia(700)] / 2 * self.cota[ACOES][dia(3)]
        self.assertGreater(metade, 1000)   # resgatar mais que o aplicado, sem ser tudo, é normal em fundo que rendeu
        r = lancamentos.movimentar_renda_fixa(aid, "resgate", metade, dia(3))
        self.assertTrue(r["ok"], r)
        self.assertAlmostEqual(r["aplicado"], 500, places=1)
        self.assertAlmostEqual(self.item()["lucro_pct"], antes["lucro_pct"], places=1)
        r = lancamentos.movimentar_renda_fixa(aid, "resgate", metade * 1.5, dia(3))
        self.assertIn("Resgatei tudo", r["erro"])
        self.assertTrue(lancamentos.movimentar_renda_fixa(aid, "resgate", metade, dia(3), total=True)["zerou"])
        self.assertIsNone(self.item())
        self.assertTrue(fc.cadastrar(ACOES, dia(3), 100)["ok"])   # a posição nova não herda os lançamentos da encerrada
        self.assertEqual(self.item()["investido"], 100)

    def test_come_cotas_avisa_e_o_extrato_acerta(self):
        fc.cadastrar(MULTI, dia(700), 1000)
        it = self.item()
        self.assertIn("come-cotas", " ".join(it["renda_fixa_detalhe"]["mercado"]["avisos"]))
        q = it["renda_fixa_detalhe"]["mercado"]["titulos"]
        self.assertTrue(lancamentos.movimentar_renda_fixa(it["id"], "cotas", q * 0.98, HOJE.isoformat())["ok"])
        novo = self.item()
        self.assertEqual(novo["renda_fixa_detalhe"]["mercado"]["avisos"], [])
        self.assertAlmostEqual(novo["valor_atual"], it["valor_atual"] * 0.98, places=1)
        self.assertEqual(novo["investido"], 1000)
        self.assertEqual(novo["classe_risco"], "multimercado")

    def test_fundo_de_acoes_nao_tem_come_cotas(self):
        fc.cadastrar(ACOES, dia(700), 1000)
        it = self.item()
        self.assertEqual((it["renda_fixa_detalhe"]["mercado"]["avisos"], it["classe_risco"]), ([], "exterior"))
        for nome, setor, prev, espera in (("X INFRA RF", "Renda Fixa", 0, False), ("X PREV", "Renda Fixa", 1, False), ("X", "Renda Fixa", 0, True), ("X", "Cambial", 0, True)):
            self.assertEqual(fc.tem_come_cotas(nome, setor, prev), espera, nome)

    def test_cotas_do_extrato_no_cadastro_e_aplicacao_anterior_a_base(self):
        self.assertIn("começam em", fc.cadastrar(RF, "2015-03-02", 1000)["erro"])
        self.assertEqual(consolidar_carteira()["itens"], [])
        self.assertTrue(fc.cadastrar(RF, "2015-03-02", 1000, "7,5")["ok"])
        self.assertAlmostEqual(self.item()["valor_atual"], 7.5 * self.cota[RF][dia(3)], places=1)

    def test_aplicacao_de_hoje_usa_a_ultima_cota_ate_a_cvm_publicar(self):
        r = fc.cadastrar(RF, HOJE.isoformat(), 1000)
        self.assertTrue(r["provisoria"])
        self.assertEqual(self.item()["valor_atual"], 1000)

    def test_entradas_invalidas_nao_gravam_nada(self):
        for args in (("", dia(9), 10), ("99999999000199", dia(9), 10), (RF, "", 10), (RF, (HOJE + timedelta(days=1)).isoformat(), 10), (RF, dia(9), 0),
                     (RF, dia(9), "abc"), (RF, dia(9), 10, "-1"), (RF, dia(9), "nan")):
            self.assertFalse(fc.cadastrar(*args)["ok"], args)
        with db.conectar() as c:
            self.assertEqual(c.execute("SELECT (SELECT COUNT(*) FROM ativos) + (SELECT COUNT(*) FROM movimentacoes)").fetchone()[0], 0)

    def test_sem_a_base_da_cvm_fica_no_valor_aplicado(self):
        fc.cadastrar(RF, dia(400), 1000)
        with mock.patch.dict(os.environ, {"CARTEIRADA_FUNDOS_DB_PATH": self.p + ".nada"}):
            it = self.item()
            self.assertEqual((it["valor_atual"], it["investido"], it["status_preco"]), (1000, 1000, "INDISPONIVEL"))
            self.assertIn("Baixe a base", it["renda_fixa_detalhe"]["mercado"]["motivo"])
            self.assertFalse(os.path.exists(self.p + ".nada"))

    def test_grafico_termina_no_valor_de_hoje(self):
        from dados import reconstruir_historico_patrimonio
        fc.cadastrar(RF, dia(60), 1000)
        cart = consolidar_carteira()
        h = reconstruir_historico_patrimonio(cart["itens"], cart["macro"], periodo="3m")
        pontos = [p for p in h["simulacao_retrospectiva"] if p["valor"]]
        self.assertAlmostEqual(pontos[-1]["valor"], cart["resumo"]["total_atual"], places=2)
        self.assertGreaterEqual(pontos[0]["data"], dia(60))

    def test_aplicar_mais_nao_vira_rentabilidade(self):
        import carteira_avancada as ca
        fc.cadastrar(RF, dia(400), 1000)
        with db.conectar() as c:
            antes = consolidar_carteira(salvar_snapshot=True)
            foto = json.loads(c.execute("SELECT detalhe_json FROM snapshots_patrimonio").fetchone()[0])["posicoes"]
        fc.cadastrar(RF, dia(3), 5000)
        lancamentos.movimentar_renda_fixa(antes["itens"][0]["id"], "cotas", 30, HOJE.isoformat())
        consolidar_carteira(salvar_snapshot=True)
        with db.conectar() as c:
            nova = json.loads(c.execute("SELECT detalhe_json FROM snapshots_patrimonio").fetchone()[0])["posicoes"]
        self.assertAlmostEqual(ca._retorno_do_dia(foto, nova), 0, places=9)

    def test_apagar_lancamento_refaz_a_posicao(self):
        fc.cadastrar(RF, dia(400), 1000)
        fc.cadastrar(RF, dia(100), 500)
        with db.conectar() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM movimentacoes ORDER BY id")]
        lancamentos.apagar(ids[0])
        self.assertEqual(self.item()["investido"], 500)
        lancamentos.apagar(ids[1])
        self.assertIsNone(self.item())

    def test_lancamentos_fora_de_ordem(self):
        fc.cadastrar(RF, dia(400), 1000)
        fc.cadastrar(RF, dia(100), 500)
        aid = self.item()["id"]
        self.assertIn("depois dessa data", lancamentos.movimentar_renda_fixa(aid, "resgate", 1100, dia(200), total=True)["erro"])   # levaria junto os 500
        self.assertEqual(self.item()["investido"], 1500)
        self.assertTrue(lancamentos.movimentar_renda_fixa(aid, "cotas", 1, dia(10))["ok"])
        self.assertTrue(lancamentos.movimentar_renda_fixa(aid, "resgate", 500, dia(200))["ok"])   # antes do acerto: o saldo do dia dava
        self.assertEqual(self.item()["renda_fixa_detalhe"]["mercado"]["titulos"], 1)
        self.assertTrue(lancamentos.movimentar_renda_fixa(aid, "aporte", 500, dia(10))["ok"])     # no dia do acerto, lançado depois dele
        self.assertAlmostEqual(self.item()["renda_fixa_detalhe"]["mercado"]["titulos"], 1 + 500 / self.cota[RF][dia(10)], places=4)

    def test_lancamento_que_deixaria_outro_resgate_sem_saldo_e_recusado(self):
        fc.cadastrar(RF, dia(90), 1000)
        aid = self.item()["id"]
        mover = lambda *a, **k: lancamentos.movimentar_renda_fixa(aid, *a, **k)  # noqa: E731
        self.assertTrue(mover("resgate", 700, dia(20))["ok"])
        self.assertIn("faltariam cotas", mover("cotas", 2, dia(30))["erro"])
        self.assertTrue(mover("cotas", 1.5, dia(20))["ok"])
        self.assertIn("faltariam cotas", mover("resgate", 600, dia(30))["erro"])   # o acerto não esconde o resgate do mesmo dia
        self.assertEqual(self.item()["renda_fixa_detalhe"]["mercado"]["titulos"], 1.5)
        self.assertTrue(mover("resgate", 200, dia(5).replace("-", ""), total=True)["ok"])
        with db.conectar() as c:
            self.assertEqual(tuple(c.execute("SELECT data, observacao FROM movimentacoes ORDER BY id DESC").fetchone()), (dia(5), "resgate total"))

    def test_apagar_sem_a_base_da_cvm_refaz_o_custo(self):
        fc.cadastrar(RF, dia(400), 1000)
        fc.cadastrar(RF, dia(100), 500)
        with db.conectar() as c:
            ultimo = c.execute("SELECT MAX(id) FROM movimentacoes").fetchone()[0]
        with mock.patch.dict(os.environ, {"CARTEIRADA_FUNDOS_DB_PATH": self.p + ".nada"}):
            lancamentos.apagar(ultimo)
            self.assertEqual(self.item()["investido"], 1000)

    def test_bens_e_direitos_pelo_custo_de_cada_ano(self):
        import imposto
        ano = HOJE.year - 1
        fc.cadastrar(RF, f"{ano}-03-10", 1000)
        fc.cadastrar(RF, f"{HOJE.year}-01-05", 500)
        b = imposto._bens_renda_fixa(ano)
        self.assertEqual([(x["grupo"], x["codigo"], x["cnpj"], x["situacao_anterior"], x["situacao_atual"]) for x in b], [("07", "01", "11.111.111/0001-11", 0, 1000)])
        self.assertEqual(imposto._bens_renda_fixa(HOJE.year)[0]["situacao_atual"], 1500)
        d = imposto.declaracao(ano)
        self.assertEqual(sum(1 for x in d["bens_e_direitos"] if x["ticker"] == b[0]["ticker"]), 1)

    def test_fundo_resgatado_por_inteiro_mostra_o_saldo_anterior(self):
        import imposto
        ano = HOJE.year
        fc.cadastrar(RF, f"{ano - 1}-03-10", 1000)
        lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 1100, f"{ano}-01-05", total=True)
        self.assertEqual([(x["situacao_anterior"], x["situacao_atual"]) for x in imposto._bens_renda_fixa(ano)], [(1000, 0)])
        with mock.patch.dict(os.environ, {"CARTEIRADA_FUNDOS_DB_PATH": self.p + ".nada"}):
            self.assertEqual([(x["situacao_anterior"], x["situacao_atual"]) for x in imposto._bens_renda_fixa(ano)], [(1000, 0)])

    def test_carteira_ideal_crises_e_cenarios_aceitam_fundo(self):
        import carteira_avancada as ca
        import cenarios
        import crises
        fc.cadastrar(RF, dia(400), 1000)
        self.assertTrue(ca.definir_ideal_classes({"fundo": 60, "renda_fixa": 40})["ok"])
        v = ca.visao_avancada()
        self.assertEqual([(c["classe"], c["ideal_pct"]) for c in v["classes"]], [("fundo", 60)])
        self.assertTrue(crises.simular_crises_historicas())
        r = cenarios.simular_choque_economico({"ibov_pct": -20.0}, usar_regressao=False)
        self.assertNotIn("PREMISSA_SETORIAL", json.dumps(r["detalhes"]))   # fundo DI não cai com a bolsa

    def test_limpar_exemplos_e_extrato_nao_tocam_no_fundo(self):
        from extrato_b3 import montar_carteira_do_livro
        fc.cadastrar(RF, dia(400), 1000)
        montar_carteira_do_livro()
        self.assertEqual([i["investido"] for i in consolidar_carteira()["itens"]], [1000])

    def test_so_busca_cotas_na_cvm_com_fundo_na_carteira_e_base_aceita(self):
        with mock.patch.object(fundos, "iniciar") as ini:
            fc.sincronizar()
            fc.cadastrar(RF, dia(400), 1000)
            fc.sincronizar()
            ini.assert_not_called()   # base sem nenhum arquivo lido: a pessoa ainda não aceitou o download
            conn = fundos.conectar()
            with conn:
                conn.execute("INSERT INTO arquivo VALUES ('202601', '', 0), ('conferido', '', 0)")
            conn.close()
            fc.sincronizar()
            ini.assert_called_once()
