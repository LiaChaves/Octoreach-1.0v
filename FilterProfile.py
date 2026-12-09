"""Filtro de perfis — direto no SQLite ( 4.6/5.6).
0.3v: normalizava (NFKD -> ASCII -> minusculas) e filtrava por Nome,
URL, Headline, Empresa Atual e Empresa Anterior com filtros_config.json,
em modo automatico (todos) ou por coluna. Sem pandas, sem CSV.
: o filtro de nome saiu — so empresa
e URL; e os filtros vivem na tabela config do SQL, nao mais no
arquivo filtros_config.json (so fonte de migracao).
Regras preservadas:
- Chaves no SQL (tabela config, chave "filtros"): empresas, urls.
- Nunca sobrescrever Enviado, Conectado, Bloqueado, Mensagem enviada.
- : o filtro NAO decide mais status —
'Aprovado'/'Rejeitado' nao existem. Ele classifica cargo/importancia
e CONTA quantos passam ou caem nas listas de proibidos; quem exclui
de verdade e o convite, que checa as listas na hora (ver
Connection.conectar_perfis e FiltrarPerfis.passa_no_filtro).
- Classifica categoria_cargo e importancia (Alta=3, Media=2, Baixa=1).
- Exportacao para .csv a partir da VIEW, sob demanda (database.py).
Heuristica de cargo/importancia: palavras-chave no cargo/headline.
E intencionalmente simples e editavel (ver CLASSIFICACAO_* abaixo);
o usuario pode corrigir Importancia/Categoria no Observador SQL."""
from __future__ import annotations

import re
import unicodedata

from config import carregar_filtros, get_default_config_dir
from database import STATUS_PROTEGIDOS, Database

# cargo/headline (normalizado) -> (categoria, importancia, score)
_REGRAS_CARGO = [
    (("ceo", "cto", "cfo", "coo", "diretor", "director", "presidente",
      "founder", "fundador", "socio", "sócio", "head "), "Liderança", "Alta", 3),
    (("gerente", "manager", "coordenador", "supervisor", "líder", "lider"),
     "Gestão", "Alta", 3),
    (("analista sr", "analista senior", "especialista", "consultor",
      "engenheiro", "engineer", "arquiteto"), "Especialista", "Média", 2),
    (("analista", "assistente", "auxiliar", "estagiario", "estagiário",
      "trainee", "vendedor", "representante"), "Operacional", "Baixa", 1),
]
_CATEGORIAS = [
    # : "programador" e
    # "desenvolvedor" (em portugues) nao caiam em nenhuma regra —
    # "dev" so casa com "developer", e "programador" nao tem nada.
    # Resultado: um programador ficava sem categoria, em vez de TI.
    (("ti", "tecnologia", "software", "dados", "infra", "dev",
      "sistemas", "programador", "desenvolvedor", "programmer",
      "desenvolvimento", "analista de sistema", "analista de suporte",
      "suporte", "help desk"),
     "TI / Sistemas"),
    (("vendas", "comercial", "sales", "contas", "negocios", "negócios"),
     "Comercial / Vendas"),
    (("financeiro", "financas", "finanças", "controladoria", "contabil"),
     "Financeiro"),
    (("rh", "recursos humanos", "talentos", "people"), "RH"),
    (("marketing", "growth", "conteudo", "conteúdo"), "Marketing"),
    (("operacoes", "operações", "logistica", "logística", "supply"), "Operações"),
    (("juridico", "jurídico", "legal", "compliance"), "Jurídico"),
]


def normalizar_texto(texto) -> str:
    """NFKD -> ASCII -> minusculas (0.3v). None -> ."""
    if texto is None:
        return ""
    texto = unicodedata.normalize("NFKD", str(texto))
    texto = texto.encode("ASCII", "ignore").decode("ASCII")
    return texto.lower()


def classificar_cargo(cargo: str, headline: str = "",
                      empresa: str = "") -> tuple[str, str, int]:
    """Classifica (categoria, importancia, score) a partir do cargo,
da headline e — , — da empresa: quando
o nome da empresa tem 'tecnologia', 'tech', 'software',
'consulting'/'consultoria' ou 'solux', geralmente e TI (a
empresa diz a area quando o cargo nao diz). A empresa so e
olhada DEPOIS das regras de cargo: 'Gerente de TI' continua
sendo Gestao, e 'Analista de infraestrutura' continua
Operacional (ela disse que faz sentido)."""
    texto = normalizar_texto(f"{cargo} {headline}")
    for palavras, categoria, importancia, score in _REGRAS_CARGO:
        if any(p in texto for p in palavras):
            return categoria, importancia, score
    for palavras, categoria in _CATEGORIAS:
        if any(p in texto for p in palavras):
            return categoria, "Baixa", 1
    empresa_n = normalizar_texto(empresa)
    if empresa_n:
        for palavras, categoria in _CATEGORIAS:
            if any(p in empresa_n for p in palavras):
                return categoria, "Baixa", 1
        # Sinais de TI que vivem no NOME da empresa (e nao no cargo).
        if any(s in empresa_n for s in
               ("tecnologia", "tech", "software", "sistemas", "solux",
                "consulting", "consultoria", "infra", "dados", "digital")):
            return "TI / Sistemas", "Baixa", 1
    return "", "Baixa", 1


def escopo_para_filtro(tipo: str, data: str | None = None,
                       categoria: str | None = None) -> tuple[str, tuple]:
    """Escopo do filtro : O QUE entra na peneira.
- "todos": tudo (comportamento antigo).
- "data": so os capturados numa data (DD-MM-AAAA).
- "ultimos_curtidores": o lote mais recente de origem='curtidor'.
- "ultima_empresa": o lote mais recente de origem='empresa'.
- "categoria" : so os perfis de
uma categoria (ex.: TI / Sistemas, Operacional) — o filtro
passa a ter controle maior, nao so por lote/data.
Retorna (where_sql, params) para Database.listar_perfis . Serve
para filtrar so o lote novo — e decidir quem NAO vai receber
convite depois — sem tocar nos perfis antigos."""
    if tipo in (None, "", "todos"):
        return "", ()
    if tipo == "data":
        if not data:
            raise ValueError("escopo 'data' precisa da data (DD-MM-AAAA).")
        return "data_captura = ?", (data,)
    if tipo == "ultimos_curtidores":
        return ("origem = 'curtidor' AND data_captura = "
                "(SELECT MAX(data_captura) FROM perfis_coletados "
                "WHERE origem = 'curtidor')", ())
    if tipo == "ultima_empresa":
        return ("origem = 'empresa' AND data_captura = "
                "(SELECT MAX(data_captura) FROM perfis_coletados "
                "WHERE origem = 'empresa')", ())
    if tipo == "categoria":
        if not categoria:
            raise ValueError("escopo 'categoria' precisa da categoria.")
        return "categoria_cargo = ?", (categoria,)
    raise ValueError(f"escopo invalido: {tipo}")


class FiltrarPerfis:
    def __init__(self, db: Database | None = None, config_dir=None):
        self.db = db or Database()
        self.config_dir = config_dir or get_default_config_dir()
        # ( — "coloca tudo dentro dos
        # SQLs"): os filtros vivem na tabela config do banco. Na
        # primeira vez, o arquivo antigo (filtros_config.json) e
        # importado para o SQL e nao e mais usado.
        from config import FILTROS_PADRAO, ler_config_sql_json
        filtros = ler_config_sql_json(
            self.db, "filtros",
            {"empresas": list(FILTROS_PADRAO["empresas"]), "urls": []},
            lambda: carregar_filtros(self.config_dir))
        self.strings_proibidas_empresas = list(filtros.get("empresas") or [])
        # ( do 'So URLs'): o banco
        # guarda a URL do perfil SEM barra final (normalizada), mas
        # a lista de bloqueadas guardava como colou (com
        # barra, do navegador) — o 'termo in texto' nunca casava e
        # o filtro de URL nao bloqueava ninguem. Normaliza na carga
        # e na gravacao.
        from config import normalizar_url_perfil
        self.strings_proibidas_urls = [
            u for u in (normalizar_url_perfil(u)
                        for u in (filtros.get("urls") or [])) if u]

    def _salvar_filtros(self) -> None:
        from config import normalizar_url_perfil
        self.strings_proibidas_urls = [
            u for u in (normalizar_url_perfil(u)
                        for u in self.strings_proibidas_urls) if u]
        self.db.set_config_json("filtros", {
            "empresas": self.strings_proibidas_empresas,
            "urls": self.strings_proibidas_urls,
        })

    # Compat: pasta_completo / pasta_filtrados nao existem mais (SQLite).
    @property
    def pasta_completo(self):
        return str(self.db.db_path.parent)

    @property
    def pasta_filtrados(self):
        return str(self.db.db_path.parent)

    def _atingido(self, valor: str, lista: list[str]) -> bool:
        texto = normalizar_texto(valor)
        if not texto:
            return False
        for termo in lista:
            termo_n = normalizar_texto(termo)
            if termo_n and termo_n in texto:
                return True
            # ( do 'So URLs'): a URL
            # colada do navegador vem COM barra final e o banco
            # guarda a URL do perfil SEM barra — o 'termo in texto'
            # nunca casava e o filtro de URL nao bloqueava ninguem.
            # Quando o termo parece URL, normaliza os dois lados
            # (sem barra, minuscula, sem query) antes de comparar.
            if "://" in (termo or ""):
                from config import normalizar_url_perfil
                termo_u = normalizar_url_perfil(termo)
                valor_u = normalizar_url_perfil(valor)
                if termo_u and termo_u in valor_u:
                    return True
        return False

    def _rejeitado_por_filtro(self, perfil: dict) -> bool:
        # ( — "tire o filtro do nome e
        # deixe so de empresa e link do linkedin"): a lista de nomes
        # proibidos saiu — o filtro so olha empresa e URL do perfil.
        # Nome e fragil (homonimo, apelido, mudanca de nome); a URL
        # e o identificador exato da pessoa.
        if self._atingido(perfil.get("url"), self.strings_proibidas_urls):
            return True
        for campo in ("empresa_atual", "historico_empresas", "headline"):
            if self._atingido(perfil.get(campo), self.strings_proibidas_empresas):
                return True
        return False

    def passa_no_filtro(self, perfil: dict) -> bool:
        """True se o perfil NAO cai em nenhuma lista de proibidos
(empresas, urls). E o que o convite checa na hora de
enviar ."""
        return not self._rejeitado_por_filtro(perfil)

    def url_bloqueada(self, url: str) -> bool:
        """True se a URL esta na lista de URLs proibidas ."""
        return self._atingido(url, self.strings_proibidas_urls)

    def aplicar_filtro_todos(self, reavaliar: bool = False,
                             onde: str = "", params: tuple = ()) -> dict:
        """Classifica cargo/importancia e CONTA quem passa ou cai nas
listas de proibidos. NAO muda mais o status .
onde/params (escopo_para_filtro): restringe a peneira a um
lote (data, ultimos curtidores, ultima empresa)."""
        perfis = self.db.listar_perfis(onde, params)
        aprovados = rejeitados = ignorados = 0
        # ( — "fiz o filtro completo de 160 pessoas
        # e travou"): cada upsert_perfil abria uma conexao e dava
        # commit sozinho, 160 vezes na thread do Tk — a janela
        # congelava. Agora junta tudo e grava num unico commit.
        lote = []
        for p in perfis:
            status = p.get("status_conexao")
            if status in STATUS_PROTEGIDOS:
                ignorados += 1
                continue
            if status != "Não realizado" and not reavaliar:
                ignorados += 1
                continue
            # : a empresa tambem classifica (ver
            # classificar_cargo — 'tecnologia' no nome = TI).
            empresa_txt = " ".join(x for x in (
                p.get("empresa_atual") or "",
                p.get("historico_empresas") or "") if x)
            categoria, importancia, score = classificar_cargo(
                p.get("cargo_atual") or "", p.get("headline") or "",
                empresa_txt)
            # : a ideia do filtro e
            # REMOVER — quem cai nas listas (ex.: trabalhou na Empresa X)
            # ganha excluido=1 e some do Observador por padrao. Quem
            # passa ganha excluido=0 (volta a aparecer se a lista
            # mudar). Nada e apagado do banco.
            rejeitado = self._rejeitado_por_filtro(p)
            lote.append((p.get("nome") or "", p["url"],
                         {"categoria_cargo": categoria,
                          "importancia": importancia,
                          "score_importancia": score,
                          "excluido": 1 if rejeitado else 0}))
            if rejeitado:
                rejeitados += 1
            else:
                aprovados += 1
        self.db.upsert_perfis_em_lote(lote)
        print(f"Filtro aplicado: {aprovados} passam, "
              f"{rejeitados} removidos da lista, {ignorados} preservados.")
        return {"aprovados": aprovados, "rejeitados": rejeitados,
                "preservados": ignorados}

    def aplicar_filtro_manual(self, coluna: str, reavaliar: bool = False,
                              onde: str = "", params: tuple = ()) -> dict:
        """Conta quem passa ou cai na lista de UMA coluna: url |
empresa_atual | empresa_anterior | headline. NAO muda o status
. onde/params (escopo_para_filtro): restringe a
peneira a um lote."""
        mapa = {"url": ("url", self.strings_proibidas_urls),
                "empresa_atual": ("empresa_atual", self.strings_proibidas_empresas),
                "empresa_anterior": ("historico_empresas", self.strings_proibidas_empresas),
                "headline": ("headline", self.strings_proibidas_empresas)}
        if coluna not in mapa:
            raise ValueError(f"coluna invalida: {coluna} (use {list(mapa)})")
        campo, lista = mapa[coluna]
        perfis = self.db.listar_perfis(onde, params)
        aprovados = rejeitados = ignorados = 0
        # : mesmo lote unico do filtro completo — um commit
        # so, em vez de um por perfil (ver aplicar_filtro_todos).
        lote = []
        for p in perfis:
            if p.get("status_conexao") in STATUS_PROTEGIDOS:
                ignorados += 1
                continue
            # : o manual tambem remove (excluido=1) ou
            # traz de volta (excluido=0), igual ao filtro de todos.
            atingido = self._atingido(p.get(campo), lista)
            lote.append((p.get("nome") or "", p["url"],
                         {"excluido": 1 if atingido else 0}))
            if atingido:
                rejeitados += 1
            else:
                aprovados += 1
        self.db.upsert_perfis_em_lote(lote)
        return {"aprovados": aprovados, "rejeitados": rejeitados,
                "preservados": ignorados}

    # Compat com a janela Tk antiga (assinatura sem input ).
    def aplicar_filtro_sem_input(self, tipo_filtro: str = "todos",
                                 coluna: str | None = None,
                                 onde: str = "", params: tuple = ()) -> dict:
        if tipo_filtro == "todos":
            return self.aplicar_filtro_todos(onde=onde, params=params)
        return self.aplicar_filtro_manual(coluna or "empresa_atual",
                                          onde=onde, params=params)
