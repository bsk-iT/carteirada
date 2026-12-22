"""ETF: classe pela lista da B3, retorno sem valor de provento e carteira mensal da CVM."""
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import bolsa_ajuste as ba  # noqa: E402
import bolsa_historica as bh  # noqa: E402
import etf_cvm  # noqa: E402
import fii_cvm  # noqa: E402

LISTA = {"BOVA": {"tipo": "ETF", "nome": "ISHARES IBOVESPA", "id": 1, "cnpj": "1" * 14}, "IRMA": {"tipo": "ETF", "nome": "OUTRO IBOV", "id": 2, "cnpj": "2" * 14},
         "SIGI": {"tipo": "ETF", "nome": "SIGILOSO", "id": 3, "cnpj": "3" * 14}, "B5P2": {"tipo": "ETF-RF", "nome": "IMA-B 5", "id": 4},
         "INFR": {"tipo": "FI-INFRA", "nome": "INFRA", "id": 5}, "PART": {"tipo": "FIP", "nome": "PARTICIPACOES", "id": 6}}


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        for p in (mock.patch.dict(os.environ, {"CARTEIRADA_BOLSA_DB_PATH": os.path.join(pasta.name, "b.db"),
                                               "CARTEIRADA_DB_PATH": os.path.join(pasta.name, "p.db")}),
                  mock.patch.object(fii_cvm, "CACHE", pasta.name), mock.patch.dict(etf_cvm._MEMO, clear=True),
                  mock.patch.dict(etf_cvm._FALHOU, clear=True), mock.patch("urllib.request.urlopen", side_effect=OSError("sem rede"))):
            p.start()
            self.addCleanup(p.stop)
        ba._SERIE_CACHE.clear()
        ba._VERSAO_MEMO.clear()
        with open(os.path.join(pasta.name, "b3_fundos.json"), "w", encoding="utf-8") as fh:
            json.dump(LISTA, fh)


class TestClasse(Base):
    def test_lista_da_b3_decide_a_classe(self):
        achado = {t: fii_cvm.classe_pelo_local(t)["classe"] for t in ("BOVA11", "B5P211", "INFR11", "PART11", "BOVA3", "XXXX11")}
        self.assertEqual(achado, {"BOVA11": "etf", "B5P211": "etf", "INFR11": "fi_infra", "PART11": "fip", "BOVA3": None, "XXXX11": None})
        self.assertEqual(etf_cvm.fundo_b3("B5P211")["rotulo"], "Renda fixa")


    def test_unit_que_o_catalogo_chama_de_etf_continua_acao(self):
        import lobos_v2
        conn = bh.conectar()
        with conn:
            conn.execute("INSERT INTO ativo_b3 VALUES ('BPAC11','BTGP BANCO','UNT N2','02','BRBPACUNT006',20200101,20261221)")
        conn.close()
        self.assertEqual(lobos_v2.classe_do_papel("BPAC11", classe_mercado="etf"), "acao_br")
        self.assertEqual(lobos_v2.classe_do_papel("XXXX11", classe_mercado="etf"), "etf")

    def test_b3_em_pane_responde_zero_e_a_lista_guardada_fica(self):
        def b3(metodo, pedido):
            achou = [{"acronym": "NOVO", "id": 9, "fundName": "NOVO INFRA"}] if pedido["typeFund"] == "FI-INFRA" else []
            return {"page": {"totalPages": len(achou)}, "results": achou}
        os.utime(etf_cvm._arq_lista(), (0, 0))
        with mock.patch.object(fii_cvm, "_pedir_b3", side_effect=b3) as pedir:
            lista = etf_cvm.fundos_b3(baixar=True)
            self.assertEqual((lista["BOVA"]["cnpj"], "NOVO" in lista, "INFR" in lista), ("1" * 14, True, False))
            chamadas = pedir.call_count
            etf_cvm.fundos_b3(baixar=True)
            self.assertEqual(pedir.call_count, chamadas)  # não insiste a cada clique


class TestRetorno(Base):
    def papel(self, ticker, marcas=()):
        dias, d = [], date.today()
        while len(dias) < 60:
            if d.weekday() < 5:
                dias.append(int(d.strftime("%Y%m%d")))
            d -= timedelta(days=1)
        dias.reverse()
        conn = bh.conectar()
        with conn:
            conn.executemany("INSERT INTO pregao VALUES (?,?,?,?,?,?,?,?,?,?)", [(ticker, x, 10, 10, 10, 10, 10, 1, 1e3, 1e4) for x in dias])
            conn.executemany("INSERT OR IGNORE INTO calendario VALUES (?)", [(x,) for x in dias])
            conn.execute("INSERT INTO ticker_isin VALUES (?,?,?,?)", (ticker, "BRTESTCTF000", dias[0], dias[-1]))
            conn.execute("INSERT INTO ativo_b3 VALUES (?,?,?,?,?,?,?)", (ticker, ticker, "CI", "14", "BRTESTCTF000", dias[0], dias[-1]))
            conn.executemany("INSERT INTO cobertura_evento (ticker, fonte, status, eventos, atualizado_em) VALUES (?,?,?,0,'')",
                             [(ticker, "yahoo", "ok"), (ticker, "yahoo_div", "sem_dados"), (ticker, "fundamentus", "sem_dados")])
            conn.executemany("INSERT INTO marca_ex (ticker, data) VALUES (?,?)", [(ticker, dias[i]) for i in marcas])
        conn.close()

    def test_etf_sem_marca_tem_retorno_igual_ao_preco(self):
        self.papel("BOVA11")
        p = ba.precos_para_pagina("BOVA11")
        self.assertNotIn("total_desde", p)
        self.assertEqual(p["a"], p["c"])
        self.assertFalse([x for x in p["avisos_memoria"] if "ainda não coletados" in x])

    def test_provento_marcado_sem_valor_nao_vira_retorno_total(self):
        self.papel("BOVA11", marcas=(30,))
        self.assertIsNone(ba.precos_para_pagina("BOVA11")["total_desde"])

    def test_preco_do_yahoo_tambem_respeita_a_marca(self):
        import ativo_historico as ah
        self.papel("ZZZZ11", marcas=(30,))
        with mock.patch.object(ah, "_precos", return_value={"ok": True, "t": ["2026-01-01"], "c": [1], "a": [1], "proventos": []}):
            self.assertIsNone(ah.precos("ZZZZ11")["total_desde"])
            self.assertNotIn("total_desde", ah.precos("YYYY11"))


    def test_preco_parado_do_yahoo_fica_de_fora(self):
        import ativo_historico as ah
        c = [70.0] * 12 + [101.0, 101.5, 101.4]
        px = {"ok": True, "t": [f"2026-01-{i + 1:02d}" for i in range(15)], "c": c, "a": c, "proventos": [], "fonte": "Yahoo Finance"}
        with mock.patch.object(ah, "_precos", return_value=px):
            d = ah.precos("B5P211")
            self.assertEqual((d["t"][0], d["c"]), ("2026-01-13", [101.0, 101.5, 101.4]))
            self.assertIn("13/01/2026", d["aviso"])
            for tk in ("PETR4", "BOVA11"):  # só renda fixa: nos outros o salto pode ser do mercado
                self.assertEqual(ah.precos(tk)["c"], c)


CAB = "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;VL_PATRIM_LIQ;TP_APLIC;QT_POS_FINAL;VL_MERC_POS_FINAL;CD_ATIVO;DT_VENC;CD_SELIC;CPF_CNPJ_EMISSOR;EMISSOR\n"


def zip_cda(aberto, sigilo=()):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("cda_fie_202611.csv", (CAB + "".join(f"CLASSES FIIM;{x}\n" for x in aberto) + "CLASSES - FIDC;9;1;Ações;1;1;PETR4;;\n").encode("latin1"))
        z.writestr("cda_fie_CONFID_202611.csv", ("TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;TP_APLIC;VL_MERC_POS_FINAL;DT_CONFID_APLIC\n"
                   + "".join(f"CLASSES FIIM;{x}\n" for x in sigilo)).encode("latin1"))
    b.seek(0)
    return zipfile.ZipFile(b)


class TestCarteira(Base):
    def setUp(self):
        super().setUp()
        a, b, s = "1" * 14, "2" * 14, "3" * 14
        velho = etf_cvm._ler_cda(zip_cda([f"{a};100;Ações;1;100;PETR4;;", f"{s};100;Ações;1;100;PETR4;;"]))
        novo = etf_cvm._ler_cda(zip_cda([
            f"{a};100;Ações;5;50;PETR4;;", f"{a};100;Ações e outros TVM cedidos em empréstimo;3;30;PETR4;;", f"{a};100;Títulos Públicos;1;25;;2029-03-01;210100",
            f"{a};100;Valores a pagar;0;5;;;", f"{b};200;Ações;5;100;PETR4;;", f"{b};200;Ações;5;100;VALE3;;"], [f"{s};Ações;90;2027-02-28"]))
        meses = {"202610": velho, "202611": novo}
        for p in (mock.patch.object(etf_cvm, "_meses", lambda: list(meses)), mock.patch.object(etf_cvm, "_cadastro", dict),
                  mock.patch.object(etf_cvm, "_mes", lambda am: {c: json.dumps(f) for c, f in meses[am].items()})):
            p.start()
            self.addCleanup(p.stop)

    def test_soma_emprestimo_desconta_divida_e_fecha_com_o_patrimonio(self):
        d = etf_cvm.carteira("BOVA11")
        self.assertEqual(d["mes"], "2026-11")
        self.assertAlmostEqual(sum(p["pct"] for p in d["posicoes"]), 100)
        self.assertEqual([(p["nome"], p["pct"]) for p in d["posicoes"]], [("PETR4", 80), ("Tesouro Selic (LFT)", 25), ("Valores a pagar", -5)])
        self.assertEqual(d["posicoes"][0]["emprestado_pct"], 37.5)
        self.assertEqual(d["itens"], 2)

    def test_cota_emprestada_volta_para_o_fundo_e_tipo_antigo_em_maiusculas_vale(self):
        c = "1" * 14
        f = etf_cvm._ler_cda(zip_cda([f"{c};100;COTAS DE FUNDOS;1;60;;;;77;FUNDO X FII", f"{c};100;AÇÕES E OUTROS TVM CEDIDOS EM EMPRÉSTIMO;1;40;;;;77;FDO X"]))[c]
        self.assertEqual([(p["nome"], p["tipo"], p["valor"], p["emprestado"]) for p in etf_cvm._posicoes(f)], [("FUNDO X FII", "Cotas de fundos", 100, 40)])

    def test_mes_em_sigilo_cai_no_ultimo_aberto_e_avisa(self):
        d = etf_cvm.carteira("SIGI11")
        self.assertEqual((d["mes"], d["ultimo"], d["ultimo_sigilo_ate"]), ("2026-10", "2026-11", "2027-02-28"))
        aberto = etf_cvm.carteira("SIGI11", "2026-11")
        self.assertEqual((aberto["patrimonio"], aberto["aberta_pct"], aberto["posicoes"][0]["nome"]), (None, 0, "Itens em sigilo"))

    def test_carteira_em_comum_e_a_soma_dos_menores_pesos(self):
        d = etf_cvm.similares("BOVA11")
        self.assertEqual([(x["ticker"], x["comum_pct"]) for x in d["fundos"]], [("BOVA11", None), ("IRMA11", 50.0), ("SIGI11", None)])

    def test_fora_da_lista_nao_e_etf(self):
        self.assertFalse(etf_cvm.carteira("INFR11")["ok"])


if __name__ == "__main__":
    unittest.main()
