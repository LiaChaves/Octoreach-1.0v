"""Envio de mensagens — Selenium + Shadow Root ( 4.9/5.9).
API Voyager NAO envia mensagens. Envio e sempre pelo navegador.
1a mensagem (enviar_mensagem_new_conexoes):
- So conexoes NOVAS: status='Conectado', conexao_nova=1 .
- Acessa perfil['url'], clica "Enviar mensagem", verifica abertura da
janela de composicao (msg-overlay-conversation-bubble--is-compose
atravessando o Shadow Root #interop-outlet).
- Regra 0.3v: se NAO abrir compositor novo porque ja ha conversa /
historico anterior -> marca 'Bloqueado' (nao insiste).
- Substitui {Nome} pelo 1o nome limpo do texto base (guardado no SQL),
insere texto multiline (insertText/InputEvent, sem pyperclip) e
clica Enviar.
- Confirmacao obrigatoria antes de gravar 'Mensagem enviada':
trecho enviado no historico DOM OU caixa esvaziada; opcionalmente
getMessages Voyager.
Reforco (enviar_mensagem_conexoes):
- Perfis 'Mensagem enviada' ha >= 15 dias (configuravel 10-15) sem
follow-up. Se o contato JA respondeu (isSelf == False no getMessages
ou clearfix[2] no DOM) -> 'Bloqueado'; senao envia o texto de
reforco (guardado no SQL).
Sem pandas: iteracao direta sobre listas do SQLite."""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

from config import (DIAS_REFORCO, TEXTO_BASE_PADRAO, TEXTO_REFORCO_PADRAO,
                    carregar_texto, dias_reforco_sql, get_default_config_dir,
                    ler_config_sql)
from database import Database, RateLimiter
from shadow_dom_utils import ShadowDomNavigator
from voyager_client import VoyagerClient

FORMATO_DATA = "%d-%m-%Y"


def primeiro_nome_limpo(nome: str) -> str:
    if not nome:
        return ""
    primeiro = str(nome).split()[0]
    return re.sub(r"[.(),]", "", primeiro).strip()


class EnviarMensagem:
    def __init__(self, driver=None, db: Database | None = None,
                 rate_limiter: RateLimiter | None = None, voyager=None,
                 config_dir=None, dias_reforco: int | None = None):
        self.driver = driver
        self.db = db or Database()
        self.rate_limiter = rate_limiter or RateLimiter(self.db)
        self.voyager = voyager
        self.config_dir = config_dir or get_default_config_dir()
        # : o intervalo do reforco (7/15/30+) e o ultimo
        # escolhido; sem escolha, 15. (
        # — "coloca tudo dentro dos SQLs"): dias, textos e filtros
        # vivem na tabela config do banco; na primeira vez, os
        # arquivos antigos sao importados para o SQL.
        self.dias_reforco = (dias_reforco if dias_reforco is not None
                             else dias_reforco_sql(self.db, self.config_dir))
        self.texto_base = ler_config_sql(
            self.db, "texto_base", TEXTO_BASE_PADRAO,
            lambda: carregar_texto("texto_base.txt", TEXTO_BASE_PADRAO,
                                   self.config_dir))
        self.texto_reforco = ler_config_sql(
            self.db, "texto_reforco", TEXTO_REFORCO_PADRAO,
            lambda: carregar_texto("texto_reforco.txt",
                                   TEXTO_REFORCO_PADRAO, self.config_dir))

    # ---- textos (compat com EditarMensagensWindow) -----------------------
    def salvar_novo_texto(self, texto: str):
        self.db.set_config("texto_base", texto)
        self.texto_base = texto
        return f"Texto salvo com sucesso: {texto}"

    def salvar_novo_texto_reforco(self, texto: str):
        self.db.set_config("texto_reforco", texto)
        self.texto_reforco = texto
        return f"Texto salvo com sucesso: {texto}"

    def excluir_texto_anterior(self):
        # Apaga do SQL e o arquivo antigo junto, senao a migracao
        # traria o texto de volta na proxima abertura.
        apagou = False
        if self.db.get_config("texto_base") is not None:
            self.db.del_config("texto_base")
            apagou = True
        p = self.config_dir / "texto_base.txt"
        if p.exists():
            p.unlink()
            apagou = True
        if apagou:
            self.texto_base = ""
            return "Texto anterior excluído com sucesso"
        return "Nenhum texto para excluir"

    def excluir_texto_anterior_reforco(self):
        apagou = False
        if self.db.get_config("texto_reforco") is not None:
            self.db.del_config("texto_reforco")
            apagou = True
        p = self.config_dir / "texto_reforco.txt"
        if p.exists():
            p.unlink()
            apagou = True
        if apagou:
            self.texto_reforco = ""
            return "Texto anterior excluído com sucesso"
        return "Nenhum texto para excluir"

    def visualizar_texto_salvo(self):
        return self.texto_base or "Nenhum texto salvo"

    def visualizar_texto_salvo_reforco(self):
        return self.texto_reforco or "Nenhum texto salvo"

    # ---- helpers ----------------------------------------------------------
    def _dias_desde(self, data_str: str) -> int | None:
        try:
            data = datetime.strptime(data_str, FORMATO_DATA)
            return (datetime.now() - data).days
        except (ValueError, TypeError):
            return None

    def _abrir_compositor(self, perfil: dict) -> str:
        """Abre o chat do perfil. Retorna 'compositor' | 'falha'."""
        nav = ShadowDomNavigator(self.driver)
        if not nav.click_enviar_mensagem(timeout=8):
            return "falha"
        # ( : "acredito que esteja clickando mt
        # rapido"): o clique abre o overlay, mas a pagina navega
        # (messaging/compose) e o compositor demora a renderizar —
        # checar 0,8s depois era cedo demais e o envio desistia com
        # "nao consegui abrir o compositor". Agora espera o compositor
        # aparecer por ate 10s e, se nao abrir, clica de novo uma vez.
        for _ in range(20):
            if nav.compositor_aberto():
                return "compositor"
            time.sleep(0.5)
        if nav.click_enviar_mensagem(timeout=5):
            for _ in range(10):
                if nav.compositor_aberto():
                    return "compositor"
                time.sleep(0.5)
        return "falha"

    def _contato_respondeu_voyager(self, vanity: str) -> bool:
        """True se ha mensagem recebida (isSelf == False) na conversa."""
        if self.voyager is None:
            return False
        try:
            convs = self.voyager.get_messaging_inbox_conversations(vanity) or []
            itens = convs.get("results") if isinstance(convs, dict) else convs
            for conv in (itens or []):
                urn = conv.get("urn") if isinstance(conv, dict) else None
                if not urn:
                    continue
                msgs = self.voyager.get_messages(urn) or []
                itens_m = msgs.get("results") if isinstance(msgs, dict) else msgs
                for m in (itens_m or []):
                    if not isinstance(m, dict):
                        continue
                    # : a lib devolve {sender: {isSelf}} —
                    # a versao antiga lia isSelf no topo da mensagem
                    # (sempre None) e nunca detectava a resposta.
                    sender = m.get("sender")
                    if isinstance(sender, dict) and sender.get("isSelf") is False:
                        return True
                    if m.get("isSelf") is False:  # formato antigo
                        return True
        except Exception:
            pass
        return False

    def _enviar_texto(self, perfil: dict, texto: str,
                      imagem: str | None = None) -> str:
        """Envia o texto (e, se pedida, uma imagem) no compositor ja
aberto. Retorna 'enviada'/'falha'. Alem de texto, da para
mandar imagem — a imagem vai pelo <input type=file> do
compositor (ver ShadowDomNavigator.anexar_arquivo) antes de
clicar Enviar; com texto vazio e so imagem, o envio e so da
imagem."""
        nav = ShadowDomNavigator(self.driver)
        caixa = None
        try:
            from selenium.webdriver.common.by import By
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.support.ui import WebDriverWait
            caixa = WebDriverWait(self.driver, 8).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "div[role='textbox']")))
        except Exception:
            try:
                from selenium.webdriver.common.by import By
                caixa = self.driver.find_element(
                    By.CSS_SELECTOR, "div.msg-form__contenteditable")
            except Exception:
                return "falha: caixa de texto não encontrada"
        texto_final = (texto or "").replace(
            "{Nome}", primeiro_nome_limpo(perfil.get("nome")))
        if texto_final.strip():
            if not nav.inserir_texto_multiline(caixa, texto_final):
                return "falha: não foi possível inserir o texto"
            time.sleep(0.8)
        if imagem:
            if not nav.anexar_arquivo(imagem):
                return "falha: não consegui anexar a imagem"
            # A pre-visualizacao da imagem demora um pouco a subir.
            time.sleep(2)
        # Botao de envio do overlay :
        # button.msg-form__send-button. O click_by_text generico
        # pegava o PRIMEIRO 'Enviar' da pagina — o link 'Enviar
        # mensagem' do perfil atras do overlay — em vez do botao.
        if not nav.click_send_button(timeout=5) and \
           not nav.click_by_text("Enviar", exact=True, timeout=5):
            return "falha: botão Enviar não encontrado"
        time.sleep(1.0)
        # Confirmacao: caixa esvaziada OU trecho no historico. Com
        # imagem, a caixa ja comeca vazia — ai so vale o historico
        # (senao, um envio de imagem que falhou pareceria ok).
        try:
            restante = (caixa.get_attribute("innerText") or "").strip()
        except Exception:
            restante = ""
        if imagem:
            if nav.contar_mensagens_historico() >= 1:
                return "enviada"
            return "falha: envio não confirmado no histórico"
        if restante == "" or nav.contar_mensagens_historico() >= 1:
            return "enviada"
        return "falha: envio não confirmado no histórico"

    def _fechar_chat(self):
        nav = ShadowDomNavigator(self.driver)
        # Botao de fechar do header do chat (fallback silencioso).
        try:
            from selenium.webdriver.common.by import By
            self.driver.find_element(By.CSS_SELECTOR, "header button").click()
        except Exception:
            pass

    # ---- 1a mensagem ------------------------------------------------------
    def enviar_mensagem_new_conexoes(self) -> dict:
        if self.driver is None:
            print("Driver Selenium não inicializado.")
            return {"enviadas": 0, "bloqueadas": 0}

        # o envio nao exclui mais ninguem por nome; so empresa e
        # URL contam (o convite ja checa isso em passa_no_filtro).
        alvos = self.db.listar_perfis(
            "status_conexao = 'Conectado' AND conexao_nova = 1")
        if not alvos:
            print("Nenhuma conexão nova para contatar no momento.")
            return {"enviadas": 0, "bloqueadas": 0}
        print(f"Conexões novas para contatar: {len(alvos)}")
        enviadas = bloqueadas = 0
        for i, perfil in enumerate(alvos, 1):
            if not self.rate_limiter.registrar("sendmenssage:primeira", perfil["url"]):
                print("Rate limit atingido: 100 ações / 24h.")
                break
            print(f"\n{i}/{len(alvos)}: {perfil.get('nome')}")
            try:
                self.driver.get(perfil["url"])
                time.sleep(2)
                estado = self._abrir_compositor(perfil)
                if estado != "compositor":
                    print("   Não foi possível abrir o compositor.")
                    continue
                # 1a mensagem: se ja ha historico, nao manda (vira
                # Bloqueado). Antes essa checagem vivia dentro de
                # _abrir_compositor (retorno 'historico'); agora ela
                # e explicita aqui, porque o reforco e o Inbox PODEM
                # mandar para quem ja tem conversa.
                nav = ShadowDomNavigator(self.driver)
                if nav.contar_mensagens_historico() >= 1:
                    self.db.upsert_perfil(perfil.get("nome") or "", perfil["url"],
                                          status_conexao="Bloqueado")
                    bloqueadas += 1
                    print("   Histórico anterior detectado -> Bloqueado.")
                    continue
                resultado = self._enviar_texto(perfil, self.texto_base)
                if resultado == "enviada":
                    hoje = datetime.now().strftime(FORMATO_DATA)
                    self.db.upsert_perfil(perfil.get("nome") or "", perfil["url"],
                                          status_conexao="Mensagem enviada")
                    perfil_id = self.db.listar_perfis(
                        "url = ?", (perfil["url"],))[0]["id"]
                    self.db.registrar_mensagem(perfil_id, "primeira", self.texto_base)
                    # data do ultimo contato via data_atualizacao nao basta;
                    # grava em motivo_erro? nao — usa mensagens_enviadas.
                    enviadas += 1
                    print("   Mensagem enviada!")
                else:
                    print(f"   {resultado}")
            except Exception as e:
                print(f"   Erro: {str(e)[:80]}")
            finally:
                self._fechar_chat()
            time.sleep(2)
        print(f"\nProcesso concluído! {enviadas} enviadas, {bloqueadas} bloqueadas.")
        return {"enviadas": enviadas, "bloqueadas": bloqueadas}

    # ---- reforco ------------------------------------------------------------
    def enviar_mensagem_conexoes(self, dias: int | None = None) -> dict:
        """Follow-up para 'Mensagem enviada' ha >= dias dias ."""
        dias = dias if dias is not None else self.dias_reforco
        if self.driver is None:
            print("Driver Selenium não inicializado.")
            return {"enviadas": 0, "bloqueadas": 0}
        alvos = []
        for p in self.db.listar_perfis("status_conexao = 'Mensagem enviada'"):
            # Ultimo contato = data da mensagem registrada (ou atualizacao).
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT MAX(data_envio) d FROM mensagens_enviadas "
                    "WHERE perfil_id = ? AND tipo_mensagem = 'primeira'",
                    (p["id"],)).fetchone()
            data_ref = (row["d"][:10] if row and row["d"] else None)
            dias_desde = None
            if data_ref:
                try:
                    dias_desde = (datetime.now()
                                  - datetime.fromisoformat(data_ref)).days
                except ValueError:
                    dias_desde = None
            if dias_desde is None:
                dias_desde = self._dias_desde(
                    p.get("data_atualizacao", "")[:10]) or 999
            if dias_desde is not None and dias_desde >= dias:
                alvos.append(p)
        if not alvos:
            print(f"Nenhuma conexão para recontatar (reforço de {dias} dias).")
            return {"enviadas": 0, "bloqueadas": 0}
        print(f"Conexões para recontatar (reforço de {dias} dias): {len(alvos)}")
        enviadas = bloqueadas = 0
        for i, perfil in enumerate(alvos, 1):
            # identifier = publicIdentifier (o que vem depois de /in/),
            # limpo de query/parametros — ver VoyagerClient.extrair_vanity.
            vanity = VoyagerClient.extrair_vanity(
                perfil.get("vanity_name") or perfil["url"])
            if self._contato_respondeu_voyager(vanity):
                self.db.upsert_perfil(perfil.get("nome") or "", perfil["url"],
                                      status_conexao="Bloqueado")
                bloqueadas += 1
                print(f"{perfil.get('nome')}: já respondeu -> Bloqueado.")
                continue
            if not self.rate_limiter.registrar("sendmenssage:reforco", perfil["url"]):
                print("Rate limit atingido: 100 ações / 24h.")
                break
            try:
                self.driver.get(perfil["url"])
                time.sleep(2)
                # : o clique antigo (click_button_aria) nao
                # achava o link <a> de 'Enviar mensagem' e o `continue`
                # era SILENCIOSO — o log mostrava '1 para recontatar'
                # e '0 enviadas' sem dizer por que. Agora usa o
                # _abrir_compositor corrigido e avisa quando falha.
                if self._abrir_compositor(perfil) != "compositor":
                    print(f"   {perfil.get('nome')}: não consegui abrir o compositor de mensagem no perfil.")
                    continue
                nav = ShadowDomNavigator(self.driver)
                # DOM 0.3v: clearfix[2] => ja houve troca/resposta.
                if nav.contar_mensagens_historico() >= 2:
                    self.db.upsert_perfil(perfil.get("nome") or "", perfil["url"],
                                          status_conexao="Bloqueado")
                    bloqueadas += 1
                    print(f"{perfil.get('nome')}: resposta no histórico -> Bloqueado.")
                    continue
                resultado = self._enviar_texto(perfil, self.texto_reforco)
                if resultado == "enviada":
                    self.db.registrar_mensagem(perfil["id"], "follow_up",
                                               self.texto_reforco)
                    enviadas += 1
                    print(f"{perfil.get('nome')}: reforço enviado!")
                else:
                    print(f"   {resultado}")
            except Exception as e:
                print(f"   Erro: {str(e)[:80]}")
            finally:
                self._fechar_chat()
            time.sleep(2)
        print(f"\nReforço concluído! {enviadas} enviadas, {bloqueadas} bloqueadas.")
        return {"enviadas": enviadas, "bloqueadas": bloqueadas}

    # ---- ja conversei (broadcast) -----------------------------------------
    def enviar_mensagem_ja_conversados(self, texto: str,
                                       imagem: str | None = None) -> dict:
        """: mandar uma mensagem
(e, se pedida, uma imagem) para TODOS com quem ela ja
conversou — status 'Mensagem enviada', sem filtro de dias
(diferente do reforco, que so pega quem recebeu ha >= N
dias). Quem ja respondeu vira Bloqueado e nao recebe de novo,
igual ao reforco."""
        if self.driver is None:
            print("Driver Selenium não inicializado.")
            return {"enviadas": 0, "bloqueadas": 0}
        alvos = self.db.listar_perfis("status_conexao = 'Mensagem enviada'")
        if not alvos:
            print("Ninguém para recontatar — nenhuma conversa anterior no banco.")
            return {"enviadas": 0, "bloqueadas": 0}
        print(f"Enviando para todos que já conversaram: {len(alvos)}")
        enviadas = bloqueadas = 0
        for i, perfil in enumerate(alvos, 1):
            vanity = VoyagerClient.extrair_vanity(
                perfil.get("vanity_name") or perfil["url"])
            if self._contato_respondeu_voyager(vanity):
                self.db.upsert_perfil(perfil.get("nome") or "", perfil["url"],
                                      status_conexao="Bloqueado")
                bloqueadas += 1
                print(f"{perfil.get('nome')}: já respondeu -> Bloqueado.")
                continue
            if not self.rate_limiter.registrar("sendmenssage:conversados",
                                               perfil["url"]):
                print("Rate limit atingido: 100 ações / 24h.")
                break
            try:
                self.driver.get(perfil["url"])
                time.sleep(2)
                if self._abrir_compositor(perfil) != "compositor":
                    print(f"   {perfil.get('nome')}: não consegui abrir o compositor de mensagem no perfil.")
                    continue
                nav = ShadowDomNavigator(self.driver)
                if nav.contar_mensagens_historico() >= 2:
                    self.db.upsert_perfil(perfil.get("nome") or "", perfil["url"],
                                          status_conexao="Bloqueado")
                    bloqueadas += 1
                    print(f"{perfil.get('nome')}: resposta no histórico -> Bloqueado.")
                    continue
                resultado = self._enviar_texto(perfil, texto, imagem=imagem)
                if resultado == "enviada":
                    self.db.registrar_mensagem(perfil["id"], "follow_up", texto)
                    enviadas += 1
                    print(f"{perfil.get('nome')}: mensagem enviada!")
                else:
                    print(f"   {resultado}")
            except Exception as e:
                print(f"   Erro: {str(e)[:80]}")
            finally:
                self._fechar_chat()
            time.sleep(2)
        print(f"\nEnvio concluído! {enviadas} enviadas, {bloqueadas} bloqueadas.")
        return {"enviadas": enviadas, "bloqueadas": bloqueadas}
