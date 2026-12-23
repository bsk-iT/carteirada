"""Criptoativos: moeda com sigla repetida, par que virou outra moeda, dias úteis, ETFs e fonte fora do ar."""
import datetime
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import acao_cvm
import criptoativos as cr
import etf_cvm

HOJE = datetime.datetime.now(datetime.timezone.utc).date()


def dia(n):
    return (HOJE - datetime.timedelta(days=n)).isoformat()


def moeda(id_="moeda", sigla="MOE", preco=500.0, **k):
    return {"id": id_, "sigla": sigla, "nome": id_.title(), "posicao": 5, "preco": preco, "d1": 0.0, "valor": 1e9, "volume": 1.0, "d7": 0, "d30": 0, "m12": 0, **k}


class Base(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.pasta.cleanup)
        for p in (mock.patch.object(cr, "_arquivo", lambda n: os.path.join(self.pasta.name, n)), mock.patch.dict(cr._MEMO, clear=True), mock.patch.dict(etf_cvm._FALHOU, clear=True),
                  mock.patch.object(cr, "_json", side_effect=OSError("sem rede"))):
            p.start()
            self.addCleanup(p.stop)

    def mercado(self, *itens):
        cr._MEMO["mercado"] = {"lido": time.time(), "itens": [*itens, moeda("tether", "USDT", 5.0)]}
        cr._MEMO["pares"] = {"lido": time.time(), "usd": [x["sigla"] for x in itens], "brl": [], "mb": []}
        return cr._MEMO["mercado"]


class Historico(Base):
    def historico(self, x, pontos, ptax=5.0):
        m = self.mercado(x)
        with mock.patch.object(cr, "_binance", return_value=pontos), mock.patch.object(cr, "_dolares", return_value=[(20100101, ptax)] + [(int(dia(n).replace("-", "")), ptax) for n in range(400, 0, -1)]):
            return cr._historico(x, m)

    def test_sigla_de_outra_moeda_nao_vale(self):
        self.assertEqual(self.historico(moeda(), [(dia(2), 99.0), (dia(1), 100.0)])["brl"][-1], (dia(1), 500.0))
        cr._MEMO.clear()
        os.remove(cr._arquivo("h_moeda.json.gz"))
        self.assertIsNone(self.historico(moeda(), [(dia(2), 9.0), (dia(1), 10.0)]))

    def test_alta_forte_no_dia_nao_derruba_o_historico(self):
        self.assertIsNotNone(self.historico(moeda(preco=750.0, d1=50.0), [(dia(2), 99.0), (dia(1), 100.0)]))

    def test_par_parado_ha_dias_nao_vale(self):
        self.assertIsNone(self.historico(moeda(), [(dia(5), 100.0), (dia(4), 100.0)]))

    def test_variacao_ausente_ou_de_menos_cem_por_cento_nao_quebra(self):
        for d1 in (None, -100.0):
            self.assertIsNotNone(self.historico(moeda(d1=d1), [(dia(2), 99.0), (dia(1), 100.0)]), d1)

    def test_moeda_que_caiu_99_por_cento_tem_analise(self):
        with mock.patch.object(cr, "_achar", return_value=(moeda(), {})), mock.patch.object(cr, "_historico", return_value={"fonte": "x", "brl": [("2026-12-21", 500.0), ("2026-12-22", 4.0)]}):
            self.assertEqual(cr.precos("moeda")["a"], [125.0, 1.0])

    def test_o_dia_de_hoje_ainda_aberto_fica_de_fora(self):
        self.assertEqual(self.historico(moeda(), [(dia(1), 100.0), (dia(0), 101.0)])["t"], [dia(1)])

    def test_volta_de_suspensao_comeca_serie_nova(self):
        p = [("2022-05-12", 0.01), ("2022-05-13", 0.0001), ("2022-05-31", 8.9), ("2022-06-01", 9.0)]
        self.assertEqual(cr.sem_buraco(p), p[2:])
        self.assertEqual(cr.sem_buraco(p[:2]), p[:2])

    def test_fim_de_semana_fica_na_segunda(self):
        p = [(f"2026-12-{d:02d}", float(d)) for d in range(17, 24)]
        self.assertEqual([d for d, _ in cr.dias_uteis(p)], ["2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"])


class Lista(Base):
    def test_fonte_fora_do_ar_usa_a_ultima_leitura_com_a_hora_dela(self):
        self.assertFalse(cr.lista()["ok"])
        cr._MEMO.clear()
        etf_cvm._FALHOU.clear()
        cr._guardar("mercado.json.gz", {"lido": 1000.0, "itens": [moeda()]})
        with mock.patch.object(cr.threading, "Thread"):
            d = cr.lista()
        self.assertEqual((d["ok"], d["lido"], d["itens"][0]["sigla"]), (True, 1000.0, "MOE"))

    def test_resposta_curta_nao_vira_lista(self):
        with self.assertRaises(ValueError):
            cr.ler_mercado([{"id": f"m{i}", "current_price": 1} for i in range(50)])

    def test_grupos_continuam_de_onde_pararam(self):
        cr._MEMO["grupos"] = {"stablecoins": {"lido": time.time(), "ids": ["tether"]}}
        pedidos = []

        def resposta(url, *_):
            pedidos.append(url.rsplit("=", 1)[1])
            if len(pedidos) == 2:
                raise OSError("429")
            return [{"id": "ouro"}]
        with mock.patch.object(cr, "_json", side_effect=resposta), mock.patch.object(cr, "PAUSA_CG_S", 0):
            cr._ler_grupos()
        self.assertEqual(pedidos, ["tokenized-products", "exchange-based-tokens"])
        self.assertEqual(cr._grupos(), {"tether": "Stablecoin", "ouro": "Ativo tokenizado"})

    def test_endereco_hostil(self):
        self.mercado(moeda())
        for ruim in ("", "../x", "a b", "x'--", "<script>", "naoexiste"):
            self.assertFalse(cr.ficha(ruim)["ok"], ruim)
            self.assertFalse(cr.precos(ruim)["ok"], ruim)


class QuemTem(Base):
    def test_etf_da_moeda_cesta_e_estrategia(self):
        fundos = {"BITH": "HASHDEX NASDAQ BITCOIN REFERENCE", "COIN": "BUENA VISTA NEOS BITCOIN HIGH INCOME", "GBTC": "INVESTO BITCOIN AND GOLD", "CRPT": "EMPIRICUS TOP20", "DUAS": "FUNDO BITCOIN E MONERO", "BOVA": "ISHARES IBOVESPA"}
        fundos = {k: {"nome": v, "tipo": "ETF" if k == "BOVA" else "ETF-CRIPTO"} for k, v in fundos.items()}
        nomes = ["BTC USD C20", "BTC - Bitcoin USD", "BTC USD", "BITCOIN", "CME BTC USD", "BTCX - Outra", "ETH USD"]
        with mock.patch.object(etf_cvm, "fundos_b3", return_value=fundos), mock.patch.object(acao_cvm, "etfs_com") as com:
            com.side_effect = lambda vale, *_: {"mes": "2026-11", "itens": [{"ticker": "CRPT11", "nome": "x", "pct": sum(vale({"tipo": "Exterior", "nome": x}) for x in nomes)}]}
            d = cr._etfs(moeda("bitcoin", "BTC"), {"itens": [moeda("bitcoin", "BTC"), moeda("monero", "XMR", posicao=21)]})
        self.assertEqual([x["ticker"] for x in d["so"]], ["BITH11"])
        self.assertEqual(d["itens"][0]["pct"], 4)

    def test_preco_em_real_de_outra_moeda_nao_aparece(self):
        self.mercado(moeda())
        cr._MEMO["pares"].update(brl=["MOE"], mb=["MOE"])
        with mock.patch.object(cr, "_json", side_effect=[{"price": "501"}, [{"last": "3"}]]):
            self.assertEqual([x["nome"] for x in cr._em_real(moeda())], ["Binance"])
        self.assertTrue(cr._bate(550.0, 500.0))
        self.assertFalse(cr._bate(551.0, 500.0))


if __name__ == "__main__":
    unittest.main()
