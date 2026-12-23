"""Busca do topo nos ativos que não estão no catálogo da bolsa: Tesouro Direto, cripto, fundos, debêntures, CRI e CRA.

A busca roda a cada letra digitada, então nunca espera a internet: responde com o que já está no computador, e o que falta
ou envelheceu é lido atrás. Enquanto isso a resposta diz `preparando`, e a tela pergunta de novo.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from datetime import date

from memoria_mercado import normalizar_texto

VALIDADE_S = 600
ESPERA_S = 60          # fonte fora do ar: quanto esperar antes de tentar de novo
POR_GRUPO = 4
# como os títulos públicos aparecem no extrato da corretora
SIGLAS_TESOURO = {"SELIC": "LFT", "PRE": "LTN", "PREJ": "NTN-F", "IPCA": "NTN-B Principal", "IPCAJ": "NTN-B", "IGPMJ": "NTN-C"}

_TRAVA = threading.Lock()
_LIDOS: dict[str, tuple[float, list[dict]]] = {}
_LENDO: set[str] = set()
_FALHOU: dict[str, float] = {}


def _item(id_: str, codigo: str, nome: str, detalhe: str, busca: str = "", **mais) -> dict:
    return {"id": id_, "codigo": codigo, "nome": nome, "detalhe": detalhe, "palavras": normalizar_texto(f"{id_} {codigo} {nome} {busca}").split(), **mais}


def _ano(venc: str | None) -> str:
    return f"vence em {venc[8:10]}/{venc[5:7]}/{venc[:4]}" if venc and len(venc) >= 10 else ""


def _juntar(*partes) -> str:
    return " · ".join(str(p) for p in partes if p)


def _tesouro() -> list[dict]:
    import titulos_publicos as tp
    chaves = tp._agora() or tp._precos()   # a tabela do site é pequena; o arquivo com o histórico, só se ela não responder
    if not chaves:
        raise OSError("Tesouro sem resposta")
    hoje = date.today().isoformat()
    return [_item(f"{tp.SIGLA[t]}-{v.replace('-', '')}", "", tp._nome(t, v), _ano(v), SIGLAS_TESOURO.get(tp.SIGLA[t], ""))
            for t, v in sorted(chaves, key=lambda k: (k[1], k[0])) if v > hoje]


def _cripto() -> list[dict]:
    import criptoativos
    m = criptoativos._mercado()
    if not m:
        raise OSError("CoinGecko sem resposta")
    return [_item(x["id"], x["sigla"], x["nome"] or x["sigla"], "", preco=x["preco"], variacao_pct=x["d1"]) for x in m["itens"]]


def _debentures() -> list[dict]:
    import debentures
    b = debentures.base()
    if not b:
        raise OSError("SND sem resposta")
    hoje = date.today().isoformat()
    return [_item(p["codigo"], p["codigo"], p["emissor"], _juntar(p["remuneracao"], _ano(p["venc"])), f"{p['cnpj'] or ''} {p['isin'] or ''} {p['venc'][:4]}")
            for p in sorted(b["papeis"].values(), key=lambda p: -(p["volume30"] or 0)) if p["venc"] >= hoje]


def _credito() -> list[dict]:
    import credito
    if not os.path.exists(credito.caminho_banco()):
        return []
    return [_item(p["cod"], p["cod"], p.get("nome") or p.get("securitizadora") or p["tipo"], _juntar(p["tipo"], p.get("taxa"), _ano(p.get("venc"))),
                  f"{p['tipo']} {p.get('isin') or ''} {p.get('securitizadora') or ''} {p.get('cnpj') or ''} {(p.get('venc') or '')[:4]}")
            for p in sorted(credito._base().values(), key=lambda p: -(p["volume30"] or 0))]


LEITORES = {"tesouro": _tesouro, "cripto": _cripto, "debentures": _debentures, "credito": _credito}


def _ler(grupo: str) -> None:
    try:
        itens = LEITORES[grupo]()
        with _TRAVA:
            _LIDOS[grupo] = (time.time(), itens)
            _FALHOU.pop(grupo, None)
    except Exception:   # uma fonte fora do ar não derruba a busca nas outras
        with _TRAVA:
            _FALHOU[grupo] = time.time()
    finally:
        with _TRAVA:
            _LENDO.discard(grupo)


def _catalogo(grupo: str) -> list[dict] | None:
    """O que está na memória, ou None na primeira leitura. Nunca espera."""
    with _TRAVA:
        lido = _LIDOS.get(grupo)
        velho = not lido or time.time() - lido[0] > VALIDADE_S
        if velho and grupo not in _LENDO and time.time() - _FALHOU.get(grupo, 0) > ESPERA_S:
            _LENDO.add(grupo)
            threading.Thread(target=_ler, args=(grupo,), daemon=True, name=f"busca-{grupo}").start()
        return lido[1] if lido else None


def _fundos(q: str) -> tuple[int, list[dict]]:
    """Direto no banco, que tem índice próprio de texto. Fundo exclusivo ou parado só aparece se não houver outro."""
    import fundos
    r = fundos.lista(q, ordem="cotistas")
    if not r["total"]:
        r = fundos.lista(q, ordem="cotistas", todos=True)
    return r["total"], [{"id": x["chave"], "codigo": "", "nome": x["nome"], "detalhe": _juntar(x["tipo"] or x["classe"], "previdência" if x["previdencia"] else "")}
                        for x in r["itens"][:POR_GRUPO]]


def buscar(q: str) -> dict:
    """Grupos com resultado. `forte`: a pessoa digitou o código ou o nome do ativo, então o grupo vem antes da bolsa."""
    norma = normalizar_texto(q)
    digitos = "".join(c for c in q if c.isdigit())
    termos = [digitos] if len(digitos) >= 8 and not any(c.isalpha() for c in q) else norma.split()   # CNPJ com pontuação
    if len(norma) < 2:
        return {"ok": True, "grupos": [], "preparando": False}
    grupos, preparando = [], False
    for grupo in LEITORES:
        itens = _catalogo(grupo)
        if itens is None:
            preparando = preparando or grupo in _LENDO
            continue
        achados = [x for x in itens if all(any(p.startswith(t) for p in x["palavras"]) for t in termos)]
        exato = lambda x: norma in (normalizar_texto(x["codigo"]), normalizar_texto(x["nome"]))  # noqa: E731
        achados.sort(key=lambda x: not exato(x))
        if achados:
            grupos.append({"aba": grupo, "total": len(achados), "forte": exato(achados[0]) or (grupo == "tesouro" and len(norma) >= 4),
                           "itens": [{k: v for k, v in x.items() if k != "palavras"} for x in achados[:POR_GRUPO]]})
    if len(norma) >= 3:
        try:
            total, itens = _fundos(q)
        except sqlite3.Error:   # base sendo gravada agora
            total, itens = 0, []
        if total:
            grupos.append({"aba": "fundos", "total": total, "forte": False, "itens": itens})
    return {"ok": True, "grupos": grupos, "preparando": preparando}
