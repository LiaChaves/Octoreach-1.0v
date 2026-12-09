"""Extracao de perfil — Voyager, DOM descontinuado ( 4.5/5.5).
0.3v acessava cada URL e raspava Headline / Empresa Atual / Empresa
Anterior com XPaths rigidos. Substituido por:
getUserMiniProfile(vanity) -> headline
getProfissionalExperiences(vanity) -> cargo_atual, empresa_atual
(experiencia com timePeriod.end is None) e historico_empresas
(demais empresas, separadas por " | ").
Enriquecimento : as mesmas funcoes recebem o identifier — o
publicIdentifier, o que vem depois de /in/ e antes da proxima /
(ver VoyagerClient.extrair_vanity) — e devolvem:
getProfileSectionAbout(vanity) -> sobre
getContactInfo(vanity) -> contato
getLinkedinSkills(vanity) -> skills
getLinkedinEducation(vanity) -> educacao
getLinkedinCertifications(vanity) -> certificacoes
Cada secao e uma chamada Voyager a mais . Se uma
secao falhar, as outras continuam — a extracao nao morre por causa
dela.
Regras:
- So perfis ainda nao extraidos (extraido_em vazio), em ordem de
score_importancia DESC. Grava extraido_em com timestamp MESMO sem
experiencias (corrige bug B13: reextracao infinita).
- Perfis 'Bloqueado' NAO entram na extracao completa: sao as
conexoes antigas do snapshot inicial, que nao recebem o script —
nao ha motivo para gastar acao Voyager com elas.
- Respeita o RateLimiter (1 acao Voyager por perfil).
- Sessao expirada (VoyagerAuthError) -> FirstLogin para renovar
li_at/JSESSIONID; nao tenta login por senha.
- Sem Voyager disponivel: nao ha fallback DOM (XPaths descontinuados);
retorna False e orienta a conectar a Voyager."""
from __future__ import annotations

import time

from database import Database, RateLimiter
from voyager_client import VoyagerAuthError, VoyagerClient


def _extrair_empresa_atual_e_historico(experiencias) -> tuple[str, str, str]:
    """Retorna (cargo_atual, empresa_atual, historico)."""
    if not experiencias:
        return "", "", ""
    if isinstance(experiencias, dict):
        experiencias = experiencias.get("results") or experiencias.get("experiences") or []
    atual = None
    anteriores: list[str] = []
    for exp in experiencias or []:
        if not isinstance(exp, dict):
            continue
        empresa = (exp.get("companyName") or exp.get("company") or "")
        if isinstance(empresa, dict):
            empresa = empresa.get("name") or ""
        cargo = exp.get("title") or exp.get("role") or ""
        periodo = exp.get("timePeriod") or {}
        fim = periodo.get("end") if isinstance(periodo, dict) else None
        if fim in (None, "", {}):
            if atual is None:
                atual = (cargo, empresa)
        else:
            if empresa and empresa not in anteriores:
                anteriores.append(empresa)
    cargo_atual, empresa_atual = atual if atual else ("", "")
    return cargo_atual, empresa_atual, " | ".join(anteriores)


def _periodo_texto(periodo) -> str:
    """timePeriod da lib ({start: {year, month}, end: {...}}) -> 'AAAA-MM'."""
    if not isinstance(periodo, dict):
        return ""
    ano = periodo.get("year") or ""
    mes = periodo.get("month") or ""
    if not ano:
        return ""
    return f"{ano}-{int(mes):02d}" if mes else str(ano)


def _normalizar_experiencias(experiencias) -> list[dict]:
    """Lista bruta da lib -> empregos separados para o SQL: UM item
por emprego, com cargo, empresa, inicio, fim e atual. Um perfil
pode ter mais de um cargo atual ao mesmo tempo (ex.: dois
empregos) e varias empresas anteriores — o resumo de 1 linha
(cargo_atual/empresa_atual) nao mostra isso; a tabela
`experiencias` mostra. 'fim' vazio = emprego atual."""
    if isinstance(experiencias, dict):
        experiencias = (experiencias.get("results")
                        or experiencias.get("experiences") or [])
    normalizadas: list[dict] = []
    for exp in experiencias or []:
        if not isinstance(exp, dict):
            continue
        empresa = exp.get("companyName") or exp.get("company") or ""
        if isinstance(empresa, dict):
            empresa = empresa.get("name") or ""
        cargo = exp.get("title") or exp.get("role") or ""
        periodo = exp.get("timePeriod") or {}
        fim = ""
        if isinstance(periodo, dict):
            fim = _periodo_texto(periodo.get("end") or {})
        inicio = ""
        if isinstance(periodo, dict):
            inicio = _periodo_texto(periodo.get("start") or {})
        if not cargo and not empresa:
            continue
        normalizadas.append({"cargo": str(cargo), "empresa": str(empresa),
                             "inicio": inicio, "fim": fim,
                             "atual": not fim})
    return normalizadas


def _texto(valor) -> str:
    """Texto de 'Sobre' (str ou dict com text/summary/about)."""
    if isinstance(valor, str):
        # (3a parte): a lib devolve "N/A" quando nao acha
        # o Sobre — guardar "N/A" no banco fingiria que o perfil tem
        # texto. Vira vazio, como as outras secoes sem dado.
        texto = valor.strip()
        return "" if texto.upper() == "N/A" else texto
    if isinstance(valor, dict):
        for chave in ("text", "summary", "about", "description"):
            if valor.get(chave):
                return str(valor[chave]).strip()
    return ""


def _lista_nomes(valor, *chaves) -> str:
    """Lista (de str ou dict) -> 'a | b | c'."""
    if isinstance(valor, dict):
        valor = (valor.get("results") or valor.get("items")
                 or valor.get("skills") or [])
    nomes: list[str] = []
    for item in valor or []:
        if isinstance(item, str):
            nomes.append(item.strip())
        elif isinstance(item, dict):
            for chave in chaves:
                if item.get(chave):
                    nomes.append(str(item[chave]).strip())
                    break
    return " | ".join(n for n in nomes if n)


def _educacao_texto(valor) -> str:
    if isinstance(valor, dict):
        # (3a parte): skills/educacao/certificacoes
        # voltam como ProfilePaged da lib — {"paging": {...},
        # "items": [...]}. O codigo so olhava "results"/"education"
        # e a educacao sempre saia vazia, mesmo com a API ok.
        valor = (valor.get("items") or valor.get("results")
                 or valor.get("education") or [])
    partes: list[str] = []
    for item in valor or []:
        if isinstance(item, str):
            partes.append(item.strip())
        elif isinstance(item, dict):
            # (3a parte): o item da lib traz degreeName
            # ("Bacharelado") E fieldOfStudy ("Computacao") — o codigo
            # antigo pegava so um dos dois (fieldOfStudy vencia) e
            # perdia o outro. Junta os dois.
            escola = item.get("schoolName") or item.get("school") or ""
            curso = (item.get("degree") or item.get("degreeName") or "")
            area = item.get("fieldOfStudy") or ""
            partes.append(" - ".join(
                p for p in (escola, curso, area) if p).strip())
    return " | ".join(p for p in partes if p)


def _contato_texto(valor) -> str:
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, dict):
        partes: list[str] = []
        for chave in ("email", "phone", "phoneNumber", "address",
                      "website", "websites", "twitter", "linkedin"):
            v = valor.get(chave)
            if isinstance(v, list):
                partes.extend(str(x) for x in v if x)
            elif v:
                partes.append(str(v))
        return " | ".join(partes)
    return ""


class ExtrairPerfil:
    def __init__(self, db: Database | None = None,
                 rate_limiter: RateLimiter | None = None, voyager=None,
                 login=None):
        self.db = db or Database()
        self.rate_limiter = rate_limiter or RateLimiter(self.db)
        self.voyager = voyager
        self.login = login  # LoginNoLinkedin (para renovar sessao)
        self.driver = None  # compat: 0.3v passava driver; nao usado mais

    def extrair_informacoes_perfis(self, limite: int | None = None) -> int:
        """Extrai perfis pendentes via Voyager. Retorna n. extraidos."""
        if self.voyager is None:
            print("API Voyager indisponível (veja o motivo no Status: "
                  "cookies ou pacote). Sem ela não há extração — o "
                  "scraping DOM antigo foi descontinuado. Faça login no "
                  "LinkedIn no Chrome do app e tente de novo; os cookies "
                  "são lidos automaticamente.")
            return 0
        pendentes = self.db.listar_perfis(
            "extraido_em = '' OR extraido_em IS NULL")
        # Bloqueado = conexoes antigas do snapshot inicial: nao recebem
        # o script, entao nao gastam acao Voyager com extracao completa.
        bloqueados = [p for p in pendentes
                      if p.get("status_conexao") == "Bloqueado"]
        if bloqueados:
            print(f"{len(bloqueados)} perfil(is) Bloqueado(s) pulado(s) "
                  "(sem extração completa).")
        pendentes = [p for p in pendentes
                     if p.get("status_conexao") != "Bloqueado"]
        if limite:
            pendentes = pendentes[:limite]
        if not pendentes:
            print("Nenhum perfil pendente de extração.")
            return 0
        print(f"\nExtraindo {len(pendentes)} perfis via Voyager...")
        extraidos = 0
        for i, perfil in enumerate(pendentes, 1):
            # identifier = publicIdentifier (o que vem depois de /in/),
            # limpo de query/parametros — ver VoyagerClient.extrair_vanity.
            vanity = VoyagerClient.extrair_vanity(
                perfil.get("vanity_name") or perfil["url"])
            print(f"{i}/{len(pendentes)}: {perfil.get('nome') or vanity}")
            try:
                mini = self.voyager.get_user_mini_profile(vanity) or {}
                exps = self.voyager.get_professional_experiences(vanity) or []
                cargo, empresa, historico = _extrair_empresa_atual_e_historico(exps)
                headline = mini.get("headline") or perfil.get("headline") or ""
                # Enriquecimento (profiles.md): cada secao tem o seu
                # try/except — uma falhando nao derruba o perfil.
                enriquecimentos = [
                    ("sobre", "get_profile_section_about", _texto),
                    ("contato", "get_contact_info", _contato_texto),
                    ("skills", "get_linkedin_skills",
                     lambda v: _lista_nomes(v, "name", "skillName", "title")),
                    ("educacao", "get_linkedin_education", _educacao_texto),
                    ("certificacoes", "get_linkedin_certifications",
                     lambda v: _lista_nomes(v, "name", "title",
                                            "certificationName")),
                ]
                dados_extra: dict[str, str] = {}
                for campo, nome_metodo, normalizar in enriquecimentos:
                    metodo = getattr(self.voyager, nome_metodo, None)
                    if metodo is None:
                        continue
                    try:
                        dados_extra[campo] = normalizar(metodo(vanity) or "")
                    except Exception as e:
                        print(f"   Aviso: {campo} indisponível: {str(e)[:60]}")
                self.db.upsert_perfil(
                    perfil.get("nome") or mini.get("name") or "",
                    perfil["url"], headline=headline, cargo_atual=cargo,
                    empresa_atual=empresa, historico_empresas=historico,
                    extraido_em=time.strftime("%d-%m-%Y %H:%M"),
                    **dados_extra)
                # Empregos separados no SQL : todos os
                # cargos/empresas, nao so o resumo de 1 linha.
                try:
                    self.db.salvar_experiencias(
                        perfil["url"], _normalizar_experiencias(exps))
                except Exception as e:
                    print(f"   Aviso: empregos não gravados: {str(e)[:60]}")
                extraidos += 1
            except VoyagerAuthError:
                # O LinkedIn rejeitou os cookies (302): a sessao
                # expirou. Nao adianta continuar — todos os proximos
                # perfis dariam o mesmo erro. Para na hora e explica
                # o que fazer (o Chrome do app ja estava aberto, mas
                # com uma sessao vencida).
                print("Aviso: Sessão expirada: o LinkedIn rejeitou os "
                      "cookies (HTTP 302). Faça login de novo no "
                      "Chrome do app — os cookies novos são lidos "
                      "automaticamente na próxima vez que você clicar "
                      "na operação.")
                if self.login is not None:
                    self.login.encerrar_sessao()
                break
            except Exception as e:
                print(f"   Erro em {perfil['url']}: {str(e)[:80]}")
                self.db.upsert_perfil(
                    perfil.get("nome") or "", perfil["url"],
                    motivo_erro=str(e)[:200],
                    extraido_em=time.strftime("%d-%m-%Y %H:%M"))
            time.sleep(0.5)
        print(f"\nExtração concluída: {extraidos}/{len(pendentes)} perfis.")
        return extraidos
