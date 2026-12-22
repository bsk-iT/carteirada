"""Composição trimestral de FII pelo informe trimestral oficial da CVM.

Lê os ZIPs `inf_trimestral_fii_AAAA.zip` de Dados Abertos (cache em
data/cvm_cache), liga o ticker ao fundo pelo ISIN de fii_cvm e filtra pelo
CNPJ. A carteira financeira (tabela de ativos) é separada do patrimônio
líquido (PL do informe mensal): os pesos das posições usam o total
financeiro como denominador, nunca o PL. Sem dado publicado, o campo volta
null — ausência nunca vira zero.
"""
from __future__ import annotations

import csv
import io
import os
import re
import zipfile
from datetime import date

from db import BASE_DIR
import fii_cvm

CACHE = os.path.join(BASE_DIR, "data", "cvm_cache")
URL_TRIM = "https://dados.cvm.gov.br/dados/FII/DOC/INF_TRIMESTRAL/DADOS/inf_trimestral_fii_{ano}.zip"
ANO_MIN = 2016
_FIM_TRI = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
# Metadados mínimos conferidos em cada ZIP antes de ler qualquer tabela.
_TABELAS = {
    "geral": {"Codigo_ISIN"},
    "ativo": {"Tipo", "Emissor", "Quantidade", "Valor"},
    "imovel": {"Classe", "Nome_Imovel", "Area", "Percentual_Vacancia", "Percentual_Inadimplencia"},
    "imovel_renda_acabado_inquilino": {"Setor_Atuacao", "Percentual_Receitas_FII"},
}
_SERIE_CACHE: dict = {}


def _digitos(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _n(v):
    """Número da CVM: decimal com ponto ou vírgula (sem separador de milhar)."""
    if v is None or str(v).strip() in ("", "-", "—"):
        return None
    try:
        return float(str(v).strip().replace(",", "."))
    except ValueError:
        return None


def _int_txt(x) -> str:
    return str(int(round(float(x))))


def _milhar_ptbr(x) -> str:
    s = _int_txt(x)
    sinal = "-" if s.startswith("-") else ""
    digs = s.lstrip("-")
    grupos = []
    while digs:
        grupos.append(digs[-3:])
        digs = digs[:-3]
    return sinal + ".".join(reversed(grupos))


def _pct_txt(v) -> str:
    if v is None:
        return "—"
    return f"{float(v):.2f}".replace(".", ",") + "%"


def _tipo(r) -> str:
    """A CVM trocou os rótulos "CRI" e "LCI" por "CRI/CRA" e "LCI/LCA": sem juntar, a evolução mostra dois tipos para o mesmo papel."""
    t = (r.get("Tipo") or "").strip() or "Outros"
    return {"CRI": "CRI/CRA", "LCI": "LCI/LCA"}.get(t.upper(), t)


def _versao(r) -> int:
    x = _n(r.get("Versao"))
    return int(x) if x is not None else 1


def _pct(v):
    """Percentual da CVM é fração (0,1492 = 14,92%); valor > 1 já é %."""
    x = _n(v)
    if x is None:
        return None
    return round(x * 100 if abs(x) <= 1.0001 else x, 4)


def _int_ou(x):
    if x is None:
        return None
    return int(x) if float(x).is_integer() else x


def _rotulo(ref: str) -> str:
    mes = int(ref[5:7])
    return f"{(mes - 1) // 3 + 1}T{ref[:4]}"


def _zip_ok(zp: str, ano: int) -> bool:
    try:
        with zipfile.ZipFile(zp) as zf:
            nomes = set(zf.namelist())
            for suf, cols in _TABELAS.items():
                nome = f"inf_trimestral_fii_{suf}_{ano}.csv"
                if nome not in nomes:
                    return False
                with zf.open(nome) as fh:
                    cab = fh.readline().decode("latin1").strip().split(";")
                if not cols.issubset(set(cab)):
                    return False
                if not ({"CNPJ_Fundo_Classe", "CNPJ_Fundo"} & set(cab)):
                    return False
        return True
    except Exception:
        return False


def _garantir_ano(ano: int, baixar: bool = True):
    """ZIP trimestral do ano em cache; None se ausente/inválido/sem rede."""
    os.makedirs(CACHE, exist_ok=True)
    zp = os.path.join(CACHE, f"inf_trimestral_fii_{ano}.zip")
    if os.path.isfile(zp) and os.path.getsize(zp) > 1000 and _zip_ok(zp, ano):
        return zp
    if os.path.isfile(zp):  # corrompido ou de outro esquema: baixa de novo
        try:
            os.remove(zp)
        except OSError:
            return None
    if not baixar:
        return None
    idade = None if ano < date.today().year else 7
    if fii_cvm._baixar(URL_TRIM.format(ano=ano), zp, idade) and _zip_ok(zp, ano):
        return zp
    return None


def _linhas(zp: str, nome: str, cnpj_dig: str) -> list[dict]:
    """Linhas do CNPJ na versão mais recente de cada competência."""
    try:
        with zipfile.ZipFile(zp) as zf:
            if nome not in zf.namelist():
                return []
            with zf.open(nome) as fh:
                rows = list(csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"))
    except Exception:
        return []
    fil = [r for r in rows if _digitos(r.get("CNPJ_Fundo_Classe") or r.get("CNPJ_Fundo")) == cnpj_dig]
    melhor: dict[str, int] = {}
    for r in fil:
        ref = (r.get("Data_Referencia") or "").strip()
        melhor[ref] = max(_versao(r), melhor.get(ref, 0))
    return [r for r in fil
            if _versao(r) == melhor.get((r.get("Data_Referencia") or "").strip(), -1)]


def _serie(cnpj_dig: str, baixar: bool = True):
    """Série trimestral do financeiro por tipo, de 2016 até o ano corrente."""
    anos = list(range(ANO_MIN, date.today().year + 1))
    chave = [(a, os.path.join(CACHE, f"inf_trimestral_fii_{a}.zip")) for a in anos]
    assinatura = tuple((a, os.path.getmtime(p) if os.path.isfile(p) else None) for a, p in chave)
    cache_key = (cnpj_dig, assinatura, baixar)
    if _SERIE_CACHE.get("chave") == cache_key:
        return _SERIE_CACHE["serie"]
    pontos: list[dict] = []
    falhas: list[int] = []
    for ano in anos:
        zp = _garantir_ano(ano, baixar)
        if not zp:
            falhas.append(ano)
            continue
        por_ref: dict[str, dict] = {}
        for r in _linhas(zp, f"inf_trimestral_fii_ativo_{ano}.csv", cnpj_dig):
            ref = (r.get("Data_Referencia") or "").strip()
            valor = _n(r.get("Valor")) or 0.0
            p = por_ref.setdefault(ref, {"tipos": {}, "total": 0.0})
            t = _tipo(r)
            ent = p["tipos"].setdefault(t, {"tipo": t, "valor": 0.0, "posicoes": 0})
            ent["valor"] += valor
            ent["posicoes"] += 1
            p["total"] += valor
        for ref in sorted(por_ref):
            p = por_ref[ref]
            tipos = []
            for t in sorted(p["tipos"].values(), key=lambda x: -x["valor"]):
                tipos.append({**t, "valor": round(t["valor"], 2),
                              "peso_financeiro_pct": round(t["valor"] / p["total"] * 100, 4) if p["total"] else 0.0})
            pontos.append({"trimestre": ref, "rotulo": _rotulo(ref),
                           "total_financeiro": round(p["total"], 2), "tipos": tipos})
    pontos.sort(key=lambda p: p["trimestre"])
    ordem: list[str] = []
    for p in pontos:
        for t in p["tipos"]:
            if t["tipo"] not in ordem:
                ordem.append(t["tipo"])
    resultado = (pontos, ordem, falhas)
    _SERIE_CACHE.update(chave=cache_key, serie=resultado)
    return resultado


def _ref_pedida(trimestre: str) -> str | None:
    s = str(trimestre or "").strip().upper()
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})[-/\s]?T([1-4])", s) or re.fullmatch(r"T?([1-4])[-/\s]?T?(\d{4})", s)
    if m:
        g = m.groups()
        ano, tri = (int(g[0]), int(g[1])) if len(g[0]) == 4 else (int(g[1]), int(g[0]))
        if ano < ANO_MIN:
            raise ValueError(s)
        return f"{ano}-{_FIM_TRI[tri]}"
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})(?:[-/]\d{1,2})?", s)
    if m:
        ano, mes = int(m.group(1)), int(m.group(2))
        if ano < ANO_MIN or not 1 <= mes <= 12:
            raise ValueError(s)
        return f"{ano}-{_FIM_TRI[(mes - 1) // 3 + 1]}"
    raise ValueError(s)


def _resolver_cnpj(ticker: str):
    """(ticker, isin, cnpj_digitos, registros_mensais, erro) via fii_cvm."""
    tk = (ticker or "").strip().upper()
    if not tk:
        return tk, None, None, [], "Informe o ticker do fundo."
    isin = fii_cvm.isin_do_ticker(tk)
    if not isin:
        return tk, None, None, [], f"{tk} não tem ISIN na memória da B3; sem ISIN não dá para ligar o papel ao informe da CVM."
    regs = list((fii_cvm.indice(baixar=False).get(isin) or []))
    if not regs:
        try:
            regs = list((fii_cvm.indice(baixar=True).get(isin) or []))
        except Exception:
            regs = []
    cnpj = _digitos(regs[-1].get("cnpj")) if regs else ""
    if not cnpj:  # mensal sem o fundo: procura o ISIN na geral trimestral recente
        for ano in (date.today().year, date.today().year - 1):
            zp = _garantir_ano(ano, baixar=False) or _garantir_ano(ano)
            if not zp:
                continue
            with zipfile.ZipFile(zp) as zf:
                nome = f"inf_trimestral_fii_geral_{ano}.csv"
                if nome not in zf.namelist():
                    continue
                with zf.open(nome) as fh:
                    for r in csv.DictReader(io.TextIOWrapper(fh, encoding="latin1"), delimiter=";"):
                        if (r.get("Codigo_ISIN") or "").strip().upper() == isin:
                            cnpj = _digitos(r.get("CNPJ_Fundo_Classe") or r.get("CNPJ_Fundo"))
                            break
            if cnpj:
                break
    if not cnpj:
        return tk, isin, None, regs, f"A CVM não publicou o ISIN {isin} no informe mensal/trimestral, então não dá para localizar o CNPJ do fundo."
    return tk, isin, cnpj, regs, None


def _pl_do_mes(regs: list[dict], ref: str):
    cand = [r for r in regs if r.get("patrimonio") and (r.get("data") or "")[:7] <= ref[:7]]
    if not cand:
        return None, None
    ult = max(cand, key=lambda r: r.get("data") or "")
    return ult.get("patrimonio"), ult.get("data")


def _stats_imoveis(imoveis: list[dict]) -> dict:
    area_total = sum(i["area"] for i in imoveis if i.get("area") is not None)
    unidades = sum(i["unidades"] for i in imoveis if i.get("unidades") is not None)
    com_vac = [i for i in imoveis if i.get("vacancia_pct") is not None]
    com_inad = [i for i in imoveis if i.get("inadimplencia_pct") is not None]

    def pond(lst, campo):
        par = [(i[campo], i["area"]) for i in lst if i.get("area")]
        base = sum(a for _, a in par)
        return round(sum(v * a for v, a in par) / base, 4) if base else None

    def media(lst, campo):
        return round(sum(i[campo] for i in lst) / len(lst), 4) if lst else None

    return {
        "total": len(imoveis),
        "area_total_m2": _int_ou(round(area_total, 2)) if imoveis else None,
        "unidades": _int_ou(unidades) if imoveis else None,
        "com_vacancia": len(com_vac),
        "vacancia_ponderada_area_pct": pond(com_vac, "vacancia_pct"),
        "vacancia_simples_pct": media(com_vac, "vacancia_pct"),
        "vacancia_maxima_pct": max((i["vacancia_pct"] for i in com_vac), default=None),
        "com_inadimplencia": len(com_inad),
        "inadimplencia_ponderada_area_pct": pond(com_inad, "inadimplencia_pct"),
        "inadimplencia_simples_pct": media(com_inad, "inadimplencia_pct"),
        "inadimplencia_maxima_pct": max((i["inadimplencia_pct"] for i in com_inad), default=None),
    }


def composicao(ticker: str, trimestre: str = "") -> dict:
    """Composição do FII num trimestre: KPIs, financeiro, imóveis, setores e série."""
    try:
        tk, isin, cnpj_dig, regs, erro = _resolver_cnpj(ticker)
        if erro:
            return {"ok": False, "ticker": tk, "erro": erro}
        try:
            pedido = _ref_pedida(trimestre)
        except ValueError:
            return {"ok": False, "ticker": tk,
                    "erro": f"Trimestre inválido: {trimestre!r}. Use 2026T3, 3T2026 ou 2026-09-30."}
        pontos, ordem_tipos, anos_falha = _serie(cnpj_dig)
        if not pontos:
            return {"ok": False, "ticker": tk, "isin": isin,
                    "erro": "A CVM não publicou informe trimestral para este fundo nos ZIPs disponíveis (2016 em diante)."}
        refs = [p["trimestre"] for p in pontos]
        avisos: list[str] = []
        if pedido is None:
            efetiva = refs[-1]
        elif pedido in refs:
            efetiva = pedido
        else:
            cand = [r for r in refs if r <= pedido]
            if not cand:
                return {"ok": False, "ticker": tk, "isin": isin,
                        "erro": f"Sem informe trimestral até {pedido} para este fundo (o mais antigo é {_rotulo(refs[0])})."}
            efetiva = cand[-1]
            avisos.append(f"Sem informe em {_rotulo(pedido)}; exibindo o trimestre anterior disponível, {_rotulo(efetiva)}.")
        if anos_falha:
            avisos.append("Série parcial: não foi possível ler o ZIP trimestral de "
                          + ", ".join(str(a) for a in anos_falha) + ".")
        ano = int(efetiva[:4])
        zp = _garantir_ano(ano)
        prefixo = f"inf_trimestral_fii"
        geral = _linhas(zp, f"{prefixo}_geral_{ano}.csv", cnpj_dig)
        g = next((r for r in geral if (r.get("Data_Referencia") or "").strip() == efetiva), {})

        pl, pl_data = _pl_do_mes(regs, efetiva)
        if pl is None:
            avisos.append("Patrimônio líquido não localizado no informe mensal em cache para a competência do trimestre; "
                          "os pesos sobre o PL ficam indisponíveis (o mensal em cache cobre só os últimos ~2 anos).")

        # Carteira financeira do trimestre (denominador = total financeiro)
        ativos = [r for r in _linhas(zp, f"{prefixo}_ativo_{ano}.csv", cnpj_dig)
                  if (r.get("Data_Referencia") or "").strip() == efetiva]
        posicoes = []
        for r in ativos:
            valor = _n(r.get("Valor"))
            if valor is None:
                continue
            papel = (r.get("Nome_Ativo") or "").strip() or (r.get("Emissor") or "").strip() or "—"
            if (r.get("Emissao") or "").strip() and "emissão" not in papel.lower():
                papel += f" emissão {(r['Emissao']).strip()}"
            if (r.get("Serie") or "").strip() and "série" not in papel.lower():
                papel += f" · série {(r['Serie']).strip()}"
            posicoes.append({
                "papel": papel,
                "tipo": _tipo(r),
                "emissor": (r.get("Emissor") or "").strip() or None,
                "codigo_acao": (r.get("Codigo_Acao") or "").strip() or None,
                "vencimento": (r.get("Data_Vencimento") or "").strip() or None,
                "quantidade": _n(r.get("Quantidade")),
                "valor": round(valor, 2),
            })
        posicoes.sort(key=lambda p: -p["valor"])
        total_fin = round(sum(p["valor"] for p in posicoes), 2)
        for i, p in enumerate(posicoes, 1):
            p["ordem"] = i
            p["peso_financeiro_pct"] = round(p["valor"] / total_fin * 100, 4) if total_fin else None
            p["peso_pl_pct"] = round(p["valor"] / pl * 100, 4) if pl else None
        tipos_map: dict[str, dict] = {}
        for p in posicoes:
            t = tipos_map.setdefault(p["tipo"], {"tipo": p["tipo"], "valor": 0.0, "posicoes": 0})
            t["valor"] += p["valor"]
            t["posicoes"] += 1
        tipos = sorted(tipos_map.values(), key=lambda t: -t["valor"])
        for t in tipos:
            t["valor"] = round(t["valor"], 2)
            t["peso_financeiro_pct"] = round(t["valor"] / total_fin * 100, 4) if total_fin else None
            t["peso_pl_pct"] = round(t["valor"] / pl * 100, 4) if pl else None

        # Imóveis um a um (vacância/inadimplência/receita são frações na CVM)
        imoveis = []
        for r in _linhas(zp, f"{prefixo}_imovel_{ano}.csv", cnpj_dig):
            if (r.get("Data_Referencia") or "").strip() != efetiva:
                continue
            imoveis.append({
                "nome": (r.get("Nome_Imovel") or "").strip() or "—",
                "endereco": (r.get("Endereco") or "").strip() or None,
                "classe": (r.get("Classe") or "").strip() or None,
                "area": _n(r.get("Area")),
                "unidades": _int_ou(_n(r.get("Numero_Unidades"))),
                "vacancia_pct": _pct(r.get("Percentual_Vacancia")),
                "inadimplencia_pct": _pct(r.get("Percentual_Inadimplencia")),
                "receita_pct": _pct(r.get("Percentual_Receitas_FII")),
            })
        stats_im = _stats_imoveis(imoveis)
        if imoveis and stats_im["com_vacancia"] < len(imoveis):
            avisos.append(f"Vacância declarada em {stats_im['com_vacancia']} de {len(imoveis)} imóveis; "
                          "imóvel sem o campo não é ocupação integral — ausência não vira zero.")

        # Setores dos inquilinos
        setores_map: dict[str, dict] = {}
        for r in _linhas(zp, f"{prefixo}_imovel_renda_acabado_inquilino_{ano}.csv", cnpj_dig):
            if (r.get("Data_Referencia") or "").strip() != efetiva:
                continue
            setor = (r.get("Setor_Atuacao") or "").strip() or "Não informado"
            ent = setores_map.setdefault(setor, {"setor": setor, "contratos": 0, "receita_pct": 0.0})
            ent["contratos"] += 1
            ent["receita_pct"] += _pct(r.get("Percentual_Receitas_FII")) or 0.0
        setores = sorted(setores_map.values(), key=lambda s: -s["receita_pct"])
        for s in setores:
            s["receita_pct"] = round(s["receita_pct"], 4)

        versao = _versao(g)
        kpis = [
            {"chave": "patrimonio_liquido", "rotulo": "Patrimônio líquido (PL)", "valor": pl,
             "formato": "brl", "detalhe": f"Informe mensal CVM · {pl_data[:7].replace('-', '/')}" if pl_data else "Sem PL no mensal em cache"},
            {"chave": "carteira_financeira", "rotulo": "Carteira financeira", "valor": total_fin or None,
             "formato": "brl", "detalhe": f"Trimestral CVM · {_rotulo(efetiva)}"},
            {"chave": "financeiro_sobre_pl", "rotulo": "Financeiro sobre o PL",
             "valor": round(total_fin / pl * 100, 4) if pl and total_fin else None, "formato": "pct",
             "detalhe": "Não é o peso na carteira financeira"},
            {"chave": "posicoes", "rotulo": "Posições financeiras", "valor": len(posicoes),
             "formato": "int", "detalhe": f"{len(tipos)} tipo(s): " + ", ".join(t["tipo"] for t in tipos)},
            {"chave": "imoveis", "rotulo": "Imóveis", "valor": stats_im["total"] or None, "formato": "int",
             "detalhe": (f"{_milhar_ptbr(stats_im['area_total_m2'])} m² · {stats_im['unidades']} unidade(s)"
                         if stats_im["area_total_m2"] is not None else "Sem tabela de imóveis no trimestre")},
            {"chave": "vacancia_ponderada", "rotulo": "Vacância ponderada por área",
             "valor": stats_im["vacancia_ponderada_area_pct"], "formato": "pct",
             "detalhe": (f"Simples {_pct_txt(stats_im['vacancia_simples_pct'])} · máx. {_pct_txt(stats_im['vacancia_maxima_pct'])} · "
                         f"{stats_im['com_vacancia']}/{stats_im['total']} imóveis com dado"
                         if stats_im["vacancia_ponderada_area_pct"] is not None else "Sem vacância declarada")},
        ]
        cnpj_fmt = g and _digitos(g.get("CNPJ_Fundo_Classe") or g.get("CNPJ_Fundo")) or cnpj_dig
        if len(cnpj_fmt) == 14:
            cnpj_fmt = f"{cnpj_fmt[:2]}.{cnpj_fmt[2:5]}.{cnpj_fmt[5:8]}/{cnpj_fmt[8:12]}-{cnpj_fmt[12:]}"
        return {
            "ok": True,
            "ticker": tk,
            "isin": isin,
            "cnpj": cnpj_fmt,
            "nome": ((g.get("Nome_Fundo_Classe") or g.get("Nome_Fundo") or "").strip()
                     or (regs[-1].get("nome") if regs else None)),
            "segmento": ((g.get("Segmento_Atuacao") or g.get("Segmento") or "").strip()
                         or (regs[-1].get("segmento") if regs else None)),
            "trimestre": efetiva,
            "rotulo": _rotulo(efetiva),
            "trimestre_solicitado": pedido,
            "retrocedeu": bool(pedido and pedido != efetiva),
            "versao": versao,
            "data_entrega": (g.get("Data_Entrega") or "").strip() or None,
            "fonte": f"Informe trimestral FII da CVM (competência {_rotulo(efetiva)}, versão {versao})",
            "patrimonio_liquido": pl,
            "patrimonio_liquido_data": pl_data,
            "kpis": kpis,
            "financeiro": {"total": total_fin or None, "tipos": tipos, "posicoes": posicoes},
            "imoveis": {**stats_im, "lista": imoveis},
            "setores": setores,
            "serie": {"tipos_ordem": ordem_tipos, "pontos": pontos},
            "trimestres_disponiveis": refs,
            "avisos": avisos,
        }
    except Exception as e:  # contrato: qualquer falha vira ok=False legível, nunca exceção crua
        return {"ok": False, "ticker": (ticker or "").strip().upper(), "erro": f"Não consegui ler a composição agora: {e}"}
