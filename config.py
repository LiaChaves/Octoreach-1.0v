"""Caminhos e configuracao do OctoReach (corrigido, ).
Regras aplicadas:
- Nao existe pasta ``LinkedInData``: nada e criado nem verificado em disco
alem do banco SQLite e da pasta de configuracao.
- CSV so e gerado quando o usuario pede; o destino padrao e Downloads.
- Nenhuma senha, li_at ou JSESSIONID e gravado em disco, em log, em
.csv, .sql ou .json. Cookies vivem so em memoria.
- Sem pandas / numpy (meta do .exe leve, secao 9)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "OctoReach"
VERSAO = "1.0"
RATE_LIMIT_MAX = 100          # acoes por janela
RATE_LIMIT_WINDOW_HOURS = 24  # janela deslizante exata
DIAS_REFORCO = 15             # 10-15 dias configuraveis; padrao = 15

# Paleta obrigatoria da 0.3v ( secao 1/2). Nao alterar.
CORES = {
    "bg_gradient_light": "#E3F2FD",
    "main_purple": "#C3A6FF",
    "main_purple_hover": "#B388FF",
    "text_color": "#5E4B8B",
    "back_purple": "#D1C4E9",
    "exit_purple": "#B39DDB",
    "success_green": "#4CAF50",
    "success_green_hover": "#388E3C",
    "error_red": "#F44336",
    "error_red_hover": "#D32F2F",
    "warning_orange": "#FF9800",
    "disabled_gray": "#B0BEC5",
    "disabled_text": "#607D8B",
}

# Lista padrao vazia de proposito: o programa serve para qualquer
# pessoa (SDR, executivo comercial, recrutador, quem prospecta
# perfis) e cada um cadastra as empresas que nao quer abordar. Um
# termo casa com parte do nome (ignora maiusculas/minusculas), entao
# vale tambem um pedaco generico, como "CONSULT".
FILTROS_PADRAO = {
    "empresas": [],
    "nomes": [],
    "urls": [],
}

# Textos padrao genericos — troque pelos seus antes de disparar.
TEXTO_BASE_PADRAO = """Oie {Nome}, obrigada por conectar!
Como você vai?

Vi seu perfil no LinkedIn e gostaria de conversar sobre como podemos ajudar sua empresa. Podemos conversar sobre?"""

TEXTO_REFORCO_PADRAO = """Oie {Nome}, tudo bem? Passando para retomar nossa conversa — continuo à disposição. Podemos conversar esta semana?"""


def _base_dir() -> Path:
    """Pasta do app: ao lado do .exe / do Main.py em dev, com fallback.
Nunca usa Desktop/LinkedInData. Em modo PyInstaller usa a pasta do
executavel; em dev, a pasta do projeto."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_default_config_dir() -> Path:
    """Pasta de configuracao (filtros + textos), com fallback sem erro.
Ordem: <pasta do app>/config (se gravavel) -> ~/.octoreach/config."""
    for cand in (_base_dir() / "config", Path.home() / ".octoreach" / "config"):
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return cand
        except OSError:
            continue
    return Path.home() / ".octoreach" / "config"


def get_default_db_path() -> Path:
    """Caminho do SQLite, com fallback para nao quebrar a abertura."""
    for cand in (_base_dir() / "octoreach.db",
                 Path.home() / ".octoreach" / "octoreach.db"):
        try:
            cand.parent.mkdir(parents=True, exist_ok=True)
            return cand
        except OSError:
            continue
    import tempfile
    return Path(tempfile.gettempdir()) / "octoreach.db"


def get_default_downloads_dir() -> Path:
    return Path.home() / "Downloads"


def carregar_filtros(config_dir: Path | None = None) -> dict:
    """Le filtros_config.json (chaves: empresas, urls). A chave
antiga "nomes" e ignorada na leitura ."""
    config_dir = config_dir or get_default_config_dir()
    path = config_dir / "filtros_config.json"
    if not path.exists():
        return {"empresas": list(FILTROS_PADRAO["empresas"]),
                "urls": []}
    try:
        dados = json.loads(path.read_text(encoding="utf-8"))
        return {
            "empresas": list(dados.get("empresas") or []),
            "urls": list(dados.get("urls") or []),
        }
    except (OSError, ValueError):
        return {"empresas": [], "urls": []}


def salvar_filtros(filtros: dict, config_dir: Path | None = None) -> Path:
    config_dir = config_dir or get_default_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "filtros_config.json"
    # : sem a chave "nomes" — o filtro de nome saiu.
    path.write_text(json.dumps({
        "empresas": list(filtros.get("empresas") or []),
        "urls": list(filtros.get("urls") or []),
    }, ensure_ascii=False, indent=4), encoding="utf-8")
    return path


def carregar_texto(nome: str, padrao: str, config_dir: Path | None = None) -> str:
    config_dir = config_dir or get_default_config_dir()
    path = config_dir / nome
    if path.exists():
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError:
            return padrao
    return padrao


def salvar_texto(nome: str, texto: str, config_dir: Path | None = None) -> Path:
    config_dir = config_dir or get_default_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / nome
    path.write_text(texto, encoding="utf-8")
    return path


def carregar_dias_reforco(config_dir: Path | None = None) -> int:
    """Intervalo do reforco em dias . Guardado em dias_reforco.txt; sem arquivo, o
padrao DIAS_REFORCO (15)."""
    config_dir = config_dir or get_default_config_dir()
    path = config_dir / "dias_reforco.txt"
    try:
        valor = int(path.read_text(encoding="utf-8").strip())
        return valor if valor in (7, 15, 30) else DIAS_REFORCO
    except (OSError, ValueError):
        return DIAS_REFORCO


def salvar_dias_reforco(dias: int, config_dir: Path | None = None) -> Path:
    config_dir = config_dir or get_default_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "dias_reforco.txt"
    path.write_text(str(int(dias)), encoding="utf-8")
    return path


def garantir_config_padrao(config_dir: Path | None = None) -> Path:
    """Cria filtros/textos padrao apenas se nao existirem (1a abertura)."""
    config_dir = config_dir or get_default_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    if not (config_dir / "filtros_config.json").exists():
        salvar_filtros(FILTROS_PADRAO, config_dir)
    if not (config_dir / "texto_base.txt").exists():
        salvar_texto("texto_base.txt", TEXTO_BASE_PADRAO, config_dir)
    if not (config_dir / "texto_reforco.txt").exists():
        salvar_texto("texto_reforco.txt", TEXTO_REFORCO_PADRAO, config_dir)
    return config_dir


# ---- configuracao no SQL --------------
# "Coloca tudo dentro dos SQLs": filtros, textos e dias do reforco
# agora vivem na tabela config do banco, nao mais em arquivos
# soltos. As funcoes carregar_*/salvar_* de arquivo continuam
# existindo so como FONTE DA MIGRACAO (1a vez que o app abre com
# o banco novo, o valor do arquivo e importado para o SQL).
def ler_config_sql(db, chave, padrao=None, migrar_de=None):
    """Le a chave do SQL; se nao existir, importa do arquivo antigo
(migrar_de) uma unica vez e grava no SQL. Retorna padrao se
nao houver valor em nenhum lugar."""
    valor = db.get_config(chave)
    if valor is not None:
        return valor
    if migrar_de is not None:
        valor = migrar_de()
        if valor is not None:
            db.set_config(chave, valor)
            return valor
    return padrao


def ler_config_sql_json(db, chave, padrao=None, migrar_de=None):
    """Igual a ler_config_sql, mas para valores JSON (filtros)."""
    valor = db.get_config_json(chave)
    if valor is not None:
        return valor
    if migrar_de is not None:
        valor = migrar_de()
        if valor is not None:
            db.set_config_json(chave, valor)
            return valor
    return padrao


def dias_reforco_sql(db, config_dir: Path | None = None) -> int:
    """Intervalo do reforco (7/15/30) lido do SQL, com migracao do
arquivo antigo na primeira vez."""
    raw = ler_config_sql(db, "dias_reforco", None,
                         lambda: str(carregar_dias_reforco(config_dir)))
    try:
        valor = int(str(raw).strip())
        return valor if valor in (7, 15, 30) else DIAS_REFORCO
    except (TypeError, ValueError):
        return DIAS_REFORCO


def salvar_dias_reforco_sql(db, dias: int) -> None:
    db.set_config("dias_reforco", str(int(dias)))


def normalizar_url_perfil(url: str) -> str:
    """Normaliza URL /in/ para comparacao e chave (minuscula, sem query)."""
    url = (url or "").strip()
    if not url:
        return ""
    url = url.split("?")[0].split("#")[0].rstrip("/")
    return url.lower()
