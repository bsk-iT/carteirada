"""Fiagro e FI-Infra: proventos oficiais da B3, ligação com a CVM pelo CNPJ e carteira aberta por dentro."""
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
import bolsa_eventos as be  # noqa: E402
import bolsa_historica as bh  # noqa: E402
import etf_cvm  # noqa: E402
import fi_infra  # noqa: E402
import fiagro  # noqa: E402
import fii_cvm  # noqa: E402
import fii_rendimentos  # noqa: E402
import lobos_v2  # noqa: E402

LISTA = {"AGRO": {"tipo": "FIAGRO", "nome": "FIAGRO DE TESTE", "id": 1, "cnpj": "1" * 14},
         "INFR": {"tipo": "FI-INFRA", "nome": "INFRA DE TESTE", "id": 2, "cnpj": "2" * 14}}
ISIN = "BRAGROCTF001"
HOJE = date.today()


def num(d: date) -> int:
    return int(d.strftime("%Y%m%d"))


def br(d: date) -> str:
    return d.strftime("%d/%m/%Y")


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = pasta.name
        for p in (mock.patch.dict(os.environ, {"CARTEIRADA_BOLSA_DB_PATH": os.path.join(self.pasta, "b.db"),
                                               "CARTEIRADA_DB_PATH": os.path.join(self.pasta, "p.db")}),
                  mock.patch.object(fii_cvm, "CACHE", self.pasta), mock.patch.dict(fii_cvm._CACHE, clear=True),
                  mock.patch.dict(etf_cvm._MEMO, clear=True), mock.patch.dict(etf_cvm._FALHOU, clear=True), mock.patch.dict(fi_infra._MEMO, clear=True),
                  mock.patch("urllib.request.urlopen", side_effect=OSError("sem rede"))):
            p.start()
            self.addCleanup(p.stop)
        ba._SERIE_CACHE.clear()
        ba._VERSAO_MEMO.clear()
        with open(os.path.join(self.pasta, "b3_fundos.json"), "w", encoding="utf-8") as fh:
            json.dump(LISTA, fh)
        self.conn = bh.conectar()
        self.addCleanup(self.conn.close)

    def papel(self, ticker, isin, fim=None, n=520):
        dias, d = [], fim or HOJE
        while len(dias) < n:
            if d.weekday() < 5:
                dias.append(num(d))
            d -= timedelta(days=1)
        dias.reverse()
        with self.conn:
            self.conn.executemany("INSERT INTO pregao VALUES (?,?,?,?,?,?,?,?,?,?)", [(ticker, x, 10, 10, 10, 10, 10, 5, 100, 1000) for x in dias])
            self.conn.executemany("INSERT OR IGNORE INTO calendario VALUES (?)", [(x,) for x in dias])
            self.conn.execute("INSERT INTO ticker_isin VALUES (?,?,?,?)", (ticker, isin, dias[0], dias[-1]))
            self.conn.execute("INSERT INTO ativo_b3 VALUES (?,?,?,?,?,?,?)", (ticker, "TESTE", "CI", "14", isin, dias[0], dias[-1]))
        return dias

    def informe(self, am, subclasses=(), **campos):
        c = {"CNPJ_Classe": "1" * 14, "Nome_Classe": "CLASSE Ú. D. C.", "Data_Referencia": f"{am[:4]}-{am[4:]}-01", "Versao": "1", "Codigo_ISIN": "BRAGROCTF999",
             "Regra_Anexo": "Anexo Normativo III", "Cotas_Emitidas": "100", "Patrimonio_Liquido": "1000", "Valor_Patrimonial_Cotas": "10",
             "Numero_Cotistas": "50", "Dividend_Yield_Mes": "1.00", **campos}
        sub = ["CNPJ_Classe;Nome_Subclasse;Numero_Cotas"] + [f"{'1' * 14};{n};{q}" for n, q in subclasses]
        with zipfile.ZipFile(os.path.join(self.pasta, f"inf_mensal_fiagro_{am}.zip"), "w") as zf:
            zf.writestr(f"inf_mensal_fiagro_{am}.csv", (";".join(c) + "\n" + ";".join(c.values()) + "\n").encode("latin1") + b" " * 0)
            zf.writestr(f"inf_mensal_fiagro_subclasse_{am}.csv", "\n".join(sub).encode("latin1"))
            zf.writestr("enche.txt", os.urandom(1200))


class TestProventosDaB3(Base):
    def pagina(self, *linhas):
        return json.dumps({"cashDividends": [{"isinCode": i, "label": t, "lastDatePrior": br(com), "paymentDate": br(com + timedelta(days=10)), "rate": v}
                                             for i, t, com, v in linhas]}).encode()

    def test_so_a_cota_negociada_e_amortizacao_separada(self):
        com = HOJE - timedelta(days=30)
        evs = be.interpretar_fundo_b3(self.pagina((ISIN, "RENDIMENTO", com, "2,20000000000"), (ISIN, "AMORTIZACAO RF", com, "9,50"),
                                                  ("BRAGROR05M16", "RENDIMENTO", com, "0,70"), (ISIN, "RENDIMENTO", com, "0,00")), ISIN)
        self.assertEqual([(e["tipo"], e["valor"]) for e in evs], [("rendimento", 2.2), ("amortizacao", 9.5)])
        self.assertEqual(evs[0]["data_pagamento"], num(com + timedelta(days=10)))
        self.assertEqual(be.interpretar_fundo_b3(b"", ISIN), [])

    def test_o_que_saiu_da_janela_de_12_meses_continua_guardado(self):
        self.papel("AGRO11", ISIN)
        velho, novo = HOJE - timedelta(days=380), HOJE - timedelta(days=20)
        for com, valor in ((velho, "1,00"), (novo, "1,10")):
            with mock.patch.object(be, "_get", return_value=self.pagina((ISIN, "RENDIMENTO", com, valor))):
                be.coletar_fundo_b3(self.conn, "AGRO11")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT valor FROM evento WHERE fonte = 'b3' ORDER BY data_ex")], [1.0, 1.1])
        with mock.patch.object(be, "_get", return_value=b""):   # B3 em pane responde vazio: nada se perde
            be.coletar_fundo_b3(self.conn, "AGRO11")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM evento WHERE fonte = 'b3'").fetchone()[0], 2)

    def test_valor_errado_do_yahoo_cede_e_o_mes_que_faltava_entra(self):
        dias = self.papel("AGRO11", ISIN)
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_ex": dias[-60], "valor": 0.925}], "yahoo_div")
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_ex": dias[-60], "valor": 0.0925},
                                                {"tipo": "rendimento", "data_ex": dias[-81], "valor": 0.11}], "b3")
        be.marcar_cobertura(self.conn, "AGRO11", "b3", "ok", 2)
        r = ba.renda_por_ano("AGRO11", conn=self.conn)
        self.assertAlmostEqual(r["dpa_12m"], 0.2025)

    def test_mes_seguinte_ao_fundamentus_parar_vem_do_yahoo(self):
        dias = self.papel("AGRO11", ISIN)
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": dias[-201], "valor": 1.0}], "fundamentus")
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_ex": dias[-200], "valor": 1.0}, {"tipo": "rendimento", "data_ex": dias[-178], "valor": 1.2}], "yahoo_div")
        s = ba.serie("AGRO11", conn=self.conn)
        self.assertEqual([(e["fonte"], e["valor"]) for e in s["eventos"]], [("fundamentus", 1.0), ("yahoo_div", 1.2)])

    def test_mesmo_rendimento_em_duas_fontes_conta_uma_vez(self):
        evs = [{"fonte": "fundamentus", "tipo": "rendimento", "data_ex": 20260601}, {"fonte": "b3", "tipo": "rendimento", "data_ex": 20260602},
               {"fonte": "b3", "tipo": "amortizacao", "data_ex": 20260602}, {"fonte": "yahoo_div", "tipo": "rendimento", "data_ex": 20260602},
               {"fonte": "yahoo_div", "tipo": "rendimento", "data_ex": 20260501}]
        evs = [{**e, "valor": 1.0} for e in evs]
        self.assertEqual([(e["fonte"], e["tipo"]) for e in be.sem_repetidos(evs)],
                         [("fundamentus", "rendimento"), ("b3", "amortizacao"), ("yahoo_div", "rendimento")])

    def test_dois_rendimentos_no_mesmo_mes_ficam_os_dois(self):
        evs = [{"fonte": "fundamentus", "tipo": "rendimento", "data_ex": 20260601, "valor": 1.0}, {"fonte": "b3", "tipo": "rendimento", "data_ex": 20260601, "valor": 1.0},
               {"fonte": "b3", "tipo": "rendimento", "data_ex": 20260608, "valor": 0.5}]
        self.assertEqual(sum(e["valor"] for e in be.sem_repetidos(evs)), 1.5)

    def test_carteira_nao_conta_duas_vezes_quando_o_fundamentus_chega_depois(self):
        import db
        import dividendos
        p = os.path.join(self.pasta, "p.db")
        db.init_db(p)
        with db.conectar(p) as c:
            c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, criado_em) VALUES ('AGRO11', 'x', 'fii', 'x', 100, 10, 'x')")
        dias = self.papel("AGRO11", ISIN)
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": dias[-30], "data_pagamento": dias[-20], "valor": 1.0}], "b3")
        dividendos.sincronizar_proventos_de_eventos(p)
        be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": dias[-31], "data_pagamento": dias[-20], "valor": 1.0}], "fundamentus")
        dividendos.sincronizar_proventos_de_eventos(p)
        with db.conectar(p) as c:
            self.assertEqual([(r[0], r[1]) for r in c.execute("SELECT fonte, valor_por_ativo FROM proventos WHERE ticker = 'AGRO11'")], [("Fundamentus", 1.0)])

    def test_carteira_acerta_quando_so_uma_das_duas_parcelas_chega_pelo_fundamentus(self):
        import db
        import dividendos
        p = os.path.join(self.pasta, "p.db")
        db.init_db(p)
        with db.conectar(p) as c:
            c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, criado_em) VALUES ('AGRO11', 'x', 'fii', 'x', 100, 10, 'x')")
        dias = self.papel("AGRO11", ISIN)
        for um, outro in ((1.0, 0.5), (1.0, 1.5)):   # a parcela que fica muda de número conforme a ordem dos valores
            be.gravar_eventos(self.conn, "AGRO11", [], "fundamentus")
            be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": dias[-30], "data_pagamento": dias[-20], "valor": v} for v in (um, outro)], "b3")
            dividendos.sincronizar_proventos_de_eventos(p)
            be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": dias[-31], "data_pagamento": dias[-20], "valor": um}], "fundamentus")
            dividendos.sincronizar_proventos_de_eventos(p)
            with db.conectar(p) as c:
                self.assertEqual(sorted(r[0] for r in c.execute("SELECT valor_por_ativo FROM proventos WHERE ticker = 'AGRO11'")), sorted((um, outro)))

    def test_imposto_de_papel_sem_pregoes_junta_as_fontes(self):
        import imposto
        ano = HOJE.year - 1

        def ev(fonte, mes, valor):
            be.gravar_eventos(self.conn, "AGRO11", [{"tipo": "rendimento", "data_com": ano * 10000 + mes * 100 + 5, "data_ex": ano * 10000 + mes * 100 + 6,
                                                     "data_pagamento": ano * 10000 + mes * 100 + 15, "valor": valor}], fonte)

        def soma():
            with mock.patch.object(imposto, "posicao_em", return_value={"AGRO11": {"qtd": 100.0}}), mock.patch.object(imposto, "_conferir_com_extrato", side_effect=lambda o, *a: o):
                return sum(x["bruto"] for x in imposto._proventos_do_ano(ano, [], {"AGRO11"}))
        ev("yahoo_div", 1, 0.7)
        ev("b3", 7, 1.0)
        self.assertAlmostEqual(soma(), 170)
        ev("fundamentus", 6, 0.5)
        self.assertAlmostEqual(soma(), 150)   # com Fundamentus, o Yahoo sai e a B3 completa

    def test_lista_antiga_sem_fiagro_e_atualizada_ao_abrir_a_ficha(self):
        self.papel("AGRO11", ISIN)
        with open(os.path.join(self.pasta, "b3_fundos.json"), "w", encoding="utf-8") as fh:
            json.dump({"INFR": LISTA["INFR"]}, fh)

        def b3(metodo, pedido):
            if metodo == "GetDetailFund":
                return {"cnpj": "1" * 14}
            achou = [{"acronym": "AGRO", "id": 1, "fundName": "FIAGRO DE TESTE"}] if pedido["typeFund"] == "FIAGRO" else []
            return {"page": {"totalPages": 1}, "results": achou}
        with mock.patch.object(fii_cvm, "_pedir_b3", side_effect=b3), mock.patch.object(be, "_get", return_value=self.pagina((ISIN, "RENDIMENTO", HOJE - timedelta(days=20), "1,00"))):
            be.garantir_fundo_b3("AGRO11")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM evento WHERE fonte = 'b3'").fetchone()[0], 1)


class TestFiagro(Base):
    AM = f"{(HOJE.replace(day=1) - timedelta(days=1)):%Y%m}"

    def test_liga_pelo_cnpj_da_b3_quando_o_isin_e_outro(self):
        self.papel("AGRO11", ISIN)
        self.informe(self.AM)
        d = fii_cvm.dados_fundo("AGRO11", baixar=False)
        self.assertTrue(d["ok"])
        self.assertEqual((d["vp_cota"], d["cotistas"], d["nome"]), (10.0, 50.0, "FIAGRO DE TESTE"))

    def test_isin_igual_em_outro_fundo_nao_empresta_o_patrimonio(self):
        self.papel("AGRO11", ISIN)
        self.informe(self.AM, Codigo_ISIN=ISIN, CNPJ_Classe="3" * 14)
        d = fii_cvm.dados_fundo("AGRO11", baixar=False)
        self.assertEqual((d["ok"], d.get("vp_cota")), (False, None))

    def test_sem_isin_ou_com_varias_subclasses_nao_ha_pvp(self):
        self.papel("AGRO11", ISIN)
        self.informe(self.AM, subclasses=(("Subclasse 1", 10), ("Subclasse 2", 90)), Codigo_ISIN="")
        d = fii_cvm.dados_fundo("AGRO11", baixar=False)
        self.assertFalse(d["ok"])
        self.assertIsNone(d["vp_cota"])
        self.assertEqual(d["patrimonio"], 1000.0)
        self.assertIn("subclasse", d["motivo"])

    def test_cota_unica_para_o_fundo_inteiro_nao_vira_pvp(self):
        self.papel("AGRO11", ISIN)
        self.informe(self.AM, Cotas_Emitidas="1", Valor_Patrimonial_Cotas="179726549.38")
        self.assertIsNone(fii_cvm.dados_fundo("AGRO11", baixar=False)["vp_cota"])

    def test_tipo_pela_carteira(self):
        base = {"Patrimonio_Liquido": "100"}
        tipo = lambda **k: fii_cvm.classificar_fiagro({**base, **k}, "Imobiliário")["rotulo"]  # noqa: E731
        self.assertEqual(tipo(Titulos_Securitizacao="55", Cotas_Fundos_Investimento="39"), "Crédito")
        self.assertEqual(tipo(Imoveis_Rurais="102"), "Terras")
        self.assertEqual(tipo(Cotas_Fundos_Investimento="98"), "Fundos")
        self.assertEqual(tipo(Imoveis_Rurais="61", Titulos_Securitizacao="62"), "Multiestratégia")
        self.assertEqual(tipo(Valores_Receber="95"), "Imobiliário")

    def test_carteira_fecha_com_o_patrimonio_e_mostra_o_que_falta_detalhar(self):
        c = {"Titulos_Securitizacao": "70", "CRA": "60", "CRI": "10", "Cotas_Fundos_Investimento": "53", "FIDC": "3", "Total_Necessidades_Liquidez": "2", "Total_Passivo": "25"}
        pos = {p["nome"]: p["valor"] for p in fiagro.posicoes(c)}
        self.assertEqual(pos, {"CRA": 60, "CRI": 10, "Cotas de fundos sem detalhe": 50, "Cotas de FIDC": 3, "Caixa e aplicações de liquidez": 2, "Contas a pagar": -25})
        self.assertEqual(sum(pos.values()), 100)

    def test_desdobramento_de_cotas_nao_vira_queda_do_patrimonio(self):
        self.papel("AGRO11", ISIN)
        ano_antes = f"{int(self.AM[:4]) - 1}{self.AM[4:]}"
        self.informe(ano_antes, Valor_Patrimonial_Cotas="1000", Cotas_Emitidas="1.5")
        self.informe(self.AM)
        self.assertIsNone(fii_cvm.dados_fundo("AGRO11", baixar=False)["variacao_vp_12m_pct"])

    def test_dy_do_informe_em_fracao_ou_em_por_cento(self):
        def recomendado(declarado, valor):
            meses = [{"competencia": "2026-09", "data": "2026-09-01", "vp_cota": 100.0, "dy_declarado_pct": None},
                     {"competencia": "2026-10", "data": "2026-10-01", "vp_cota": 100.0, "dy_declarado_pct": declarado, "dy_unidade_incerta": True}]
            evs = [{"tipo": "rendimento", "data_com": 20261030, "data_ex": 20261102, "data_pagamento": 20261112, "valor": valor, "fonte": "b3"}] if valor else []
            r = fii_rendimentos._consolidar("AGRO11", date(2026, 12, 22), ISIN, {"classe": "fiagro"}, meses, evs, {}, 90.0, {}, [])
            return r["cvm"]["meses"][-1]["recomendado_pct"]
        self.assertEqual(recomendado(0.0101, 1.0), 1.01)
        self.assertEqual(recomendado(1.01, 1.0), 1.01)
        self.assertIsNone(recomendado(0.0101, None))


class TestInfra(Base):
    DIARIO = ("TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;ID_SUBCLASSE;DT_COMPTC;VL_TOTAL;VL_QUOTA;VL_PATRIM_LIQ;CAPTC_DIA;RESG_DIA;NR_COTST\n"
              "CLASSES - FIF;22.222.222/2222-22;;{b};1;102.5;2050;0;0;1\nCLASSES - FIF;22.222.222/2222-22;;{a};1;101;2020;0;0;1\n"
              "CLASSES - FIF;33.333.333/3333-33;;{a};1;7;7;0;0;9\n")

    def test_cota_do_informe_diario_e_cotista_unico_fica_de_fora(self):
        dias = self.papel("INFR11", "BRINFRCTF001")
        a, b = (f"{str(x)[:4]}-{str(x)[4:6]}-{str(x)[6:]}" for x in dias[-2:])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("inf_diario.csv", self.DIARIO.format(a=a, b=b))
        with mock.patch.object(fi_infra, "_baixar", return_value=buf.getvalue()), mock.patch.object(etf_cvm, "_cadastro", return_value={}):
            d = fii_cvm.dados_fundo("INFR11")
        self.assertEqual((d["ok"], d["vp_cota"], d["data"], d["cotas"], d["cotistas"]), (True, 102.5, b, 20, None))

    def test_carteira_por_dentro_na_parte_do_fundo_listado(self):
        cota = lambda j, v: {"t": "Cotas de Fundos", "j": j, "v": v, "q": 1}  # noqa: E731
        todos = {"A": {"pl": 100, "nome": "LISTADO", "linhas": [cota("B", 80), {"t": "Disponibilidades", "v": 20}]},
                 "B": {"pl": 400, "nome": "MASTER", "linhas": [{"t": "Debêntures", "c": "AESLA9", "e": "AESLA9", "v": 300, "q": 10}, cota("A", 60), cota("Z", 40)]}}
        linhas, caminho = fi_infra.abrir(todos, "A")
        self.assertEqual([(x["t"], x["v"]) for x in linhas], [("Debêntures", 60.0), ("Cotas de Fundos", 12.0), ("Cotas de Fundos", 8.0), ("Disponibilidades", 20.0)])
        self.assertEqual(sum(x["v"] for x in linhas), 100)
        self.assertEqual(caminho, [{"nome": "MASTER", "pct": 80.0}])

    def test_fundo_investido_sem_posicoes_no_arquivo_continua_como_cota(self):
        todos = {"A": {"pl": 100, "nome": "LISTADO", "linhas": [{"t": "Cotas de Fundos", "j": "B", "v": 98}, {"t": "Disponibilidades", "v": 2}]},
                 "B": {"pl": 400, "nome": "MASTER", "linhas": []}}
        for posicoes in ([], [{"t": "Debêntures", "e": "X", "v": 220}], [{"t": "Debêntures", "e": "X", "v": 300}, {"t": "Valores a pagar", "v": 250}]):
            todos["B"]["linhas"] = posicoes
            linhas, caminho = fi_infra.abrir(todos, "A")
            self.assertEqual((sum(x["v"] for x in linhas), caminho), (100, []))

    def test_le_a_cda_so_dos_fundos_do_caminho(self):
        buf = io.BytesIO()
        f = {"A": "22.222.222/2222-22", "B": "44.444.444/4444-44", "C": "55.555.555/5555-55"}
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("cda_fi_PL_202611.csv", "CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;VL_PATRIM_LIQ\n" + "".join(f"{c};F{k};100\n" for k, c in f.items()))
            zf.writestr("cda_fi_BLC_2_202611.csv", f"CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_APLIC;VL_MERC_POS_FINAL;CNPJ_FUNDO_CLASSE_COTA;NM_FUNDO_CLASSE_SUBCLASSE_COTA\n"
                                                   f"{f['A']};FA;Cotas de Fundos;97;{f['B']};FB\n{f['A']};FA;Cotas de Fundos;3;{f['C']};FC\n")
            zf.writestr("cda_fi_BLC_4_202611.csv", "CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_APLIC;VL_MERC_POS_FINAL;CD_ATIVO;DS_ATIVO;DT_FIM_VIGENCIA\n".encode("latin1")
                        + f"{f['B']};FB;Debêntures;100;AESLA9;DEB;2035-05-15\n{f['C']};FC;Debêntures;100;XXXX11;DEB;2030-01-01\n".encode("latin1"))
        with zipfile.ZipFile(buf) as zf:
            todos = fi_infra.ler_cda(zf, {"2" * 14})
        self.assertEqual(set(todos), {"2" * 14, "4" * 14})   # quem pesa menos de 5% é caixa e não é aberto
        pos = etf_cvm._posicoes({"pl": 100, "linhas": fi_infra.abrir(todos, "2" * 14)[0]})
        self.assertEqual([(p["nome"], p["tipo"], p["vencimento"], p["valor"]) for p in pos], [("AESLA9", "Debêntures", "2035-05-15", 97.0), ("FC", "Cotas de fundos", None, 3.0)])

    def test_emissor_e_indice_da_lista_de_debentures(self):
        raw = "aviso\n\nCodigo do Ativo\tEmpresa        \tSerie\tindice\tCriterio\nAESLA9    \tRGE SUL S/A\t UNI\tIPCA\t x\n".encode("latin1")
        self.assertEqual(fi_infra.ler_debentures(raw), {"AESLA9": {"emissor": "RGE SUL S/A", "indice": "IPCA"}})


class TestQuemTem(Base):
    def test_cota_de_fiagro_e_infra_conta_mesmo_sem_o_tipo_na_cvm(self):
        import acao_cvm
        cda = os.path.join(self.pasta, "cda.zip")
        with zipfile.ZipFile(cda, "w") as zf:
            zf.writestr("cda_fi_BLC_4_202608.csv", "CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_APLIC;TP_ATIVO;VL_MERC_POS_FINAL;CD_ATIVO\n")
            zf.writestr("cda_fi_BLC_2_202608.csv", "CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_ATIVO;VL_MERC_POS_FINAL;CNPJ_FUNDO_CLASSE_COTA\n"
                        + "".join(f"9;DONO;Outros;5;{c * 14}\n" for c in "127"))
            zf.writestr("cda_fi_PL_202608.csv", "CNPJ_FUNDO_CLASSE;VL_PATRIM_LIQ\n9;50\n")
        self.papel("AGRO11", ISIN)
        with zipfile.ZipFile(cda) as zf, mock.patch.object(acao_cvm, "_abrir", return_value=zf):
            acao_cvm._ler_posse("202608")
        with mock.patch.object(acao_cvm, "preparar", return_value=False), mock.patch.object(acao_cvm, "_etfs_com", return_value={"mes": None, "itens": []}):
            d, infra, nada = (acao_cvm.quem_tem(t) for t in ("AGRO11", "INFR11", "XXXX11"))
        self.assertEqual((d["total"], d["mes"], d["fundos"][0]["pct"]), (1, "2026-08", 10.0))
        self.assertEqual((infra["total"], nada["total"]), (1, 0))


class TestPapelParado(unittest.TestCase):
    def test_preco_velho_nao_vira_pvp(self):
        fundo = {"ok": True, "vp_cota": 84.85, "fonte": "CVM"}
        velho = lobos_v2.avaliar_fundo("HCRA11", {"preco": 10.22, "ultimo_pregao": num(HOJE - timedelta(days=200))}, fundo)
        vivo = lobos_v2.avaliar_fundo("HCRA11", {"preco": 42.425, "ultimo_pregao": num(HOJE - timedelta(days=3))}, fundo)
        self.assertEqual((velho["p_vp"], velho["parado_desde"]), (None, (HOJE - timedelta(days=200)).isoformat()))
        self.assertEqual((vivo["p_vp"], vivo["parado_desde"]), (0.5, None))


if __name__ == "__main__":
    unittest.main()
