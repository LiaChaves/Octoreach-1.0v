"""Funcionarios de empresa — Voyager (preferencial) + fallback Shadow Root.
Validacao de URL da 0.3v, preservada integralmente ( 4.4/5.4):
remover /about/, /posts/?feedView=all/, /posts/?feedView=all, /jobs/
e garantir sufixo /people/ SEM gerar barra dupla //people/.
(Bug 0.3v: url + '/people/' sem rstrip gerava //people/.)
Modo preferencial (Voyager): slug -> getCompanyEntityId(slug) ->
searchCompanyPeople({companyId, includePrivateProfiles: false})
paginando o offset pelo rawCount retornado, para nao parar antes do
fim quando houver perfis privados. So perfis publicos /in/.
Modo fallback (Selenium + Shadow Root): driver.get(url /people/)
+ ShadowDomNavigator filtrando estritamente a[href*='/in/'].
(Bug B11 da 0.3v: salvava outros links de <li>.)
Gravacao: empresas, empresa_funcionarios, perfis_coletados
(origem='empresa')."""
from __future__ import annotations

import time

from config import normalizar_url_perfil
from database import Database, RateLimiter
from shadow_dom_utils import ShadowDomNavigator
from voyager_client import VoyagerClient


def _filtro_urls_bloqueadas(db):
    """FiltrarPerfis NOVO a cada chamada : a lista de
URLs bloqueadas e lida do disco na hora. Um cache por id(db)
ficava velho na mesma sessao do app — se bloqueasse
uma URL na janela de Filtros e capturasse funcionarios depois,
o cache antigo nao via a URL nova. O custo e so reler um JSON
pequeno, uma vez por captura (quem chama guarda numa variavel
local e reusa dentro da mesma captura)."""
    from FilterProfile import FiltrarPerfis
    return FiltrarPerfis(db=db)


def limpar_url_empresa(url: str) -> str:
    """Limpeza exata da 0.3v + correcao da barra dupla.
: a versao original tambem tirava o /home/
do fim da URL (ex.: /company/devstarx/home/ -> /company/devstarx/
-> /people/). Sem isso, a URL virava .../home/people/ — pagina
que nao existe — e a captura voltava vazia."""
    url = (url or "").strip()
    for fragmento in ("/about/", "/posts/?feedView=all/",
                      "/posts/?feedView=all", "/jobs/",
                      "/home/", "/home"):
        url = url.replace(fragmento, "")
    url = url.rstrip("/")
    if url.endswith("/people"):
        return url + "/"
    return url + "/people/"


def extrair_slug(url_empresa_limpa: str) -> str:
    partes = [p for p in url_empresa_limpa.split("/") if p]
    # .../company/<slug>/people/ -> slug e o segmento apos 'company'
    if "company" in partes:
        i = partes.index("company")
        if i + 1 < len(partes):
            return partes[i + 1]
    return partes[-2] if len(partes) >= 2 else (partes[-1] if partes else "")


class CapturarFuncionariosEmpresas:
    def __init__(self, driver=None, db: Database | None = None,
                 rate_limiter: RateLimiter | None = None,
                 voyager=None):
        self.driver = driver
        self.db = db or Database()
        self.rate_limiter = rate_limiter or RateLimiter(self.db)
        self.voyager = voyager  # VoyagerClient ou None (fallback Selenium)
        self.url_empresa: str | None = None
        self.slug: str | None = None

    def _obter_url_empresa(self, url=None) -> str:
        if url:
            return limpar_url_empresa(url)
        return limpar_url_empresa(
            input("Cole a URL da empresa do LinkedIn: ").strip())

    def acessar_empresa(self, url=None) -> bool:
        self.url_empresa = self._obter_url_empresa(url)
        self.slug = extrair_slug(self.url_empresa)
        if self.voyager is not None:
            return True  # Voyager nao precisa navegar
        if self.driver is None:
            raise RuntimeError("Driver Selenium não inicializado.")
        if not self.rate_limiter.registrar("getbusiness:acessar", self.url_empresa):
            print("Rate limit atingido: 100 ações / 24h.")
            return False
        try:
            self.driver.get(self.url_empresa)
            time.sleep(5)
            return True
        except Exception as e:
            print(f"Erro ao acessar empresa: {e}")
            return False

    def capturar_nome(self) -> str:
        if self.driver is None:
            return self.slug or "Empresa_Desconhecida"
        try:
            from selenium.webdriver.common.by import By
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.support.ui import WebDriverWait
            el = WebDriverWait(self.driver, 10).until(
                EC.presence_of_element_located(
                    (By.XPATH, "//h1[contains(@class,'org-top-card-summary__title')]")))
            return el.text.strip() or (self.slug or "Empresa_Desconhecida")
        except Exception:
            return self.slug or "Empresa_Desconhecida"

    # ---- Voyager --------------------------------------------------------
    def _capturar_voyager(self) -> list[dict]:
        company_id = self.voyager.get_company_entity_id(self.slug)
        if isinstance(company_id, dict):
            company_id = company_id.get("companyId") or company_id.get("id")
        empresa_id = self.db.upsert_empresa(
            self.slug, nome=self.capturar_nome() if self.driver else self.slug,
            url=self.url_empresa or "", company_id=str(company_id or ""))
        perfis, offset, limit = [], 0, 25
        filtro = _filtro_urls_bloqueadas(self.db)
        while True:
            pagina = self.voyager.search_company_people(
                company_id, offset=offset, limit=limit,
                include_private_profiles=False) or {}
            resultados = pagina.get("results") or []
            bruto = pagina.get("rawCount")
            if isinstance(pagina, list):
                resultados, bruto = pagina, len(pagina)
            if not resultados:
                break
            for item in resultados:
                vanity = VoyagerClient.extrair_vanity(item)
                nome = item.get("name") or item.get("fullName") or ""
                headline = item.get("headline") or ""
                if not vanity:
                    continue
                url = normalizar_url_perfil(f"https://www.linkedin.com/in/{vanity}/")
                # : igual aos curtidores — URL bloqueada ja
                # nasce excluida (ver GetLikers).
                campos = {"origem": "empresa",
                          "status_conexao": "Não realizado",
                          "headline": headline, "vanity_name": vanity}
                if filtro.url_bloqueada(url):
                    campos["excluido"] = 1
                pid = self.db.upsert_perfil(nome, url, **campos)
                self.db.vincular_funcionario(empresa_id, pid)
                perfis.append({"Nome": nome, "URL": url, "HeadLine": headline})
            # Avanca pelo rawCount (nao pelo n. filtrado) para nao parar
            # antes do fim quando ha perfis privados na pagina.
            avancar = bruto if isinstance(bruto, int) and bruto > 0 else len(resultados)
            offset += avancar
            if len(resultados) < limit:
                break
        return perfis

    # ---- Fallback Selenium ----------------------------------------------
    def _capturar_selenium(self) -> list[dict]:
        nome_empresa = self.capturar_nome()
        empresa_id = self.db.upsert_empresa(
            self.slug or nome_empresa, nome=nome_empresa,
            url=self.url_empresa or "")
        nav = ShadowDomNavigator(self.driver)
        # : na /people/ o scroll nao rolava e nao
        # capturava nada — a leitura de cards restrita ao container
        # rolado nao achava a lista desta pagina. Volta
        # a ler os cards do documento inteiro, como a versao anterior
        # que funcionava (na /people/ nao ha modal: nada de fora
        # entra na conta).
        nav.usar_container = False
        filtro = _filtro_urls_bloqueadas(self.db)
        nav.scroll_to_bottom(max_scrolls=40)
        time.sleep(1)
        # Se a pagina for o muro de login (sessao expirada no Chrome),
        # nao ha lista para rolar — avisa em vez de devolver 0 seco.
        try:
            url_atual = (self.driver.current_url or "").lower()
        except Exception:
            url_atual = ""
        if "login" in url_atual or "checkpoint" in url_atual:
            print("Aviso: O Chrome não está logado no LinkedIn (a página "
                  "abriu o login). Faça login no Chrome do app e "
                  "tente de novo.")
            return []
        perfis, vistos = [], set()
        for card in nav.get_cards():
            url = normalizar_url_perfil(card.get("url", ""))
            nome = (card.get("nome") or "").strip()
            if not url or "/in/" not in url or url in vistos or not nome:
                continue
            vistos.add(url)
            headline = (card.get("headline") or "").strip()
            campos = {"origem": "empresa", "status_conexao": "Não realizado",
                      "headline": headline,
                      "vanity_name": VoyagerClient.extrair_vanity(url)}
            if filtro.url_bloqueada(url):
                campos["excluido"] = 1
            pid = self.db.upsert_perfil(nome, url, **campos)
            self.db.vincular_funcionario(empresa_id, pid)
            perfis.append({"Nome": nome, "URL": url, "HeadLine": headline})
        return perfis

    def capturar_funcionarios(self) -> list[dict]:
        print("Iniciando captura de funcionários...")
        try:
            if self.voyager is not None:
                perfis = self._capturar_voyager()
                # Voyager com 0 resultados nao e "sucesso": cai para o
                # Selenium em vez de terminar com "Total: 0 perfis".
                if not perfis:
                    print("Aviso: Voyager devolveu 0 funcionários — "
                          "tentando fallback Selenium...")
                    perfis = self._capturar_selenium()
            else:
                perfis = self._capturar_selenium()
        except Exception as e:
            # 302 = sessao expirada: o fallback Selenium roda com o
            # Chrome (que tem a sessao do navegador), e o cliente
            # Voyager morto e descartado na proxima operacao.
            from voyager_client import VoyagerAuthError
            if isinstance(e, VoyagerAuthError):
                print("Voyager falhou — sessão expirada (302); "
                      "tentando fallback Selenium...")
            else:
                print(f"Voyager falhou ({e}); tentando fallback Selenium...")
            if self.driver is None:
                return []
            if not self.url_empresa:
                return []
            # : o fallback tambem pode falhar (Chrome morto,
            # pagina de login) — antes, a excecao subia, matava a
            # operacao e deixava o app num estado que so o restart
            # resolvia. Agora devolve [] com o motivo, e o app segue
            # funcionando (o proximo _obter_driver abre outro Chrome).
            try:
                self.driver.get(self.url_empresa)
                time.sleep(3)
                perfis = self._capturar_selenium()
            except Exception as e2:
                print(f"Fallback Selenium também falhou: {e2}")
                return []
        print(f"\nCaptura concluída! Total: {len(perfis)} perfis (SQLite).")
        return perfis
