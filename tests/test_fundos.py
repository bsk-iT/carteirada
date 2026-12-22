"""Fundos fora da bolsa: leitura do informe da CVM, desdobramento, pagamento ao cotista, retorno e carteira."""
import datetime
import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import etf_cvm
import fundos

A, B, C = "11111111000111", "22222222000122", "33333333000133"
NOVO = "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;ID_SUBCLASSE;DT_COMPTC;VL_TOTAL;VL_QUOTA;VL_PATRIM_LIQ;CAPTC_DIA;RESG_DIA;NR_COTST"


def fmt(c):
    return fundos._cnpj_cvm(c)


def linhas_mes(ids, *linhas):
    return fundos.ler_informe(("\n".join((NOVO, *linhas)) + "\n").encode("latin1"), ids)


class Leitura(unittest.TestCase):
    def test_formatos_antigo_e_novo_e_subclasse(self):
        antigo = f"CNPJ_FUNDO;DT_COMPTC;VL_TOTAL;VL_QUOTA;VL_PATRIM_LIQ;CAPTC_DIA;RESG_DIA;NR_COTST\r\n{fmt(A)};2016-03-01;1;2.5;1000;10;5;7\r\n"
        r = fundos.ler_informe(antigo.encode(), {A: 1})[0]
        self.assertEqual((r[0], r[1], r[2], r[4], r[8]), (1, 201603, 1 << 1, 2.5, 7))
        novas = linhas_mes({A: 1, f"{A}-SUB1": 2}, f"X;{fmt(A)};;2026-03-02;1;10;1000;0;0;9", f"X;{fmt(A)};SUB1;2026-03-02;1;20;500;0;0;3",
                           f"X;{fmt(B)};;2026-03-02;1;10;1000;0;0;9")
        self.assertEqual([(x[0], x[4]) for x in novas], [(1, 10.0), (2, 20.0)])   # B não está no catálogo

    def test_cota_zero_nao_vira_preco_e_dia_repetido_fica_com_a_ultima(self):
        r = linhas_mes({A: 1}, f"X;{fmt(A)};;2026-03-02;1;0;0;0;0;0", f"X;{fmt(A)};;2026-03-03;1;10;100;0;0;1", f"X;{fmt(A)};;2026-03-03;1;11;110;0;0;1")[0]
        self.assertEqual((r[2], r[4], r[6]), (1 << 3, 11.0, 11.0))
        self.assertEqual(linhas_mes({A: 1}, f"X;{fmt(A)};;2026-03-02;1;0;0;0;0;0"), [])

    def test_desdobramento_nao_e_queda(self):
        r = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 10.1, 1.01e6, 0, 0, 5)])
        self.assertAlmostEqual(r[9], 0.1)
        self.assertEqual(r[10:], (0, 0))
        v = memoryview(r[1]).cast("f")
        self.assertAlmostEqual(v[1] / v[0], 1.01, places=5)

    def test_erro_que_volta_nao_deixa_residuo(self):
        um_dia = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 45, 4.5e5, 0, 0, 5), (3, 99, 1e6, 0, 0, 5)])
        self.assertEqual((um_dia[0], um_dia[9], um_dia[10]), (1 << 1 | 1 << 3, 1.0, 0))
        dias = fundos.resumir_mes([(1, 677.8, 1e6, 0, 0, 5), (2, 0.1, 1e6, 0, 0, 5), (3, 0.1, 1e6, 0, 0, 5), (4, 677.1, 0.999e6, 0, 0, 5)])
        v = memoryview(dias[1]).cast("f")
        self.assertAlmostEqual(dias[9], 1.0, places=9)
        self.assertAlmostEqual(v[3] / v[0], 677.1 / 677.8, places=5)

    def test_queda_real_nao_e_salto_mas_cota_errada_e(self):
        real = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 55, 5.5e5, 0, 0, 5)])
        com_resgate = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 55, 4.5e5, 0, 1e5, 5)])
        errada = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 41, 1e6, 0, 0, 5)])   # não fecha com 2 nem com 3 cotas novas
        alta = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 170, 1.7e6, 0, 0, 5)])
        self.assertEqual([x[10] for x in (real, com_resgate, errada, alta)], [0, 0, 1, 1])

    def test_pagamento_ao_cotista_e_diferente_de_resgate(self):
        pagou = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 99, 9.9e5, 0, 1e4, 5)])
        resgate = fundos.resumir_mes([(1, 100, 1e6, 0, 0, 5), (2, 100, 9.9e5, 0, 1e4, 5)])
        self.assertEqual((pagou[11], resgate[11]), (1, 0))


class Banco(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        p = mock.patch.dict(os.environ, {"CARTEIRADA_FUNDOS_DB_PATH": os.path.join(self.dir.name, "f.db")})
        p.start()
        self.addCleanup(p.stop)

    def gravar(self, series, **cad):
        """series: {chave: [(data, cota, pl, capt, resg, cotistas)]}"""
        conn = fundos.conectar()
        with conn:
            for i, (chave, dias) in enumerate(series.items(), 1):
                c = {"nome": f"FUNDO {i}", "classe": "Renda Fixa", "tipo": "RF", "publico": "Público Geral", "exclusivo": 0, "fechado": 0, "taxa": 1.0, **cad.get("c" + chave[:1], {})}
                conn.execute("INSERT INTO fundo VALUES (?, ?)", (i, chave))
                conn.execute("INSERT INTO cadastro VALUES (?,?,?,?,?,?,?,0,?,?,'{}')", (chave, c["nome"], fundos._sem_acento(c["nome"] + " " + chave), c["classe"], c["tipo"],
                                                                                    c["publico"], c["exclusivo"], c["fechado"], c["taxa"]))
                meses = {}
                for d, *resto in dias:
                    meses.setdefault(int(d[:4] + d[5:7]), []).append((int(d[8:]), *resto))
                for am, x in meses.items():
                    conn.execute(f"INSERT INTO mes VALUES ({','.join('?' * 14)})", (i, am, *fundos.resumir_mes(x)))
        fundos._resumir(conn)
        conn.close()

    @staticmethod
    def diario(dias=800, cota=lambda i: 1.0005 ** i, pl=1e6, cotistas=50, fim=None):
        fim = fim or datetime.date.today()
        ds = [fim - datetime.timedelta(days=dias - 1 - i) for i in range(dias)]
        return [(d.isoformat(), 100 * cota(i), pl * cota(i), 0, 0, cotistas) for i, d in enumerate(ds)]

    def resumo(self, chave):
        conn = fundos.conectar()
        try:
            return dict(conn.execute("SELECT * FROM resumo WHERE chave = ?", (chave,)).fetchone())
        finally:
            conn.close()

    def test_retorno_do_resumo_bate_com_a_serie_e_atravessa_desdobramento_na_virada_do_mes(self):
        dias = self.diario()
        corte = next(i for i in range(len(dias) - 60, 0, -1) if dias[i][0].endswith("-01"))
        dias = [(d, c / (10 if i >= corte else 1), pl, a, r, n) for i, (d, c, pl, a, r, n) in enumerate(dias)]
        self.gravar({A: dias})
        t, v = fundos.serie(A)
        self.assertEqual(len(t), 800)
        self.assertLess(max(abs(b / a - 1) for a, b in zip(v, v[1:])), 0.001)
        i = t.index(fundos._mes_antes(t[-1], 12))
        self.assertAlmostEqual(self.resumo(A)["m12"], (v[-1] / v[i] - 1) * 100, places=3)
        self.assertIsNone(self.resumo(A)["m36"])   # o fundo não existia

    def test_periodo_sem_informe_nao_vira_retorno(self):
        dias = self.diario()
        alvo = fundos._mes_antes(dias[-1][0], 12)
        longe = (datetime.date.fromisoformat(alvo) - datetime.timedelta(days=15)).isoformat()
        self.gravar({A: [d for d in dias if not longe < d[0] <= alvo]})
        self.assertIsNone(self.resumo(A)["m12"])

    def test_mes_antes_respeita_o_fim_do_mes(self):
        self.assertEqual([fundos._mes_antes("2024-03-31", 1), fundos._mes_antes("2026-01-15", 1), fundos._mes_antes("2024-02-29", 12)], ["2024-02-29", "2025-12-15", "2023-02-28"])

    def test_lista_filtra_e_poe_retorno_que_nao_vale_no_fim(self):
        def paga(i):
            return 1.002 ** i
        pagador = self.diario(cota=paga)
        for k in (300, 500):   # dois pagamentos de 1%
            d, c, pl, *_ = pagador[k]
            pagador = pagador[:k] + [(d2, c2 * .99, pl2 * .99, a, r, n) for d2, c2, pl2, a, r, n in pagador[k:]]
            d, c, pl, _, _, n = pagador[k]
            pagador[k] = (d, c, pl, 0, pagador[k - 1][2] * .012, n)
        velho = self.diario(fim=datetime.date.today() - datetime.timedelta(days=60))
        self.gravar({A: self.diario(), B: pagador, C: self.diario(cotistas=1), "44444444000144": velho}, c4={"nome": "FUNDO AÇÃO VELHO"})
        self.assertEqual(self.resumo(B)["pagou"], 1)
        l = fundos.lista(ordem="m12")
        self.assertEqual([x["chave"] for x in l["itens"]], [A, B])   # B rendeu mais, mas o número não vale
        self.assertEqual(fundos.lista(todos=True)["total"], 4)
        self.assertEqual([x["chave"] for x in fundos.lista(q="acao velho", todos=True)["itens"]], ["44444444000144"])
        self.assertEqual([x["chave"] for x in fundos.lista(q=fmt(B))["itens"]], [B])
        self.assertEqual(fundos.lista(q="100%_")["total"], 0)
        self.assertEqual(fundos.lista(pagina=99)["pagina"], 1)
        self.assertEqual(fundos.lista(ordem="nome; DROP TABLE resumo")["total"], 2)

    def test_analise_recusa_fundo_que_paga_e_avisa_o_fechado(self):
        dias = self.diario()
        k = 400
        dias = dias[:k] + [(d, c * .97, pl * .97, a, r, n) for d, c, pl, a, r, n in dias[k:]]
        dias[k] = (*dias[k][:4], dias[k - 1][2] * .03, dias[k][5])
        self.gravar({A: dias, B: self.diario()}, c1={"fechado": 1}, c2={"fechado": 1})
        self.assertIn("paga rendimento", fundos.precos(A)["erro"])
        self.assertTrue(any("Fundo fechado" in x for x in fundos.precos(B)["avisos_memoria"]))
        self.assertFalse(fundos.precos(C)["ok"])
        import fii_analise
        self.assertIn("paga rendimento", fii_analise.analise(A)["erro"])

    def test_leitura_interrompida_continua_e_falha_chega_na_tela(self):
        self.assertFalse(fundos.estado()["pronto"])
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("inf.csv", f"{NOVO}\nX;{fmt(A)};;2026-03-02;1;10;1000;0;0;9\n")
        catalogo = [(A, "F", "F", "Renda Fixa", "RF", "Público Geral", 0, 0, 0, 1.0, "{}")] * 1
        lidos = []

        def baixar(url):
            if url.startswith("cat"):
                return b"", ""
            lidos.append(url)
            if url == "dois" and lidos.count("dois") == 1:
                raise OSError("queda")
            return z.getvalue(), "m1"

        def guardar(conn):
            with conn:
                conn.executemany("INSERT OR REPLACE INTO cadastro VALUES (?,?,?,?,?,?,?,?,?,?,?)", catalogo)
                conn.execute("INSERT OR IGNORE INTO fundo (chave) VALUES (?)", (A,))
        with mock.patch.multiple(fundos, _baixar=baixar, _guardar_catalogo=guardar, _marca=lambda u: "m1", _arquivos=lambda: [("202603", "um"), ("202602", "dois")]):
            fundos._coletar()
            self.assertIn("parou", fundos.estado()["erro"])
            self.assertFalse(fundos._ESTADO["lendo"])
            fundos._coletar()
        self.assertEqual(lidos, ["um", "dois", "dois"])   # o que já foi lido não é baixado de novo
        e = fundos.estado()
        self.assertEqual((e["erro"], e["completo"], e["pronto"], e["desde"]), ("", True, True, "2026-02"))


    def test_carteira_nao_baixa_nada_sem_aceite_nem_de_cnpj_desconhecido(self):
        with mock.patch.object(fundos, "_zip_carteira", side_effect=AssertionError("baixou")):
            self.assertFalse(fundos.carteira(A)["ok"])
            self.assertFalse(os.path.exists(fundos.caminho_banco()))
            self.gravar({B: self.diario()})
            self.assertFalse(fundos.carteira(A)["ok"])

    def test_banco_que_nao_abre_vira_erro_e_nao_trava_a_leitura(self):
        os.makedirs(fundos.caminho_banco())   # pasta no lugar do arquivo
        with mock.patch.dict(fundos._ESTADO, lendo=True, erro=""):
            fundos._coletar()
            self.assertEqual((fundos._ESTADO["lendo"], "parou" in fundos._ESTADO["erro"]), (False, True))
            self.assertEqual((fundos.estado()["ok"], "abrir" in fundos.estado()["erro"]), (False, True))


class Catalogo(unittest.TestCase):
    def test_registro_repetido_taxa_absurda_e_subclasse(self):
        cab = ("ID_Registro_Fundo;ID_Registro_Classe;CNPJ_Classe;Tipo_Classe;Situacao;Denominacao_Social;Classificacao;Classificacao_Anbima;Publico_Alvo;Exclusivo;"
               "Forma_Condominio;Indicador_Desempenho;Classe_Cotas;Custodiante;Auditor;Data_Constituicao")
        linha = lambda i, nome, tipo="FIF": f"1;{i};{A};Classes de Cotas de Fundos {tipo};Em Funcionamento Normal;{nome};Ações;Livre;Público Geral;N;Aberto;Ibovespa;N;;;2020-01-01"
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("registro_fundo.csv", "ID_Registro_Fundo;Gestor;Administrador;Data_Constituicao\n1;GESTORA É;ADM;2019-01-01".encode("latin1"))
            f.writestr("registro_classe.csv", "\n".join((cab, linha(5, "VELHO"), linha(6, 'FUNDO "X RESPONSABILIDADE LIMITADA'), linha(7, "FIP", "FIP").replace(A, B))).encode("latin1"))
            f.writestr("registro_subclasse.csv", "ID_Registro_Classe;ID_Subclasse;Situacao;Denominacao_Social;Publico_Alvo;Exclusivo;Forma_Condominio;Previdenciario\n"
                                                 "6;SUB1;Em Funcionamento Normal;SUBCLASSE UM;Profissional;N;Aberto;S")
        extrato = f"CNPJ_FUNDO_CLASSE;DT_COMPTC;TAXA_ADM;EXISTE_TAXA_PERFM\n{fmt(A)};2025-01-01;450000;N\n{fmt(A)};2020-01-01;2;N\n"
        out = {x[0]: x for x in fundos.montar_catalogo(z.getvalue(), extrato.encode())}
        self.assertEqual(sorted(out), [A, f"{A}-SUB1"])
        self.assertEqual((out[A][1], out[A][9], out[A][7]), ('FUNDO "X', None, 0))   # taxa declarada em reais não é percentual
        self.assertIn("GESTORA E", out[A][2])
        self.assertEqual((out[f"{A}-SUB1"][5], out[f"{A}-SUB1"][7]), ("Profissional", 1))


class Carteira(unittest.TestCase):
    def test_abre_o_fundo_investido_e_nao_confunde_quem_so_aparece_como_cota(self):
        blocos = {
            "cda_fi_PL_202611.csv": f"CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;VL_PATRIM_LIQ\n{fmt(A)};DONO;1000\n{fmt(B)};MASTER;2000\n",
            "cda_fi_BLC_2_202611.csv": f"CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_APLIC;VL_MERC_POS_FINAL;CNPJ_FUNDO_CLASSE_COTA\n{fmt(C)};OUTRO;Cotas de Fundos;5;{fmt(A)}\n{fmt(A)};DONO;Cotas de Fundos;1000;{fmt(B)}\n",
            "cda_fi_BLC_5_202611.csv": f"CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;TP_APLIC;VL_MERC_POS_FINAL;EMISSOR\n{fmt(B)};MASTER;Depósitos a prazo e outros títulos de IF;2000;BANCO X",
        }
        out = fundos.ler_carteira({k: v.encode("latin1") for k, v in blocos.items()}, A)
        self.assertEqual(sorted(out), [A, B])
        import fi_infra
        linhas, caminho = fi_infra.abrir(out, A)
        self.assertEqual([(x["e"], x["v"]) for x in linhas], [("BANCO X", 1000)])
        self.assertEqual(len(caminho), 1)

    def test_opcao_vendida_e_swap_a_pagar_sao_divida(self):
        pos = etf_cvm._posicoes({"pl": 100, "linhas": [{"t": "Opções - Posições titulares", "c": "X1", "v": 10}, {"t": "Opções - Posições lançadas", "c": "X2", "v": 4},
                                                       {"t": "DIFERENCIAL DE SWAP A PAGAR", "v": 3}, {"t": "Depósitos a prazo e outros títulos de IF", "e": "BANCO", "v": 50}]})
        self.assertEqual({(p["tipo"], p["valor"]) for p in pos}, {("Opções", 10), ("Opções", -4), ("A pagar", -3), ("Títulos de bancos", 50)})


if __name__ == "__main__":
    unittest.main()
