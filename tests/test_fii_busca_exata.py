"""Regressão FII: busca exata por ticker e identificação coerente sem mercado_ativos.

Cenário: banco de mercado vazio, mas com evidência local (memória B3 em bolsa.db descartável +
informe CVM em cache descartável). HGLG11 não pode virar "Ação" nem sumir da busca; cota confirmada
sem tipo confiável vira "pendente" sem análise de ações. Rede bloqueada no setUp.
"""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

raiz = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(raiz), str(raiz / "src")]

import bolsa_historica as bh  # noqa: E402
import db  # noqa: E402
import demonstracoes  # noqa: E402
import fii_cvm  # noqa: E402
import preco  # noqa: E402
from lobos_v2 import classe_do_papel, cruzar_lentes_empresa  # noqa: E402
from memoria_mercado import buscar_ativos_memoria, sincronizar_memoria_mercado  # noqa: E402
from radar_inteligente import raio_x_ativo_completo  # noqa: E402

ANO = date.today().year
ISIN_HGLG = "BRHGLGCTF001"
ISIN_XPML = "BRXPMLCTF001"
ISIN_KNCA = "BRKNCACTF001"


def _zip_bytes(arquivos: dict[str, list[list[str]]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nome, linhas in arquivos.items():
            z.writestr(nome, "\n".join(";".join(l) for l in linhas).encode("latin1"))
    return buf.getvalue()


class ComEvidenciaLocal(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        base = Path(self.pasta.name)
        self.db_path = str(base / "carteirada.db")
        self.bolsa_path = str(base / "bolsa.db")
        self.cvm_cache = base / "cvm_cache"
        self.cvm_cache.mkdir()
        env = mock.patch.dict(os.environ, {
            "CARTEIRADA_DB_PATH": self.db_path,
            "CARTEIRADA_BOLSA_DB_PATH": self.bolsa_path,
            "CARTEIRADA_CACHE_VIVO_DIR": str(base / "vivo"),
        })
        env.start()
        self.addCleanup(env.stop)
        db.init_db(db_path=self.db_path, popular_exemplos=False)
        cache_patch = mock.patch.object(fii_cvm, "CACHE", str(self.cvm_cache))
        cache_patch.start()
        self.addCleanup(cache_patch.stop)
        rede = mock.patch("urllib.request.urlopen", side_effect=OSError("sem rede no teste"))
        rede.start()
        self.addCleanup(rede.stop)
        self.garantir = mock.patch.object(demonstracoes, "garantir_demonstracao", return_value=None)
        self.garantir_mock = self.garantir.start()
        self.addCleanup(self.garantir.stop)
        self._preco = mock.patch.object(preco, "preco_atual", return_value={
            "preco": 150.0, "variacao_pct": 0.0, "quando": "mock", "fonte": "preço mock",
            "moeda": "BRL", "tipo": "b3"})
        self._preco.start()
        self.addCleanup(self._preco.stop)
        self._cvm_fii()
        self._cvm_fiagro()

    # ---------- sementes ----------
    def _cvm_fii(self):
        geral = [["CNPJ_Fundo_Classe", "Data_Referencia", "Versao", "Codigo_ISIN", "Nome_Fundo_Classe",
                  "Segmento_Atuacao", "Mandato", "Tipo_Gestao", "Nome_Administrador"]]
        comp = [["CNPJ_Fundo_Classe", "Data_Referencia", "Versao", "Valor_Patrimonial_Cotas",
                 "Patrimonio_Liquido", "Cotas_Emitidas", "Total_Numero_Cotistas"]]
        for isin, cnpj, nome in ((ISIN_HGLG, "11.728.688/0001-47", "CSHG Logistica FII"),
                                 (ISIN_XPML, "28.516.104/0001-56", "XP Malls FII")):
            for ano_ref, vp in ((ANO - 1, "100,00"), (ANO, "110,00")):
                d = f"{ano_ref}-01-31"
                geral.append([cnpj, d, "1", isin, nome, "Logistica", "Renda", "Ativa", "CSHG Girls Nope SA"])
                comp.append([cnpj, d, "1", vp, "1000000,00", "10000", "9000"])
        raw = _zip_bytes({f"inf_mensal_fii_geral_{ANO}.csv": geral,
                          f"inf_mensal_fii_complemento_{ANO}.csv": comp})
        (self.cvm_cache / f"inf_mensal_fii_{ANO}.zip").write_bytes(raw)

    def _cvm_fiagro(self):
        a, m = ANO, date.today().month - 1
        if m <= 0:
            a, m = a - 1, m + 12
        am = f"{a}{m:02d}"
        linhas = [["Codigo_ISIN", "Data_Referencia", "CNPJ_Classe", "Nome_Classe", "Nome_Administrador",
                   "Nome_Gestor", "Valor_Patrimonial_Cotas", "Patrimonio_Liquido", "Cotas_Emitidas", "Numero_Cotistas"],
                  [ISIN_KNCA, f"{a}-{m:02d}-28", "41.181.614/0001-00", "Kinea Credito Agro Fiagro",
                   "Intrag Distribuidora", "Kinea", "98,00", "900000,00", "9000", "8000"]]
        (self.cvm_cache / f"inf_mensal_fiagro_{am}.zip").write_bytes(_zip_bytes({f"inf_mensal_fiagro_{am}.csv": linhas}))

    def papel_b3(self, tk, codbdi, nome, espec, isin, com_proventos=False):
        hoje = date.today()
        dias = [hoje - timedelta(days=i) for i in range(40, -1, -1)]
        ini, fim = int(dias[0].strftime("%Y%m%d")), int(dias[-1].strftime("%Y%m%d"))
        with closing(bh.conectar()) as c, c:
            if isin:
                c.execute("INSERT OR REPLACE INTO ticker_isin VALUES (?,?,?,?)", (tk, isin, ini, fim))
            c.execute("INSERT OR REPLACE INTO ativo_b3 VALUES (?,?,?,?,?,?,?)",
                      (tk, nome, espec, codbdi, isin, ini, fim))
            if com_proventos:
                c.executemany("INSERT OR REPLACE INTO pregao VALUES (?,?,?,?,?,?,?,?,?,?)",
                              [(tk, int(d.strftime("%Y%m%d")), 150.0, 150.0, 150.0, 150.0, 150.0, 10, 1000.0, 150000.0) for d in dias])
                evs = []
                for i in range(1, 13):
                    mes = hoje - timedelta(days=30 * i)
                    ex = int(mes.strftime("%Y%m%d"))
                    pg = int((mes + timedelta(days=5)).strftime("%Y%m%d"))
                    evs.append((tk, "rendimento", "rendimento", ex, ex, pg, 1.0, "fundamentus", f"{tk}-rend-{i}"))
                c.executemany(
                    "INSERT OR IGNORE INTO evento (ticker, tipo, tipo_original, data_com, data_ex, data_pagamento, valor, fonte, chave)"
                    " VALUES (?,?,?,?,?,?,?,?,?)", evs)

    def semear_tudo(self):
        self.papel_b3("HGLG11", "12", "HGLG11", "CI", ISIN_HGLG, com_proventos=True)
        self.papel_b3("XPML11", "14", "XPML11", "CI", ISIN_XPML)        # codbdi genérico: CVM local decide FII
        self.papel_b3("KNCA11", "13", "KNCA11", "CI", ISIN_KNCA)        # Fiagro pela B3 e pela CVM
        self.papel_b3("XTOT11", "14", "XTOT11", "CI", "BRXTOTCTF001")   # cota confirmada, tipo desconhecido
        self.papel_b3("BOVA11", "14", "ISHARES IBOVESPA", "CI", "BRBOVAETF001")
        self.papel_b3("TAEE11", "02", "TAEE11", "UNT N1", "BRTAEEACNOR3")
        self.papel_b3("PETR4", "02", "PETR4", "PN", "BRPETRACNOR9")
        with closing(bh.conectar()) as c, c:  # ZETA11: só o ISIN CTF, sem ativo_b3
            c.execute("INSERT OR REPLACE INTO ticker_isin VALUES ('ZETA11', 'BRZETACTF001', 20260101, 20261231)")

    def ativo_carteira(self, tk, classe="acao_br", nome=None, setor="Geral"):
        with db.conectar(self.db_path) as c:
            c.execute("INSERT INTO ativos (ticker, nome, classe, setor, quantidade, preco_medio, exemplo, criado_em)"
                      " VALUES (?,?,?,?,?,?,?,?)", (tk, nome or tk, classe, setor, 10, 100.0, 0, db.agora_iso()))

    def busca_um(self, tk, **kw):
        r = buscar_ativos_memoria(query=tk, db_path=self.db_path, **kw)
        itens = [x for x in r["itens"] if x["ticker"] == tk]
        return itens[0] if itens else None


class TestBuscaExataSemMercado(ComEvidenciaLocal):
    def test_hglg11_encontrado_como_fii_sem_mercado_ativos(self):
        self.semear_tudo()
        self.ativo_carteira("HGLG11")  # cadastro genérico (ação, nome=ticker): evidência vence, nome vem da CVM
        item = self.busca_um("HGLG11")
        self.assertIsNotNone(item, "busca exata vazia sem mercado_ativos")
        self.assertEqual(item["classe"], "fii")
        self.assertEqual(item["nome"], "CSHG Logistica FII")

    def test_outras_classes_e_pendente(self):
        self.semear_tudo()
        self.assertEqual(self.busca_um("XPML11")["classe"], "fii")       # CVM local sobre codbdi 14
        self.assertEqual(self.busca_um("KNCA11")["classe"], "fiagro")
        self.assertEqual(self.busca_um("BOVA11")["classe"], "etf")
        un = self.busca_um("TAEE11")
        self.assertEqual((un["classe"], un["subtipo"]), ("acao_br", "UNIT"))
        self.assertEqual(self.busca_um("PETR4")["classe"], "acao_br")
        self.assertEqual(self.busca_um("XTOT11")["classe"], "pendente")  # codbdi 14 sem tipo confiável
        self.assertEqual(self.busca_um("ZETA11")["classe"], "pendente")  # CTF isolado: cota, não FII

    def test_sem_evidencia_nao_inventa_papel_e_parcial_acha_pela_b3(self):
        self.semear_tudo()
        self.assertIsNone(self.busca_um("WXYZ11"))
        self.assertIsNone(self.busca_um("WXYZ"))
        for parcial in ("HGLG1", "HGLG", "HGL"):
            r = buscar_ativos_memoria(query=parcial, db_path=self.db_path)
            self.assertEqual([(i["ticker"], i["classe"]) for i in r["itens"]], [("HGLG11", "fii")])

    def test_escopos_e_filtros_preservados(self):
        self.semear_tudo()
        self.ativo_carteira("HGLG11")
        self.assertIsNotNone(self.busca_um("HGLG11", escopo="carteira"))
        self.assertIsNone(self.busca_um("XPML11", escopo="carteira"))
        self.assertIsNone(self.busca_um("HGLG11", escopo="fora_carteira"))
        self.assertIsNotNone(self.busca_um("XPML11", escopo="fora_carteira"))
        self.assertIsNone(self.busca_um("HGLG11", classe="acao_br"))
        self.assertIsNone(self.busca_um("KNCA11", classe="fii"))
        self.assertIsNotNone(self.busca_um("KNCA11", classe="fiagro"))

    def test_cadastro_especifico_preserva_nome(self):
        self.semear_tudo()
        self.ativo_carteira("XPML11", classe="fii", nome="XP Malls (nome da carteira)", setor="FII Shopping")
        item = self.busca_um("XPML11")
        self.assertEqual(item["classe"], "fii")
        self.assertEqual(item["nome"], "XP Malls (nome da carteira)")
        self.assertEqual(item["setor"], "FII Shopping")

    def test_sincronizar_sem_tipo_tv_usa_evidencia_local(self):
        self.semear_tudo()
        r = sincronizar_memoria_mercado(data_ref="2026-01-10", db_path=self.db_path, registros_override=[
            {"name": "XPML11", "description": "XPML11", "close": 100.0, "volume": 1000, "Value.Traded": 1e5}])
        self.assertTrue(r["ok"])
        with db.conectar(self.db_path) as c:
            row = c.execute("SELECT classe FROM mercado_ativos WHERE ticker = 'XPML11'").fetchone()
        self.assertEqual(row["classe"], "fii")


class TestLentesERaioXSemMercado(ComEvidenciaLocal):
    def test_classe_do_papel(self):
        self.semear_tudo()
        self.ativo_carteira("HGLG11")
        self.assertEqual(classe_do_papel("HGLG11", db_path=self.db_path), "fii")
        self.assertEqual(classe_do_papel("XTOT11", db_path=self.db_path), "pendente")
        self.assertEqual(classe_do_papel("KNCA11", db_path=self.db_path), "fiagro")
        self.assertEqual(classe_do_papel("TAEE11", db_path=self.db_path), "acao_br")
        self.assertEqual(classe_do_papel("PETR4", db_path=self.db_path), "acao_br")

    def test_cruzar_hglg_usa_lente_de_fundo_sem_buscar_balanco(self):
        self.semear_tudo()
        r = cruzar_lentes_empresa("HGLG11", db_path=self.db_path)
        met = r["metodologias"]
        self.assertIn("fundo", met)
        self.assertEqual(met["graham"]["status"], "NAO_APLICAVEL")
        self.garantir_mock.assert_not_called()

    def test_cruzar_pendente_sem_analise_de_acoes(self):
        self.semear_tudo()
        r = cruzar_lentes_empresa("XTOT11", db_path=self.db_path)
        self.assertIn("fundo", r["metodologias"])
        self.assertEqual(r["metodologias"]["graham"]["status"], "NAO_APLICAVEL")
        self.garantir_mock.assert_not_called()

    def test_cruzar_acao_preserva_lentes_de_empresa(self):
        self.semear_tudo()
        r = cruzar_lentes_empresa("PETR4", db_path=self.db_path)
        self.assertIn("graham", r["metodologias"])
        self.assertNotIn("fundo", r["metodologias"])

    def test_raio_x_hglg_coerente_e_dy_da_lente(self):
        self.semear_tudo()
        self.ativo_carteira("HGLG11")
        rx = raio_x_ativo_completo("HGLG11", db_path=self.db_path)
        self.assertTrue(rx["ok"], rx.get("erro"))
        self.assertEqual(rx["visao_geral"]["classe"], "fii")
        self.assertEqual(rx["visao_geral"]["nome_comercial"], "CSHG Logistica FII")
        met = rx["lente_dos_lobos"]["cruzamento_detalhado"]["metodologias"]
        self.assertEqual(met["fundo"]["status"], "CALCULADO")
        self.assertAlmostEqual(rx["indicadores_atuais"]["dy_pct"], met["fundo"]["dy_12m_pct"])
        self.assertAlmostEqual(met["fundo"]["dy_12m_pct"], 8.0)  # 12 x R$1,00 / R$150,00
        self.assertEqual(rx["indicadores_atuais"]["pvp"], met["fundo"]["p_vp"])
        self.assertEqual(met["fundo"]["informe"]["isin"], ISIN_HGLG)
        self.assertIsNone(rx["dividendos"]["dividend_trap"])
        self.assertIsNotNone(rx["posicao_fii"]["cotas"])

    def test_busca_antes_e_depois_da_sincronizacao(self):
        self.assertIsNone(self.busca_um("XTOT11"))
        self.semear_tudo()
        self.assertEqual(self.busca_um("XTOT11")["classe"], "pendente")

    def test_raio_x_pendente_sem_lente_de_acao(self):
        self.semear_tudo()
        rx = raio_x_ativo_completo("XTOT11", db_path=self.db_path)
        self.assertTrue(rx["ok"], rx.get("erro"))
        self.assertEqual(rx["visao_geral"]["classe"], "pendente")
        met = rx["lente_dos_lobos"]["cruzamento_detalhado"]["metodologias"]
        self.assertIn("fundo", met)
        self.assertEqual(met["graham"]["status"], "NAO_APLICAVEL")


if __name__ == "__main__":
    unittest.main()
