"""Debênture, CRI e CRA na carteira e aplicações encerradas na declaração. Valores conferidos à mão: quantidade x preço, juro por papel x quantidade."""
import copy
import json
import os
import urllib.error
from datetime import date, timedelta
from unittest import mock

from tests import test_debentures, test_etf_e_tesouro

import credito
import db
import debentures
import credito_privado as dc
import fii_cvm
import imposto
import lancamentos
from lobos import consolidar_carteira

HOJE = date.today()


def dia(n):
    return (HOJE - timedelta(days=n)).isoformat()


VENC = dia(-1500)
PAGO = "LIQUIDADO"


class Base(test_etf_e_tesouro.Base):
    def setUp(self):
        super().setUp()
        for alvo in (mock.patch.object(fii_cvm, "CACHE", self.p + ".cache"), mock.patch.dict(debentures._MEMO, clear=True)):
            alvo.start()
            self.addCleanup(alvo.stop)
        self.cad = test_debentures.papel("AAAA11", emissor="ALFA S.A.", cnpj="11.111.111/0001-11", indice="IPCA", mult=None, taxa=6.0, venc=VENC, emitida=dia(900), inicio=dia(900))
        # curva: 1.000 no início, 1 real por dia de juro, zerado a cada pagamento; amortização de 10% no segundo
        self.hist = {"lido_em": 9e12, "agenda": [], "eventos": [[dia(400), "Juros", 60.0, PAGO], [dia(200), "Juros", 60.0, PAGO], [dia(200), "Amortização", 100.0, PAGO]],
                     "pu": [[dia(n), 900.0 if n <= 200 else 1000.0, 0.0, 900.0 + (200 - n) / 10 if n <= 200 else 1000.0 + ((400 if n <= 400 else 900) - n) / 10, True] for n in range(900, 0, -1)],
                     "negocios": [[dia(300), 10, 1, 990.0, 990.0, 990.0, 98.0], [dia(5), 10, 1, 880.0, 880.0, 880.0, 96.0]]}
        self.gravar()

    def gravar(self, anbima=None, **cad):
        p = {**self.cad, **cad}
        papeis = test_debentures.montar([p], anbima={"AAAA11": anbima} if anbima else None)
        base = {"lido_em": 9e12, "tentou_em": 9e12, "faltou": [], "anbima_data": HOJE.isoformat(), "papeis": copy.deepcopy(papeis)}
        debentures._MEMO["base"] = base
        debentures._guardar("base.json.gz", base)
        debentures._guardar("p_AAAA11.json.gz", self.hist)

    def item(self):
        return next(iter(consolidar_carteira()["itens"]), None)


class TestDebentureNaCarteira(Base):
    def test_preco_do_negocio_juros_e_amortizacao(self):
        r = dc.cadastrar("debenture", "aaaa11", dia(500), "10", "10040")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["aviso"], "")
        it = self.item()
        mm = it["renda_fixa_detalhe"]["mercado"]
        self.assertEqual((it["classe"], it["ticker"], it["valor_atual"], mm["fonte"], mm["data_preco"]), ("renda_fixa", "AAAA11", 8800, "último negócio", dia(5)))
        self.assertAlmostEqual(it["investido"], 10040 * 0.9, places=2)          # devolveu 10% do principal
        self.assertAlmostEqual(mm["juros_rs"], 600 + 600 + 1000 - 1004, places=2)   # amortização menos o custo que saiu
        self.assertAlmostEqual(it["lucro_rs"], 8800 + 2200 - 10040, places=2)   # tudo o que entrou menos tudo o que saiu
        self.assertEqual(mm["avisos"], [])

    def test_venda_parcial_nao_muda_o_resultado_percentual(self):
        dc.cadastrar("debenture", "AAAA11", dia(500), 10, 10040)
        antes = self.item()
        lancamentos.movimentar_renda_fixa(antes["id"], "resgate", 7040, dia(1), quantidade=8)
        self.assertEqual(self.item()["quantidade"], 2)
        self.assertAlmostEqual(self.item()["lucro_pct"], antes["lucro_pct"], places=1)

    def test_anbima_vem_antes_do_negocio_e_curva_sem_os_dois(self):
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        self.gravar(anbima=test_debentures.anb(pu=890.0, pct_par=97.0))
        self.assertEqual((self.item()["valor_atual"], self.item()["renda_fixa_detalhe"]["mercado"]["fonte"]), (8900, "ANBIMA"))
        self.hist["negocios"] = self.hist["negocios"][:1]
        self.gravar()
        self.assertEqual((self.item()["valor_atual"], self.item()["renda_fixa_detalhe"]["mercado"]["fonte"]), (9199, "curva do SND"))

    def test_quem_compra_no_dia_do_pagamento_nao_recebe(self):
        dc.cadastrar("debenture", "AAAA11", dia(200), 10, 9000)
        self.assertEqual((self.item()["renda_fixa_detalhe"]["mercado"]["juros_rs"], self.item()["investido"]), (0, 9000))

    def test_venda_parcial_total_e_fora_de_ordem(self):
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        aid = self.item()["id"]
        mover = lambda *a, **k: lancamentos.movimentar_renda_fixa(aid, *a, **k)  # noqa: E731
        r = mover("resgate", 3520, dia(5), quantidade="4")
        self.assertEqual((r["ok"], r["aplicado"]), (True, 5460))
        self.assertIn("Você tinha", mover("resgate", 7000, dia(5), quantidade=7)["erro"])
        self.assertIn("Você tinha", mover("resgate", 7000, dia(50), quantidade=7)["erro"])   # a venda de 4 depois ficaria sem papel
        self.assertFalse(mover("resgate", 100, dia(5), quantidade="1.5")["ok"])
        self.assertIn("por papel", mover("aporte", 900, dia(5), quantidade=10)["aviso"])   # digitou o unitário no lugar do total
        self.assertEqual(self.item()["quantidade"], 16)
        self.assertTrue(mover("resgate", 14000, dia(1), total=True)["zerou"])
        self.assertIsNone(self.item())

    def test_venda_que_zera_precisa_ser_a_ultima(self):
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        aid = self.item()["id"]
        self.assertTrue(lancamentos.movimentar_renda_fixa(aid, "resgate", 3500, dia(5), quantidade=4)["ok"])
        self.assertIn("na ordem das datas", lancamentos.movimentar_renda_fixa(aid, "resgate", 5300, dia(50), quantidade=6)["erro"])
        self.assertIn("foi emitido", lancamentos.movimentar_renda_fixa(aid, "aporte", 900, dia(901), quantidade=1)["erro"])
        self.assertTrue(lancamentos.movimentar_renda_fixa(aid, "resgate", 5300, dia(5), quantidade=6)["zerou"])

    def test_dia_sem_papel_vale_zero_mesmo_sem_preco(self):
        from lobos import valor_rf_por_dia
        self.hist.update(pu=[], negocios=[])
        self.gravar()
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        dc.cadastrar("debenture", "AAAA11", dia(20), 2, 1830)
        lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 9100, dia(60), quantidade=10)
        self.assertEqual(valor_rf_por_dia(self.item(), 12, 4)(HOJE - timedelta(days=40)), 0)

    def test_cadastro_recusa_o_que_nao_faz_sentido(self):
        for args in (("ZZZZ99", dia(9), 1, 900), ("AAAA11", dia(9), 0, 900), ("AAAA11", dia(9), 1.5, 900), ("AAAA11", dia(9), 1, 0), ("AAAA11", dia(-1), 1, 900),
                     ("AAAA11", dia(901), 1, 900), ("AAAA11", "", 1, 900)):
            self.assertFalse(dc.cadastrar("debenture", *args)["ok"], args)
        self.assertIsNone(self.item())

    def test_resgate_antecipado_congela_o_valor(self):
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        self.hist["eventos"] += [[dia(30), "Prêmio", 5.0, PAGO], [dia(30), "Resgate Total Antecipado", 917.0, PAGO]]
        self.gravar()
        it = self.item()
        self.assertTrue(it["renda_fixa_detalhe"]["vencido"])
        self.assertEqual((it["data_vencimento"], it["renda_fixa_detalhe"]["mercado"]["juros_rs"], it["renda_fixa_detalhe"]["mercado"]["data_preco"]), (dia(30), 0, dia(31)))
        self.assertIn("foi resgatado", lancamentos.movimentar_renda_fixa(it["id"], "aporte", 900, dia(10), quantidade=1)["erro"])

    def test_isencao_vem_do_cadastro(self):
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        self.assertFalse(self.item()["renda_fixa_detalhe"]["imposto_resgate"]["isento_ir"])
        with db.conectar() as c:
            c.execute("DELETE FROM ativos")
        self.gravar(isenta=True)
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        self.assertTrue(self.item()["renda_fixa_detalhe"]["imposto_resgate"]["isento_ir"])
        b = imposto._bens_renda_fixa(HOJE.year)[0]
        self.assertEqual((b["grupo"], b["codigo"], b["cnpj"]), ("04", "03", "11.111.111/0001-11"))

    def test_grafico_termina_no_valor_de_hoje_e_compra_nao_vira_rentabilidade(self):
        from dados import reconstruir_historico_patrimonio
        from lobos import _posicao_do_dia
        dc.cadastrar("debenture", "AAAA11", dia(60), 10, 9100)
        cart = consolidar_carteira()
        h = reconstruir_historico_patrimonio(cart["itens"], cart["macro"], periodo="3m")
        pontos = [p for p in h["simulacao_retrospectiva"] if p["valor"]]
        self.assertAlmostEqual(pontos[-1]["valor"], cart["resumo"]["total_atual"], places=2)
        antes = _posicao_do_dia(cart["itens"][0])[1][2]
        dc.cadastrar("debenture", "AAAA11", dia(5), 10, 8800)
        self.assertEqual(_posicao_do_dia(self.item())[1][2], antes)

    def test_apagar_compra_de_papel_ja_vendido_e_recusado(self):
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        dc.cadastrar("debenture", "AAAA11", dia(50), 2, 1830)
        lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 4400, dia(5), quantidade=5)
        with db.conectar() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM movimentacoes ORDER BY id")]
        self.assertIn("Apague a venda antes", lancamentos.apagar(ids[0])["erro"])
        self.assertTrue(lancamentos.apagar(ids[2])["ok"] and lancamentos.apagar(ids[0])["ok"])
        self.assertEqual(self.item()["quantidade"], 2)

    def test_dias_sem_nenhum_papel_valem_zero(self):
        from lobos import valor_rf_por_dia
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        dc.cadastrar("debenture", "AAAA11", dia(20), 2, 1830)
        self.assertTrue(lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 9100, dia(60), quantidade=10)["ok"])
        self.assertEqual(valor_rf_por_dia(self.item(), 12, 4)(HOJE - timedelta(days=40)), 0)
        self.assertAlmostEqual(valor_rf_por_dia(self.item(), 12, 4)(HOJE - timedelta(days=80)), 9120, places=1)
        with db.conectar() as c:
            ultima = c.execute("SELECT id FROM movimentacoes WHERE data = ?", (dia(20),)).fetchone()[0]
        self.assertIn("não sobra papel", lancamentos.apagar(ultima)["erro"])
        self.assertEqual(self.item()["quantidade"], 2)

    def test_amortizacao_que_nao_foi_paga_nao_baixa_o_custo(self):
        self.hist["eventos"][2][3] = "NÃO LIQUIDADO"
        self.gravar()
        dc.cadastrar("debenture", "AAAA11", dia(500), 10, 10000)
        mm = self.item()["renda_fixa_detalhe"]["mercado"]
        self.assertEqual((self.item()["investido"], mm["juros_rs"]), (10000, 1200))
        self.assertIn("não confirma o pagamento", mm["avisos"][0])

    def test_emissor_com_nome_de_titulo_isento_nao_ganha_isencao(self):
        self.gravar(emissor="CRI S.A.")
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        self.assertFalse(self.item()["renda_fixa_detalhe"]["imposto_resgate"]["isento_ir"])

    def test_compra_depois_do_resgate_antecipado(self):
        self.hist["eventos"] += [[dia(30), "Resgate Total Antecipado", 917.0, PAGO]]
        self.gravar()
        self.assertIn("resgatado pela empresa", dc.cadastrar("debenture", "AAAA11", dia(10), 1, 900)["erro"])

    def test_sem_historico_e_sem_preco(self):
        dc.cadastrar("debenture", "AAAA11", dia(100), 10, 9100)
        os.remove(os.path.join(debentures._pasta(), "p_AAAA11.json.gz"))
        self.assertEqual(self.item()["valor_atual"], self.item()["renda_fixa_detalhe"]["valor_curva"])   # sem preço nenhum, a taxa contratada
        self.gravar(anbima=test_debentures.anb(pu=890.0, pct_par=97.0))
        os.remove(os.path.join(debentures._pasta(), "p_AAAA11.json.gz"))
        self.assertIn("juros já pagos", self.item()["renda_fixa_detalhe"]["mercado"]["avisos"][0])

    def test_periodo_com_erro_no_snd_nao_derruba_o_resto(self):
        def site(url):
            if "dt_ini=2024" in url:
                raise urllib.error.HTTPError(url, 500, "erro", {}, None)
            return url
        with mock.patch.object(debentures, "_baixar", site), mock.patch.object(debentures, "ler_negocios", lambda u: [u.split("dt_ini=")[1][:4]]):
            self.assertEqual(debentures._negocios("X", "2024-05-02", date(2026, 3, 1)), ["2025", "2026"])
        proibido = urllib.error.HTTPError("u", 403, "não", {}, None)
        with mock.patch.object(debentures, "_baixar", side_effect=proibido) as baixar, self.assertRaises(urllib.error.HTTPError):
            debentures._negocios("X", "2024-05-02", date(2026, 3, 1))
        self.assertEqual(baixar.call_count, 1)


def mes(n):
    """AAAA-MM de n meses atrás."""
    a, m = divmod(HOJE.year * 12 + HOJE.month - 1 - n, 12)
    return f"{a}-{m + 1:02d}"


class TestCriECra(test_etf_e_tesouro.Base):
    COD = "21A0000001"

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"CARTEIRADA_BALCAO_DB_PATH": self.p + ".balcao"})
        env.start()
        self.addCleanup(env.stop)
        credito._MEMO.clear()
        self.addCleanup(credito._MEMO.clear)
        # valor de 1.000 por papel, juro de 10 todo mês; no terceiro mês atrás devolveu 100 do principal
        self.meses = {mes(n): [10.0, 100.0 if n == 3 else 0.0, 900.0 if n <= 3 else 1000.0] for n in range(12, 1, -1)}
        self.papel = {"cod": self.COD, "tipo": "CRI", "isin": "BRX", "nome": "CRI Teste", "securitizadora": "SEC S.A.", "cnpj": "11111111000111", "taxa": "IPCA + 7,5% a.a.",
                      "venc": VENC, "emitida": f"{mes(12)}-01", "ref": mes(2), "valor": 900.0, "situacao": "Adimplente"}
        self.gravar([(dia(3), 880.0)])

    def gravar(self, negocios, **mais):
        c = credito.conectar()
        with c:
            c.execute("DELETE FROM negocio")
            c.executemany("INSERT INTO negocio VALUES (?, ?, 'CRI', 'BRX', 'SEC S.A.', 1, ?, 1, ?, ?, ?, 8.0)", [(self.COD, d, p, p, p, p) for d, p in negocios])
            c.execute("INSERT OR REPLACE INTO papel VALUES (?, ?)", (self.COD, json.dumps({**self.papel, "meses": self.meses, **mais})))
        c.close()
        credito._MEMO.clear()

    def comprar(self, dia_, n=10, valor=10000):
        return dc.cadastrar("credito", self.COD, dia_, n, valor)

    def item(self):
        return next(iter(consolidar_carteira()["itens"]), None)

    def test_preco_do_negocio_com_juros_e_amortizacao_do_informe(self):
        r = self.comprar(f"{mes(6)}-10")
        self.assertTrue(r["ok"], r)
        it = self.item()
        mm = it["renda_fixa_detalhe"]["mercado"]
        self.assertEqual((it["ticker"], it["classe"], it["indexador"], it["taxa_anual"], it["valor_atual"], mm["fonte"]), (self.COD, "renda_fixa", "IPCA", 7.5, 8800, "último negócio"))
        self.assertAlmostEqual(it["investido"], 9000, places=2)     # devolveu 100 de cada 1.000
        self.assertAlmostEqual(mm["juros_rs"], 4 * 10 * 10, places=2)   # do mês seguinte à compra até o último informe: 5, 4, 3 e 2 meses atrás
        self.assertEqual(mm["avisos"], [])
        self.assertTrue(it["renda_fixa_detalhe"]["imposto_resgate"]["isento_ir"])
        b = imposto._bens_renda_fixa(HOJE.year)[0]
        self.assertEqual((b["grupo"], b["codigo"], b["cnpj"]), ("04", "03", "11.111.111/0001-11"))

    def test_sem_negocio_recente_vale_o_informe_e_a_tela_avisa(self):
        self.gravar([(dia(200), 700.0)])
        self.comprar(f"{mes(6)}-10")
        mm = self.item()["renda_fixa_detalhe"]["mercado"]
        self.assertEqual((mm["valor_mercado"], mm["fonte"], mm["data_preco"][:7]), (9000, "informe da CVM", mes(2)))
        self.assertIn("Sem negócio recente", mm["avisos"][0])

    def test_mes_com_erro_de_preenchimento_fica_fora(self):
        self.meses[mes(4)][0] = 5000.0
        self.meses[mes(5)][0] = -3.0
        self.gravar([(dia(3), 880.0)])
        self.comprar(f"{mes(6)}-10")
        mm = self.item()["renda_fixa_detalhe"]["mercado"]
        self.assertAlmostEqual(mm["juros_rs"], 2 * 10 * 10, places=2)
        self.assertIn("parece errado", mm["avisos"][0])

    def test_mes_com_erro_nao_serve_de_preco(self):
        self.meses[mes(2)] = [-3.0, 200.0, 700.0]
        self.gravar([], valor=700.0)
        self.comprar(f"{mes(6)}-10")
        mm = self.item()["renda_fixa_detalhe"]["mercado"]
        self.assertEqual((mm["valor_mercado"], mm["data_preco"][:7]), (9000, mes(3)))

    def test_informe_em_outra_unidade_nao_vira_dinheiro(self):
        self.gravar([(dia(3), 880.0)], valor=9e6)
        self.comprar(f"{mes(6)}-10")
        mm = self.item()["renda_fixa_detalhe"]["mercado"]
        self.assertEqual((mm["juros_rs"], self.item()["investido"], mm["valor_mercado"]), (0, 10000, 8800))
        self.assertIn("não dá para ler", mm["avisos"][0])

    def test_papel_vencido_para_e_continua_com_os_juros(self):
        self.gravar([(dia(3), 880.0)])
        self.comprar(f"{mes(6)}-10")
        juros = self.item()["renda_fixa_detalhe"]["mercado"]["juros_rs"]
        self.gravar([(dia(3), 880.0)], venc=dia(1))
        it = self.item()
        self.assertTrue(it["renda_fixa_detalhe"]["vencido"])
        self.assertEqual((it["renda_fixa_detalhe"]["mercado"]["juros_rs"], it["valor_atual"]), (juros, 8800))
        self.assertIn("venceu", self.comprar(dia(0))["erro"])
        self.meses[mes(1)] = [0.0, 900.0, None]   # o informe do mês em que o papel foi pago vem sem valor
        self.gravar([(dia(3), 880.0)], venc=dia(1), valor=None, ref=mes(1))
        self.assertEqual((self.item()["renda_fixa_detalhe"]["mercado"]["juros_rs"], self.item()["investido"], self.item()["valor_atual"]), (juros, 9000, 8800))

    def test_pagamentos_antigos_sobrevivem_a_virada_do_ano(self):
        self.comprar(f"{mes(11)}-10")
        antes = self.item()["renda_fixa_detalhe"]["mercado"]["juros_rs"]
        novo = {self.COD: {**self.papel, "meses": {m: v for m, v in self.meses.items() if m >= mes(4)}}}
        with mock.patch.object(credito, "_informes", return_value=novo), mock.patch.object(credito, "_dias_faltantes", return_value=[]):
            credito._coletar()
        self.assertEqual(credito._ESTADO["erro"], "")
        self.assertEqual(self.item()["renda_fixa_detalhe"]["mercado"]["juros_rs"], antes)

    def test_compra_anterior_ao_que_a_cvm_tem_avisa(self):
        self.gravar([(dia(3), 880.0)], emitida="2015-01-02")
        self.comprar("2016-05-10")
        self.assertIn("começam em", self.item()["renda_fixa_detalhe"]["mercado"]["avisos"][0])

    def test_venda_e_recusas(self):
        for args in (("credito", "NAOEXISTE1", dia(9), 1, 900), ("credito", self.COD, f"{mes(13)}-01", 1, 900), ("credito", self.COD, dia(9), 0, 900)):
            self.assertFalse(dc.cadastrar(*args)["ok"], args)
        self.comprar(dia(20), 10, 8900)
        r = lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 3520, dia(1), quantidade=4)
        self.assertEqual((r["ok"], r["aplicado"]), (True, 5340))
        self.assertTrue(lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 5280, dia(1), total=True)["zerou"])

    def test_taxa_do_texto(self):
        self.assertEqual([dc._taxa_do_texto(*x) for x in (("100% DI + 1,3%", "CDI"), ("110% do CDI", "CDI"), ("11.50% a.a. + IPCA", "IPCA"), ("IPCA+ 3,4465% a.a", "IPCA"), (None, ""))],
                         [1.3, 110, 11.5, 3.4465, 0])

    def test_so_baixa_a_base_de_quem_ja_aceitou(self):
        self.comprar(dia(20), 10, 8900)
        with mock.patch.object(credito, "iniciar") as ini:
            with mock.patch.object(credito, "estado", return_value={"aceito": False}):
                dc.sincronizar()
            ini.assert_not_called()
            dc.sincronizar()
            ini.assert_called_once()


class TestEncerradasNaDeclaracao(Base):
    def bens(self, ano):
        return [(b["ticker"], b["situacao_anterior"], b["situacao_atual"], b["discriminacao"]) for b in imposto._bens_renda_fixa(ano)]

    def cdb(self, valor=10000):
        aid = self.ativo("CDB-X", "renda_fixa", 1, valor, indexador="PRE", taxa=10, aplicacao="2024-03-10")
        return aid

    def test_cdb_resgatado_por_inteiro_mostra_o_saldo_anterior(self):
        aid = self.cdb()
        lancamentos.movimentar_renda_fixa(aid, "aporte", 2000, "2025-02-01")
        r = lancamentos.movimentar_renda_fixa(aid, "resgate", 13000, "2025-08-01", total=True)
        self.assertTrue(r["zerou"])
        self.assertEqual([x[:3] for x in self.bens(2024)], [("CDB-X", 0, 10000)])
        (_, antes, depois, texto), = self.bens(2025)
        self.assertEqual((antes, depois), (10000, 0))
        self.assertIn("Resgatado por inteiro em 01/08/2025", texto)
        self.assertEqual(self.bens(2026), [])

    def test_mesmo_codigo_aplicado_de_novo_nao_mistura(self):
        lancamentos.movimentar_renda_fixa(self.cdb(), "resgate", 11000, "2025-08-01", total=True)
        aid = self.ativo("CDB-X", "renda_fixa", 1, 3000, indexador="PRE", taxa=10, aplicacao="2025-09-01")
        lancamentos.movimentar_renda_fixa(aid, "aporte", 500, "2025-10-01")
        self.assertEqual(sorted(x[1:3] for x in self.bens(2025)), [(0, 3500), (10000, 0)])

    def test_desfazer_resgate_com_o_mesmo_codigo_ja_aplicado_de_novo(self):
        lancamentos.movimentar_renda_fixa(self.cdb(), "resgate", 11000, "2025-08-01", total=True)
        self.ativo("CDB-X", "renda_fixa", 1, 3000, indexador="PRE", taxa=10, aplicacao="2025-09-01")
        with db.conectar() as c:
            mid = c.execute("SELECT MAX(id) FROM movimentacoes").fetchone()[0]
        self.assertIn("já foi aplicado de novo", lancamentos.apagar(mid)["erro"])
        self.assertEqual(sorted(x[1:3] for x in self.bens(2025)), [(0, 3000), (10000, 0)])
        lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 3100, "2025-11-01", total=True)
        self.assertIn("já foi aplicado de novo", lancamentos.apagar(mid)["erro"])
        self.assertTrue(lancamentos.apagar(mid + 1)["ok"])
        self.assertEqual(self.item()["investido"], 3000)

    def test_lancamento_de_aplicacao_encerrada_nao_se_apaga(self):
        aid = self.cdb()
        lancamentos.movimentar_renda_fixa(aid, "aporte", 2000, "2024-06-01")
        lancamentos.movimentar_renda_fixa(aid, "resgate", 13000, "2025-08-01", total=True)
        with db.conectar() as c:
            aporte = c.execute("SELECT id FROM movimentacoes WHERE tipo = 'aporte'").fetchone()[0]
        self.assertIn("já encerrada", lancamentos.apagar(aporte)["erro"])
        self.assertEqual([x[1:3] for x in self.bens(2025)], [(12000, 0)])

    def test_apagar_o_resgate_total_traz_a_aplicacao_de_volta(self):
        lancamentos.movimentar_renda_fixa(self.cdb(), "resgate", 11000, "2025-08-01", total=True)
        with db.conectar() as c:
            mid = c.execute("SELECT MAX(id) FROM movimentacoes").fetchone()[0]
        self.assertTrue(lancamentos.apagar(mid)["ok"])
        self.assertEqual((self.item()["ticker"], self.item()["investido"]), ("CDB-X", 10000))
        self.assertEqual([x[:3] for x in self.bens(2025)], [("CDB-X", 10000, 10000)])

    def test_debenture_vendida_e_custo_sem_o_principal_devolvido(self):
        ano = HOJE.year
        self.hist["eventos"] = [[f"{ano - 1}-06-15", "Amortização", 100.0, PAGO]]
        self.hist["pu"] = [[f"{ano - 1}-06-15", 900.0, 0.0, 900.0, True]]
        self.gravar(emitida=f"{ano - 2}-01-02")
        dc.cadastrar("debenture", "AAAA11", f"{ano - 2}-03-10", 10, 10000)
        lancamentos.movimentar_renda_fixa(self.item()["id"], "resgate", 9000, f"{ano}-01-05", total=True)
        self.assertEqual([x[1:3] for x in self.bens(ano - 2)], [(0, 10000)])
        self.assertEqual([x[1:3] for x in self.bens(ano - 1)], [(10000, 9000)])
        self.assertEqual([x[1:3] for x in self.bens(ano)], [(9000, 0)])
