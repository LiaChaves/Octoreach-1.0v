"""Curtidores de post — Selenium + Bypass Shadow Root ( 4.3/5.3).
API Voyager NAO cobre curtidores: permanece 100% Selenium + Shadow DOM.
Preservado da 0.3v: prefixo http(s):// na URL, driver.get(url),
clique no botao de contagem de reacoes, total -> ceil(total/8) scrolls,
"Exibir mais resultados". Corrigido: XPath rigido /html/body/div[4]...
trocado por ShadowDomNavigator; coleta via get_card_info (texto + a[href*='/in/']
dentro do Shadow DOM de cada <li>); gravacao no SQLite
(origem='curtidor', status='Não realizado') — nao mais CSV fragmentado.
CSV so sai sob demanda, pela VIEW (database.exportar_view_para_csv)."""
from __future__ import annotations

import math
import re
import time

from config import normalizar_url_perfil
from database import Database, RateLimiter
from shadow_dom_utils import ShadowDomNavigator
from voyager_client import VoyagerClient


def normalizar_url_publicacao(url: str) -> str:
    """0.3v: garante prefixo http:// ou https://."""
    url = (url or "").strip()
    if url and not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def extrair_activity_id(url: str) -> str:
    """ID numerico da atividade de uma URL de post: /feed/update/
urn:li:activity:7449400321992216576/ ou /posts/...-activity-
7449400321992216576-.... se nao for URL de post."""
    url = url or ""
    m = re.search(r"urn:li:activity:(\d+)", url)
    if m:
        return m.group(1)
    m = re.search(r"activity-(\d+)", url)
    return m.group(1) if m else ""


JS_CLICAR_REACOES_DO_POST = """
(function(){
  var id = arguments[0];
  var el = document.querySelector('[data-urn*="urn:li:activity:' + id + '"]');
  if (!el) return 'sem-post';
  var alvo = el;
  for (var i = 0; i < 6 && alvo; i++) {
    var btn = alvo.querySelector('button.social-details-social-counts__count-value');
    if (btn) { btn.click(); return 'ok'; }
    alvo = alvo.parentElement;
  }
  return 'sem-botao';
})()
"""


def extrair_total_reacoes(texto: str) -> int:
    """Total de reacoes escrito no modal de Reacoes . O cabecalho do modal
diz 'Todas as 11' (ou '11 reações'); aceita tambem '1.342
reações' e o texto do botao de contagem. 0 se nao achou nada."""
    texto = texto or ""
    for padrao in (r"Todas as\s+([\d.,]+)",
                   r"([\d.,]+)\s*rea[cç][aãõ]es?",
                   r"([\d.,]+)\s*reactions?",
                   r"([\d.,]+)\s*curtidas?"):
        m = re.search(padrao, texto, flags=re.IGNORECASE)
        if m:
            try:
                return int(m.group(1).replace(".", "").replace(",", ""))
            except ValueError:
                continue
    return 0


class CapturarCurtidores:
    def __init__(self, driver=None, db: Database | None = None,
                 rate_limiter: RateLimiter | None = None):
        self.driver = driver
        self.db = db or Database()
        self.rate_limiter = rate_limiter or RateLimiter(self.db)
        self.url_publicacao: str | None = None

    # Compat 0.3v: _obter_url_publicacao(url) devolve a URL normalizada.
    def _obter_url_publicacao(self, url=None) -> str:
        if url:
            return normalizar_url_publicacao(url)
        url_input = input("Cole a URL da publicação do LinkedIn: ").strip()
        return normalizar_url_publicacao(url_input)

    def acessar_publicacao(self, url=None) -> bool:
        if self.driver is None:
            raise RuntimeError("Driver Selenium não inicializado (use Main.py).")
        self.url_publicacao = self._obter_url_publicacao(url)
        if not self.rate_limiter.registrar("getlikers:acessar", self.url_publicacao):
            print("Rate limit atingido: 100 ações / 24h.")
            return False
        try:
            print(f"\nAcessando publicação: {self.url_publicacao}")
            self.driver.get(self.url_publicacao)
            time.sleep(5)
            return True
        except Exception as e:
            print(f"Erro ao acessar publicação: {e}")
            return False

    def _total_likes(self) -> int:
        nav = ShadowDomNavigator(self.driver)
        # ( — post feed/update): na URL
        # /feed/update/urn:li:activity:ID/ o LinkedIn abre o FEED,
        # com varios posts na pagina — o clique generico no botao de
        # reacoes pegava o PRIMEIRO post da pagina, nao o dela (as
        # vezes o modal nem abria para o post certo e a captura vinha
        # vazia ou com gente do feed). Agora procura o post certo
        # pelo URN da atividade e clica no botao DELE.
        clicou = False
        activity_id = extrair_activity_id(self.url_publicacao)
        if activity_id:
            try:
                resultado = self.driver.execute_script(
                    JS_CLICAR_REACOES_DO_POST, activity_id)
                clicou = resultado == "ok"
                if resultado == "sem-post":
                    print("Aviso: Não achei o post na página pelo URN da "
                          "atividade — tentando o botão de reações geral.")
                elif resultado == "sem-botao":
                    print("Aviso: Achei o post, mas não achei o botão de "
                          "reações dele — tentando o botão geral.")
            except Exception:
                pass
        if not clicou:
            # Botao de contagem de reacoes (classe 0.3v, buscada em profundidade).
            try:
                from selenium.webdriver.common.by import By
                from selenium.webdriver.support import expected_conditions as EC
                from selenium.webdriver.support.ui import WebDriverWait
                WebDriverWait(self.driver, 30).until(EC.element_to_be_clickable(
                    (By.CSS_SELECTOR,
                     "button.social-details-social-counts__count-value"))).click()
                clicou = True
            except Exception:
                # Fallback: clicar via travessia profunda no botao de reacoes.
                clicou = nav.click_by_text("reações", exact=False, timeout=5)
        if not clicou:
            print("Não achei o botão de reações nesta publicação — "
                  "confira no Chrome se o post abriu e se ele tem "
                  "reações. Sem o modal, não dá para capturar.")
            return 0
        time.sleep(2)
        # 1) O total esta no cabecalho do proprio modal ("Todas as
        # 11") — e a fonte mais confiavel ( : o leitor
        # antigo, do span da pagina, voltou 0 e a captura trouxe 24
        # num post com 11).
        try:
            # (3a parte): o modal e <dialog> nativo sem
            # role="dialog" (print dela) — com '[role="dialog"]' o
            # texto vinha vazio e o total ficava "não lido".
            texto_modal = self.driver.execute_script(
                "const d=document.querySelector('dialog, [role=\"dialog\"], [data-testid=\"dialog\"]');"
                "return d ? (d.innerText||'') : '';")
            total = extrair_total_reacoes(texto_modal or "")
            if total > 0:
                return total
        except Exception:
            pass
        # 2) Fallback: o span de contagem da pagina do post.
        texto = ""
        try:
            span = self.driver.execute_script(
                "const r=[]; document.querySelectorAll"
                "('.social-details-social-counts__reactions-count').forEach(e=>r.push(e.innerText));"
                "return r.join(' ');")
            texto = span or ""
        except Exception:
            texto = ""
        return extrair_total_reacoes(texto or "")

    def capturar_curtidores(self) -> list[dict]:
        """Retorna a lista coletada e grava no SQLite."""
        if self.driver is None:
            raise RuntimeError("Driver Selenium não inicializado.")
        print("Iniciando captura de curtidores...")
        nav = ShadowDomNavigator(self.driver)
        # (3a parte — o post com 11 curtidores trouxe 24
        # DE NOVO, com scroll no fundo): o scroll com preferencia por
        # dialogo nao rolava o modal porque o seletor '[role="dialog"]'
        # nunca casava — o modal do LinkedIn e um <dialog> nativo sem
        # esse atributo (prova nos prints dela: <dialog
        # data-testid="dialog"> com a lista em
        # div[data-testid="lazy-column"]). Com o seletor corrigido
        # (JS_SCROLLABLE/get_cards/_total_likes), o scroll volta a
        # preferir o dialogo: rola a lazy-column DENTRO do modal, os
        # cards vem SO de dentro dele (somente_dialogo=True) e o total
        # lido do cabecalho ("Todas as 11/13") e o ALVO: a captura
        # para nele (se 100 curtiram, extrai 100; se 11, extrai 11).
        # O scroll geral continua valendo para Funcionarios e
        # Conexoes, que nao tem modal — la nada muda.
        nav.preferir_dialogo = True
        nav.usar_container = False
        nav.somente_dialogo = True
        total_likes = self._total_likes()
        # O teto e folgado porque o proprio scroll para sozinho quando
        # nada cresce por 3 voltas; o teto antigo (total/8) cortava a
        # lista quando o total vinha errado.
        max_tentativas = max(math.ceil(total_likes / 8) if total_likes > 0 else 0, 60)
        print(f"Total de reações: {total_likes or 'não lido'} — "
              f"rolando o modal até o fim (máx. {max_tentativas} voltas)...")
        # : o
        # modal carrega os curtidores em levas e o scroll parava cedo
        # (3 voltas sem crescimento) antes da ultima leva chegar.
        # Pausa maior por volta (1s) para a leva carregar antes de
        # decidir que acabou; o teto continua sendo o total do modal.
        feitos = nav.scroll_to_bottom(max_scrolls=max_tentativas, pausa=1.0)
        print(f"Scroll concluído: {feitos} voltas.")
        time.sleep(1)
        perfis = []
        vistos = set()
        for card in nav.get_cards():
            url = normalizar_url_perfil(card.get("url", ""))
            nome = (card.get("nome") or "").strip()
            if not url or "/in/" not in url or url in vistos or not nome:
                continue
            vistos.add(url)
            perfis.append({"Nome": nome, "URL": url,
                           "HeadLine": (card.get("headline") or "").strip()})
        # Trava de seguranca: o modal diz quantas reacoes existem —
        # nunca salva mais que isso (se veio gente a mais, e do feed).
        if total_likes > 0 and len(perfis) > total_likes:
            print(f"\u26a0\ufe0f O post tem {total_likes} reações e a captura "
                  f"trouxe {len(perfis)} perfis — cortando para os "
                  f"{total_likes} do modal (o resto era gente do feed).")
            perfis = perfis[:total_likes]
        # : se a URL esta na lista de
        # bloqueadas, o perfil ja nasce excluido=1 — a mesma pessoa
        # curtindo outro post nao volta para a lista, sem precisar
        # refiltrar. So passa excluido=1 quando bloqueado (passar 0
        # apagaria a exclusao que o filtro ja marcou por empresa/nome).
        from FilterProfile import FiltrarPerfis
        filtro = FiltrarPerfis(db=self.db)
        for p in perfis:
            campos = {"origem": "curtidor",
                      "status_conexao": "Não realizado",
                      "headline": p.get("HeadLine", ""),
                      "vanity_name": VoyagerClient.extrair_vanity(p["URL"])}
            if filtro.url_bloqueada(p["URL"]):
                campos["excluido"] = 1
            self.db.upsert_perfil(p["Nome"], p["URL"], **campos)
        print(f"\nCaptura concluída! Total: {len(perfis)} perfis (SQLite).")
        return perfis
