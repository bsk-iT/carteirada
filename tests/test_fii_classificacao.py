"""Tipo do FII pela regra da ANBIMA, dono do ISIN repetido e rendimento ex ainda sem valor."""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("CARTEIRADA_DB_PATH", os.path.join(tempfile.mkdtemp(), "t.db"))
os.environ.setdefault("CARTEIRADA_BOLSA_DB_PATH", os.path.join(tempfile.mkdtemp(), "b.db"))

import bolsa_ajuste as ba  # noqa: E402
import fii_cvm  # noqa: E402


class TestTipo(unittest.TestCase):
    def tipo(self, pl=100, seg="Logística", **carteira):
        carteira.setdefault("Total_Investido", sum(v for k, v in carteira.items() if not k.startswith("Imoveis")))
        c = fii_cvm.classificar_fii({k: str(v) for k, v in carteira.items()}, pl, seg)
        return c and (c["tipo"], c["subtipo"], c["segmento"])

    def test_tijolo_conta_imovel_dentro_de_sociedade(self):
        self.assertEqual(self.tipo(Direitos_Bens_Imoveis=70, Imoveis_Renda_Acabados=70), ("Tijolo", "Renda", "Logística"))
        self.assertEqual(self.tipo(Direitos_Bens_Imoveis=30, Imoveis_Renda_Acabados=30, Acoes_Sociedades_Atividades_FII=50),
                         ("Tijolo", None, "Logística"))
        self.assertEqual(self.tipo(Direitos_Bens_Imoveis=80, Imoveis_Venda_Construcao=80), ("Tijolo", "Desenvolvimento", "Logística"))

    def test_papel_nao_tem_segmento_de_imovel(self):
        self.assertEqual(self.tipo(CRI_CRA=85, Direitos_Bens_Imoveis=10), ("Papel", "CRI", None))
        self.assertEqual(self.tipo(CRI_CRA=40, FII=40), ("Papel", "Híbrido", None))

    def test_cotas_de_fii_nao_viram_papel_nem_tijolo(self):
        self.assertEqual(self.tipo(FII=80, CRI_CRA=5)[0], "Fundos")

    def test_dois_tercos_exatos_nao_bastam(self):
        self.assertEqual(self.tipo(pl=3, Direitos_Bens_Imoveis=2)[0], "Multiestratégia")
        self.assertEqual(self.tipo(Direitos_Bens_Imoveis=46, CRI_CRA=44)[0], "Multiestratégia")

    def test_sem_patrimonio_ou_carteira_nao_inventa(self):
        self.assertIsNone(self.tipo(pl=0, FII=1))
        self.assertIsNone(self.tipo(pl=-5, FII=1))
        self.assertIsNone(fii_cvm.classificar_fii(None, 100, "Hotel"))


class TestDonoDoIsin(unittest.TestCase):
    REGS = [{"cnpj": "28.548.288/0001-52", "data": "2026-09-01", "vp_cota": 96.0, "tipo": "FII"},
            {"cnpj": "63.134.454/0001-75", "data": "2026-11-01", "vp_cota": 0.75, "tipo": "FII"}]

    def usar(self, regs, cnpj):
        for p in (mock.patch.object(fii_cvm, "indice", lambda baixar=True: {"X": regs}),
                  mock.patch.object(fii_cvm, "isin_do_ticker", lambda t: "X"),
                  mock.patch.object(fii_cvm, "cnpj_b3", lambda t, baixar=True: cnpj)):
            p.start()
            self.addCleanup(p.stop)

    def test_cnpj_da_b3_desempata(self):
        self.usar(self.REGS, "28548288000152")
        self.assertEqual(fii_cvm.dados_fundo("TRXF11")["vp_cota"], 96.0)

    def test_sem_resposta_da_b3_nao_mostra_dado_de_outro_fundo(self):
        self.usar(self.REGS, None)
        d = fii_cvm.dados_fundo("TRXF11")
        self.assertFalse(d["ok"])
        self.assertIn("Mais de um fundo", d["motivo"])

    def test_rendimentos_sem_confirmacao_fica_sem_informe(self):
        import fii_rendimentos as fr
        self.usar(self.REGS, None)
        local = {"isin": "X", "classe": {}, "eventos": [], "cobertura": {}, "avisos": [], "ultimo_preco_ajustado": 50.0,
                 "ultimo_pregao": "2026-12-21", "fechamento_fim_ano": {}}
        with mock.patch.object(fr, "_local", return_value=local), mock.patch.object(fr, "_cvm_mensal") as mensal:
            d = fr.rendimentos("TRXF11")
        mensal.assert_not_called()
        self.assertIn("Mais de um fundo", str(d))

    def test_mesmo_cnpj_com_e_sem_pontuacao_e_um_fundo_so(self):
        self.usar([self.REGS[0], {**self.REGS[0], "cnpj": "28548288000152", "data": "2026-10-01"}], None)
        self.assertEqual(len(fii_cvm.registros("TRXF11", "X")), 2)


class TestExSemValor(unittest.TestCase):
    HOJE = date(2026, 12, 21)

    def caso(self, ex_ha_dias, com_valor=()):
        i = lambda n: int((self.HOJE - timedelta(days=n)).strftime("%Y%m%d"))  # noqa: E731
        datas = [i(n) for n in range(200, -1, -1)]
        return ba._ex_sem_valor_recente(datas, [(i(95), i(90)), (i(ex_ha_dias), i(max(0, ex_ha_dias - 4)))], [i(n) for n in com_valor])

    def test_ex_recente_espera_publicacao(self):
        self.assertEqual(self.caso(6, com_valor=(95, 36)), 20261215)

    def test_ex_antigo_continua_sendo_buraco(self):
        self.assertIsNone(self.caso(40, com_valor=(95, 70)))

    def test_ex_ja_publicado_ou_sem_historico(self):
        self.assertIsNone(self.caso(6, com_valor=(95, 6)))
        self.assertIsNone(self.caso(6))


class TestSharpeSemCdi(unittest.TestCase):
    def test_cdi_ausente_deixa_sharpe_vazio(self):
        import fii_analise
        datas = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(60)]
        vals = [100 + (i % 7) * 0.4 + i * 0.05 for i in range(60)]
        self.assertIsNone(fii_analise._resumo(datas, vals, None)["sharpe"])
        self.assertIsNotNone(fii_analise._resumo(datas, vals, 0.1)["sharpe"])


if __name__ == "__main__":
    unittest.main()
