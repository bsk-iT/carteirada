"""Extrato do banco para o orçamento: lê CSV, XLSX, OFX, QIF e MT940 e devolve as linhas (data, descrição, valor).

Valor negativo é saída (despesa); positivo é entrada. Cada linha ganha uma marca (`hash`) que não muda entre
importações do mesmo extrato: é o que impede importar a mesma linha duas vezes.
"""
from __future__ import annotations

import base64
import hashlib
import re
from datetime import date, datetime

from extrato_b3 import _norm, ler_csv, ler_xlsx

LIMITE_BYTES = 20 * 1024 * 1024


def _valor(v) -> float | None:
    """Valor como o banco escreve: "-1.234,56", "1234.56", "R$ 12,00 D", "(45,00)"."""
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v or "").replace("R$", "").replace("\xa0", "").replace(" ", "").strip()
    if not t:
        return None
    neg = t.startswith("(") and t.endswith(")") or t.upper().endswith("D") or t.startswith("-")
    t = t.strip("()").rstrip("DdCc").lstrip("+-")
    if "," in t and "." in t:   # o separador que vem por último é o decimal: "1.234,56" (BR) ou "1,234.56" (EUA)
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        n = float(t)
    except ValueError:
        return None
    return -n if neg else n


def _data(v) -> str | None:
    if isinstance(v, (int, float)) and 20000 < v < 80000:   # número de série do Excel
        from datetime import timedelta
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    t = str(v or "").strip()
    for fmt, n in (("%d/%m/%Y", 10), ("%Y-%m-%d", 10), ("%d-%m-%Y", 10), ("%d.%m.%Y", 10), ("%Y%m%d", 8), ("%d/%m/%y", 8)):
        try:
            return datetime.strptime(t[:n], fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _ofx(texto: str) -> list[dict]:
    """OFX 1 (SGML, sem tags de fechamento) e 2 (XML): um <STMTTRN> por lançamento."""
    linhas = []
    # FITID só é único dentro da conta: a marca leva banco e conta junto (cada <STMTRS> é uma conta)
    for conta in re.findall(r"<(?:STMTRS|CCSTMTRS)>(.*?)(?=</(?:STMTRS|CCSTMTRS)>|<(?:STMTRS|CCSTMTRS)>|\Z)", texto, re.S | re.I) or [texto]:
        ident = lambda nome, base: (re.search(rf"<{nome}>([^<\r\n]*)", base, re.I) or [None, ""])[1].strip()
        dono = f"{ident('BANKID', conta)}/{ident('ACCTID', conta)}"
        for bloco in re.findall(r"<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>)", conta, re.S | re.I):
            campo = lambda nome: ident(nome, bloco)
            try:   # OFX usa ponto decimal ("10.000" é dez); alguns bancos brasileiros mandam vírgula
                v = float(campo("TRNAMT").replace(",", "."))
            except ValueError:
                v = None
            d = _data(campo("DTPOSTED")[:8])
            desc = " ".join(x for x in (campo("NAME"), campo("MEMO")) if x) or campo("TRNTYPE")
            if d and v is not None:
                linhas.append({"data": d, "descricao": desc, "valor": v, "id_banco": f"{dono}:{campo('FITID')}" if campo("FITID") else ""})
    return linhas


def _qif(texto: str) -> list[dict]:
    linhas = []
    for reg in texto.split("^"):
        c: dict[str, str] = {}
        for ln in reg.splitlines():
            if ln[:1] in "DTPM" and ln[:1] not in c:
                c[ln[:1]] = ln[1:].strip()
        d = _data(c.get("D", "").replace("'", "/"))
        v = _valor(c.get("T", ""))
        if d and v is not None:
            linhas.append({"data": d, "descricao": " ".join(x for x in (c.get("P"), c.get("M")) if x), "valor": v})
    return linhas


def _mt940(texto: str) -> list[dict]:
    """:61: AAMMDD[MMDD] C|D|RC|RD valor,cc ... seguido de :86: com a descrição."""
    linhas = []
    partes = re.split(r"\r?\n(?=:61:)", texto)
    for p in partes[1:]:
        m = re.match(r":61:(\d{6})(?:\d{4})?(R?[CD])[A-Z]?([\d,]+)", p)
        if not m:
            continue
        d = _data("20" + m.group(1))
        v = float(m.group(3).replace(",", "."))
        if m.group(2) in ("D", "RC"):
            v = -v
        desc = re.search(r":86:(.*?)(?=\r?\n:\d{2}[A-Z]?:|\Z)", p, re.S)
        if d:
            linhas.append({"data": d, "descricao": " ".join((desc.group(1) if desc else "").split()), "valor": v})
    return linhas


CAB_DATA = ("data", "data lancamento", "data movimento", "dt", "date")
CAB_DESC = ("descricao", "historico", "lancamento", "memo", "detalhe", "estabelecimento", "description")
CAB_VALOR = ("valor", "valor r", "valor rs", "montante", "amount", "quantia")


def _planilha(rows: list[list]) -> list[dict]:
    """CSV ou XLSX: acha a linha de cabeçalho (data, descrição, valor ou débito/crédito) nas primeiras 30."""
    for i, r in enumerate(rows[:30]):
        cab = [_norm(x) for x in r]
        acha = lambda nomes: next((j for j, c in enumerate(cab) if c in nomes or any(c.startswith(n + " ") for n in nomes)), None)
        tem = lambda palavras: next((j for j, c in enumerate(cab) if any(p in c.split() for p in palavras)), None)
        jd, jt = acha(CAB_DATA), acha(CAB_DESC)
        # colunas separadas de débito e crédito ("Valor Débito", "Valor Crédito") valem antes de uma coluna "Valor" genérica
        jdeb, jcred = tem(("debito", "debitos", "saida", "saidas")), tem(("credito", "creditos", "entrada", "entradas"))
        if jdeb is not None and jdeb == jcred:   # uma coluna só, "Valor (Débito/Crédito)": o valor já vem com sinal
            jv, jdeb, jcred = jdeb, None, None
        else:
            jv = None if jdeb is not None and jcred is not None else acha(CAB_VALOR)
        if jd is None or jt is None or (jv is None and jdeb is None and jcred is None):
            continue
        linhas = []
        for r2 in rows[i + 1:]:
            g = lambda j: r2[j] if j is not None and j < len(r2) else ""
            d = _data(g(jd))
            if not d:
                continue
            if jv is not None and jv not in (jdeb, jcred):
                v = _valor(g(jv))
            else:
                deb, cred = _valor(g(jdeb)), _valor(g(jcred))
                v = (cred or 0) - abs(deb or 0) if (deb or cred) else None
            desc = str(g(jt)).strip()
            if v is not None and desc and not re.match(r"saldo", _norm(desc)):   # linhas de saldo do dia não são lançamentos
                linhas.append({"data": d, "descricao": desc, "valor": v})
        return linhas
    raise ValueError("Não achei as colunas de data, descrição e valor no arquivo.")


def ler(dados: bytes) -> list[dict]:
    if dados[:2] == b"PK":
        return _planilha(ler_xlsx(dados))
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texto = dados.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if re.search(r"<OFX>|OFXHEADER", texto[:4000], re.I):
        return _ofx(texto)
    if texto.lstrip().startswith("!Type") or texto.lstrip().startswith("!Account"):
        return _qif(texto)
    if ":61:" in texto and (":20:" in texto or ":25:" in texto):
        return _mt940(texto)
    return _planilha(ler_csv(texto))


def com_marcas(linhas: list[dict]) -> list[dict]:
    """A marca de cada linha: o id do banco quando o arquivo traz (OFX); senão data, valor, descrição e a ordem entre
    linhas iguais (dois cafés iguais no mesmo dia são duas linhas, e reimportar o mesmo extrato dá as mesmas marcas)."""
    vistos: dict[tuple, int] = {}
    for x in linhas:
        x["valor"] = round(x["valor"], 2)
        chave = (x["data"], x["valor"], _norm(x["descricao"]))
        vistos[chave] = vistos.get(chave, 0) + 1
        base = f"id:{x['id_banco']}" if x.get("id_banco") else f"{chave[0]}|{chave[1]:.2f}|{chave[2]}|{vistos[chave]}"
        x["hash"] = hashlib.sha1(base.encode()).hexdigest()[:20]
        x.pop("id_banco", None)
    return linhas


def ler_base64(conteudo: str) -> list[dict]:
    b64 = (conteudo or "").rpartition(",")[2].strip()
    if len(b64) * 3 // 4 > LIMITE_BYTES:
        raise ValueError("O arquivo passa de 20 MB: não parece um extrato.")
    try:
        dados = base64.b64decode(b64, validate=True)
    except (ValueError, TypeError):
        raise ValueError("Não consegui ler o arquivo. Escolha o extrato de novo.")
    linhas = ler(dados)
    if not linhas:
        raise ValueError("Não achei lançamentos no arquivo. Formatos aceitos: CSV, Excel (.xlsx), OFX, QIF e MT940.")
    return com_marcas(linhas)
