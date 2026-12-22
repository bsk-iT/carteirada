"""Proventos oficiais da B3 em todos os papéis: prioridade entre as fontes, histórico das ações e carteira."""
import json
import os
import sys
import unittest
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

import test_fiagro_infra as base  # noqa: E402
from test_fiagro_infra import HOJE, Base, ba, be, br, num  # noqa: E402

ACAO = "BRTESTACNOR1"


def ev(fonte, dex, valor, tipo="rendimento", **k):
    return {"fonte": fonte, "tipo": tipo, "data_ex": dex, "valor": valor, "data_pagamento": None, **k}


def resumo(evs):
    return [(e["fonte"], e["data_ex"], round(e["valor"], 6)) for e in be.sem_repetidos(evs)]


class TestPrioridade(unittest.TestCase):
    def test_b3_corrige_o_arredondamento_e_a_repeticao_do_fundamentus(self):
        evs = [ev("fundamentus", 20260401, 0.10), ev("fundamentus", 20260401, 0.10), ev("b3", 20260401, 0.095), ev("yahoo_div", 20260401, 0.0949)]
        self.assertEqual(resumo(evs), [("b3", 20260401, 0.095)])

    def test_yahoo_devolve_as_casas_so_quando_nao_ajustou_o_valor(self):
        evs = [ev("fundamentus", 20240401, 0.10), ev("yahoo_div", 20240401, 0.095), ev("fundamentus", 20240502, 0.10), ev("yahoo_div", 20240502, 0.099922),
               ev("fundamentus", 20240603, 0.10), ev("yahoo_div", 20240603, 0.12), ev("fundamentus", 20240701, 0.1234), ev("yahoo_div", 20240701, 0.123)]
        self.assertEqual([v for f, _, v in resumo(evs) if f == "fundamentus"], [0.095, 0.10, 0.10, 0.1234])

    def test_buraco_da_b3_fica_com_o_fundamentus_e_o_pagamento_antigo_e_emprestado(self):
        evs = [ev("b3", 20190311, 0.30395, "jcp"), ev("fundamentus", 20190311, 0.304, "jcp", data_pagamento=20190401), ev("fundamentus", 20190611, 0.20, "jcp")]
        r = be.sem_repetidos(evs)
        self.assertEqual([(e["fonte"], e["valor"], e["data_pagamento"]) for e in r], [("b3", 0.30395, 20190401), ("fundamentus", 0.20, None)])
        self.assertIsNone(evs[0]["data_pagamento"])   # a lista de quem chamou não muda

    def test_jcp_e_dividendo_do_mesmo_dia_continuam_dois(self):
        evs = [ev("b3", 20261218, 0.1881, "dividendo"), ev("b3", 20261218, 0.227, "jcp"), ev("fundamentus", 20261218, 0.1881, "dividendo"),
               ev("fundamentus", 20261218, 0.227, "jcp"), ev("yahoo_div", 20261218, 0.4151, "dividendo")]
        self.assertAlmostEqual(sum(e["valor"] for e in be.sem_repetidos(evs)), 0.4151)

    def test_mesmo_provento_com_nome_diferente_conta_uma_vez(self):
        self.assertEqual(resumo([ev("b3", 20190311, 0.5, "jcp"), ev("fundamentus", 20190311, 0.5, "dividendo")]), [("b3", 20190311, 0.5)])

    def test_pagamentos_proximos_e_diferentes_nao_se_anulam(self):
        for fonte, dex, valor, tipo in (("jcp", 20190318, 0.2, "jcp"), ("jcp", 20190319, 0.5, "dividendo"), ("rendimento", 20190313, 0.8, "rendimento")):
            self.assertEqual(len(resumo([ev("b3", 20190311, 0.5, fonte), ev("fundamentus", dex, valor, tipo)])), 2)


class TestAcao(Base):
    def setUp(self):
        super().setUp()
        be._B3.update(falhas=0, pausa_ate=0.0)
        self.addCleanup(be._B3.update, falhas=0, pausa_ate=0.0)
        self.papel("TEST3", ACAO)
        with self.conn:
            self.conn.execute("UPDATE ativo_b3 SET codbdi = '02'")
        self.com = HOJE - timedelta(days=40)

    def coletar(self, empresa, historico):
        def b3(url, pedido, timeout):
            if url == be.URL_B3_HISTORICO:
                return json.dumps({"page": {"totalPages": 1}, "results": historico}).encode()
            return json.dumps(json.dumps([{"tradingName": "TESTE   ", "cashDividends": empresa}])).encode()
        with mock.patch.object(be, "_pedir_b3", side_effect=b3) as pedir:
            be.coletar_b3(self.conn, "TEST3")
        return pedir.call_count

    def linha(self, com, valor, tipo="JRS CAP PROPRIO", pag="31/12/9999", isin=ACAO):
        return {"isinCode": isin, "label": tipo, "lastDatePrior": br(com), "paymentDate": pag, "rate": valor}

    def antigo(self, com, valor, tipo="DIVIDENDO", classe="ON", ratio="1"):
        return {"typeStock": classe, "corporateAction": tipo, "lastDatePriorEx": com, "valueCash": valor, "ratio": ratio}

    def eventos(self):
        return [tuple(r) for r in self.conn.execute("SELECT data_com, tipo, valor, data_pagamento FROM evento WHERE fonte = 'b3' ORDER BY data_com, valor")]

    def test_janela_de_12_meses_mais_historico_por_acao(self):
        historico = [self.antigo(br(self.com), "0,50", "JRS CAP PROPRIO"), self.antigo("10/03/2003", "5,00", ratio="1000"),
                     self.antigo("10/03/1993", "9,00"), self.antigo("10/03/2010", "0,70", classe="PN"), self.antigo("25/05/2016", "1,25", "REST CAP DIN")]
        n = self.coletar([self.linha(self.com, "0,50"), self.linha(self.com, "0,99", isin="BRTESTACNPR1")], historico)
        self.assertEqual(self.eventos(), [(20030310, "dividendo", 0.005, None), (20160525, "amortizacao", 1.25, None), (num(self.com), "jcp", 0.5, None)])
        self.assertEqual((n, self.coletar([self.linha(self.com, "0,50")], [])), (2, 1))   # o histórico não é relido toda semana
        self.assertEqual(len(self.eventos()), 3)

    def test_pagamento_conhecido_na_janela_nao_se_perde_quando_ela_anda(self):
        velho = HOJE - timedelta(days=400)
        self.coletar([self.linha(velho, "0,40", pag=br(HOJE - timedelta(days=370)))], [])
        with self.conn:
            self.conn.execute("DELETE FROM cobertura_evento WHERE fonte = 'b3_historico'")
        self.coletar([self.linha(self.com, "0,50")], [self.antigo(br(velho), "0,40", "JRS CAP PROPRIO")])
        self.assertEqual(self.eventos()[0][3], num(HOJE - timedelta(days=370)))

    def test_parcelas_iguais_guardam_cada_uma_o_seu_pagamento(self):
        velho, pags = HOJE - timedelta(days=400), [HOJE - timedelta(days=d) for d in (370, 200)]
        for historico in ([self.antigo(br(velho), "0,40", "JRS CAP PROPRIO")] * 2, [self.antigo("10/03/2010", "0,70")]):
            self.coletar([self.linha(velho, "0,40", pag=br(p)) for p in pags], [])
            with self.conn:
                self.conn.execute("DELETE FROM cobertura_evento WHERE fonte = 'b3_historico'")
            self.coletar([self.linha(self.com, "0,50")], historico)
            self.assertEqual(sorted(e[3] for e in self.eventos() if e[0] == num(velho)), [num(p) for p in pags])

    def test_historico_parcial_nao_perde_e_valor_corrigido_nao_dobra(self):
        velho = HOJE - timedelta(days=400)
        for historico, esperado in (([self.antigo("10/03/2010", "0,70")], [0.4, 0.4]), ([self.antigo(br(velho), "0,40", "JRS CAP PROPRIO")], [0.4, 0.4]),
                                    ([self.antigo(br(velho), "0,41", "JRS CAP PROPRIO")], [0.41])):
            self.coletar([self.linha(velho, "0,40")] * 2, [])
            with self.conn:
                self.conn.execute("DELETE FROM cobertura_evento WHERE fonte = 'b3_historico'")
            self.coletar([self.linha(self.com, "0,50")], historico)
            self.assertEqual([e[2] for e in self.eventos() if e[0] == num(velho)], esperado)
            with self.conn:
                self.conn.execute("DELETE FROM evento")

    def test_historico_parcial_guarda_a_outra_parcela_de_valor_diferente(self):
        velho = HOJE - timedelta(days=400)
        self.coletar([self.linha(velho, "0,40"), self.linha(velho, "0,50")], [])
        with self.conn:
            self.conn.execute("DELETE FROM cobertura_evento WHERE fonte = 'b3_historico'")
        self.coletar([self.linha(self.com, "0,50")], [self.antigo(br(velho), "0,40", "JRS CAP PROPRIO")])
        self.assertEqual([e[2] for e in self.eventos() if e[0] == num(velho)], [0.4, 0.5])

    def test_fundamentus_gravado_depois_nao_apaga_a_b3(self):
        e = {"tipo": "jcp", "data_com": num(self.com), "valor": 0.5}
        be.gravar_eventos(self.conn, "TEST3", [{**e, "data_pagamento": 20270101}], "b3")
        be.gravar_eventos(self.conn, "TEST3", [{**e, "data_pagamento": 20270601}], "fundamentus")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM evento").fetchone()[0], 2)
        evs = [x for x in ba._eventos(self.conn, ba._linha_base(self.conn, "TEST3"))[2] if x["valor"]]
        self.assertEqual([(x["fonte"], x["data_pagamento"]) for x in evs], [("b3", 20270101)])

    def test_amortizacoes_do_mesmo_dia_se_somam(self):
        import livro_eventos
        e = {"tipo": "amortizacao", "data_com": num(self.com), "valor": 0.25}
        be.gravar_eventos(self.conn, "TEST3", [e] * 4, "b3")
        be.gravar_eventos(self.conn, "TEST3", [e], "fundamentus")
        self.assertEqual([a["valor"] for a in livro_eventos.amortizacoes_da_bolsa(["TEST3"])], [1.0])

    def test_b3_fora_do_ar_nao_apaga_nada_e_a_coleta_da_um_tempo(self):
        self.coletar([self.linha(self.com, "0,50")], [])
        with mock.patch.object(be, "_get", side_effect=TimeoutError("lento")) as get:
            for _ in range(8):
                be.coletar_b3(self.conn, "TEST3")
        self.assertEqual(get.call_count, 5)
        self.assertEqual(len(self.eventos()), 1)
        self.assertEqual(self.conn.execute("SELECT status FROM cobertura_evento WHERE fonte = 'b3'").fetchone()[0], "erro")

    def test_correcao_de_dividendo_de_acao_nao_vira_isento(self):
        import dividendos
        import imposto
        with mock.patch.object(imposto, "classificar", side_effect=lambda t: {"provento": "isento" if t == "TEST3" else "rendimento_isento"}):
            self.assertEqual([imposto._ficha_do_provento(t, "rendimento") for t in ("TEST3", "AGRO11")], ["conferir", "rendimento_isento"])
        with mock.patch.object(ba, "nao_e_empresa", side_effect=lambda t: t != "TEST3"):
            self.assertEqual([dividendos._tipo_na_carteira(t, "rendimento") for t in ("TEST3", "AGRO11")], ["rendimento", "rendimento_fii"])
        self.assertIsNone(dividendos.calcular_tributacao_provento("rendimento")["aliquota"])


class TestCarteira(Base):
    def setUp(self):
        super().setUp()
        import db
        self.p = os.path.join(self.pasta, "p.db")
        db.init_db(self.p)
        self.db = db
        with db.conectar(self.p) as c:
            c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, criado_em) VALUES ('AGRO11', 'x', 'fii', 'x', 100, 10, 'x')")
        self.dias = self.papel("AGRO11", base.ISIN)

    def linhas(self):
        with self.db.conectar(self.p) as c:
            return [tuple(r) for r in c.execute("SELECT fonte, valor_por_ativo, data_pagamento FROM proventos WHERE ticker = 'AGRO11'")]

    def test_troca_do_fundamentus_pela_b3_nao_duplica_a_linha(self):
        import dividendos
        com = self.dias[-31]
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": com, "data_pagamento": self.dias[-20], "valor": 0.10}], "fundamentus")
        dividendos.sincronizar_proventos_de_eventos(self.p)
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": com, "data_pagamento": self.dias[-18], "valor": 0.095}], "b3")
        dividendos.sincronizar_proventos_de_eventos(self.p)
        d = str(self.dias[-18])
        self.assertEqual(self.linhas(), [("B3", 0.095, f"{d[:4]}-{d[4:6]}-{d[6:]}")])

    def extrato(self, *linhas):
        d = str(self.dias[-20])
        with self.db.conectar(self.p) as c:
            c.execute("DELETE FROM proventos_extrato")
            c.executemany("INSERT INTO proventos_extrato (ticker, data, tipo, quantidade, valor_unitario, valor, importado_em) VALUES ('AGRO11', ?, 'rendimento', ?, ?, ?, 'x')",
                          [(f"{d[:4]}-{d[4:6]}-{d[6:]}", *x) for x in linhas])

    def test_parcelas_do_mesmo_dia_nao_somam_dinheiro_alem_do_extrato(self):
        import dividendos
        import imposto
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": self.dias[-31], "data_pagamento": self.dias[-20], "valor": v} for v in (0.1, 0.2)], "b3")
        ano = self.dias[-20] // 10000
        # (linhas do extrato, bruto de cada parcela, cotas): a carteira calcula 100 cotas, e o extrato manda
        for linhas, brutos, cotas in (([(100, 0.3, 30)], [10, 20], 100), ([(100, 0.1, 10), (100, 0.2, 20)], [10, 20], 100), ([(50, 0.3, 15)], [5, 10], 50),
                                      ([(80, 0.3, 24)], [8, 16], 80), ([(33, 0.1, 3.3), (33, 0.2, 6.6)], [3.3, 6.6], 33), ([(33, 0.3, 9.9)], [3.3, 6.6], 33)):
            self.extrato(*linhas)
            for _ in range(2):
                dividendos.sincronizar_proventos_de_eventos(self.p)
            with self.db.conectar(self.p) as c:
                self.assertEqual([(round(r[0], 2), r[1]) for r in c.execute("SELECT valor_bruto, quantidade_elegivel FROM proventos ORDER BY valor_bruto")],
                                 [(b, cotas) for b in brutos])
            with mock.patch.object(imposto, "posicao_em", return_value={"AGRO11": {"qtd": 100.0}}):
                provs = imposto._proventos_do_ano(ano, [], {"AGRO11"})
            self.assertEqual(sorted((round(x["bruto"], 2), x["quantidade"]) for x in provs), [(b, cotas) for b in brutos])

    def test_extrato_com_uma_parcela_so_nao_mexe_na_outra(self):
        self.assertEqual(ba.credito_das_parcelas(10.05, 100, [0.1, 0.101], [10, 10.1], 0), (True, 50))   # 50 cotas em duas linhas
        self.assertEqual(ba.credito_das_parcelas(10.02, 100, [0.1, 0.1004], [10, 10.04], 0), (True, 50))
        self.assertEqual([ba.credito_das_parcelas(b, q, [0.1, u], [10, u * 100], 0) for b, q, u in ((10, 100, 0.1), (10, 0, 0.2), (30, 0, 0.2), (10, 100, 0.2))],
                         [(False, 0.0), (False, 0.0), (True, 0.0), (False, 0.0)])

    def test_lancamento_proprio_nao_some_na_sincronizacao(self):
        import dividendos
        dividendos.registrar_provento("AGRO11", "amortizacao", 1.0, data_com="2025-01-10", fonte="B3 manual", db_path=self.p)
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": self.dias[-31], "data_pagamento": self.dias[-20], "valor": 0.1}], "b3")
        dividendos.sincronizar_proventos_de_eventos(self.p)
        self.assertEqual(len(self.linhas()), 2)

    def test_extrato_da_b3_acerta_o_rendimento_do_fundo(self):
        import dividendos
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": self.dias[-31], "data_pagamento": self.dias[-20], "valor": 0.10}], "b3")
        self.extrato((80, 0.1, 8))
        dividendos.sincronizar_proventos_de_eventos(self.p)
        with self.db.conectar(self.p) as c:
            self.assertEqual(tuple(c.execute("SELECT valor_bruto, quantidade_elegivel, evidencia_pagamento FROM proventos").fetchone()),
                             (8.0, 80.0, "Extrato de Movimentação da B3"))


if __name__ == "__main__":
    unittest.main()
