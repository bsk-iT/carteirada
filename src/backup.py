"""Backup da carteira: baixar uma cópia do banco e restaurar a partir de uma.

Só o banco da carteira (data/carteirada.db). O histórico da bolsa fica de fora: é grande e baixa de novo sozinho.
Restaurar guarda antes uma cópia do banco atual em data/backups, para dar para voltar atrás.
"""
from __future__ import annotations

import base64
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime

from db import get_db_path, init_db

# o que um banco precisa ter para ser uma carteira do Carteirada
TABELAS = ("ativos", "movimentacoes", "config")
LIMITE_BYTES = 200 * 1024 * 1024


def _copiar(origem: str, destino: str) -> None:
    """Cópia consistente pela API de backup do SQLite: vale com o app aberto e o banco em uso."""
    # closing: no Windows, conexão aberta impede apagar o arquivo temporário
    with closing(sqlite3.connect(origem)) as src, closing(sqlite3.connect(destino)) as dst:
        src.backup(dst)


def exportar() -> tuple[bytes, str]:
    """O banco da carteira em bytes e o nome do arquivo para baixar."""
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        _copiar(get_db_path(), tmp)
        with open(tmp, "rb") as f:
            dados = f.read()
    finally:
        os.remove(tmp)
    return dados, f"carteirada-backup-{datetime.now():%Y-%m-%d-%H%M}.db"


def _validar(caminho: str) -> str | None:
    """None quando o arquivo é uma carteira inteira; senão, o motivo em português."""
    with open(caminho, "rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            return "Esse arquivo não é um backup do Carteirada."
    try:
        with closing(sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                return "O backup está corrompido. Tente outro arquivo."
            tem = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.DatabaseError:
        return "O backup está corrompido. Tente outro arquivo."
    falta = [t for t in TABELAS if t not in tem]
    return f"Esse banco não é uma carteira do Carteirada (faltam as tabelas {', '.join(falta)})." if falta else None


def restaurar(arquivo_b64: str) -> dict:
    """Troca a carteira atual pela do backup. Antes guarda a atual em data/backups."""
    b64 = (arquivo_b64 or "").rpartition(",")[2]
    if len(b64) * 3 // 4 > LIMITE_BYTES:   # checa antes de decodificar: não aloca o arquivo inteiro à toa
        return {"ok": False, "erro": "O arquivo passa de 200 MB: não parece um backup da carteira."}
    try:
        dados = base64.b64decode(b64, validate=True)
    except (ValueError, TypeError):
        return {"ok": False, "erro": "Não consegui ler o arquivo. Escolha o backup de novo."}
    if not dados:
        return {"ok": False, "erro": "Escolha o arquivo de backup."}
    fd, tmp = tempfile.mkstemp(suffix=".db")
    with os.fdopen(fd, "wb") as f:
        f.write(dados)
    try:
        erro = _validar(tmp)
        if erro:
            return {"ok": False, "erro": erro}
        atual = get_db_path()
        pasta = os.path.join(os.path.dirname(os.path.abspath(atual)), "backups")
        os.makedirs(pasta, exist_ok=True)
        guardado = os.path.join(pasta, f"carteirada-antes-de-restaurar-{datetime.now():%Y-%m-%d-%H%M%S}.db")
        try:
            _copiar(atual, guardado)
        except sqlite3.Error as ex:
            return {"ok": False, "erro": f"Não consegui guardar a carteira atual antes de restaurar ({ex}). Nada foi trocado."}
        try:
            _copiar(tmp, atual)
            init_db(popular_exemplos=False)   # backup de versão antiga ganha as colunas novas
        except sqlite3.Error as ex:
            return {"ok": False, "guardado": os.path.basename(guardado),
                    "erro": f"A restauração falhou no meio ({ex}). Feche o Carteirada e copie data/backups/{os.path.basename(guardado)} "
                            "por cima de data/carteirada.db para voltar à carteira de antes."}
    finally:
        os.remove(tmp)
    _chave_ia_de_outro_pc()
    try:
        import vivo
        vivo.invalidar()
    except Exception:
        pass
    return {"ok": True, "guardado": os.path.basename(guardado)}


def _chave_ia_de_outro_pc() -> None:
    """Backup de outro computador diz que a chave da IA está no cofre, mas o cofre deste está vazio: a tela
    mostraria a IA como configurada sem chave. Zera a marca para a pessoa colar a chave de novo."""
    from db import get_config, set_config
    if get_config("ai_key_onde", "") != "cofre":
        return
    try:
        from cenarios import chave_ia
        if chave_ia():
            return
    except Exception:
        pass
    set_config("ai_key_onde", "")
