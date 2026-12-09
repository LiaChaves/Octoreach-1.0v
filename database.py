"""SQLite do OctoReach — fonte unica da verdade ( secao 2).
Tabelas: perfis_coletados, empresas, empresa_funcionarios,
mensagens_enviadas, rate_limit_log.
Views: vw_perfis_linkedin, vw_conexoes_monitoramento,
vw_perfis_por_cargo, vw_fila_priorizada_conexao.
Exportacao sob demanda: .csv (UTF-8-SIG) e dump .sql completo.
Rate limit persistente: 100 acoes / 24h em janela deslizante exata."""
from __future__ import annotations

import csv
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import (RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_HOURS,
                    get_default_db_path, normalizar_url_perfil)

STATUS = (
    "Não realizado", "Enviado", "Conectado",
    "Bloqueado", "Mensagem enviada", "Erro na conexão", "Sem convite pendente",
)
# : "Aprovado"/"Rejeitado" foram
# REMOVIDOS — nao faziam sentido no fluxo dela (o filtro nao decide
# status; ele so exclui empresas e nomes proibidos, e o convite
# checa isso na hora). Os status que ficam sao o ciclo de vida da
# conexao/mensagem.
# Status que o filtro nunca pode sobrescrever ( 4.6 / 5.6).
STATUS_PROTEGIDOS = {"Enviado", "Conectado", "Bloqueado", "Mensagem enviada"}
ORIGENS = ("curtidor", "empresa", "conexao_monitorada")
# : as categorias de cargo (classificador + Observador +
# convite por categoria). Mesma lista do combo de Editar Perfil.
CATEGORIAS_CARGO = (
    "Liderança", "Gestão", "Especialista", "Operacional",
    "TI / Sistemas", "Comercial / Vendas", "Financeiro", "RH",
    "Marketing", "Operações", "Jurídico",
)

DIAS_REFORCO_MENSAGEM = 15  # esperar 15 dias para mandar outra msg

VIEW_PERFIS_SQL = """
CREATE VIEW IF NOT EXISTS vw_perfis_linkedin AS
SELECT
    p.id,
    p.nome AS Nome,
    p.url AS URL,
    p.headline AS Headline,
    p.cargo_atual AS Cargo_Atual,
    p.empresa_atual AS Empresa_Atual,
    p.historico_empresas AS Empresa_Anterior,
    p.categoria_cargo AS Categoria_Cargo,
    p.sobre AS Sobre,
    p.contato AS Contato,
    p.skills AS Skills,
    p.educacao AS Educacao,
    p.certificacoes AS Certificacoes,
    p.status_conexao AS Status_Conexao,
    p.excluido AS Excluido,
    p.origem AS Origem,
    p.conexao_nova AS Conexao_Nova,
    p.extraido_em AS Extraido_Em,
    p.data_captura AS Data_Captura,
    p.data_atualizacao AS Ultima_Atualizacao,
    p.motivo_erro AS Observacao,
    m.ultima AS Ultima_Mensagem,
    CAST(julianday('now') - julianday(m.ultima) AS INTEGER)
        AS Dias_Desde_Ultima_Mensagem,
    -- Empregos separados: um perfil pode ter mais de um cargo
    -- atual e varias empresas anteriores.
    (SELECT COUNT(*) FROM experiencias e
      WHERE e.perfil_id = p.id AND e.atual = 1) AS Qtd_Cargos_Atuais,
    (SELECT COUNT(*) FROM experiencias e
      WHERE e.perfil_id = p.id) AS Qtd_Empresas
FROM perfis_coletados p
LEFT JOIN (SELECT perfil_id, MAX(data_envio) AS ultima
           FROM mensagens_enviadas GROUP BY perfil_id) m
       ON m.perfil_id = p.id
ORDER BY p.score_importancia DESC, p.data_atualizacao DESC
"""

# Separacao pedida pela : o que foi capturado de
# publicacao, de empresa, os conectados, quem ja pode enviar msg e
# quem esta esperando os 15 dias para mandar outra msg. Cada grupo
# tem sua view (usavel direto no console SQL) e o Observador filtra
# pelo mesmo grupo via buscar_view({"grupo": ...}).
VIEW_GRUPOS_SQL = {
    "publicacao": """
        CREATE VIEW IF NOT EXISTS vw_curtidores AS
        SELECT * FROM vw_perfis_linkedin WHERE Origem = 'curtidor'""",
    "empresa": """
        CREATE VIEW IF NOT EXISTS vw_funcionarios_empresa AS
        SELECT * FROM vw_perfis_linkedin WHERE Origem = 'empresa'""",
    "conectados": """
        CREATE VIEW IF NOT EXISTS vw_conectados AS
        SELECT * FROM vw_perfis_linkedin
        WHERE Status_Conexao = 'Conectado'""",
    "pode_enviar_msg": """
        CREATE VIEW IF NOT EXISTS vw_aptos_mensagem AS
        SELECT * FROM vw_perfis_linkedin
        WHERE Status_Conexao = 'Conectado' AND Conexao_Nova = 1
          AND Ultima_Mensagem IS NULL""",
    "aguardando_15_dias": """
        CREATE VIEW IF NOT EXISTS vw_aguardando_15_dias AS
        SELECT * FROM vw_perfis_linkedin
        WHERE Status_Conexao = 'Mensagem enviada'
          AND Dias_Desde_Ultima_Mensagem < 15""",
    "reforco_pronto": """
        CREATE VIEW IF NOT EXISTS vw_reforco_pronto AS
        SELECT * FROM vw_perfis_linkedin
        WHERE Status_Conexao = 'Mensagem enviada'
          AND Dias_Desde_Ultima_Mensagem >= 15""",
}

# SQL de cada grupo, para buscar_view (as views acima sao a mesma
# coisa, para uso direto no console SQL).
GRUPO_WHERE = {
    "publicacao": "Origem = 'curtidor'",
    "empresa": "Origem = 'empresa'",
    "conectados": "Status_Conexao = 'Conectado'",
    "pode_enviar_msg": ("Status_Conexao = 'Conectado' AND Conexao_Nova = 1 "
                        "AND Ultima_Mensagem IS NULL"),
    "aguardando_15_dias": ("Status_Conexao = 'Mensagem enviada' "
                           "AND Dias_Desde_Ultima_Mensagem < 15"),
    "reforco_pronto": ("Status_Conexao = 'Mensagem enviada' "
                       "AND Dias_Desde_Ultima_Mensagem >= 15"),
}

GRUPOS_ROTULOS = {
    "publicacao": "Publicação (curtidores)",
    "empresa": "Empresa (funcionários)",
    "conectados": "Conectados",
    "pode_enviar_msg": "Pode enviar msg (conectado, sem msg ainda)",
    "aguardando_15_dias": "Aguardando 15 dias (msg enviada há < 15 dias)",
    "reforco_pronto": "Reforço pronto (msg enviada há 15+ dias)",
}

VIEW_CONEXOES_SQL = """
CREATE VIEW IF NOT EXISTS vw_conexoes_monitoramento AS
SELECT p.id, p.nome AS Nome, p.url AS URL,
       p.status_conexao AS Status_Conexao, p.conexao_nova AS Conexao_Nova,
       p.data_atualizacao AS Ultima_Atualizacao
FROM perfis_coletados p
WHERE p.origem = 'conexao_monitorada' OR p.status_conexao IN ('Conectado', 'Bloqueado', 'Mensagem enviada', 'Enviado')
ORDER BY p.conexao_nova DESC, p.data_atualizacao DESC
"""

VIEW_POR_CARGO_SQL = """
CREATE VIEW IF NOT EXISTS vw_perfis_por_cargo AS
SELECT categoria_cargo AS Categoria_Cargo, COUNT(*) AS Total
FROM perfis_coletados
GROUP BY categoria_cargo
ORDER BY Total DESC
"""

VIEW_FILA_SQL = """
CREATE VIEW IF NOT EXISTS vw_fila_priorizada_conexao AS
SELECT id, nome AS Nome, url AS URL, importancia AS Importancia,
       score_importancia AS Score, status_conexao AS Status_Conexao
FROM perfis_coletados
WHERE status_conexao = 'Não realizado'
ORDER BY score_importancia DESC, data_atualizacao DESC
"""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS perfis_coletados (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL UNIQUE,
    vanity_name TEXT DEFAULT '',
    headline TEXT DEFAULT '',
    cargo_atual TEXT DEFAULT '',
    empresa_atual TEXT DEFAULT '',
    historico_empresas TEXT DEFAULT '',
    categoria_cargo TEXT DEFAULT '',
    importancia TEXT DEFAULT 'Baixa',
    score_importancia INTEGER DEFAULT 1,
    origem TEXT DEFAULT 'curtidor',
    status_conexao TEXT DEFAULT 'Não realizado',
    conexao_nova INTEGER DEFAULT 1,
    extraido_em TEXT DEFAULT '',
    tentativas_conexao INTEGER DEFAULT 0,
    tentativas_mensagem INTEGER DEFAULT 0,
    motivo_erro TEXT DEFAULT '',
    data_captura TEXT DEFAULT '',
    data_atualizacao TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS empresas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    nome TEXT DEFAULT '',
    url TEXT DEFAULT '',
    company_id TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS empresa_funcionarios (
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    perfil_id INTEGER NOT NULL REFERENCES perfis_coletados(id),
    PRIMARY KEY (empresa_id, perfil_id)
);
CREATE TABLE IF NOT EXISTS mensagens_enviadas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    perfil_id INTEGER REFERENCES perfis_coletados(id),
    tipo_mensagem TEXT NOT NULL,
    texto_enviado TEXT DEFAULT '',
    data_envio TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS rate_limit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    url TEXT DEFAULT '',
    operacao TEXT DEFAULT ''
);
-- Empregos separados por perfil: um perfil pode ter mais de um
-- cargo atual ao mesmo tempo e varias empresas anteriores. A
-- extracao Voyager grava todos aqui
-- (GetProfile.salvar_experiencias); cargo_atual/empresa_atual/
-- historico_empresas continuam como resumo de 1 linha na tabela
-- de perfis (o que os filtros e o Observador ja usam).
CREATE TABLE IF NOT EXISTS experiencias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    perfil_id INTEGER NOT NULL REFERENCES perfis_coletados(id),
    cargo TEXT DEFAULT '',
    empresa TEXT DEFAULT '',
    inicio TEXT DEFAULT '',
    fim TEXT DEFAULT '',
    atual INTEGER DEFAULT 0,
    ordem INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_exp_perfil ON experiencias(perfil_id);
CREATE INDEX IF NOT EXISTS idx_perfis_status ON perfis_coletados(status_conexao);
CREATE INDEX IF NOT EXISTS idx_perfis_vanity ON perfis_coletados(vanity_name);
CREATE INDEX IF NOT EXISTS idx_rate_ts ON rate_limit_log(timestamp);
-- Configuracao do app DENTRO do banco: filtros (empresas e
-- URLs), textos das mensagens e dias do reforco ficam guardados
-- aqui, em vez de arquivos soltos fora do banco — ao extrair
-- um zip novo em outra pasta, as configuracoes se perdiam. Agora
-- tudo vive aqui, junto com os perfis, e viaja com o banco.
CREATE TABLE IF NOT EXISTS config (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL DEFAULT ''
);
"""


def _agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hoje() -> str:
    return datetime.now().strftime("%d-%m-%Y")


class Database:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else get_default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(_SCHEMA)
            self._migrar_schema(conn)
            # DROP antes de criar: CREATE VIEW IF NOT EXISTS nao atualiza
            # a definicao de uma view que ja existe num banco antigo
            # (o dela ja tinha vw_perfis_linkedin sem Ultima_Mensagem).
            for nome in ("vw_perfis_linkedin", "vw_conexoes_monitoramento",
                         "vw_perfis_por_cargo_importancia",
                         "vw_perfis_por_cargo",
                         "vw_fila_priorizada_conexao",
                         "vw_curtidores", "vw_funcionarios_empresa",
                         "vw_conectados", "vw_aptos_mensagem",
                         "vw_aguardando_15_dias", "vw_reforco_pronto"):
                conn.execute(f"DROP VIEW IF EXISTS {nome}")
            for view in (VIEW_PERFIS_SQL, VIEW_CONEXOES_SQL,
                         VIEW_POR_CARGO_SQL, VIEW_FILA_SQL,
                         *VIEW_GRUPOS_SQL.values()):
                conn.execute(view)
            conn.commit()

    def _migrar_schema(self, conn: sqlite3.Connection) -> None:
        """Adiciona colunas novas a bancos criados pela 0.5v (idempotente)."""
        # : 'Aprovado'/'Rejeitado' nao existem mais — quem
        # tinha esses status volta a 'Nao realizado' (o convite checa
        # as listas de empresas/nomes proibidos na hora, entao ninguem
        # rejeitado volta a receber convite por engano).
        conn.execute(
            "UPDATE perfis_coletados SET status_conexao = 'Não realizado' "
            "WHERE status_conexao IN ('Aprovado', 'Rejeitado')")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(perfis_coletados)")}
        novas = {
            "origem": "TEXT DEFAULT 'curtidor'",
            "conexao_nova": "INTEGER DEFAULT 1",
            "vanity_name": "TEXT DEFAULT ''",
            "categoria_cargo": "TEXT DEFAULT ''",
            "importancia": "TEXT DEFAULT 'Baixa'",
            "score_importancia": "INTEGER DEFAULT 1",
            "extraido_em": "TEXT DEFAULT ''",
            "tentativas_conexao": "INTEGER DEFAULT 0",
            "tentativas_mensagem": "INTEGER DEFAULT 0",
            "motivo_erro": "TEXT DEFAULT ''",
            "data_captura": "TEXT DEFAULT ''",
            "data_atualizacao": "TEXT DEFAULT ''",
            # : o filtro REMOVE da lista
            # quem cai nas listas de proibidos — 1 = excluido pelo
            # filtro (nao aparece no Observador por padrao; nada e
            # apagado, da para mostrar de novo com a caixa).
            "excluido": "INTEGER DEFAULT 0",
            # Enriquecimento Voyager (profiles.md da API).
            "sobre": "TEXT DEFAULT ''",
            "contato": "TEXT DEFAULT ''",
            "skills": "TEXT DEFAULT ''",
            "educacao": "TEXT DEFAULT ''",
            "certificacoes": "TEXT DEFAULT ''",
        }
        for nome, ddl in novas.items():
            if nome not in cols:
                conn.execute(f"ALTER TABLE perfis_coletados ADD COLUMN {nome} {ddl}")

    # ---- perfis ---------------------------------------------------------
    def upsert_perfil(self, nome: str, url: str, **campos) -> int:
        """Insere ou atualiza por URL (UNIQUE). Nunca apaga dados ja extraidos
quando o novo valor vem vazio."""
        url = normalizar_url_perfil(url)
        if not url:
            raise ValueError("url vazia")
        with self.connect() as conn:
            return self._upsert_um(conn, nome, url, campos)

    def upsert_perfis_em_lote(self, itens) -> None:
        """O MESMO upsert, mas N perfis num unico commit .
Cada upsert_perfil abre uma conexao e da commit sozinho — o
filtro completo de 160 pessoas travava o app, e o primeiro
monitoramento (1.300+ conexoes) tambem. Em lote, 160 upserts
viram uma transacao so. Itens: (nome, url, campos-dict)."""
        itens = list(itens or [])
        if not itens:
            return
        with self.connect() as conn:
            for nome, url, campos in itens:
                url = normalizar_url_perfil(url)
                if url:
                    self._upsert_um(conn, nome, url, campos)

    @staticmethod
    def _upsert_um(conn, nome: str, url: str, campos: dict) -> int:
        # Normaliza na entrada (minuscula, sem query, sem barra final) para
        # que a mesma URL nao vire dois perfis por diferenca de barra/caixa.
        agora = _agora_iso()
        row = conn.execute(
            "SELECT * FROM perfis_coletados WHERE url = ?", (url,)).fetchone()
        if row is None:
            dados = {"nome": nome or "", "url": url, "origem": "curtidor",
                     "status_conexao": "Não realizado",
                     "data_captura": _hoje(), "data_atualizacao": agora}
            dados.update({k: v for k, v in campos.items() if v not in (None, "")})
            cols = ", ".join(dados)
            conn.execute(f"INSERT INTO perfis_coletados ({cols}) "
                         f"VALUES ({', '.join('?' * len(dados))})",
                         tuple(dados.values()))
            return conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        atual = {}
        if nome:
            atual["nome"] = nome
        for k, v in campos.items():
            if v not in (None, ""):
                atual[k] = v
        atual["data_atualizacao"] = agora
        if atual:
            sets = ", ".join(f"{k} = ?" for k in atual)
            conn.execute(f"UPDATE perfis_coletados SET {sets} WHERE url = ?",
                         (*atual.values(), url))
        return row["id"]

    # ---- experiencias (empregos separados) ---------------------------
    def salvar_experiencias(self, url: str, experiencias: list[dict]) -> int:
        """Substitui os empregos do perfil pelos da extracao Voyager.
Cada item: cargo, empresa, inicio ('AAAA-MM'), fim, atual
(1/0). Retorna quantos foram gravados."""
        url = normalizar_url_perfil(url)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id FROM perfis_coletados WHERE url = ?",
                (url,)).fetchone()
            if row is None:
                return 0
            perfil_id = row[0]
            conn.execute("DELETE FROM experiencias WHERE perfil_id = ?",
                         (perfil_id,))
            n = 0
            for i, exp in enumerate(experiencias or []):
                if not isinstance(exp, dict):
                    continue
                if not (exp.get("cargo") or exp.get("empresa")):
                    continue
                conn.execute(
                    "INSERT INTO experiencias "
                    "(perfil_id, cargo, empresa, inicio, fim, atual, ordem) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (perfil_id, exp.get("cargo") or "", exp.get("empresa") or "",
                     exp.get("inicio") or "", exp.get("fim") or "",
                     1 if exp.get("atual") else 0, i))
                n += 1
            return n

    def listar_experiencias(self, url: str) -> list[dict]:
        """Todos os empregos do perfil: atuais primeiro, na ordem da
extracao. Cada item: cargo, empresa, inicio, fim, atual."""
        url = normalizar_url_perfil(url)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT cargo, empresa, inicio, fim, atual FROM experiencias "
                "WHERE perfil_id = (SELECT id FROM perfis_coletados "
                "WHERE url = ?) ORDER BY atual DESC, ordem ASC",
                (url,)).fetchall()
            return [{"cargo": r[0], "empresa": r[1], "inicio": r[2],
                     "fim": r[3], "atual": bool(r[4])} for r in rows]

    def listar_perfis(self, where: str = "", params: tuple = (),
                      order: str = "score_importancia DESC, data_atualizacao DESC"):
        with self.connect() as conn:
            sql = "SELECT * FROM perfis_coletados"
            if where:
                sql += f" WHERE {where}"
            sql += f" ORDER BY {order}"
            return [dict(r) for r in conn.execute(sql, params)]

    def buscar_view(self, filtros: dict | None = None):
        """Le vw_perfis_linkedin com os filtros do Observador SQL.
'grupo' separa Publicacao / Empresa / Conectados /
Pode enviar msg / Aguardando 15 dias / Reforco pronto."""
        filtros = filtros or {}
        where, params = [], []
        if filtros.get("grupo") in GRUPO_WHERE:
            where.append(f"({GRUPO_WHERE[filtros['grupo']]})")
        # : por padrao o Observador esconde quem o filtro
        # excluiu; so o Observador passa essa chave (o Inbox e os
        # outros usos de buscar_view continuam vendo todo mundo).
        if filtros.get("excluir_excluidos"):
            where.append("Excluido = 0")
        # : com a caixa marcada, o
        # Observador mostra SO os excluidos (para revisar e excluir
        # todos de uma vez), em vez de mostrar todo mundo junto.
        if filtros.get("somente_excluidos"):
            where.append("Excluido = 1")
        if filtros.get("status"):
            where.append("Status_Conexao = ?"); params.append(filtros["status"])
        if filtros.get("categoria"):
            where.append("Categoria_Cargo = ?"); params.append(filtros["categoria"])
        if filtros.get("origem"):
            where.append("Origem = ?"); params.append(filtros["origem"])
        if filtros.get("busca"):
            b = f"%{filtros['busca']}%"
            where.append("(Nome LIKE ? OR Headline LIKE ? OR Empresa_Atual LIKE ? "
                         "OR Empresa_Anterior LIKE ? OR URL LIKE ?)")
            params += [b, b, b, b, b]
        sql = "SELECT * FROM vw_perfis_linkedin"
        if where:
            sql += " WHERE " + " AND ".join(where)
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql, params)]

    def excluir_perfis_por_urls(self, urls) -> int:
        """Apaga os perfis das URLs dadas (e tudo que aponta para
eles). : e o 'excluir todos'
dos excluidos no Observador — antes de apagar, as URLs vao
para a lista de bloqueadas, para a mesma pessoa nao voltar
quando curtir outro post. Retorna quantos perfis foram
apagados.
A exclusao apaga as tres tabelas filhas antes do perfil, na
mesma transacao: quem tinha mensagem enviada
(mensagens_enviadas) ou vinculo com empresa
(empresa_funcionarios) estourava 'sqlite3.IntegrityError:
FOREIGN KEY constraint failed' e o perfil ficava no banco.
As URLs sao normalizadas antes (sem barra final), porque o
banco guarda sem barra — com barra, o DELETE nao casava nada
e devolvia 0."""
        urls = [normalizar_url_perfil(u)
                for u in dict.fromkeys(urls or []) if u]
        urls = [u for u in urls if u]
        if not urls:
            return 0
        marcadores = ",".join("?" * len(urls))
        with self.connect() as conn:
            ids = [r[0] for r in conn.execute(
                f"SELECT id FROM perfis_coletados WHERE url IN ({marcadores})",
                urls)]
            if ids:
                marc_ids = ",".join("?" * len(ids))
                for tabela in ("mensagens_enviadas",
                               "empresa_funcionarios", "experiencias"):
                    conn.execute(
                        f"DELETE FROM {tabela} WHERE perfil_id IN ({marc_ids})",
                        ids)
            cur = conn.execute(
                f"DELETE FROM perfis_coletados WHERE url IN ({marcadores})",
                urls)
            return cur.rowcount

    # ---- configuracao ----------------------
    def get_config(self, chave: str, padrao=None):
        """Valor de texto da chave, ou padrao se nao existir."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT valor FROM config WHERE chave = ?",
                (chave,)).fetchone()
        return row[0] if row else padrao

    def set_config(self, chave: str, valor) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO config (chave, valor) VALUES (?, ?) "
                "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                (chave, "" if valor is None else str(valor)))

    def del_config(self, chave: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM config WHERE chave = ?", (chave,))

    def get_config_json(self, chave: str, padrao=None):
        import json
        raw = self.get_config(chave)
        if raw is None:
            return padrao
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return padrao

    def set_config_json(self, chave: str, valor) -> None:
        import json
        self.set_config(chave, json.dumps(valor, ensure_ascii=False))

    def restaurar_excluidos(self, urls) -> int:
        """Tira os perfis das URLs dadas da lixeira (excluido=0) —
eles voltam a aparecer na lista normal. : na lixeira, antes de excluir, tem que
dar para salvar o perfil e tirar ele dos excluidos. Retorna
quantos perfis voltaram."""
        urls = [normalizar_url_perfil(u)
                for u in dict.fromkeys(urls or []) if u]
        urls = [u for u in urls if u]
        if not urls:
            return 0
        marcadores = ",".join("?" * len(urls))
        with self.connect() as conn:
            cur = conn.execute(
                f"UPDATE perfis_coletados SET excluido = 0 "
                f"WHERE url IN ({marcadores}) AND excluido = 1",
                urls)
            return cur.rowcount

    def atualizar_status(self, url: str, status: str, **campos) -> None:
        if status not in STATUS:
            raise ValueError(f"status invalido: {status}")
        campos["status_conexao"] = status
        campos["data_atualizacao"] = _agora_iso()
        sets = ", ".join(f"{k} = ?" for k in campos)
        with self.connect() as conn:
            conn.execute(f"UPDATE perfis_coletados SET {sets} WHERE url = ?",
                         (*campos.values(), url))

    def atualizar_perfil(self, url: str, **campos) -> None:
        """Edicao manual do Observador :
muda QUALQUER campo do perfil — nome, headline, cargo,
empresa, categoria, importancia, status, origem, observacao
(motivo_erro). Diferente do upsert_perfil (que ignora valores
vazios para nao apagar dado extraido), aqui o valor passado
vale como esta, inclusive vazio (limpa o campo). O status,
quando passado, e validado contra STATUS — e assim que ela
muda Bloqueado -> 'Mensagem enviada' ou 'Conectado' para
testar o envio de mensagem."""
        url = normalizar_url_perfil(url)
        if not url:
            raise ValueError("url vazia")
        if "status_conexao" in campos and campos["status_conexao"] not in STATUS:
            raise ValueError(f"status invalido: {campos['status_conexao']}")
        permitidos = {"nome", "headline", "cargo_atual", "empresa_atual",
                      "empresa_anterior", "categoria_cargo", "importancia",
                      "status_conexao", "origem", "motivo_erro",
                      "vanity_name", "conexao_nova"}
        campos = {k: v for k, v in campos.items() if k in permitidos}
        if not campos:
            return
        campos["data_atualizacao"] = _agora_iso()
        sets = ", ".join(f"{k} = ?" for k in campos)
        with self.connect() as conn:
            conn.execute(f"UPDATE perfis_coletados SET {sets} WHERE url = ?",
                         (*campos.values(), url))

    def contar_por_status(self) -> dict:
        with self.connect() as conn:
            return {r["status_conexao"]: r["total"] for r in conn.execute(
                "SELECT status_conexao, COUNT(*) total FROM perfis_coletados "
                "GROUP BY status_conexao")}

    # ---- empresas -------------------------------------------------------
    def upsert_empresa(self, slug: str, nome: str = "", url: str = "",
                       company_id: str = "") -> int:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO empresas (slug, nome, url, company_id) VALUES (?,?,?,?) "
                "ON CONFLICT(slug) DO UPDATE SET nome=excluded.nome, "
                "url=excluded.url, company_id=excluded.company_id",
                (slug, nome, url, company_id))
            row = conn.execute("SELECT id FROM empresas WHERE slug = ?", (slug,)).fetchone()
            return row["id"]

    def vincular_funcionario(self, empresa_id: int, perfil_id: int) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO empresa_funcionarios "
                         "(empresa_id, perfil_id) VALUES (?,?)", (empresa_id, perfil_id))

    def registrar_mensagem(self, perfil_id: int, tipo: str, texto: str) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO mensagens_enviadas "
                         "(perfil_id, tipo_mensagem, texto_enviado, data_envio) "
                         "VALUES (?,?,?,?)",
                         (perfil_id, tipo, texto, _agora_iso()))

    # ---- rate limit (janela deslizante exata de 24h) --------------------
    def registrar_acao(self, operacao: str, url: str = "") -> bool:
        """Registra 1 acao se houver cota; False se a cota de 100/24h acabou."""
        if self.acoes_restantes() <= 0:
            return False
        with self.connect() as conn:
            conn.execute("INSERT INTO rate_limit_log (timestamp, url, operacao) "
                         "VALUES (?,?,?)", (_agora_iso(), url, operacao))
        return True

    def acoes_restantes(self) -> int:
        """Conta apenas timestamp > agora-24h (limpeza exata da 2.4)."""
        limite = (datetime.now(timezone.utc)
                  - timedelta(hours=RATE_LIMIT_WINDOW_HOURS)).isoformat(timespec="seconds")
        with self.connect() as conn:
            conn.execute("DELETE FROM rate_limit_log WHERE timestamp <= ?", (limite,))
            usadas = conn.execute(
                "SELECT COUNT(*) c FROM rate_limit_log WHERE timestamp > ?",
                (limite,)).fetchone()["c"]
        return max(0, RATE_LIMIT_MAX - usadas)

    def acoes_usadas(self) -> int:
        return RATE_LIMIT_MAX - self.acoes_restantes()

    # ---- exportacao (sob demanda) ---------------------------------------
    def exportar_view_para_csv(self, destino: Path | str, filtros: dict | None = None,
                               etapa: str | None = None) -> Path:
        """Exporta vw_perfis_linkedin (com filtros) para .csv UTF-8-SIG, ';'."""
        destino = Path(destino)
        if etapa in GRUPO_WHERE:
            linhas = self.buscar_view({"grupo": etapa})
        else:
            linhas = self.buscar_view(filtros)
        if etapa:
            if etapa == "captura":
                linhas = [l for l in linhas if l.get("Origem") in ("curtidor", "empresa")]
            elif etapa == "conexoes":
                linhas = [l for l in linhas if l.get("Origem") == "conexao_monitorada"
                         or l.get("Status_Conexao") in ("Conectado", "Bloqueado", "Enviado")]
            elif etapa == "mensagens":
                linhas = [l for l in linhas if l.get("Status_Conexao") == "Mensagem enviada"]
        destino.parent.mkdir(parents=True, exist_ok=True)
        colunas = ["Nome", "URL", "Headline", "Cargo_Atual", "Empresa_Atual",
                   "Empresa_Anterior", "Categoria_Cargo",
                   "Status_Conexao", "Origem", "Conexao_Nova", "Extraido_Em",
                   "Data_Captura", "Ultima_Atualizacao", "Ultima_Mensagem",
                   "Dias_Desde_Ultima_Mensagem", "Observacao"]
        with destino.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=colunas, delimiter=";",
                               extrasaction="ignore")
            w.writeheader()
            w.writerows(linhas)
        return destino

    def exportar_sql(self, destino: Path | str) -> Path:
        """Dump .sql completo: schema, dados e views (sem credenciais)."""
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn, destino.open("w", encoding="utf-8") as f:
            f.write(f"-- OctoReach dump {datetime.now():%d/%m/%Y %H:%M}\n")
            for linha in conn.iterdump():
                f.write(linha + "\n")
        return destino

    def resumo_cargo(self):
        # : a parte de Alta/Media/Baixa
        # saiu inteira — o resumo do Observador agora conta so por
        # categoria (a view antiga vw_perfis_por_cargo_importancia
        # foi substituida por vw_perfis_por_cargo).
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM vw_perfis_por_cargo")]

    def executar_select_somente_leitura(self, sql: str, limite: int = 500):
        """Console SQL do Observador: so SELECT/WITH/PRAGMA de leitura/EXPLAIN,
via authorizer + conexao read-only. Retorna (colunas, linhas)."""
        txt = sql.strip()
        if not txt:
            raise ValueError("Consulta vazia.")
        primeira = txt.split(None, 1)[0].upper().rstrip(";")
        if primeira not in ("SELECT", "WITH", "EXPLAIN", "PRAGMA"):
            raise ValueError("Somente SELECT, WITH, PRAGMA de leitura e EXPLAIN.")
        if primeira == "PRAGMA" and any(p in txt.upper() for p in
                                        ("WRITE", "JOURNAL", "SYNCHRONOUS", "FOREIGN_KEYS")):
            raise ValueError("PRAGMA de escrita nao permitido.")
        uri = f"file:{self.db_path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row

        def authorizer(action, *_a):
            # SQLITE_SELECT=21, SQLITE_READ=20, SQLITE_FUNCTION=31, SQLITE_TRANSACTION=22
            return sqlite3.SQLITE_OK if action in (21, 20, 31, 22) else sqlite3.SQLITE_DENY
        conn.set_authorizer(authorizer)
        try:
            cur = conn.execute(txt)
            cols = [d[0] for d in cur.description] if cur.description else []
            return cols, [dict(r) for r in cur.fetchmany(limite)]
        finally:
            conn.close()


# Compat: RateLimiter como classe separada ( cita RateLimiter.py).
class RateLimiter:
    def __init__(self, db: Database | None = None, db_path=None):
        self.db = db or Database(db_path)

    def pode_agir(self) -> bool:
        return self.db.acoes_restantes() > 0

    def registrar(self, operacao: str, url: str = "") -> bool:
        return self.db.registrar_acao(operacao, url)

    def restantes(self) -> int:
        return self.db.acoes_restantes()

    def usadas(self) -> int:
        return self.db.acoes_usadas()
