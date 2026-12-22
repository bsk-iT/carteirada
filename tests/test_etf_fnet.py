"""Informes, custo e diferença para o índice de ETF, sem rede: src/etf_fnet.py."""
import os
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import ativo_historico  # noqa: E402
import benchmarks  # noqa: E402
import bolsa_eventos as be  # noqa: E402
import bolsa_historica as bh  # noqa: E402
import etf_cvm  # noqa: E402
import etf_fnet as fn  # noqa: E402
import fii_cvm  # noqa: E402
from etf_indices import INDICES  # noqa: E402

CNPJ = "10406511000161"


def estado(**k) -> dict:
    return {"ate_id": 0, "dias": {}, "balancetes": {}, "proventos": {}, "regulamento": None, "pendentes": [], "faltam": [], "lido_em": time.time(), **k}


def dias(*linhas) -> dict:
    return {d: [i, [cota, pl, 100]] for i, (d, cota, pl) in enumerate(linhas, 1)}


def informe(dia: str, cota: str, cabecalho: bool = False) -> bytes:
    c = f"<CNPJ_FDO>{CNPJ}</CNPJ_FDO>"
    return (f"<?xml version='1.0'?><DOC_ARQ><CAB_INFORM><DT_COMPT>{dia}</DT_COMPT>{c if cabecalho else ''}</CAB_INFORM><LISTA_INFORM><INFORM>{'' if cabecalho else c}"
            f"<VL_QUOTA>{cota}</VL_QUOTA><PATRIM_LIQ>1.000,50</PATRIM_LIQ><NR_COTST>12</NR_COTST></INFORM></LISTA_INFORM></DOC_ARQ>").encode()


class Leitura(unittest.TestCase):
    def test_informe_novo_antigo_e_de_outro_fundo(self):
        for antigo in (False, True):
            self.assertEqual(fn.ler_informe(informe("21/12/2026", "164,926346000000", antigo), CNPJ), ("2026-12-21", [164.926346, 1000.5, 12]))
        self.assertIsNone(fn.ler_informe(informe("21/12/2026", "1,00"), "0" * 14))
        self.assertIsNone(fn.ler_informe(informe("21/12/2026", "0,00"), CNPJ))

    def test_balancete_em_centavos_e_estorno(self):
        conta = lambda c, v, s: f"<Conta><CodigoConta>{c}</CodigoConta><ValorSaldo>{v}</ValorSaldo><SinalValorSaldo>{s}</SinalValorSaldo></Conta>"  # noqa: E731
        b = fn.ler_balancete(f"<D><Balancete>{conta(fn.DESPESAS, 12345, '-')}{conta('81781001', 100, '+')}{conta('999', 5, '-')}</Balancete></D>".encode())
        self.assertEqual((b[fn.DESPESAS], b["81781001"], "999" in b), (123.45, -1.0, False))

    def test_provento_so_do_ticker_e_ultimo_aviso_vale(self):
        xml = lambda tk, v: (f"<D><Provento><CodNegociacao>{tk}</CodNegociacao><Rendimento><DataBase>2026-12-07</DataBase><ValorProvento>{v}</ValorProvento>"  # noqa: E731
                             "<DataPagamento>2026-12-14</DataPagamento></Rendimento></Provento></D>").encode()
        self.assertEqual(fn.ler_proventos(xml("OUTR11", "1"), "NDIV"), [])
        e = estado(proventos={"9": fn.ler_proventos(xml("NDIV11", "0.7553774"), "NDIV"), "10": fn.ler_proventos(xml("NDIV11", "0.76"), "NDIV")})
        self.assertEqual([(p["data_com"], p["pagamento"], p["valor"]) for p in fn.proventos(e)], [("2026-12-07", "2026-12-14", 0.76)])


class Contas(unittest.TestCase):
    def test_desdobramento_de_cota_sai_da_serie_e_queda_de_mercado_fica(self):
        l = fn.cotas(estado(dias=dias(("2026-01-05", 100, 1000), ("2026-01-06", 10.1, 1010), ("2026-01-07", 5.5, 550))))
        self.assertEqual([round(x[1], 4) for x in l], [10.0, 10.1, 5.5])
        l = fn.cotas(estado(dias=dias(("2026-01-05", 1, 1000), ("2026-01-06", 10, 1000))))   # grupamento
        self.assertEqual([round(x[1], 4) for x in l], [10.0, 10.0])

    def custo(self, valores: list[float], primeiro_dia: str = "2025-01-31", taxa: list[float] | None = None) -> dict | None:
        meses = [f"{2025 + i // 12}-{i % 12 + 1:02d}" for i in range(len(valores))]   # começa em janeiro: a virada é o 4º valor
        bal = {m: [i, dict.fromkeys((fn.DESPESAS, *fn.PARTES), 0.0) | {fn.DESPESAS: v, fn.TAXA: t}] for i, (m, v, t) in enumerate(zip(meses, valores, taxa or valores))}
        d = {primeiro_dia: [1, [1, 1200.0, 100]], **{f"{m}-28": [1, [1, 1200.0, 100]] for m in meses}}
        return fn.custo(estado(balancetes=bal, dias=d))

    def test_custo_atravessa_virada_estorno_e_troca_de_exercicio(self):
        reto = [float(i) for i in range(1, 15)]
        self.assertEqual((self.custo(reto)["pct"], self.custo(reto)["meses"], self.custo(reto)["por_10_mil"]), (1.0, 12, 100.0))
        virada = [10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
        self.assertEqual(self.custo(virada)["pct"], 1.0)
        pct = lambda despesa: round(despesa / 1200 * 100, 4)  # noqa: E731
        ano = [10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]   # 12 meses de despesa 1, com a virada em abril
        com = lambda i, v: [*ano[:i], v, *ano[i + 1:]]  # noqa: E731
        self.assertEqual(self.custo(com(6, 2))["pct"], 1.0)      # UTLL11: balancete repetido se compensa no mês seguinte
        self.assertEqual(self.custo(com(4, 13))["pct"], 1.0)     # QQQI11: maio ainda com o saldo do exercício velho
        self.assertEqual(self.custo([*ano[:3], 4, 3.5, *ano[5:]])["pct"], 1.0)   # BOVA11: abril alto, estorno em maio
        # BDEF11: o total cai para 60% por estorno, mas a taxa de administração segue subindo
        self.assertEqual(self.custo([10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 4.2, 5.2, 6.2, 7.2], taxa=ano)["pct"], pct(12 - 3.8))
        # IVVB11: não virou em abril e foi acertado em dezembro
        self.assertEqual(self.custo([10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 9, 10, 11])["pct"], 1.0)
        # ESGB11: recomeça de fato em setembro
        self.assertEqual(self.custo([10, 11, 12, 1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 6])["pct"], 1.0)
        # ELAS11: a taxa é devolvida e o total segue subindo
        self.assertEqual(self.custo(ano, taxa=[5, 6, 7, 1, 0.2, 0.4, 0.6, 0.8, 1, 1.2, 1.4, 1.6, 1.8, 2])["pct"], 1.0)
        self.assertEqual(self.custo(ano, taxa=[0.0] * 14)["pct"], 1.0)   # taxa zerada: vale o total
        self.assertEqual(self.custo(ano, taxa=[0.0] * 10 + [1, 2, 3, 4])["pct"], 1.0)   # BOVX11: taxa zerada só na virada
        # T10R11: abril continua o exercício anterior, no mesmo ritmo; PACC11: ritmo muda muito depois da virada
        self.assertEqual(self.custo([10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23])["pct"], 1.0)
        self.assertEqual(self.custo([1.3, 2.4, 3.2, 2.1, 9, 16])["pct"], round((3.2 - 1.3 + 1.3 + 16) / 6 * 12 / 1200 * 100, 4))
        # 5PRE11: em abril, sem maio para comparar, o fundo novo já conta como recomeço
        self.assertEqual(self.custo([1, 2.5, 4.2, 6])["pct"], round((4.2 + 6) / 4 * 12 / 1200 * 100, 4))
        self.assertEqual(self.custo([10, 11, 12, 13], "2024-03-28")["pct"], 1.0)
        # XETH11: abril ainda com resto do ano anterior, acertado em maio
        self.assertEqual(self.custo([10, 11, 12, 4, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11])["pct"], 1.0)
        # GOLX11: fundo novo, com um mês de despesa antes da virada e cota crescendo
        self.assertEqual(self.custo([0.9, 1.0, 1.1, 1.0, 2.1, 3.2])["pct"], round((1.1 + 3.2) / 6 * 12 / 1200 * 100, 4))

    def test_patrimonio_medio_nao_muda_com_o_download_pela_metade(self):
        bal = {f"2026-0{m}": [1, dict.fromkeys((fn.DESPESAS, *fn.PARTES), float(m))] for m in range(1, 5)}
        fins = dias(("2026-01-31", 1, 100), ("2026-02-28", 1, 100), ("2026-03-31", 1, 100), ("2026-04-30", 1, 400))
        cheio = {**dias(*((f"2026-04-{d:02d}", 1, 400) for d in range(1, 30))), **fins}
        a, b = (fn.custo(estado(balancetes=bal, dias=d, pendentes=[{"id": 1}]))["patrimonio_medio"] for d in (fins, cheio))
        self.assertEqual((a, b), (175.0, 175.0))

    def test_custo_de_fundo_novo_e_mes_faltando(self):
        self.assertIsNone(self.custo([1, 2]))
        self.assertEqual((self.custo([1, 2, 3])["pct"], self.custo([1, 2, 3])["meses"]), (1.0, 3))
        self.assertEqual(self.custo([50, 51, 52, 53], "2024-06-30")["meses"], 3)   # fundo velho: o primeiro acumulado não é um mês
        e = {"2026-01": 1.0, "2026-03": 3.0, "2026-04": 4.0}
        bal = {m: [1, dict.fromkeys((fn.DESPESAS, *fn.PARTES), v)] for m, v in e.items()}
        self.assertIsNone(fn.custo(estado(balancetes=bal, dias=dias(("2025-01-31", 1, 1), ("2026-04-30", 1, 1)))))

    def test_provento_reinvestido_e_diferenca_nas_mesmas_datas(self):
        d = dias(("2025-12-30", 100, 1000), ("2026-06-30", 110, 1000), ("2026-07-01", 100, 1000), ("2026-12-30", 100, 1000), ("2026-12-31", 200, 1000))
        e = estado(dias=d)
        total = fn._retorno_total(fn.cotas(e), [{"tipo": "rendimento", "data_com": "2026-06-30", "valor": 10}], d)
        self.assertAlmostEqual(total[2][1], total[1][1])
        indice = {"t": ["2025-12-30", "2026-12-30"], "v": [1.0, 1.05], "ate": "2026-12-30"}
        r = fn.comparar(total, indice)   # o índice para em 30/12: a cota de 31/12 fica fora dos dois lados
        self.assertEqual((r["doze_meses"]["fundo_pct"], r["doze_meses"]["indice_pct"], r["doze_meses"]["diferenca"]), (10.0, 5.0, 5.0))
        self.assertEqual((r["anos"][0]["ano"], r["anos"][0]["ate"]), (2026, "2026-12-30"))
        self.assertIsNone(fn.comparar(total, None)["doze_meses"]["indice_pct"])

    def test_ano_que_o_indice_nao_cobre_inteiro_e_parcial(self):
        total = [("2024-12-30", 100.0), ("2025-06-30", 110.0), ("2025-12-30", 120.0), ("2026-01-30", 130.0)]
        r = fn.comparar(total, {"t": ["2024-12-30", "2025-06-30"], "v": [1.0, 1.1], "ate": "2025-06-30"})["anos"]
        self.assertEqual([(x["ano"], x["ate"], x["parcial"]) for x in r], [(2025, "2025-06-30", True)])

    def test_indice_que_comeca_depois_do_fundo(self):
        total = [("2020-01-02", 50.0), ("2022-05-02", 100.0), ("2026-05-04", 200.0)]
        r = fn.comparar(total, {"t": ["2022-05-02", "2026-05-04"], "v": [10.0, 19.0], "ate": "2026-05-04"})["inicio"]
        self.assertEqual((r["de"], r["fundo_pct"], r["indice_pct"]), ("2022-05-02", 100.0, 90.0))

    def test_toda_serie_da_tabela_existe(self):
        self.assertEqual({c for _, c in INDICES.values() if c} - set(benchmarks._TODOS), set())
        self.assertFalse({x["id"] for x in benchmarks.catalogo()} & set(benchmarks.SEGUIDOS))


class Coleta(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        for p in (mock.patch.object(fii_cvm, "CACHE", pasta.name), mock.patch.dict(etf_cvm._FALHOU, clear=True),
                  mock.patch.object(etf_cvm, "cnpj", lambda t: CNPJ), mock.patch.object(etf_cvm, "fundos_b3", lambda baixar=False: {"BOVA": {"tipo": "ETF", "cnpj": CNPJ}}),
                  mock.patch.object(fn.time, "sleep"), mock.patch.object(fn, "_get", self.get)):
            p.start()
            self.addCleanup(p.stop)
        self.lista, self.caidos, self.pedidos = [], set(), []

    def doc(self, i: int, atras: int, **k) -> None:
        ref = (date.today() - timedelta(days=atras)).strftime("%d/%m/%Y")
        self.lista.insert(0, {"id": i, "tipoDocumento": "Informe Diário", "categoriaDocumento": "Informes Periódicos", "dataReferencia": ref,
                              "dataEntrega": ref + " 10:00", "situacaoDocumento": "A", "status": "AC", **k})

    def get(self, rota: str) -> bytes:
        import json
        if rota.startswith("pesquisar"):
            s = int(rota.split("&s=")[1].split("&")[0])
            return json.dumps({"recordsTotal": len(self.lista), "data": self.lista[s:s + fn.POR_PAGINA]}).encode()
        i = int(rota.split("=")[1])
        self.pedidos.append(i)
        if i in self.caidos:
            raise OSError("caiu")
        return informe(next(x["dataReferencia"] for x in self.lista if x["id"] == i), f"{i},00")

    def test_primeira_leitura_curta_completa_depois_e_so_pede_o_novo(self):
        for i in range(1, 251):
            self.doc(i, 1000 - i)          # 250 dias antigos, em três páginas
        self.doc(300, 2)
        e = fn.documentos("BOVA11")
        self.assertIn(300, self.pedidos)
        self.assertLess(len(e["dias"]), 15)
        self.assertEqual(len(e["dias"]) + len(e["pendentes"]), 251)
        fn._completar("BOVA", CNPJ)
        e = fn.documentos("BOVA11")
        self.assertEqual((len(e["dias"]), e["pendentes"], sorted(self.pedidos)), (251, [], sorted({*range(1, 251), 300})))
        self.pedidos.clear()
        self.doc(301, 1)
        with mock.patch.object(fn, "VALIDADE_H", 0):
            fn.documentos("BOVA11")
        self.assertEqual(self.pedidos, [301])

    def test_arquivo_que_caiu_volta_e_reentrega_vale_a_ultima(self):
        self.doc(1, 3)
        self.doc(2, 3)
        self.doc(3, 2)
        self.doc(4, 1, status="IC")
        self.caidos = {3}
        self.assertEqual([x["id"] for x in fn.documentos("BOVA11")["faltam"]], [3])
        self.caidos = set()
        with mock.patch.object(fn, "VALIDADE_H", 0):
            e = fn.documentos("BOVA11")
        self.assertEqual((e["faltam"], [v[0] for _, v in sorted(e["dias"].items())]), ([], [2, 3]))

    def test_pagina_html_no_lugar_do_arquivo_volta_depois_e_desiste(self):
        self.doc(1, 3)
        self.doc(2, 2)
        bom, html = self.get, lambda r: b"<html>manutencao</html>" if r.endswith("id=1") else bom(r)
        with mock.patch.object(fn, "VALIDADE_H", 0):
            with mock.patch.object(fn, "_get", html):
                self.assertEqual([x["id"] for x in fn.documentos("BOVA11")["faltam"]], [1])
            e = fn.documentos("BOVA11")
            self.assertEqual((e["faltam"], len(e["dias"])), ([], 2))
            self.doc(3, 1)
            with mock.patch.object(fn, "_get", lambda r: b"%PDF" if r.endswith("id=3") else bom(r)):
                self.assertEqual(fn.documentos("BOVA11")["faltam"], [])   # não é informe: pedir de novo não muda
            self.doc(4, 1)
            self.caidos = {4}
            for _ in range(8):
                e = fn.documentos("BOVA11")
            self.assertEqual([x["id"] for x in e["faltam"]], [4])
            self.caidos = set()
            self.assertIn(4, [v[0] for v in fn.documentos("BOVA11")["dias"].values()])

    def test_cache_corrompido_le_tudo_de_novo(self):
        self.doc(1, 3)
        fn.documentos("BOVA11")
        arq = fn._arquivo(CNPJ)
        with open(arq, "rb") as fh:
            b = bytearray(fh.read())
        for ruim in (b[:10] + b"\xff" + b[11:], b[:20], b"lixo"):
            with open(arq, "wb") as fh:
                fh.write(ruim)
            self.assertEqual(len(fn.documentos("BOVA11")["dias"]), 1)

    def test_fnet_fora_do_ar_mantem_o_guardado(self):
        self.assertTrue(fn.documentos("BOVA11") is not None)
        with mock.patch.object(fn, "_get", side_effect=OSError("fora")), mock.patch.object(fn, "VALIDADE_H", 0):
            self.assertIsNotNone(fn.documentos("BOVA11"))
        self.assertEqual(fn._NA_TELA, [])


class Proventos(unittest.TestCase):
    """O aviso vigente do fundo corrige a lista da B3 e traz o que ela não tem."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        p = mock.patch.dict(os.environ, {"CARTEIRADA_BOLSA_DB_PATH": os.path.join(pasta.name, "b.db")})
        p.start()
        self.addCleanup(p.stop)
        self.conn = bh.conectar()
        self.addCleanup(self.conn.close)
        with self.conn:
            self.conn.execute("INSERT INTO ativo_b3 VALUES ('GDIV11','GDIV','CI','14','BRGDIVCTF000',20200101,20261221)")

    def coletar(self, na_b3: list, avisos: dict) -> list:
        import json
        bruto = json.dumps([{"cashDividends": [{"isinCode": "BRGDIVCTF000", "label": "RENDIMENTO", "lastDatePrior": d, "rate": v, "paymentDate": "08/12/2026"} for d, v in na_b3]}])
        self.baixou = []
        doc = lambda tk, baixar=True: self.baixou.append(baixar) or estado(proventos=avisos)  # noqa: E731
        with mock.patch.object(be, "_pedir_b3", lambda *a: bruto.encode()), mock.patch.object(be, "_eh_etf", lambda t: True), mock.patch.object(fn, "documentos", doc):
            be.coletar_b3(self.conn, "GDIV11")
        return [tuple(r) for r in self.conn.execute("SELECT data_com, valor FROM evento WHERE ticker = 'GDIV11' AND fonte = 'b3' ORDER BY data_com")]

    def test_correcao_e_provento_antigo_vem_do_aviso(self):
        aviso = lambda d, v: [{"tipo": "rendimento", "data_com": d, "pagamento": None, "valor": v}]  # noqa: E731
        r = self.coletar([("17/11/2026", "0,76609292"), ("20/10/2026", "0,79")], {"1": aviso("2026-11-17", 0.90097534), "2": aviso("2024-01-10", 0.5)})
        self.assertEqual((r, self.baixou), ([(20240110, 0.5), (20261020, 0.79), (20261117, 0.90097534)], [True]))

    def test_provento_que_so_a_b3_publicou_fica_quando_a_janela_anda(self):
        avisos = {"1": [{"tipo": "rendimento", "data_com": "2024-01-10", "pagamento": None, "valor": 0.5}]}
        self.coletar([("20/10/2025", "0,79")], avisos)
        self.assertEqual(self.coletar([("17/11/2026", "0,90")], avisos), [(20240110, 0.5), (20251020, 0.79), (20261117, 0.9)])
        self.assertEqual([p["data_com"] for p in fn._so_na_b3("GDIV11", avisos["1"])], ["2025-10-20", "2026-11-17"])

    def test_aviso_que_a_memoria_nao_tem_entra_ao_abrir_a_ficha(self):
        self.coletar([("17/11/2026", "0,90")], {})
        avisos = [{"tipo": "rendimento", "data_com": d, "pagamento": None, "valor": v} for d, v in (("2024-01-10", 0.5), ("2026-11-17", 0.9))]
        self.coletar([("20/10/2026", "0,79"), ("17/11/2026", "0,80")], {})   # um só da B3 e um com valor corrigido depois
        with mock.patch.object(be, "_pedir_b3", side_effect=OSError("B3 fora do ar")), \
                mock.patch.object(fn, "documentos", lambda tk, baixar=True: estado(proventos={"1": avisos})), \
                mock.patch.object(be, "juntar_avisos_etf", wraps=be.juntar_avisos_etf) as gravou:
            for _ in range(2):
                self.assertEqual([p["data_com"] for p in fn._so_na_b3("GDIV11", avisos)], ["2026-10-20"])
            fn._so_na_b3("FORA11", avisos)
        self.assertEqual(gravou.call_count, 1)   # a segunda abertura não grava de novo, e papel fora da lista da bolsa não entra
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT data_com, valor FROM evento ORDER BY data_com")],
                         [(20240110, 0.5), (20261020, 0.79), (20261117, 0.9)])

    def test_coleta_nao_grava_no_meio_da_juncao(self):
        import sqlite3
        self.coletar([("20/10/2026", "0,79")], {})
        outra = sqlite3.connect(os.environ["CARTEIRADA_BOLSA_DB_PATH"], timeout=0)
        self.addCleanup(outra.close)
        gravar, barrado = be.gravar_eventos, []

        def no_meio(*a):
            try:
                outra.execute("DELETE FROM evento")
            except sqlite3.OperationalError as x:
                barrado.append(str(x))
            return gravar(*a)
        avisos = [{"tipo": "rendimento", "data_com": "2024-01-10", "pagamento": None, "valor": 0.5}]
        with mock.patch.object(be, "gravar_eventos", no_meio), mock.patch.object(fn, "documentos", lambda tk, baixar=True: estado(proventos={"1": avisos})):
            be.juntar_avisos_etf(self.conn, "GDIV11")
        self.assertEqual((len(barrado), self.conn.in_transaction), (1, False))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT data_com FROM evento ORDER BY data_com")], [20240110, 20261020])

    def test_etf_que_nao_distribui_nao_dispara_leitura(self):
        self.assertEqual((self.coletar([], {}), self.baixou), ([], [False]))


class Contrato(unittest.TestCase):
    def informes(self, e: dict, px: dict) -> dict:
        with mock.patch.object(etf_cvm, "_etf", lambda t: {"tipo": "ETF"}), mock.patch.object(fn, "documentos", lambda t: e), \
                mock.patch.object(ativo_historico, "precos", lambda t: px), mock.patch.object(fn, "_so_na_b3", lambda t, p: self.b3):
            return fn.informes("XXXX11")

    b3: list = []

    def test_provento_so_da_b3_entra_no_retorno(self):
        self.b3 = [{"tipo": "rendimento", "data_com": "2026-01-06", "pagamento": None, "valor": 10}]
        e = estado(dias=dias(("2026-01-05", 100, 1000), ("2026-01-06", 90, 1000), ("2026-01-07", 80, 1000)),
                   proventos={"1": [{"tipo": "rendimento", "data_com": "2026-01-05", "pagamento": None, "valor": 10}]})
        d = self.informes(e, {"ok": False})
        self.assertEqual(d["retorno"]["inicio"]["fundo_pct"], 0.0)

    def test_retorno_comeca_no_primeiro_provento_conhecido(self):
        e = estado(dias=dias(("2025-01-02", 100, 1000), ("2025-06-02", 90, 1000), ("2026-06-02", 99, 1000)),
                   proventos={"1": [{"tipo": "rendimento", "data_com": "2025-06-10", "pagamento": None, "valor": 1.0}]})
        d = self.informes(e, {"ok": True, "t": [], "c": [], "total_desde": "2025-06-02"})
        self.assertEqual((d["retorno_desde"], d["retorno"]["inicio"]["de"], d["indice"]), ("2025-06-02", "2025-06-02", None))

    def test_marca_ex_sem_valor_nao_vira_retorno_e_depositaria_nao_vira_cotista(self):
        e = estado(dias={"2026-01-02": [1, [10, 1000, 2]], "2026-01-05": [2, [11, 1000, 2]]})
        d = self.informes(e, {"ok": True, "t": [], "c": [], "total_desde": None})
        self.assertEqual((d["sem_valor"], d["retorno"]["inicio"], d["cotistas"]), (True, None, None))
        self.assertEqual(self.informes(e, {"ok": False})["retorno"]["inicio"]["fundo_pct"], 10.0)
        self.assertTrue(self.informes(estado(), {"ok": False})["vazio"])


class RendaFixa(unittest.TestCase):
    px = {"ok": True, "t": ["2026-01-08", "2026-01-09"], "c": [100.0, 101.0], "a": [100.0, 101.0], "proventos": [], "fonte": "Yahoo Finance"}

    def juntar(self, e):
        with mock.patch.object(fn, "documentos", lambda tk, baixar=True: e), mock.patch.object(fn, "completar"):
            return ativo_historico._com_cota_oficial("B5P211", self.px)

    def test_cota_oficial_cobre_o_trecho_antigo(self):
        d = dias(("2026-01-05", 98, 1000), ("2026-01-06", 110, 1000), ("2026-01-07", 99, 1000), ("2026-01-08", 100, 1000))
        aviso = [{"tipo": "rendimento", "data_com": "2026-01-06", "pagamento": None, "valor": 11.0}]
        r = self.juntar(estado(dias=d, proventos={"1": aviso}))
        self.assertEqual((r["t"], r["c"]), (["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09"], [98, 110, 99, 100.0, 101.0]))
        self.assertAlmostEqual(r["a"][1], 99.0)   # 110 menos o provento de 11 pago no dia seguinte
        self.assertEqual(r["proventos"], [("2026-01-07", 11.0)])

    def test_historico_incompleto_nao_entra(self):
        self.assertIs(self.juntar(estado(dias=dias(("2026-01-05", 98, 1000)), pendentes=[{"id": 1}])), self.px)
        self.assertIs(self.juntar(None), self.px)


if __name__ == "__main__":
    unittest.main()
