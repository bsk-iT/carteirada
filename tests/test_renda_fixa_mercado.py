"""Tesouro para consulta e CRI/CRA: leitura das fontes, juros pela regra do título, unidade do informe e lista."""
import datetime
import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import credito as cr
import titulos_publicos as tp

HOJE = datetime.date.today()
FUTURO = (HOJE + datetime.timedelta(days=1500)).isoformat()
CAB = "Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;PU Compra Manha;PU Venda Manha;PU Base Manha\n"


def dia(d, venda):
    return (d, 10.0, 10.1, venda + 1, venda)


class Tesouro(unittest.TestCase):
    def test_arquivo_ignora_preco_zero_e_titulo_vencido(self):
        s = tp.ler_precos(CAB + "Tesouro Selic;01/03/2031;02/01/2026;0,10;0,11;100,00;99,00;99,00\nTesouro Selic;01/03/2031;03/01/2026;0,10;0,11;0,00;0,00;0,00\n"
                          "Tesouro Prefixado;01/01/2026;30/12/2025;9;9;99,00;98,00;98,00\n")
        self.assertEqual(s, {("Tesouro Selic", "2031-03-01"): [("2026-01-02", 0.10, 0.11, 100.0, 99.0)]})
        for vazio in (CAB, ""):
            with self.assertRaises(ValueError):
                tp.ler_precos(vazio)

    def test_furo_na_inflacao_nao_vira_valor_menor(self):
        self.assertEqual(tp._sem_furo({"2000-06": 1.0, "2000-07": 1.1, "2000-09": 1.2}), {"2000-06": 1.0, "2000-07": 1.1})

    def test_juros_do_prefixado_entram_no_dia_em_que_o_preco_cai(self):
        juros = 1000 * (1.1 ** 0.5 - 1)
        r = tp.retorno(tp.PRE_J, "2033-01-01", [dia("2025-12-31", 900.0), dia("2026-01-02", 900.0 - juros), dia("2026-01-05", 900.0 - juros)])
        self.assertAlmostEqual(r["a"][-1], 1.0, places=6)
        self.assertEqual(r["aviso"], "")

    def test_parcela_do_educa_e_cupom_do_ipca(self):
        niveis = {"2000-06": 1.0, "2025-12": 4.0, "2026-01": 4.5}
        self.assertAlmostEqual(tp._pagamento(tp.EDUCA, "2030-12-15", "2026-01-15", niveis), 4000 / 60)
        self.assertAlmostEqual(tp._pagamento(tp.IPCA_J, "2032-08-15", "2026-02-15", niveis), 4500 * (1.06 ** 0.5 - 1))
        self.assertAlmostEqual(tp._pagamento(tp.IGPM, "2031-01-01", "2026-01-01", niveis), 4000 * (1.12 ** 0.5 - 1))
        self.assertEqual(tp.datas_de_pagamento(tp.EDUCA, "2030-12-15", "2025-12-31", "2026-02-20"), ["2026-01-15", "2026-02-15"])
        self.assertEqual(tp.datas_de_pagamento(tp.IPCA_J, "2032-08-15", "2026-01-01", "2026-12-31"), ["2026-02-15", "2026-08-15"])
        self.assertEqual(tp.datas_de_pagamento(tp.IPCA_P, "2032-08-15", "2026-01-01", "2032-12-31"), [])

    def test_sem_inflacao_a_conta_para_antes_do_pagamento(self):
        with mock.patch.object(tp, "_niveis", return_value={}):
            r = tp.retorno(tp.IPCA_J, "2032-08-15", [dia("2026-02-12", 100.0), dia("2026-02-13", 101.0), dia("2026-02-18", 98.0)])
        self.assertEqual(r["t"][-1], "2026-02-13")
        self.assertIn("15/02/2026", r["aviso"])

    def test_nomes_e_taxas(self):
        self.assertEqual([tp._nome(tp.EDUCA, "2030-12-15"), tp._nome(tp.RENDA, "2049-12-15"), tp._nome(tp.SELIC, "2031-03-01")],
                         ["Tesouro Educa+ 2026", "Tesouro Renda+ Aposentadoria Extra 2030", "Tesouro Selic 2031"])
        self.assertEqual([tp._taxa(x) for x in ("IPCA + 7,43%", "SELIC + 0,107%", "13,49%", "SELIC", "SELIC - 0,02%", None)], [7.43, 0.107, 13.49, 0.0, -0.02, None])
        self.assertEqual([tp._texto(tp.IPCA_P, 7.4), tp._texto(tp.SELIC, 0.107), tp._texto(tp.PRE_P, 13.49), tp._texto(tp.SELIC, -0.02)],
                         ["IPCA + 7,40%", "SELIC + 0,107%", "13,49% ao ano", "SELIC − 0,02%"])

    def test_so_diz_que_esta_a_venda_quando_o_site_respondeu(self):
        chave, serie = (tp.PRE_P, FUTURO), [dia("2026-01-02", 700.0), dia("2026-01-05", 701.0)]
        with mock.patch.object(tp, "_precos", return_value={chave: serie}):
            with mock.patch.object(tp, "_agora", return_value={}):
                x = tp.lista()["itens"][0]
                self.assertIsNone(x["a_venda"])
                self.assertEqual((x["taxa"], x["pu"], x["quando"]), (10.0, 702.0, "2026-01-05"))
            outro = {(tp.SELIC, FUTURO): {"a_venda": True, "isin": "X", "minimo": 1.0, "quando": "2026-01-06T10:00", "taxa_compra": 0.1, "taxa_resgate": 0.1, "pu_compra": 10.0, "pu_resgate": 9.9}}
            with mock.patch.object(tp, "_agora", return_value=outro):
                x = next(i for i in tp.lista()["itens"] if i["tipo"] == tp.PRE_P)
                self.assertEqual((x["a_venda"], x["taxa"], x["pu"], x["pu_resgate"]), (False, None, None, 701.0))

    def test_endereco_hostil(self):
        for ruim in ("", "SELIC", "SELIC-2031", "../x", "SELIC-20310301'", "XPTO-20310301", "SELIC-٢٠٣١٠٣٠١"):
            self.assertFalse(tp.ficha(ruim)["ok"], ruim)


NEG = ("Data Atualizacao: 21/12/2026\nInstrumento Financeiro;Emissor;Codigo IF;Quantidade Negociada;Preco Negocio;Volume Financeiro R$;Taxa Negocio;Origem Negocio;Horario Negocio;Data Negocio;"
       "Cod. Identificador do Negocio;Cod. Isin;Data Liquidacao;Situacao Negocio\n")


def neg(cod="24A0000001", q="10", p="1.000,00", t="6,5", tipo="CRI", sit="Confirmado"):
    return f"{tipo};OPEA;{cod};{q};{p};0;{t};X;10:00;21/12/2026;#1;BRXXXXCRI001;21/12/2026;{sit}\n"


def informe(classe):
    base = {"CNPJ_Emissora": "02773542000122", "Codigo_Identificacao_Certificado": "1", "Data_Referencia": "2026-10-31", "Versao": "1", "Codigo_CETIP": "24A0000001", "Codigo_ISIN": "BRXXXXCRI001", "Classe": "Sênior", "Numero_Serie": "1",
            "Data_Vencimento": FUTURO, "Taxa_Juros": "IPCA + 6,5% a.a.", "Pagamento_Periodicidade": "Mensal", "Situacao": "Adimplente", "Quantidade_Certificados": "100", "Valor_Certificados": "1010", "Total_Integralizado": "100000",
            "Rendimentos": "500", "Amortizacoes": "200", "Classificacao_Risco_Atual": "Não há classificação", "Tipo_Oferta": "Profissionais"}
    linhas = [{**base, **c} for c in classe]
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("inf_mensal_cri_classe_2026.csv", (";".join(base) + "\n" + "".join(";".join(x.values()) + "\n" for x in linhas)).encode("cp1252"))
    return cr.ler_informe(b.getvalue(), "CRI", 2026)


class Credito(unittest.TestCase):
    def test_negocios_somam_por_dia_sem_cancelado_nem_outro_papel(self):
        r = cr.ler_negocios(NEG + neg() + neg(q="30", p="1.040,00", t="") + neg(sit="Cancelado", p="1,00") + neg(tipo="DEB"))
        self.assertEqual(r, [("24A0000001", "2026-12-21", "CRI", "BRXXXXCRI001", "OPEA", 40.0, 41200.0, 2, 1000.0, 1030.0, 1040.0, 6.5)])
        with self.assertRaises(ValueError):
            cr.ler_negocios("<html>manutenção</html>")

    def test_valor_do_informe_por_papel_ou_do_total(self):
        self.assertEqual(informe([{}])["24A0000001"]["valor"], 1010.0)
        p = informe([{"Valor_Certificados": "101000"}])["24A0000001"]
        self.assertEqual((p["valor"], p["meses"]), (1010.0, {"2026-10": [5.0, 2.0, 1010.0]}))

    def test_vale_a_ultima_versao_do_informe(self):
        p = informe([{"Versao": "2", "Situacao": "Em atraso"}, {"Versao": "1"}])["24A0000001"]
        self.assertEqual((p["situacao"], p["nota"]), ("Em atraso", None))

    def test_mes_em_outra_unidade_sai_dos_pagamentos(self):
        p = {"unidade": True, "preco": 1000.0, "valor": 1010.0, "meses": {"2026-09": [5.0, 0.0, 1005.0], "2026-10": [0.005, 0.0, 0.76], "2026-11": [None, None, None]}}
        self.assertEqual([x["mes"] for x in cr._pagamentos(p, [{"data": "2026-10-05", "medio": 1011.0}])], ["2026-09"])

    def test_taxa_em_texto_livre(self):
        self.assertEqual([cr.taxa_legivel(x) for x in ("0.1151", "12,68", "IPCA + 6,44 a.a.", "1º", "Não definido", "0", "+ 12,99% a.a")],
                         ["11,51% ao ano", "12,68% ao ano", "IPCA + 6,44 a.a.", None, None, None, "+ 12,99% a.a"])
        self.assertEqual([cr.indice(x) for x in ("100% CDI + 1,5% a.a.", "DI + 3,0%", "6,8 % a.a. + IPCA", "11,51% ao ano", "+ 12,99% a.a", None)], ["CDI", "CDI", "IPCA", "Prefixado", None, None])

    def test_lista_ficha_e_informe_em_outra_unidade(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, mock.patch.dict(os.environ, {"CARTEIRADA_BALCAO_DB_PATH": os.path.join(d, "b.db")}):
            cr._MEMO.clear()
            self.assertFalse(cr.lista()["ok"])
            self.assertFalse(cr.estado()["aceito"])
            papeis = {**informe([{"Situacao": "Em atraso"}]), **informe([{"Codigo_CETIP": "24B0000002", "Codigo_ISIN": "BRYYYYCRI002", "Valor_Certificados": "350", "Total_Integralizado": "35000"}])}
            c = cr.conectar()
            with c:
                c.executemany("INSERT INTO papel VALUES (?,?)", [(k, cr.json.dumps(p)) for k, p in papeis.items()])
                ontem = (HOJE - datetime.timedelta(days=1)).isoformat()
                c.executemany("INSERT INTO negocio VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [(k, ontem, "CRI", "", "OPEA", 1, v, 1, v, v, v, None) for k, v in (("24A0000001", 1000.0), ("24B0000002", 99999.0))])
            c.close()
            try:
                self.assertEqual([x["cod"] for x in cr.lista()["itens"]], ["24B0000002", "24A0000001"])
                self.assertEqual([x["cod"] for x in cr.lista(atraso=True)["itens"]], ["24A0000001"])
                self.assertEqual(cr.lista(q="yyyy")["total"], 1)
                f = cr.ficha("24B0000002")
                self.assertEqual((f["valor"], f["pagamentos"]), (None, []))
                self.assertEqual(cr.ficha("24A0000001")["pagamentos"][0]["juros"], 5.0)
                for ruim in ("", "x' OR 1=1", "../../x", "24Z9999999"):
                    self.assertFalse(cr.ficha(ruim)["ok"])
            finally:
                cr._MEMO.clear()


if __name__ == "__main__":
    unittest.main()
