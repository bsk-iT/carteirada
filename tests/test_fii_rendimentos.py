"""Aba Rendimentos FII: bordas da consolidação (DY CVM × declarado/calculado, splits, agenda).

Sem rede e sem banco: _consolidar é pura; rendimentos() é testado com _local/_cvm_mensal patchados.
"""
import json
import shutil
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

raiz = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(raiz), str(raiz / "src")]

import fii_rendimentos as fr  # noqa: E402

HOJE = date(2026, 12, 21)
CLASSE = {"classe": "fii", "subtipo": "FII", "nome": "Fundo Teste", "fonte": "teste",
          "confirmado_cota": True}


def ev(tipo="rendimento", com=20180329, ex=20180402, pag=20180416, valor=8.8, fonte="fundamentus", futuro=False):
    return {"tipo": tipo, "tipo_original": tipo.title(), "data_com": com, "data_ex": ex,
            "data_pagamento": pag, "valor": valor, "fator": None, "proporcao": "",
            "fonte": fonte, "futuro": futuro}


def split(ex=20180418, fator=10.0):
    return {"tipo": "desdobramento", "data_ex": ex, "fator": fator, "proporcao": "10:1", "fonte": "b3"}


def mes(comp, vp, dy):
    return {"competencia": comp, "data": comp + "-01", "vp_cota": vp, "dy_declarado_pct": dy}


def consolidar(mensal, eventos, classe=None, preco=150.0, fim_ano=None, hoje=HOJE):
    return fr._consolidar("HGLG11", hoje, "BRHGLGCTF004", classe or CLASSE, mensal, eventos,
                          {"fundamentus": {"status": "ok", "eventos": len(eventos), "atualizado_em": "2026-12-20"}},
                          preco, fim_ano or {}, [])


class ConferenciaCVM(unittest.TestCase):
    def test_split_na_competencia_usa_base_nominal_da_epoca(self):
        # mar/2018: 8,80/1100 = 0,80%. abr/2018 (pós-split 10:1): VP-base 1110/10=111 → 0,92/111 = 0,8288%.
        r = consolidar(
            [mes("2018-02", 1100.0, 0.8), mes("2018-03", 1110.0, 0.8), mes("2018-04", 111.0, 0.8288),
             mes("2018-05", 116.0, 0.7838)],
            [ev(), ev(com=20180427, ex=20180430, pag=20180515, valor=0.92),
             ev(com=20180531, ex=20180601, pag=20180615, valor=0.87), split()],
            hoje=date(2018, 6, 1))
        m = {x["competencia"]: x for x in r["cvm"]["meses"]}
        self.assertAlmostEqual(m["2018-03"]["dy_calculado_pct"], 0.8, places=3)
        self.assertTrue(m["2018-03"]["conferido"])
        self.assertAlmostEqual(m["2018-04"]["dy_calculado_pct"], 0.8288, places=3)
        self.assertTrue(m["2018-04"]["conferido"])
        # mai/2018: VP de abril já é pós-split (foto de 30/04) — não divide de novo
        self.assertAlmostEqual(m["2018-05"]["dy_calculado_pct"], 0.7838, places=3)
        self.assertTrue(m["2018-05"]["conferido"])
        # nominal × ajustado: pré-split divide pelo fator futuro
        pre = next(e for e in r["eventos"] if e["data_ex"] == "2018-04-02")
        self.assertEqual(pre["valor_nominal"], 8.8)
        self.assertAlmostEqual(pre["valor_ajustado"], 0.88, places=6)

    def test_divergente_adota_calculado(self):
        r = consolidar([mes("2026-09", 100.0, 1.0), mes("2026-10", 100.0, 0.5)],
                       [ev(com=20261030, ex=20261103, pag=20261116, valor=1.0)])
        m = r["cvm"]["meses"][-1]
        self.assertFalse(m["conferido"])
        self.assertEqual(m["origem"], "calculado")
        self.assertAlmostEqual(m["recomendado_pct"], 1.0, places=4)

    def test_sem_base_ou_sem_evento_nao_confer(self):
        r = consolidar([mes("2026-09", None, 0.7), mes("2026-10", 100.0, 0.7), mes("2026-11", 100.0, 0.7)],
                       [ev(com=20261030, ex=20261103, pag=20261116, valor=0.7)])
        m = r["cvm"]["meses"]
        self.assertIsNone(m[0]["dy_calculado_pct"])  # primeiro mês: sem anterior
        self.assertIsNone(m[0]["conferido"])
        self.assertEqual(m[0]["recomendado_pct"], 0.7)
        self.assertIsNone(m[1]["dy_calculado_pct"])  # VP anterior nulo
        self.assertIsNone(m[2]["dy_calculado_pct"])  # sem provento na competência
        self.assertIsNone(m[2]["conferido"])

    def test_amortizacao_fora_do_dy_e_do_valor_anual(self):
        r = consolidar([mes("2026-09", 100.0, 1.0), mes("2026-10", 100.0, 1.0)],
                       [ev(com=20261030, ex=20261103, pag=20261116, valor=1.0),
                        ev(tipo="amortizacao", com=20261030, ex=20261103, pag=20261120, valor=5.0)])
        ano = next(a for a in r["anos"] if a["ano"] == 2026)
        self.assertEqual(ano["valor_ajustado"], 1.0)
        self.assertEqual(ano["amortizacao_ajustado"], 5.0)
        self.assertEqual(r["cvm"]["meses"][-1]["eventos"], 1)


class EventosEJanela(unittest.TestCase):
    def test_agenda_futuro_e_a_receber(self):
        eventos = [
            ev(com=20261130, ex=20261201, pag=20261214, valor=1.1),                    # último realizado
            ev(com=20261230, ex=20261231, pag=20270115, valor=1.2),                    # ex futuro, pagamento futuro
            ev(com=20270130, ex=20270201, pag=20270215, valor=1.2, futuro=True, fonte="yahoo_div"),
        ]
        r = consolidar([], eventos)
        self.assertEqual(len(r["agenda"]), 2)
        self.assertEqual(r["proximo_pagamento"]["pagamento"], "2027-01-15")
        self.assertEqual(r["agenda"][1]["fonte"], "Yahoo")
        self.assertEqual(r["ultimo_rendimento"]["valor_nominal"], 1.1)

    def test_valor_12m_e_frequencia(self):
        eventos = [ev(com=20250131, ex=20250203, pag=20250214, valor=1.0),
                   ev(com=20251128, ex=20251201, pag=20251215, valor=2.0),
                   ev(com=20261130, ex=20261201, pag=20261214, valor=3.0)]
        r = consolidar([], eventos, preco=120.0)
        self.assertEqual(r["valor_12m_ajustado"], 3.0)
        self.assertEqual(r["janela_12m"], {"de": "2025-12-21", "ate": "2026-12-21"})
        self.assertEqual(consolidar([], eventos[:2])["valor_12m_ajustado"], 0)
        self.assertAlmostEqual(r["dy_preco_12m_pct"], 2.5, places=4)

    def test_sem_cvm_segue_com_eventos_e_aviso(self):
        r = consolidar([], [ev()], classe={"classe": "pendente", "subtipo": "PENDENTE", "nome": None,
                                           "fonte": "B3", "confirmado_cota": True})
        self.assertTrue(r["ok"])
        self.assertFalse(r["cvm"]["disponivel"])
        self.assertFalse(r["classe"]["identificada"])
        self.assertTrue(any("CVM" in a for a in r["avisos"]))
        json.dumps(r)  # contrato JSON

    def test_patrimonial_12m_exige_12_meses(self):
        mensal = [mes(f"2026-{m:02d}", 100.0, 0.7) for m in range(1, 12)]  # só 11 meses apurados
        self.assertIsNone(consolidar(mensal, [])["dy_patrimonial_12m_pct"])
        self.assertEqual(consolidar(mensal, [])["meses_apurados_12m"], 11)
        completo = [mes(f"2025-{m:02d}", 100.0, 0.7) for m in range(1, 13)] + \
                   [mes(f"2026-{m:02d}", 100.0, 0.7) for m in range(1, 13)]
        self.assertAlmostEqual(consolidar(completo, [])["dy_patrimonial_12m_pct"], 8.4, places=4)
        completo.pop(-2)
        lacuna = consolidar(completo, [ev(com=20261201, ex=20261202, pag=20261214, valor=1)])
        self.assertIsNone(lacuna["dy_patrimonial_12m_pct"])
        self.assertIsNone(lacuna["cvm"]["meses"][-1]["dy_calculado_pct"])


class Contrato(unittest.TestCase):
    def test_ticker_invalido(self):
        self.assertFalse(fr.rendimentos("")["ok"])
        self.assertIn("erro", fr.rendimentos("@@@"))
        self.assertFalse(fr.rendimentos("X" * 20)["ok"])

    def test_falha_local_vira_ok_false_com_erro(self):
        with mock.patch.object(fr, "_local", return_value={"erro": "sem série"}):
            r = fr.rendimentos("HGLG11", baixar=False, hoje=HOJE)
        self.assertFalse(r["ok"])
        self.assertEqual(r["erro"], "sem série")
        with mock.patch.object(fr, "_local", side_effect=RuntimeError("boom")):
            r = fr.rendimentos("HGLG11", baixar=False, hoje=HOJE)
        self.assertFalse(r["ok"])
        self.assertIn("erro", r)

    def test_ok_comfontes_patchadas(self):
        loc = {"isin": "BRHGLGCTF004", "classe": CLASSE,
               "eventos": [ev(com=20261030, ex=20261103, pag=20261116, valor=1.17)],
               "cobertura": {}, "avisos": [], "ultimo_preco_ajustado": 143.75,
               "ultimo_pregao": "2026-12-18", "fechamento_fim_ano": {2026: 143.75}}
        mensal = [mes("2026-09", 165.47, 0.7052), mes("2026-10", 165.02, 0.6943)]
        with mock.patch.object(fr, "_local", return_value=loc), \
                mock.patch.object(fr, "_cvm_mensal", return_value=(mensal, [])):
            r = fr.rendimentos("hglg11", baixar=False, hoje=HOJE)
        self.assertTrue(r["ok"], r)
        self.assertIsNone(r["erro"])
        self.assertEqual(r["ticker"], "HGLG11")
        out = r["cvm"]["meses"][-1]  # 1,17/165,47 = 0,707% × declarado 0,6943% (mesma ordem do caso real)
        self.assertAlmostEqual(out["dy_calculado_pct"], 0.7072, places=3)
        json.dumps(r)

    def test_leitor_aceita_cabecalho_antigo_cnpj_fundo(self):
        import io, os, tempfile, zipfile
        def csv_bytes(linhas):
            return "\n".join(";".join(l) for l in linhas).encode("latin1")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("inf_mensal_fii_geral_2018.csv", csv_bytes([
                ["CNPJ_Fundo", "Data_Referencia", "Versao", "Codigo_ISIN"],
                ["11.728.688/0001-47", "2018-03-01", "1", "BRHGLGCTF004"],
                ["99.999.999/0001-99", "2018-03-01", "1", "BRXXXXCTF001"],
            ]))
            zf.writestr("inf_mensal_fii_complemento_2018.csv", csv_bytes([
                ["CNPJ_Fundo", "Data_Referencia", "Versao", "Valor_Patrimonial_Cotas", "Percentual_Dividend_Yield_Mes"],
                ["99.999.999/0001-99", "2018-03-01", "1", "9,58", "0,09"],
                ["11.728.688/0001-47", "2018-03-01", "1", "1173,48", "0,0078"],
                ["11.728.688/0001-47", "2018-03-01", "2", "1174,00", "0,0079"],
            ]))
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
            f.write(buf.getvalue())
            caminho = f.name
        try:
            rows = fr._ler_ano(caminho, 2018, "BRHGLGCTF004")
        finally:
            os.unlink(caminho)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["vp_cota"], 1174.0)  # versão maior do fundo certo, não o outro CNPJ
        self.assertAlmostEqual(rows[0]["dy_declarado_pct"], 0.79, places=4)

    def test_sem_isin_cvm_indisponivel_sem_chute(self):
        meses, avisos = fr._cvm_mensal(None)
        self.assertEqual(meses, [])
        self.assertTrue(avisos)


class Javascript(unittest.TestCase):
    def test_montar_escape_e_desconectado(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node ausente")
        arq = raiz / "tests" / "fii_rendimentos_js_test.mjs"
        res = subprocess.run([node, str(arq)], capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
