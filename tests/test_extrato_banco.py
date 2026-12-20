import base64
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

CSV = "Data;Histórico;Valor\n02/03/2026;SALDO ANTERIOR;1.000,00\n03/03/2026;PIX IFOOD *Restaurante;-45,90\n03/03/2026;PIX IFOOD *Restaurante;-45,90\n05/03/2026;SALARIO EMPRESA X;5.000,00\n07/03/2026;Aluguel março;-1.800,00\n"
OFX = """OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260310120000[-3:BRT]<TRNAMT>-89.90<FITID>A1<MEMO>Netflix
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260311<TRNAMT>150.00<FITID>A2<NAME>Reembolso
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
QIF = "!Type:Bank\nD12/03/2026\nT-30,00\nPPadaria\n^\nD13/03/2026\nT1.200,00\nPFreela\n^\n"
MT940 = ":20:REF\n:25:12345\n:61:2603140314D120,50NTRFNONREF\n:86:Conta de luz\n:61:2603150315C80,00NTRFNONREF\n:86:Estorno\n"


def b64(t: str) -> str:
    return "data:text/plain;base64," + base64.b64encode(t.encode("utf-8")).decode()


class TestLeitura(unittest.TestCase):
    def test_csv_brasileiro_sem_linha_de_saldo_e_com_repeticoes_distintas(self):
        import extrato_banco as X
        ls = X.ler_base64(b64(CSV))
        self.assertEqual([(x["data"], x["valor"]) for x in ls],
                         [("2026-03-03", -45.9), ("2026-03-03", -45.9), ("2026-03-05", 5000.0), ("2026-03-07", -1800.0)])
        self.assertNotEqual(ls[0]["hash"], ls[1]["hash"])
        self.assertEqual([x["hash"] for x in X.ler_base64(b64(CSV))], [x["hash"] for x in ls])   # mesmo arquivo, mesmas marcas

    def test_ofx_qif_e_mt940(self):
        import extrato_banco as X
        self.assertEqual([(x["data"], x["valor"], x["descricao"]) for x in X.ler_base64(b64(OFX))],
                         [("2026-03-10", -89.9, "Netflix"), ("2026-03-11", 150.0, "Reembolso")])
        self.assertEqual([(x["data"], x["valor"]) for x in X.ler_base64(b64(QIF))], [("2026-03-12", -30.0), ("2026-03-13", 1200.0)])
        self.assertEqual([(x["data"], x["valor"], x["descricao"]) for x in X.ler_base64(b64(MT940))],
                         [("2026-03-14", -120.5, "Conta de luz"), ("2026-03-15", 80.0, "Estorno")])

    def test_colunas_de_debito_e_credito_e_convencoes_de_decimal(self):
        import extrato_banco as X
        csv = "Data;Descrição;Valor Débito;Valor Crédito\n01/03/2026;Mercado;45,00;\n02/03/2026;Pix recebido;;120,00\n"
        self.assertEqual([x["valor"] for x in X.ler_base64(b64(csv))], [-45.0, 120.0])
        self.assertEqual(X._valor("-1,234.56"), -1234.56)
        self.assertEqual(X._valor("1.234,56"), 1234.56)
        self.assertEqual(X._valor("(45,00)"), -45.0)
        self.assertEqual(X._valor("12,00 D"), -12.0)
        ofx = "<OFX><STMTRS><BANKID>1<ACCTID>9<BANKTRANLIST><STMTTRN><DTPOSTED>20260301<TRNAMT>10.000<FITID>1<MEMO>X</BANKTRANLIST></STMTRS></OFX>"
        self.assertEqual(X.ler_base64(b64(ofx))[0]["valor"], 10.0)

    def test_coluna_unica_de_debito_e_credito_usa_o_sinal(self):
        import extrato_banco as X
        csv = "Data;Descrição;Valor (Débito/Crédito)\n01/03/2026;Mercado;-45,00\n02/03/2026;Pix;120,00\n"
        self.assertEqual([x["valor"] for x in X.ler_base64(b64(csv))], [-45.0, 120.0])

    def test_mesmo_fitid_em_contas_diferentes_sao_linhas_diferentes(self):
        import extrato_banco as X
        conta = lambda a: f"<STMTRS><BANKID>1<ACCTID>{a}<BANKTRANLIST><STMTTRN><DTPOSTED>20260301<TRNAMT>-5.00<FITID>1<MEMO>Cafe</BANKTRANLIST></STMTRS>"
        ls = X.ler_base64(b64("OFXHEADER:100\n<OFX>" + conta("A") + conta("B") + "</OFX>"))
        self.assertEqual(len({x["hash"] for x in ls}), 2)

    def test_arquivo_sem_colunas_e_recusado(self):
        import extrato_banco as X
        with self.assertRaises(ValueError):
            X.ler_base64(b64("a;b\n1;2\n"))


class TestImportacao(unittest.TestCase):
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

    def test_regra_sugere_e_reimportar_nao_duplica(self):
        import orcamento as O
        cats = O.mes("2026-03")["categorias"]
        self.assertTrue(O.salvar_regras([{"contem": "ifood", "categoria_id": cats[1]["id"]}, {"contem": "aluguel", "categoria_id": cats[0]["id"]}])["ok"])
        p = O.ler_extrato(b64(CSV))
        self.assertEqual([x["categoria_id"] for x in p["linhas"] if x["valor"] < 0], [cats[0]["id"], cats[1]["id"], cats[1]["id"]])
        r = O.importar(p["linhas"])
        self.assertEqual((r["despesas"], r["rendas"]), (3, 1))
        m = O.mes("2026-03")
        self.assertEqual((m["gasto"], m["renda"]), (1891.8, 5000.0))
        p2 = O.ler_extrato(b64(CSV))
        self.assertTrue(all(x["ja_importada"] for x in p2["linhas"]))
        self.assertEqual(O.importar(p2["linhas"])["puladas"], 4)
        self.assertEqual(O.mes("2026-03")["gasto"], 1891.8)

    def test_previa_nao_grava_categorias(self):
        import orcamento as O
        from db import conectar
        O.ler_extrato(b64(CSV))
        with conectar() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM orc_categorias").fetchone()[0], 0)

    def test_saida_sem_categoria_nao_grava_nada(self):
        import orcamento as O
        p = O.ler_extrato(b64(CSV))
        r = O.importar(p["linhas"])
        self.assertFalse(r["ok"])
        self.assertEqual(O.mes("2026-03")["despesas"], [])
        self.assertEqual(O.mes("2026-03")["rendas"], [])

    def test_reimportar_linha_ja_importada_sem_categoria_so_pula(self):
        import orcamento as O
        cid = O.mes("2026-03")["categorias"][0]["id"]
        linhas = [dict(x, categoria_id=cid) for x in O.ler_extrato(b64(CSV))["linhas"] if x["valor"] < 0]
        O.importar(linhas)
        r = O.importar([dict(x, categoria_id=None) for x in linhas])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["puladas"], 3)

    def test_apagar_despesa_importada_deixa_importar_de_novo(self):
        import orcamento as O
        cid = O.mes("2026-03")["categorias"][0]["id"]
        linhas = [dict(x, categoria_id=cid) for x in O.ler_extrato(b64(CSV))["linhas"] if x["valor"] < 0][:1]
        O.importar(linhas)
        O.apagar("despesa", O.mes("2026-03")["despesas"][0]["id"])
        self.assertFalse(O.ler_extrato(b64(CSV))["linhas"][0]["ja_importada"])


if __name__ == "__main__":
    unittest.main()
