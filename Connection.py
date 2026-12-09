"""Conexao — Voyager (preferencial) + 2 maneiras Selenium ( 4.7/5.7).
0.3v, preservado:
- Maneira 1: botao direto "Convidar ... se conectar" -> "Enviar sem nota"
(fallback artdeco-button--primary).
- Maneira 2: "Mais ações" -> "Conectar" (match EXATO, para nao clicar
em "Desconectar") -> "Enviar sem nota".
- Pausa a cada lote (agora via RateLimiter, nao contador % 71 em memoria).
Novo:
- Fonte: SQLite, perfis Aprovado ordenados por score_importancia DESC
(vw_fila_priorizada_conexao). Sem CSV, sem pandas.
- Voyager primeiro: sendConnectionRequest({vanityName}).
Regra critica: se falhar APOS requisicao de rede, consultar
sentInvitation e getMyConnections ANTES do fallback Selenium,
para nao enviar dois convites a mesma pessoa.
- Status gravado: Enviado (sucesso) / Erro na conexão (motivo_erro).
- RateLimiter 100/24h em toda tentativa."""
from __future__ import annotations

import random
import time

from database import Database, RateLimiter
from shadow_dom_utils import ShadowDomNavigator
from voyager_client import VoyagerClient


class ConectarPerfis:
    def __init__(self, driver=None, db: Database | None = None,
                 rate_limiter: RateLimiter | None = None, voyager=None):
        self.driver = driver
        self.db = db or Database()
        self.rate_limiter = rate_limiter or RateLimiter(self.db)
        self.voyager = voyager

    # ---- verificacao anti-duplicata ( 5.7) ----------------------
    def _ja_convidado_ou_conectado(self, vanity: str) -> bool:
        if self.voyager is None:
            return False
        try:
            enviados = self.voyager.sent_invitation(start=0, count=50) or {}
            itens = enviados.get("results") or enviados if isinstance(enviados, dict) else enviados
            for item in (itens if isinstance(itens, list) else []):
                if VoyagerClient.extrair_vanity(item) == vanity:
                    return True
        except Exception:
            pass
        try:
            for item in self.voyager.get_all_my_connections():
                if VoyagerClient.extrair_vanity(item) == vanity:
                    return True
        except Exception:
            pass
        return False

    def _tentar_voyager(self, vanity: str) -> str:
        try:
            self.voyager.send_connection_request(vanity)
            return "conectado"
        except Exception as e:
            # Pode ter enviado antes de falhar: verificar antes do fallback.
            if self._ja_convidado_ou_conectado(vanity):
                return "conectado"
            return f"falha voyager: {str(e)[:80]}"

    # ---- 2 maneiras Selenium (Shadow Root) --------------------------------
    def _confirmar_envio(self) -> bool:
        nav = ShadowDomNavigator(self.driver)
        time.sleep(0.5)
        if nav.click_by_text("Enviar sem nota", exact=False, timeout=5):
            return True
        # Fallback 0.3v: artdeco-button--primary
        try:
            from selenium.webdriver.common.by import By
            self.driver.find_element(
                By.CSS_SELECTOR, "button.artdeco-button--primary").click()
            return True
        except Exception:
            return False

    def _tentar_conectar_selenium(self, nome_perfil: str) -> str:
        nav = ShadowDomNavigator(self.driver)
        # Maneira 1: botao direto "Convidar ... se conectar"
        if nav.click_button_aria("Convidar", timeout=5) or \
           nav.click_button_aria("se conectar", timeout=3):
            time.sleep(0.5)
            return "conectado" if self._confirmar_envio() else \
                "falha: botão de confirmação não encontrado"
        # Maneira 2: "Mais ações" -> "Conectar" (match EXATO)
        try:
            if nav.click_button_aria("Mais ações", timeout=5):
                time.sleep(0.5)
                if nav.click_by_text("Conectar", exact=True, timeout=5) or \
                   nav.click_by_text("Connect", exact=True, timeout=3):
                    time.sleep(0.5)
                    return "conectado" if self._confirmar_envio() else \
                        "falha: botão de confirmação não encontrado no segundo método"
                return "falha no segundo método: opção Conectar não encontrada"
            return "falha: botão Convidar nem Mais ações encontrados"
        except Exception as e:
            return f"falha no segundo método: {str(e)[:50]}"

    def _tentar_conectar(self, perfil: dict) -> str:
        # identifier = publicIdentifier (o que vem depois de /in/),
        # limpo de query/parametros — ver VoyagerClient.extrair_vanity.
        vanity = VoyagerClient.extrair_vanity(
            perfil.get("vanity_name") or perfil["url"])
        if self.voyager is not None:
            resultado = self._tentar_voyager(vanity)
            if resultado == "conectado":
                return "conectado"
            print(f"   Voyager falhou ({resultado}); fallback Selenium...")
        if self.driver is None:
            return "falha: sem Voyager e sem driver Selenium"
        self.driver.get(perfil["url"])
        time.sleep(1)
        return self._tentar_conectar_selenium(perfil.get("nome") or "")

    def conectar_perfis(self, limite: int | None = None,
                        origem: str | None = None,
                        categoria: str | None = None) -> dict:
        """Conecta os perfis 'Não realizado'. 'origem' escolhe o filtro
: None/'todos' = todos os pendentes,
'curtidor' = so Publicacao, 'empresa' = so Empresa.
: sem status 'Aprovado' — o filtro de empresas e
nomes proibidos e checado NA HORA aqui (passa_no_filtro), e
quem cai na lista e pulado sem receber convite.
: 'categoria' filtra por
categoria_cargo (ex.: so 'TI / Sistemas', so 'Operacional')."""
        if categoria and origem in (None, "categoria"):
            perfis = self.db.listar_perfis(
                "status_conexao = 'Não realizado' AND categoria_cargo = ?",
                (categoria,))
        elif origem in ("curtidor", "empresa", "conexao_monitorada"):
            perfis = self.db.listar_perfis(
                "status_conexao = 'Não realizado' AND origem = ?", (origem,))
        else:
            perfis = self.db.listar_perfis("status_conexao = 'Não realizado'")
        from FilterProfile import FiltrarPerfis
        filtro = FiltrarPerfis(db=self.db)
        antes = len(perfis)
        perfis = [p for p in perfis if filtro.passa_no_filtro(p)]
        if antes - len(perfis):
            print(f"{antes - len(perfis)} perfil(is) excluido(s) "
                  "pelas listas de empresas/nomes proibidos.")
        if limite:
            perfis = perfis[:limite]
        if not perfis:
            print("Nenhum perfil pendente para conectar.")
            return {"sucesso": 0, "erro": 0, "total": 0}
        print(f"\nIniciando conexões: {len(perfis)} perfis pendentes")
        sucesso = erro = 0
        for i, perfil in enumerate(perfis, 1):
            if not self.rate_limiter.registrar("connection:conectar", perfil["url"]):
                print("Rate limit atingido: 100 ações / 24h. Parando.")
                break
            print(f"\n{i}/{len(perfis)}: {perfil.get('nome')}")
            resultado = self._tentar_conectar(perfil)
            if resultado == "conectado":
                self.db.upsert_perfil(perfil.get("nome") or "", perfil["url"],
                                      status_conexao="Enviado")
                sucesso += 1
                print("   Convite enviado!")
            else:
                self.db.upsert_perfil(
                    perfil.get("nome") or "", perfil["url"],
                    status_conexao="Erro na conexão",
                    motivo_erro=resultado[:200],
                    tentativas_conexao=(perfil.get("tentativas_conexao") or 0) + 1)
                erro += 1
                print(f"   Falha: {resultado}")
            time.sleep(random.uniform(2, 6))
        print(f"\nConexões: {sucesso} enviadas, {erro} com falha, "
              f"total {sucesso + erro}.")
        return {"sucesso": sucesso, "erro": erro, "total": sucesso + erro}
