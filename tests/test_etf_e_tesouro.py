"""ETF com classe própria e Tesouro a mercado, conferidos como o investidor confere: o valor certo foi calculado à mão
(R$ aplicados ÷ PU de compra do dia × PU de resgate de hoje) e não pelo que o código já fazia."""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

raiz = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(raiz), str(raiz / "src")]

import db  # noqa: E402

CAB = "Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;PU Compra Manha;PU Venda Manha;PU Base Manha\n"
# planilha pequena no formato do Tesouro Transparente (vírgula decimal, data dd/mm/aaaa, linhas fora de ordem)
CSV = CAB + "\n".join([
    "Tesouro IPCA+;15/05/2035;18/12/2026;7,42;7,54;2640,67;2613,47;2613,47",
    "Tesouro IPCA+;15/05/2035;02/06/2025;7,16;7,28;2279,12;2253,15;2253,15",
    "Tesouro IPCA+;15/05/2035;03/11/2025;7,48;7,60;2306,35;2281,37;2281,37",
    "Tesouro IPCA+ com Juros Semestrais;15/05/2035;18/12/2026;7,30;7,42;4300,00;4280,00;4280,00",
    "Tesouro IPCA+ com Juros Semestrais;15/05/2035;02/06/2025;7,00;7,12;4100,00;4080,00;4080,00",
    "Tesouro Selic;01/03/2029;02/06/2025;0,10;0,11;16609,84;16594,54;16594,54",
    "Tesouro Selic;01/03/2029;18/12/2026;0,05;0,06;20529,33;20514,34;20514,34",
    "Tesouro Prefixado;01/01/2024;02/01/2023;12,00;12,10;900,00;899,00;899,00",
]) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.p = str(Path(pasta.name) / "t.db")
        env = mock.patch.dict(os.environ, {"CARTEIRADA_DB_PATH": self.p, "CARTEIRADA_BOLSA_DB_PATH": str(Path(pasta.name) / "b.db"),
                                           "CARTEIRADA_CACHE_VIVO_DIR": str(Path(pasta.name) / "vivo")})
        env.start()
        self.addCleanup(env.stop)
        db.init_db(popular_exemplos=False)
        rede_fora = mock.patch("urllib.request.urlopen", side_effect=OSError("sem rede no teste"))
        rede_fora.start()
        self.addCleanup(rede_fora.stop)

    def catalogo(self, tk, classe, nome=""):
        with db.conectar() as c:
            c.execute("INSERT OR REPLACE INTO mercado_ativos (ticker, classe, nome_comercial, setor, status_negociacao, primeira_coleta_em, "
                      "atualizado_em) VALUES (?, ?, ?, 'Geral', 'ATIVO', '2025-01-01', '2025-01-01')", (tk, classe, nome or tk))

    def ativo(self, tk, classe, q, pm, nome=None, **rf):
        with db.conectar() as c:
            c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, indexador, taxa_anual, exemplo, criado_em, "
                      "data_aplicacao, data_vencimento) VALUES (?, ?, ?, 'Geral', ?, ?, ?, ?, 0, ?, ?, ?)",
                      (tk, nome or tk, classe, q, pm, rf.get("indexador", ""), rf.get("taxa", 0), db.agora_iso(),
                       rf.get("aplicacao", ""), rf.get("vencimento", "")))
            return c.execute("SELECT id FROM ativos WHERE ticker = ?", (tk,)).fetchone()[0]


class TestEtfClassePropria(Base):
    def test_extrato_importado_poe_etf_na_classe_etfs_e_a_meta_enxerga(self):
        self.catalogo("BOVA11", "etf", "iShares Ibovespa Fundo de Indice")
        self.catalogo("IVVB11", "etf", "iShares S&P 500 Fundo de Indice - Investimento no Exterior")
        self.catalogo("B5P211", "etf", "IT Now IMA-B5 P2 Fundo de Indice")
        self.catalogo("PETR4", "acao_br", "Petrobras")
        with db.conectar() as c:
            for tk, q, px in (("BOVA11", 100, 120.0), ("IVVB11", 50, 300.0), ("B5P211", 100, 100.0), ("PETR4", 300, 35.0)):
                c.execute("INSERT INTO movimentacoes (ticker, data, tipo, quantidade, preco_unitario, valor_total, moeda, observacao, criado_em) "
                          "VALUES (?, '2025-03-10', 'compra', ?, ?, ?, 'BRL', '', '2025-03-10')", (tk, q, px, q * px))
        import extrato_b3
        extrato_b3.montar_carteira_do_livro()
        with db.conectar() as c:
            classes = dict(c.execute("SELECT ticker, classe FROM ativos").fetchall())
        self.assertEqual(classes, {"BOVA11": "etf", "IVVB11": "etf", "B5P211": "etf", "PETR4": "acao_br"})
        import carteira_avancada as ca
        ca.definir_ideal_classes({"acao_br": 30, "etf": 70})
        al = {a["classe"]: a for a in ca.visao_avancada()["alocacao"]}
        # ETFs: 12.000 + 15.000 + 10.000 = 37.000 de 47.500 (sem cotação no teste, vale o preço médio)
        self.assertAlmostEqual(al["etf"]["valor"], 37000.0)
        self.assertAlmostEqual(al["etf"]["atual_pct"], 77.89, places=2)
        self.assertEqual(al["etf"]["ideal_pct"], 70.0)
        self.assertAlmostEqual(al["acao_br"]["atual_pct"], 22.11, places=2)

    def test_risco_conta_o_que_o_etf_carrega(self):
        self.catalogo("BOVA11", "etf", "iShares Ibovespa Fundo de Indice")
        self.catalogo("IVVB11", "etf", "iShares S&P 500 - Investimento no Exterior")
        self.catalogo("B5P211", "etf", "IT Now IMA-B5 P2 Fundo de Indice")
        for tk, nome in (("BOVA11", "iShares Ibovespa Fundo de Indice"), ("IVVB11", "iShares S&P 500 - Investimento no Exterior"),
                         ("B5P211", "IT Now IMA-B5 P2 Fundo de Indice")):
            self.ativo(tk, "etf", 100, 100.0, nome=nome)
        self.ativo("HASH11", "etf", 100, 100.0, nome="HASH11")   # sem nome: o código basta
        from lobos import consolidar_carteira
        cart = consolidar_carteira()
        risco = {i["ticker"]: i["classe_risco"] for i in cart["itens"]}
        self.assertEqual(risco, {"BOVA11": "acao_br", "IVVB11": "exterior", "B5P211": "renda_fixa", "HASH11": "cripto"})
        # cripto entra na camada de renda variável, como a cripto comprada direto
        self.assertEqual(cart["markowitz"]["exposicao"], {"renda_variavel": 20000.0, "renda_fixa": 10000.0, "exterior": 10000.0})

    def test_etf_tem_cotacao_da_b3(self):
        from coletor import _eh_ativo_b3
        self.assertTrue(_eh_ativo_b3("BOVA11", "etf"))

    def test_lancamento_manual_usa_a_mesma_regra(self):
        self.catalogo("SMAL11", "etf", "iShares Small Cap")
        import lancamentos
        with db.conectar() as c:
            self.assertEqual(lancamentos._classificar(c, "SMAL11")[1], "etf")

    def test_banco_antigo_migra_uma_vez_e_depois_respeita_a_escolha(self):
        from classes_carteira import reclassificar_etfs
        with db.conectar() as c:
            c.execute("DELETE FROM config WHERE chave = 'etf_classe_propria'")
        self.catalogo("BOVA11", "etf")
        self.catalogo("IVVB11", "etf")
        self.ativo("BOVA11", "acao_br", 10, 100.0)
        self.ativo("IVVB11", "exterior", 10, 100.0)
        import carteira_avancada as ca
        ca.definir_ideal_classes({"acao_br": 70, "exterior": 30})
        self.assertEqual(reclassificar_etfs(), 2)
        with db.conectar() as c:
            self.assertEqual(dict(c.execute("SELECT ticker, classe FROM ativos").fetchall()), {"BOVA11": "etf", "IVVB11": "etf"})
            c.execute("UPDATE ativos SET classe = 'acao_br' WHERE ticker = 'BOVA11'")   # a pessoa quis assim
        self.assertEqual(reclassificar_etfs(), 0)
        with db.conectar() as c:
            self.assertEqual(c.execute("SELECT classe FROM ativos WHERE ticker = 'BOVA11'").fetchone()[0], "acao_br")
        self.assertEqual(len(ca.visao_avancada()["avisos_ideal"]), 1)   # a meta de Exterior era de quando os ETFs moravam ali
        ca.definir_ideal_classes({"acao_br": 50, "etf": 30, "exterior": 20})
        self.assertEqual(ca.visao_avancada()["avisos_ideal"], [])

    def test_catalogo_vazio_espera_para_migrar(self):
        from classes_carteira import reclassificar_etfs
        with db.conectar() as c:
            c.execute("DELETE FROM config WHERE chave = 'etf_classe_propria'")
        self.ativo("BOVA11", "acao_br", 10, 100.0)
        self.assertEqual(reclassificar_etfs(), 0)
        self.catalogo("BOVA11", "etf")
        self.assertEqual(reclassificar_etfs(), 1)


class TestTesouroAMercado(Base):
    def setUp(self):
        super().setUp()
        import tesouro
        self.t = tesouro
        tesouro.gravar_csv(CSV)

    def mercado(self, tk):
        from lobos import consolidar_carteira
        it = next(i for i in consolidar_carteira()["itens"] if i["ticker"] == tk)
        return it, it["renda_fixa_detalhe"]

    def test_ipca_com_aporte_vale_o_preco_de_resgate(self):
        aid = self.ativo("TESOURO-IPCA35", "renda_fixa", 1, 8000, nome="Tesouro IPCA+ 2035", indexador="IPCA", taxa=7.16,
                         aplicacao="2025-06-02", vencimento="2035-05-15")
        import lancamentos
        lancamentos.movimentar_renda_fixa(aid, "aporte", 2000, "2025-11-03")
        it, rf = self.mercado("TESOURO-IPCA35")
        titulos = 8000 / 2279.12 + 2000 / 2306.35           # à mão: R$ ÷ PU de compra de cada dia
        self.assertAlmostEqual(rf["mercado"]["titulos"], round(titulos, 4), places=4)
        self.assertAlmostEqual(it["valor_atual"], round(titulos * 2613.47, 2), places=2)   # × PU de resgate de hoje
        self.assertEqual(rf["mercado"]["titulo"], "Tesouro IPCA+ 15/05/2035")
        self.assertEqual(rf["mercado"]["taxa_mercado_aa"], 7.54)
        self.assertNotEqual(it["valor_atual"], rf["valor_curva"])   # a curva continua no detalhe

    def test_resgate_sai_pelo_preco_de_venda_do_dia(self):
        aid = self.ativo("TESOURO-SELIC29", "renda_fixa", 1, 15000, nome="Tesouro Selic 2029", indexador="SELIC", taxa=0.1,
                         aplicacao="2025-06-02", vencimento="2029-03-01")
        import lancamentos
        lancamentos.movimentar_renda_fixa(aid, "resgate", 5000, "2026-12-18")
        it, rf = self.mercado("TESOURO-SELIC29")
        # o resgate de R$ 5.000 baixa o aplicado para 10.000; a aplicação inicial continua sendo 15.000
        titulos = 15000 / 16609.84 - 5000 / 20514.34
        self.assertAlmostEqual(it["valor_atual"], round(titulos * 20514.34, 2), places=2)

    def test_juros_semestrais_pelo_nome_e_vencimento_pelo_ano(self):
        self.ativo("NTNB35", "renda_fixa", 1, 4100, nome="Tesouro IPCA+ com Juros Semestrais 2035", indexador="IPCA", taxa=7,
                   aplicacao="2025-06-02", vencimento="2035-01-01")   # vencimento digitado aproximado
        it, rf = self.mercado("NTNB35")
        self.assertEqual(rf["mercado"]["titulo"], "Tesouro IPCA+ com Juros Semestrais 15/05/2035")
        self.assertAlmostEqual(it["valor_atual"], 4280.00, places=2)   # 1 título comprado a 4.100, resgate hoje 4.280

    def test_sem_data_fica_na_curva_e_diz_o_que_falta(self):
        self.ativo("TESOURO-X", "renda_fixa", 1, 5000, nome="Tesouro IPCA+ 2035", indexador="IPCA", taxa=7)
        it, rf = self.mercado("TESOURO-X")
        self.assertEqual(it["valor_atual"], rf["valor_curva"])
        self.assertIn("data da aplicação", rf["mercado"]["motivo"])

    def test_cdb_nao_tem_marcacao_a_mercado(self):
        self.ativo("CDB-X", "renda_fixa", 1, 10000, nome="CDB Banco X", indexador="CDI", taxa=100, aplicacao="2025-06-02")
        it, rf = self.mercado("CDB-X")
        self.assertNotIn("mercado", rf)
        self.assertEqual(it["valor_atual"], rf["valor_curva"])

    def test_titulo_escolhido_na_lista_nao_depende_do_nome(self):
        aid = self.ativo("X", "renda_fixa", 1, 4100, nome="aposentadoria", indexador="IPCA", taxa=7, aplicacao="2025-06-02", vencimento="2035-05-15")
        with db.conectar() as c:
            c.execute("UPDATE ativos SET titulo = 'tesouro:IPCAJ-20350515' WHERE id = ?", (aid,))
        it, _ = self.mercado("X")
        self.assertAlmostEqual(it["valor_atual"], 4280.00, places=2)

    def test_juros_pagos_entram_no_resultado_e_nao_no_saldo(self):
        self.ativo("NTNB35", "renda_fixa", 1, 8200, nome="Tesouro IPCA+ com Juros Semestrais 2035", indexador="IPCA", taxa=7,
                   aplicacao="2025-06-02", vencimento="2035-05-15")   # 2 títulos
        niveis = {"2000-06": 1.0, "2025-10": 4.5, "2026-04": 4.6, "2026-10": 4.7}
        with mock.patch("titulos_publicos._niveis", return_value=niveis):
            it, rf = self.mercado("NTNB35")
            from lobos import consolidar_carteira
            resumo = consolidar_carteira()["resumo"]
            import carteira_avancada
            classe = next(c for c in carteira_avancada.visao_avancada()["classes"] if c["classe"] == "renda_fixa")
        juros = 2 * 0.0295630141 * (4500 + 4600 + 4700)   # 15/11/2025, 15/05/2026 e 15/11/2026: 6% ao ano sobre o valor corrigido
        self.assertAlmostEqual(rf["mercado"]["juros_rs"], juros, places=1)
        self.assertAlmostEqual(it["valor_atual"], 8560.0, places=2)
        self.assertAlmostEqual(it["lucro_rs"], 360 + juros, places=1)
        self.assertAlmostEqual(resumo["lucro_rs"], it["lucro_rs"], places=2)
        self.assertAlmostEqual(classe["resultado_pct"], it["lucro_pct"], places=2)

    def test_aporte_antigo_lancado_depois_nao_vira_rentabilidade_e_juros_nao_contam_duas_vezes(self):
        from carteira_avancada import _retorno_do_dia
        from lobos import _posicao_do_dia
        import lancamentos
        k = "Tesouro Prefixado com Juros Semestrais;01/01/2031;"
        self.t.gravar_csv(CSV + "".join(f"{k}{d};13,00;13,10;{c};{v};{v}\n" for d, c, v in (
            ("30/06/2026", "1000,00", "998,00"), ("01/07/2026", "952,00", "950,00"), ("18/12/2026", "1000,00", "998,00"))))
        a = {"classe": "renda_fixa", "titulo": "tesouro:PREJ-20310101", "data_vencimento": "2031-01-01"}
        conta = self.t.avaliador(a, [("2026-06-30", 1000.0)])
        antes, no_dia = conta(date(2026, 6, 30)), conta(date(2026, 7, 1))
        self.assertEqual((antes["juros_rs"], no_dia["juros_rs"]), (0, 48.81))
        self.assertAlmostEqual(no_dia["cota"] / antes["cota"], (950 + 48.8088) / 998, places=6)
        with db.conectar() as c:
            c.execute("DELETE FROM tesouro_precos WHERE data > '2026-06-30' AND tipo = 'Tesouro Prefixado com Juros Semestrais'")
        self.assertEqual(self.t.avaliador(a, [("2026-06-30", 1000.0)])(date(2026, 7, 1))["juros_rs"], 0)   # preço da véspera ainda tem os juros
        self.t.gravar_csv(CSV + "".join(f"{k}{d};13,00;13,10;{c};{v};{v}\n" for d, c, v in (
            ("30/06/2026", "1000,00", "998,00"), ("01/07/2026", "952,00", "950,00"), ("18/12/2026", "1000,00", "998,00"))))
        aid = self.ativo("PREJ31", "renda_fixa", 1, 1000, nome="Tesouro Prefixado com Juros Semestrais 2031", indexador="PRE", taxa=13,
                         aplicacao="2026-07-02", vencimento="2031-01-01")
        x = dict([_posicao_do_dia(self.mercado("PREJ31")[0])])
        lancamentos.movimentar_renda_fixa(aid, "aporte", 1000, "2026-06-30")
        self.assertAlmostEqual(_retorno_do_dia(x, dict([_posicao_do_dia(self.mercado("PREJ31")[0])])), 0, places=9)

    def test_peso_do_titulo_na_rentabilidade_e_o_saldo(self):
        from carteira_avancada import _retorno_do_dia
        antes = {"T@titulos": [1, 950.0, 1400.0], "PETR4": [10, 950.0]}
        self.assertAlmostEqual(_retorno_do_dia(antes, {"T@titulos": [1, 950.0, 1400.0], "PETR4": [10, 1045.0]}), 0.05)
        self.assertAlmostEqual(_retorno_do_dia(antes, {"T@titulos": [1, 900.0, 1400.0 * 1.01], "PETR4": [10, 950.0]}), 0.005)   # pagou juros

    def test_sem_a_inflacao_do_mes_a_tela_diz_o_que_falta(self):
        self.ativo("NTNB35", "renda_fixa", 1, 4100, nome="Tesouro IPCA+ com Juros Semestrais 2035", indexador="IPCA", taxa=7,
                   aplicacao="2025-06-02", vencimento="2035-05-15")
        with mock.patch("titulos_publicos._niveis", return_value={}):
            _, rf = self.mercado("NTNB35")
        self.assertIn("15/11/2025", rf["mercado"]["juros_aviso"])

    def test_vencido_fica_no_ultimo_preco_e_para_de_render(self):
        a = {"classe": "renda_fixa", "nome": "Tesouro Prefixado 2026", "indexador": "PRE", "data_vencimento": "2026-01-01"}
        self.t.gravar_csv(CSV + "Tesouro Prefixado;01/01/2026;02/01/2025;14,00;14,10;875,00;874,00;874,00\n"
                                "Tesouro Prefixado;01/01/2026;30/12/2025;14,94;15,06;999,44;998,88;998,88\n")
        r = self.t.valor_a_mercado(a, [("2025-01-02", 8750.0)], hoje=date(2026, 12, 20))
        self.assertEqual((r["valor_mercado"], r["vencido"]), (9988.8, True))
        from renda_fixa import avaliar_renda_fixa
        no_dia, depois = (avaliar_renda_fixa(1000, "PRE", 12, 12, 4, "2023-01-02", "2025-01-01", data_ref=d)
                          for d in (date(2025, 1, 1), date(2026, 12, 23)))
        self.assertEqual(no_dia["valor_curva"], depois["valor_curva"])

    def test_grafico_do_patrimonio_termina_no_valor_de_hoje(self):
        aid = self.ativo("TESOURO-IPCA35", "renda_fixa", 1, 8000, nome="Tesouro IPCA+ 2035", indexador="IPCA", taxa=7.16,
                         aplicacao="2025-06-02", vencimento="2035-05-15")
        import lancamentos
        from dados import reconstruir_historico_patrimonio
        from lobos import consolidar_carteira
        lancamentos.movimentar_renda_fixa(aid, "aporte", 2000, "2025-11-03")
        cart = consolidar_carteira()
        pontos = reconstruir_historico_patrimonio(cart["itens"], cart["macro"], "1y")["simulacao_retrospectiva"]
        self.assertEqual(pontos[-1]["valor"], cart["resumo"]["total_atual"])

    def test_aplicar_mais_nao_vira_rentabilidade(self):
        from carteira_avancada import _retorno_do_dia
        from lobos import _posicao_do_dia
        aid = self.ativo("TESOURO-IPCA35", "renda_fixa", 1, 8000, nome="Tesouro IPCA+ 2035", indexador="IPCA", taxa=7.16,
                         aplicacao="2025-06-02", vencimento="2035-05-15")
        antes = dict([_posicao_do_dia(self.mercado("TESOURO-IPCA35")[0])])
        import lancamentos
        lancamentos.movimentar_renda_fixa(aid, "aporte", 8000, "2026-12-18")
        depois = dict([_posicao_do_dia(self.mercado("TESOURO-IPCA35")[0])])
        self.assertAlmostEqual(_retorno_do_dia(antes, depois), 0, places=5)
        aid = self.ativo("POUCO", "renda_fixa", 1, 26.41, nome="Tesouro IPCA+ 2035", indexador="IPCA", taxa=7.42, aplicacao="2026-12-18", vencimento="2035-05-15")
        antes = dict([_posicao_do_dia(self.mercado("POUCO")[0])])
        lancamentos.movimentar_renda_fixa(aid, "aporte", 26.41, "2026-12-19")
        self.assertAlmostEqual(_retorno_do_dia(antes, dict([_posicao_do_dia(self.mercado("POUCO")[0])])), 0, places=9)
        cdb = self.ativo("CDB-X", "renda_fixa", 1, 26.41, nome="CDB Banco X", indexador="PRE", taxa=12, aplicacao="2025-01-02")
        antes = dict([_posicao_do_dia(self.mercado("CDB-X")[0])])
        lancamentos.movimentar_renda_fixa(cdb, "aporte", 26.41, "2026-06-01")   # sem preço de mercado: conta pela curva
        depois = dict([_posicao_do_dia(self.mercado("CDB-X")[0])])
        self.assertAlmostEqual(_retorno_do_dia(antes, depois), 0, places=9)

    def test_cadastrar_pela_lista_somar_e_resgatar_tudo(self):
        serie = {("Tesouro IPCA+", "2035-05-15"): [("2025-06-02", 7.16, 7.28, 2279.12, 2253.15), ("2025-11-03", 7.48, 7.60, 2306.35, 2281.37),
                                                    ("2026-12-18", 7.42, 7.54, 2640.67, 2613.47)]}
        import lancamentos
        with mock.patch("titulos_publicos._precos", return_value=serie):
            for id_, dia, valor, erro in (("IPCA-20350515", "2024-01-02", 1000, "não estava à venda"), ("IPCA-20350515", "", 1000, "Informe a data"),
                                          ("IPCA-20350515", "2999-01-01", 1000, "futuro"), ("IPCA-20350515", "2025-06-02", "nan", "quanto você aplicou"),
                                          ("IPCA-20350515", "2025-06-02", 0, "quanto você aplicou"), ("XX", "2025-06-02", 1000, "da lista"),
                                          ("SELIC-20310301", "2025-06-02", 1000, "não mandou os preços")):
                r = self.t.cadastrar(id_, dia, valor)
                self.assertFalse(r["ok"])
                self.assertIn(erro, r["erro"])
            r = self.t.cadastrar("IPCA-20350515", "2025-11-04", 2000)
            self.assertEqual((r["ticker"], r["titulos"], r["taxa_texto"]), ("IPCA-2035", 0.8672, "IPCA + 7,48%"))
            self.assertTrue(self.t.cadastrar("IPCA-20350515", "2025-06-02", 8000)["somou_titulo"])   # aplicação mais antiga, lançada depois
        it, rf = self.mercado("IPCA-2035")
        self.assertEqual((it["investido"], rf["mercado"]["titulos"]), (10000.0, round(2000 / 2306.35 + 8000 / 2279.12, 4)))
        self.assertFalse(lancamentos.movimentar_renda_fixa(it["id"], "resgate", 11460, "2026-12-18")["ok"])
        self.assertTrue(lancamentos.movimentar_renda_fixa(it["id"], "resgate", 11460, "2026-12-18", total=True)["zerou"])
        with db.conectar() as c:   # o mesmo título de novo, tempos depois: os lançamentos antigos não podem entrar na conta
            c.execute("UPDATE movimentacoes SET criado_em = '2999-01-01'")   # nem no mesmo segundo
        with mock.patch("titulos_publicos._precos", return_value=serie):
            self.t.cadastrar("IPCA-20350515", "2026-12-18", 2640.67)
        self.assertEqual(self.mercado("IPCA-2035")[1]["mercado"]["titulos"], 1.0)

    def test_cadastrar_soma_no_que_foi_cadastrado_pelo_nome_e_recusa_dia_sem_venda(self):
        self.ativo("MEU-IPCA", "renda_fixa", 1, 8000, nome="Tesouro IPCA+", indexador="IPCA", taxa=7.16, aplicacao="2025-06-02", vencimento="15/05/2035")
        self.assertIn("venceu em 01/01/2026", self.t.cadastrar("PRE-20260101", "2026-01-02", 500)["erro"])
        serie = {("Tesouro IPCA+", "2035-05-15"): [("2025-11-03", 7.48, 7.60, 2306.35, 2281.37), ("2025-11-04", None, 7.60, None, 2281.90)]}
        with mock.patch("titulos_publicos._precos", return_value=serie):
            self.assertIn("não estava à venda", self.t.cadastrar("IPCA-20350515", "2025-11-04", 2000)["erro"])
            self.assertEqual(self.t.cadastrar("IPCA-20350515", "2025-11-03", 2000)["ticker"], "MEU-IPCA")
        serie[("Tesouro IPCA+", "2035-05-15")].pop()   # dia suspenso some da série: usa o anterior e devolve de que dia é o preço
        with mock.patch("titulos_publicos._precos", return_value=serie):
            self.assertEqual(self.t.cadastrar("IPCA-20350515", "2025-11-04", 2000)["dia_preco"], "2025-11-03")

    def test_aplicacao_de_verdade_nao_entra_na_posicao_de_exemplo(self):
        aid = self.ativo("TESOURO-IPCA35", "renda_fixa", 1, 8000, nome="Tesouro IPCA+ 2035", indexador="IPCA", taxa=7.16, aplicacao="2025-06-02", vencimento="2035-05-15")
        with db.conectar() as c:
            c.execute("UPDATE ativos SET exemplo = 1 WHERE id = ?", (aid,))
        with mock.patch("titulos_publicos._precos", return_value={("Tesouro IPCA+", "2035-05-15"): [("2025-11-03", 7.48, 7.60, 2306.35, 2281.37)]}):
            self.assertEqual(self.t.cadastrar("IPCA-20350515", "2025-11-03", 1000)["ticker"], "IPCA-2035")
        with db.conectar() as c:
            c.execute("DELETE FROM ativos WHERE exemplo = 1")
        self.assertEqual(self.mercado("IPCA-2035")[0]["investido"], 1000)

    def test_cdb_vencido_com_data_escrita_no_formato_brasileiro_tem_imposto(self):
        aid = self.ativo("CDB-V", "renda_fixa", 1, 1000, nome="CDB Banco X", indexador="PRE", taxa=12, aplicacao="02/01/2023", vencimento="01/01/2025")
        it, rf = self.mercado("CDB-V")
        self.assertEqual(rf["imposto_resgate"]["iof_rs"], 0)
        from lobos import valor_rf_por_dia
        self.assertEqual(valor_rf_por_dia(it, 12.0, 4.5)(date.today()), it["valor_atual"])   # o gráfico também entende a data
        import lancamentos
        self.assertIn("venceu em 01/01/2025", lancamentos.movimentar_renda_fixa(aid, "aporte", 500, "2025-01-01")["erro"])
        self.assertEqual(rf["imposto_resgate"]["aliquota_ir_pct"], 15.0)
        import carteira_avancada
        p = carteira_avancada.visao_avancada()["classes"][0]["posicoes"][0]
        self.assertEqual((p["data_aplicacao"], p["data_vencimento"]), ("2023-01-02", "2025-01-01"))

    def test_tesouro_antigo_sem_vencimento_usa_o_do_titulo_reconhecido(self):
        aid = self.ativo("LTN24", "renda_fixa", 1, 900, nome="Tesouro Prefixado 2024", indexador="PRE", taxa=12, aplicacao="2023-01-02")
        it, rf = self.mercado("LTN24")
        self.assertEqual((it["data_vencimento"], rf["vencido"]), ("2024-01-01", True))
        self.assertAlmostEqual(it["valor_atual"], 1006.19, places=2)
        import lancamentos
        self.assertIn("venceu", lancamentos.movimentar_renda_fixa(aid, "aporte", 100, "2025-01-02")["erro"])
        with db.conectar() as c:   # data digitada errada: vale a oficial
            c.execute("UPDATE ativos SET data_vencimento = '2024-12-31' WHERE id = ?", (aid,))
        self.assertIn("venceu em 01/01/2024", lancamentos.movimentar_renda_fixa(aid, "aporte", 100, "2024-06-03")["erro"])

    def test_titulo_vencido_nao_inventa_preco(self):
        r = self.t.valor_a_mercado({"classe": "renda_fixa", "nome": "Tesouro Prefixado 2024", "indexador": "PRE",
                                    "data_vencimento": "2024-01-01"}, [("2023-01-02", 900.0)], hoje=date(2026, 12, 20))
        self.assertIn("venceu", r["motivo"])

    def test_so_baixa_quando_ha_tesouro_na_carteira(self):
        with db.conectar() as c:
            c.execute("DELETE FROM ativos")
        self.assertEqual(self.t.sincronizar()["pulado"], "sem Tesouro na carteira")


class TestCurvaPorAporte(Base):
    def test_aporte_rende_so_desde_o_dia_em_que_entrou(self):
        aid = self.ativo("PRE-X", "renda_fixa", 1, 10000, nome="CDB Prefixado", indexador="PRE", taxa=12.0, aplicacao="2025-01-02")
        import lancamentos
        from renda_fixa import avaliar_renda_fixa
        lancamentos.movimentar_renda_fixa(aid, "aporte", 10000, "2026-12-01")
        from lobos import consolidar_carteira
        it = next(i for i in consolidar_carteira()["itens"] if i["ticker"] == "PRE-X")
        um = avaliar_renda_fixa(10000, "PRE", 12.0, 12.0, 4.5, data_aplicacao="2025-01-02")["valor_curva"]
        dois = avaliar_renda_fixa(10000, "PRE", 12.0, 12.0, 4.5, data_aplicacao="2026-12-01")["valor_curva"]
        self.assertAlmostEqual(it["valor_atual"], round(um + dois, 2), places=2)
        self.assertLess(it["valor_atual"], 2 * um)   # antes: os 20.000 rendiam desde 2025


if __name__ == "__main__":
    unittest.main()
