"""OctoReach — Main.py corrigido .
Design 0.3v preservado: ctk dark + fundo #E3F2FD, paleta em config.CORES,
botoes corner_radius=15, Helvetica 14 bold, height=30, cabecalho
"OctoReach" 32 bold / "Bem-vinda à OctoReach" 16.
Correcoes principais em relacao a 0.3v/0.5v:
- Sem pasta LinkedInData (nada criado/verificado alem do SQLite e config).
- Sem pandas/numpy: tudo no SQLite; CSV so sob demanda (VIEW).
- Barra superior: cota persistente X/100 acoes (24h) + status da sessao.
- FirstLogin (cookies) obrigatorio antes de qualquer operacao Voyager.
- UrlInputWindow e aberta na THREAD PRINCIPAL (0.3v a abria dentro da
thread de trabalho — Tkinter nao e thread-safe).
- Logs via queue.Queue: threads nunca chamam Tkinter diretamente.
- Imports pesados (selenium, Voyager, webdriver_manager) sob demanda:
a primeira tela aparece antes deles.
- --self-check: verifica banco/views/icone sem abrir a GUI.
- --noconsole: guarda _NullStream antes de importar customtkinter."""
import os
import queue
import sys
import threading
import time

# --- Hidden imports do PyInstaller ----------------------
# O .exe falhava em Captura Completa com
# "No module named 'selenium.webdriver.chrome.webdriver : o PyInstaller
# nao empacotava esse modulo (importado via selenium_stealth /
# selenium.webdriver), porque o .spec tinha hiddenimports=[] e o comando
# nao tinha --hidden-import. Estes imports explicitos fazem o
# PyInstaller enxerga-los na analise estatica. O try/except e so para
# rodar em codigo-fonte sem o Selenium instalado ainda.
try:
    import selenium.webdriver.chrome.webdriver  # noqa: F401
    import selenium.webdriver.chromium.webdriver  # noqa: F401
    import selenium.webdriver.remote.webdriver  # noqa: F401
    import selenium_stealth  # noqa: F401
    import webdriver_manager.chrome  # noqa: F401
except Exception:
    pass

# --- Guarda --noconsole (antes de qualquer import de GUI) -----------------
class _NullStream:
    def write(self, *a, **k):
        return 0

    def flush(self, *a, **k):
        pass

    def isatty(self):
        return False


if sys.stdout is None:
    sys.stdout = _NullStream()
if sys.stderr is None:
    sys.stderr = _NullStream()

# --- --self-check (antes dos imports pesados / GUI) ------------------------
from pathlib import Path  # noqa: E402 (usado pelas funcoes de self-check)


def _executar_self_check() -> tuple[bool, str]:
    """Verifica banco/views/icone (e, no .exe, o Selenium empacotado).
Retorna (ok, texto). O texto vai para o print, para o arquivo
self_check.txt ao lado do .exe e para uma janela — porque o .exe
e --noconsole: o print sozinho some ."""
    from pathlib import Path
    _root = Path(__file__).resolve().parent
    sys.path.insert(0, str(_root))
    from config import CORES  # noqa: E402
    from database import Database  # noqa: E402
    assert CORES["bg_gradient_light"] == "#E3F2FD"
    assert (_root / "icon.ico").exists(), "icon.ico ausente"
    _db = Database()
    assert _db.acoes_restantes() >= 0
    assert _db.buscar_view() is not None
    voyager = "VOYAGER_FALTA"
    try:
        from voyager_client import VoyagerClient  # noqa: E402
        voyager = ("VOYAGER_OK" if VoyagerClient.pacote_instalado()
                   else "VOYAGER_FALTA")
    except Exception:
        voyager = "VOYAGER_ERRO"
    # No .exe (sys.frozen), verifica tambem o que so aparece na hora
    # da captura: se o Selenium nao foi empacotado, o self-check
    # FALHA aqui, em vez de falhar so em Captura Completa com
    # "No module named 'selenium.webdriver.chrome.webdriver .
    if getattr(sys, "frozen", False):
        import selenium.webdriver.chrome.webdriver  # noqa: F401
        import selenium_stealth  # noqa: F401
        import webdriver_manager.chrome  # noqa: F401
        import OpenChrome  # noqa: F401
        import GetLikers, GetProfile, GetBusiness  # noqa: F401
        import FilterProfile, SendMenssage  # noqa: F401
        import Connection, ConnectionManager, FirstLogin  # noqa: F401
        import shadow_dom_utils, voyager_client  # noqa: F401
    return True, f"SELF_CHECK_OK | {voyager}"


def _registrar_self_check(texto: str) -> Path:
    """Grava o resultado do self-check num arquivo ao lado do .exe
(ou do projeto, quando rodado por python)."""
    from pathlib import Path
    if getattr(sys, "frozen", False):
        destino = Path(sys.executable).resolve().parent / "self_check.txt"
    else:
        destino = Path(__file__).resolve().parent / "self_check.txt"
    destino.write_text(texto + "\n", encoding="utf-8")
    return destino


if "--self-check" in sys.argv:
    try:
        _ok, _texto = _executar_self_check()
    except Exception as e:  # noqa: BLE001
        _ok, _texto = False, f"SELF_CHECK_FAIL: {e}"
    print(_texto)
    try:
        _arquivo = _registrar_self_check(_texto)
        print(f"Resultado gravado em: {_arquivo}")
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        # Sem console o print some: mostra o resultado numa janela.
        try:
            import tkinter as _tk
            from tkinter import messagebox as _mb
            _r = _tk.Tk()
            _r.withdraw()
            _mb.showinfo("OctoReach — self-check", _texto)
            _r.destroy()
        except Exception:
            pass
    sys.exit(0 if _ok else 1)

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from config import CORES, garantir_config_padrao, get_default_downloads_dir
from database import Database, RateLimiter

ctk.set_appearance_mode("dark")


class _QueueWriter:
    """sys.stdout thread-safe: escreve na fila; a GUI drena no after ."""

    def __init__(self, fila: queue.Queue):
        self.fila = fila

    def write(self, string):
        if string:
            self.fila.put(string)

    def flush(self):
        pass


class OctoReachApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.db = Database()
        self.rate_limiter = RateLimiter(self.db)
        self.driver = None
        self.navegador = None
        self.voyager = None
        self.login = None  # LoginNoLinkedin (lazy, evita importar requests cedo? nao — leve)
        from FirstLogin import LoginNoLinkedin
        self.login = LoginNoLinkedin()
        self.protocol("WM_DELETE_WINDOW", self.on_closing)
        from config import VERSAO
        self.title(f"OctoReach {VERSAO}")
        # Janela redimensionavel : antes era fixa 340x680
        # e nao cabia em monitor menor (1366x768, por ex.). Agora a
        # altura inicial respeita a tela e o usuario pode arrastar a
        # borda para diminuir/aumentar; minsize impede sumir botoes.
        largura = min(360, self.winfo_screenwidth() - 20)
        altura = min(680, self.winfo_screenheight() - 100)
        self.geometry(f"{largura}x{altura}")
        self.resizable(True, True)
        self.minsize(320, 420)
        self.colors = dict(CORES)
        self.operacao_em_andamento = False
        self.botoes_operacionais: dict = {}
        self.log_queue: queue.Queue = queue.Queue()
        garantir_config_padrao()
        self.configure(fg_color=self.colors["bg_gradient_light"])
        self.status_frame = None
        self.status_text = None
        self.barra_label = None
        self.show_dashboard()
        self.status_frame = ctk.CTkFrame(self)
        # fill="both" + expand: ao redimensionar a janela, a caixa de
        # Status cresce junto em vez de ficar com altura fixa.
        self.status_frame.pack(fill="both", expand=True, padx=10, pady=10,
                               side="bottom")
        ctk.CTkLabel(self.status_frame, text="Status:",
                     font=("Helvetica", 11, "bold")).pack(anchor="w")
        self.status_text = ctk.CTkTextbox(self.status_frame, height=100)
        self.status_text.pack(fill="both", expand=True, pady=5)
        sys.stdout = _QueueWriter(self.log_queue)
        sys.stderr = _QueueWriter(self.log_queue)
        self.after(100, self._drenar_logs)
        self._atualizar_barra()

    # ---- logs thread-safe -------------------------------------------------
    def _drenar_logs(self):
        try:
            while True:
                texto = self.log_queue.get_nowait()
                if self.status_text and self.status_text.winfo_exists():
                    self.status_text.insert("end", texto)
                    self.status_text.see("end")
        except queue.Empty:
            pass
        self.after(100, self._drenar_logs)

    def _atualizar_barra(self):
        # O limite de 100/24h vale SO para os links acessados pelo
        # Chrome (Selenium) — a Voyager nao tem mais limite do app

        restantes = self.rate_limiter.restantes()
        usados = 100 - restantes
        sessao = "Sessão ativa" if (self.login and self.login.autenticado) else "Aviso: Sem sessão"
        if self.barra_label and self.barra_label.winfo_exists():
            self.barra_label.configure(
                text=f"{usados}/100 ações Chrome (24h)  •  {sessao}")

    # ---- operacao unica ---------------------------------------------------
    def iniciar_operacao(self, nome):
        self.operacao_em_andamento = True
        print(f"Iniciando operação: {nome}")
        self.desabilitar_botoes_operacionais()

    def finalizar_operacao(self, nome):
        self.operacao_em_andamento = False
        print(f"Operação concluída: {nome}")
        self.habilitar_botoes_operacionais()
        self._atualizar_barra()

    def registrar_botao_operacional(self, nome, botao):
        self.botoes_operacionais[nome] = botao

    def desabilitar_botoes_operacionais(self):
        for botao in self.botoes_operacionais.values():
            if botao and botao.winfo_exists():
                try:
                    botao.configure(state="disabled",
                                    fg_color=self.colors["disabled_gray"],
                                    text_color=self.colors["disabled_text"])
                except Exception:
                    pass

    def habilitar_botoes_operacionais(self):
        for botao in self.botoes_operacionais.values():
            if botao and botao.winfo_exists():
                try:
                    botao.configure(state="normal",
                                    fg_color=self.colors["main_purple"],
                                    text_color=self.colors["text_color"])
                except Exception:
                    pass

    def clear_status(self):
        if self.status_text and self.status_text.winfo_exists():
            self.status_text.delete("1.0", "end")

    limpa_status = clear_status

    # ---- infra lazy --------------------------------------------------------
    def _obter_driver(self):
        """Abre o Chrome com o OpenChrome ORIGINAL (sem alteracoes).
Retorna o driver, ou False/None se nao abriu — o motivo sai
no Status pelo proprio OpenChrome ('Erro ao abrir LinkedIn')."""
        # Chrome morreu? ( : depois de um crash do Chrome, o
        # driver morto ficava guardado e TODA operacao falhava ate
        # reiniciar o .exe. Agora testa e abre outro, sozinho.)
        if self.driver:
            try:
                _ = self.driver.current_url
            except Exception:
                print("Aviso: O Chrome tinha morrido — abrindo de novo...")
                self.driver = None
                self.navegador = None
        if not self.driver:
            try:
                from OpenChrome import NavegadorLinkedInWindows
            except ModuleNotFoundError as e:
                print(f"Módulo do Selenium faltando: {e}")
                print("   Isso acontece no .exe quando o build nao incluiu "
                      "os hidden imports. Rebuild com o OctoReach.spec "
                      "atualizado (ou o build_dist.bat) e rode "
                      "'OctoReach.exe --self-check' para confirmar.")
                return None
            self.navegador = NavegadorLinkedInWindows()
            try:
                self.driver = self.navegador.abrir_linkedin()
            except ModuleNotFoundError as e:
                print(f"Módulo do Selenium faltando: {e}")
                print("   Rebuild com o OctoReach.spec atualizado "
                      "(hiddenimports) e confirme com --self-check.")
                return None
            if not self.driver:
                print("Chrome não abriu — operação cancelada. "
                      "Veja o motivo acima, no Status.")
        return self.driver

    def _iniciar_voyager(self, cookies, atualizar_barra: bool = True):
        """Tenta subir a Voyager com estes cookies. Retorna
(voyager_ou_None, motivo): motivo e 'ok', 'sem_cookies',
'auth' (302/401 — sessao expirada) ou 'outro' (Node/pacote).
Nao abre janela nenhuma — pode rodar na thread de trabalho."""
        from voyager_client import VoyagerClient, VoyagerAuthError
        if not cookies:
            return None, "sem_cookies"
        # (2a parte): junto com li_at/JSESSIONID, passa o
        # cookie COMPLETO lido do Chrome — a lib envia os cookies
        # congelados do autor e o LinkedIn devolve 302 mesmo com o
        # LinkedIn logado. O bridge troca o header pelo conjunto da
        # sessao real. O completo vem DA SESSAO (capturado junto com
        # os cookies, no instante da leitura); so se nao houver nada
        # guardado e que tenta ler o driver de novo — na 1a versao a
        # leitura tardia voltava None sem motivo e o bridge caia para
        # o minimo, que o LinkedIn rejeita com 302. Sem completo, o
        # motivo aparece no Status (nunca os valores).
        cookie_completo = getattr(self.login, "cookie_completo", None)
        motivo_cookie = "da_sessao" if cookie_completo else None
        if not cookie_completo:
            try:
                from FirstLogin import obter_cookie_completo_do_driver
                cookie_completo, motivo_cookie = \
                    obter_cookie_completo_do_driver(self.driver)
            except Exception as e:
                cookie_completo, motivo_cookie = None, type(e).__name__
        if not cookie_completo:
            print(f"Cookie completo indisponível ({motivo_cookie}) — "
                  "a Voyager vai tentar com o cookie mínimo.")
        try:
            self.voyager = VoyagerClient(
                cookies["li_at"], cookies["JSESSIONID"],
                rate_limiter=self.rate_limiter,
                cookie=cookie_completo)
            self.voyager.start()
            if atualizar_barra:
                self._atualizar_barra()
            return self.voyager, "ok"
        except VoyagerAuthError as e:
            # Sessao rejeitada (302): os cookies que entraram nao
            # foram aceitos pela API. Limpa a memoria para a proxima
            # tentativa ler os cookies FRESCOS do Chrome — antes, a
            # sessao morta ficava em memoria e tudo falhava ate
            # reiniciar o .exe. O '/voyager/api/me' no erro NAO e uma
            # pagina para abrir no navegador: e a checagem interna da
            # API (o proprio site do LinkedIn chama esse endereco para
            # carregar o seu perfil); abrir ele direto no navegador
            # sempre cai no login, porque e uma API, nao uma pagina.
            print(f"Aviso: O LinkedIn rejeitou a sessão da API "
                  f"(checagem /voyager/api/me): {e}")
            self.login.encerrar_sessao()
            try:
                if self.voyager is not None:
                    self.voyager.close()
            except Exception:
                pass
            self.voyager = None
            return None, "auth"
        except Exception as e:
            print(f"Não foi possível iniciar a Voyager: {e}")
            try:
                if self.voyager is not None:
                    self.voyager.close()
            except Exception:
                pass
            self.voyager = None
            return None, "outro"

    def _obter_voyager(self, solicitar: bool = False,
                       atualizar_barra: bool = True):
        """Devolve a Voyager ja iniciada, ou None.
Coleta de cookies 100% AUTOMATICA :
quem chama abre o Chrome antes (Capturar Perfis abre;
Funcionarios e Conexoes ja abriam) e os cookies sao lidos
dele. Sem cookies (ou sessao expirada): o app ESPERA o login
no Chrome que abriu (ate 3 min, lendo os cookies a cada 2s)
e tenta de novo sozinho — nada para colar, nada para clicar.
Se a sessao em memoria estiver vencida (302), descarta e tenta
com os cookies frescos do Chrome antes de desistir — antes,
desistia na hora e a tela so mostrava 'o scraping DOM antigo
foi descontinuado', sem nunca ter tentado ligar a API.
Pode rodar na thread de trabalho (nada de Tk aqui dentro)."""
        if self.voyager is not None:
            # Cliente morto (bridge morreu ou sessao 302/401):
            # descarta e tenta de novo com os cookies frescos do
            # Chrome — antes, o cliente morto ficava em memoria e TODA
            # operacao Voyager falhava ate reiniciar o .exe.
            if self.voyager.sessao_morta() or not self.voyager.vivo():
                print("Aviso: Sessão Voyager morreu (o LinkedIn rejeitou os "
                      "cookies ou o bridge fechou). Descartando e lendo "
                      "os cookies de novo do Chrome...")
                try:
                    self.voyager.close()
                except Exception:
                    pass
                self.voyager = None
                self.login.encerrar_sessao()
            else:
                return self.voyager
        # 1) cookies em memoria ou lidos do Chrome (automatico).
        cookies = self.login.verificar_login(
            driver=self.driver, esperar_login=False, parent=self)
        voyager, motivo = self._iniciar_voyager(cookies, atualizar_barra)
        if voyager is not None:
            return voyager
        # 2) falhou por autenticacao: os cookies em memoria estavam
        # vencidos — tenta de novo com os cookies atuais do Chrome.
        if motivo == "auth" and self.driver is not None:
            print("Tentando de novo com os cookies atuais do Chrome...")
            cookies = self.login.verificar_login(
                driver=self.driver, esperar_login=False, parent=self)
            voyager, motivo = self._iniciar_voyager(cookies, atualizar_barra)
            if voyager is not None:
                return voyager
        # 3) sem cookies ou sessao expirada: espera o login no Chrome
        # que ja esta aberto (ate 3 min) e tenta de novo — e o que
        # substitui a janela de colar, removida em . So
        # quando quem chamou pediu (solicitar=True): nas sondas
        # silenciosas (Funcionarios/Conexoes, solicitar=False) o
        # chamador ainda vai abrir o Chrome e tentar de novo — esperar
        # agora, antes disso, travaria a operacao a toa.
        if solicitar and motivo in ("sem_cookies", "auth") \
                and self.driver is not None:
            print("Faça login no LinkedIn no Chrome que abriu — "
                  "estou esperando (até 3 min)...")
            cookies = self.login.aguardar_login_no_chrome(self.driver)
            if cookies:
                voyager, motivo = self._iniciar_voyager(cookies, atualizar_barra)
                if voyager is not None:
                    return voyager
        if solicitar and motivo == "auth":
            print("Aviso: Sessão expirada e não consegui ler cookies novos: "
                  "faça login no LinkedIn no Chrome do app e tente "
                  "a operação de novo.")
        elif solicitar and motivo == "sem_cookies":
            print("Aviso: Sem cookies: faça login no LinkedIn no Chrome do "
                  "app e tente de novo.")
        return None

    def _executar_em_thread(self, nome, fn):
        def executar():
            self.iniciar_operacao(nome)
            try:
                fn()
            except Exception as e:
                print(f"Erro em {nome}: {e}")
            finally:
                self.finalizar_operacao(nome)
        thread = threading.Thread(target=executar, daemon=True)
        thread.start()
        return thread

    def _perguntar_url(self, titulo, prompt):
        """Sempre na thread principal (antes de iniciar a thread de trabalho)."""
        win = UrlInputWindow(self, titulo, prompt)
        self.wait_window(win)
        return win.result

    # ---- janelas ------------------------------------------------------------
    def clear_window(self):
        for widget in self.winfo_children():
            if widget is not self.status_frame:
                widget.destroy()

    def create_action_button(self, parent, text, command, fg_color=None,
                             operacional=False, nome=None):
        if fg_color is None:
            fg_color = self.colors["main_purple"]
        if nome is None:
            nome = f"btn_{text.replace(' ', '_').lower()}"

        def comando_verificado():
            if operacional and self.operacao_em_andamento:
                messagebox.showwarning("Operação em andamento",
                                       "Aguarde a operação atual terminar!")
                return
            command()

        botao = ctk.CTkButton(
            parent, text=text,
            command=comando_verificado if operacional else command,
            fg_color=fg_color, text_color=self.colors["text_color"],
            hover_color="#B388FF", corner_radius=15,
            font=("Helvetica", 14, "bold"), height=30, border_spacing=5)
        if operacional:
            self.registrar_botao_operacional(nome, botao)
        return botao

    def on_closing(self):
        try:
            if self.voyager is not None:
                self.voyager.close()
            if self.navegador is not None:
                # OpenChrome original: fechar_programa nao recebe driver.
                self.navegador.fechar_programa()
            elif self.driver is not None:
                try:
                    self.driver.quit()
                except Exception:
                    pass
        except Exception as e:
            print(f"Erro ao fechar navegador: {e}")
        finally:
            self.destroy()

    def show_dashboard(self):
        self.clear_window()
        # Barra superior: cota + sessao
        self.barra_label = ctk.CTkLabel(
            self, text="0/100 ações Chrome (24h)  •  Aviso: Sem sessão",
            font=("Helvetica", 11, "bold"), text_color=self.colors["text_color"])
        self.barra_label.pack(pady=(12, 0))
        ctk.CTkLabel(self, text="OctoReach", font=("Helvetica", 32, "bold"),
                     text_color=self.colors["text_color"]).pack(pady=(24, 5))
        ctk.CTkLabel(self, text="Bem-vinda à OctoReach", font=("Helvetica", 16),
                     text_color=self.colors["text_color"]).pack(pady=(0, 28))
        self.menu_container = ctk.CTkFrame(self, fg_color="transparent")
        self.menu_container.pack(fill="both", expand=True, padx=40)
        self.load_main_menu()

    def load_main_menu(self):
        self.clear_container()
        self.create_action_button(self.menu_container, "Captura de Leads",
                                  self.menu_captura, nome="btn_captura_leads").pack(fill="x", pady=8)
        # : "Enviar Mensagens"
        # abre o Inbox direto — o envio (1as mensagens, reforco,
        # todas, todos que ja conversei) mora DENTRO do Inbox, nao
        # mais num submenu. O submenu menu_mensagens foi removido.
        self.create_action_button(self.menu_container, "Enviar Mensagens",
                                  self.abrir_inbox, nome="btn_enviar_mensagens").pack(fill="x", pady=8)
        self.create_action_button(self.menu_container, "Conexões",
                                  self.menu_conexoes, nome="btn_conexoes").pack(fill="x", pady=8)
        # Botao 'Infos' REMOVIDO : travava
        # quando clicado. No lugar, o Observador SQL abre direto do
        # menu principal — e a exportacao (CSV ou .SQL) fica dentro
        # dele, num unico botao com as 2 opcoes.
        self.create_action_button(self.menu_container, "Observador SQL",
                                  self.abrir_observador_sql,
                                  nome="btn_observador").pack(fill="x", pady=8)
        # Botao "Sessao LinkedIn (Cookies)" removido (pedido
        # ): a coleta de cookies e automatica — o Chrome abre
        # e os cookies sao lidos dele em cada operacao. A janela de
        # colar continua existindo como ultimo recurso, mas abre
        # sozinha quando o automatico falha, sem botao no menu.
        # Botao "Instalar Voyager junto do .exe" removido
        # : a Voyager ja vem embutida no .exe pelo
        # build (vendor/, antes node_modules), nao precisa instalar a parte.

    def clear_container(self):
        for widget in self.menu_container.winfo_children():
            widget.destroy()

    # ---- menu captura -------------------------------------------------------
    def menu_captura(self):
        self.clear_container()
        ctk.CTkLabel(self.menu_container, text="> CAPTURA",
                     text_color=self.colors["text_color"]).pack(pady=5)
        # : o botao "Captura Completa
        # Leads" saiu — o resto fica. Quem quiser as duas fases usa
        # Capturar Curtidores e depois Capturar Perfis.
        self.create_action_button(self.menu_container, "Capturar Curtidores",
                                  self.capturar_curtidores, operacional=True,
                                  nome="btn_capturar_curtidores").pack(fill="x", pady=5)
        self.create_action_button(self.menu_container, "Capturar Funcionários",
                                  self.capturar_empresa, operacional=True,
                                  nome="btn_capturar_empresa").pack(fill="x", pady=5)
        # : o botao de extracao virou
        # so "Capturar Perfis" e foi para a ultima etapa, acima dos
        # Filtros (a extracao vem depois da captura).
        self.create_action_button(self.menu_container, "Capturar Perfis",
                                  self.capturar_perfis, operacional=True,
                                  nome="btn_capturar_perfis").pack(fill="x", pady=5)
        self.create_action_button(self.menu_container, "Filtros",
                                  self.abrir_filtros, nome="btn_filtros").pack(fill="x", pady=5)
        self.create_action_button(self.menu_container, "Voltar",
                                  self.load_main_menu, fg_color="#D1C4E9",
                                  nome="btn_voltar_captura").pack(fill="x", pady=20)

    def capturar_curtidores(self):
        """Selenium apenas — NUNCA pede li_at (Voyager nao faz curtidores)."""
        url = self._perguntar_url("URL da Publicação",
                                  "Cole a URL da publicação do LinkedIn:")
        if not url:
            return
        self.clear_status()
        def fn():
            driver = self._obter_driver()
            if not driver:
                return
            from GetLikers import CapturarCurtidores
            cap = CapturarCurtidores(driver, db=self.db, rate_limiter=self.rate_limiter)
            if cap.acessar_publicacao(url):
                cap.capturar_curtidores()
        self._executar_em_thread("Capturar Curtidores", fn)

    def capturar_perfis(self):
        """Unica captura que SO funciona com Voyager. Tudo na thread
de trabalho : o Chrome e aberto ANTES de pedir a
Voyager — era a ligacao que faltava; sem ele, a leitura
automatica de cookies nunca tinha chance de acontecer e o app
desistia com 'o scraping DOM antigo foi descontinuado'. Sem
cookies, o app espera o login no Chrome que abriu (ate 3 min)
e continua sozinho. Sem janela de colar, sem botao de sessao."""
        self.clear_status()
        def fn():
            print("Abrindo o Chrome para ler os cookies automaticamente...")
            if self._obter_driver() is None:
                return
            voyager = self._obter_voyager(solicitar=True, atualizar_barra=False)
            if not voyager:
                print("Sem Voyager, não há como extrair perfis: a "
                      "extração só funciona com a API. Veja o motivo "
                      "acima no Status (pacote ou cookies) — se for "
                      "sessão expirada, faça login no LinkedIn no "
                      "Chrome do app e clique de novo em 'Capturar "
                      "Perfis Curtidores'.")
                return
            self.after(0, self._atualizar_barra)
            from GetProfile import ExtrairPerfil
            ExtrairPerfil(db=self.db, rate_limiter=self.rate_limiter,
                          voyager=voyager, login=self.login).extrair_informacoes_perfis()
        self._executar_em_thread("Capturar Perfis", fn)

    def capturar_empresa(self):
        """Voyager so se ja estiver pronta (silencioso, sem pedir li_at);
sem ela, vai de Selenium direto."""
        url = self._perguntar_url("URL da Empresa",
                                  "Cole a URL da Empresa do LinkedIn:")
        if not url:
            return
        self.clear_status()
        voyager = self._obter_voyager(solicitar=False)
        def fn():
            nonlocal voyager
            driver = self.driver
            if voyager is None:
                driver = self._obter_driver()
                if not driver:
                    return
                # Chrome acabou de abrir: tenta de novo pegar os
                # cookies dele automaticamente (sem pedir para colar).
                voyager = self._obter_voyager(solicitar=False,
                                              atualizar_barra=False)
            from GetBusiness import CapturarFuncionariosEmpresas
            emp = CapturarFuncionariosEmpresas(
                driver, db=self.db, rate_limiter=self.rate_limiter, voyager=voyager)
            if emp.acessar_empresa(url):
                emp.capturar_funcionarios()
        self._executar_em_thread("Capturar Funcionários", fn)

    def abrir_filtros(self):
        # : tudo numa tela so (escopo + empresa + cargo).
        FiltrosWindow(self)

    # ---- menu mensagens -----------------------------------------------------
    def _enviar(self, modo):
        self.clear_status()
        dias = getattr(self, "_dias_reforco", None)
        def fn():
            driver = self._obter_driver()
            if not driver:
                return
            from SendMenssage import EnviarMensagem
            msg = EnviarMensagem(driver, db=self.db,
                                 rate_limiter=self.rate_limiter,
                                 voyager=self.voyager)
            if modo in ("novas", "todas"):
                msg.enviar_mensagem_new_conexoes()
            if modo in ("reforco", "todas"):
                msg.enviar_mensagem_conexoes(dias=dias)
        self._executar_em_thread(f"Enviar Mensagens ({modo})", fn)

    def enviar_novas(self):
        self._enviar("novas")

    def enviar_reforco(self):
        # : antes de mandar o reforco,
        # escolhe o intervalo — 7, 15 ou 30+ dias. A escolha fica
        # guardada e vira o padrao (botao do Inbox, proxima vez).
        dias = self._perguntar_dias_reforco()
        if dias is None:
            return  # cancelou
        from config import salvar_dias_reforco_sql
        salvar_dias_reforco_sql(self.db, dias)
        self._dias_reforco = dias
        self._enviar("reforco")

    def _perguntar_dias_reforco(self):
        """Dialogo (thread principal) para escolher o intervalo do
reforco. Retorna 7 | 15 | 30 | None (cancelou)."""
        from config import dias_reforco_sql
        win = ctk.CTkToplevel(self)
        win.title("Reforço — depois de quantos dias?")
        win.geometry("440x280")
        win.resizable(True, True)
        win.minsize(380, 240)
        win.transient(self)
        win.grab_set()
        escolha = {"valor": None}
        ctk.CTkLabel(win, text="Mandar o reforço para quem recebeu\n"
                     "mensagem há quantos dias?",
                     font=("Helvetica", 13, "bold")).pack(pady=16)
        var = ctk.StringVar(value=str(dias_reforco_sql(self.db)))
        for valor, rotulo in [
                ("7", "7 dias"),
                ("15", "15 dias"),
                ("30", "30 dias ou mais")]:
            ctk.CTkRadioButton(win, text=rotulo, variable=var,
                               value=valor).pack(anchor="w", padx=40, pady=4)

        def confirmar():
            escolha["valor"] = int(var.get())
            win.destroy()
        ctk.CTkButton(win, text="Confirmar", command=confirmar,
                      fg_color="#4CAF50").pack(pady=14)
        win.wait_window()
        return escolha["valor"]

    def enviar_todas(self):
        self._enviar("todas")

    def enviar_ja_conversados(self):
        """: mandar uma mensagem
(e, se pedida, uma imagem) para TODOS com quem ela ja
conversou. Abre um dialogo para escrever a mensagem (vem
preenchida com o texto de reforco) e, se quiser, anexar uma
imagem; o envio roda em thread, como os outros."""
        from tkinter import filedialog
        win = ctk.CTkToplevel(self)
        win.title("Enviar para todos que já conversei")
        win.geometry("560x420")
        win.resizable(True, True)
        win.minsize(480, 360)
        win.transient(self)
        win.grab_set()
        from SendMenssage import EnviarMensagem
        env = EnviarMensagem(driver=None, db=self.db)
        ctk.CTkLabel(win, text="Mensagem para todos que já conversaram:",
                     font=("Helvetica", 12, "bold")).pack(anchor="w",
                                                          padx=12, pady=(10, 4))
        caixa = ctk.CTkTextbox(win, height=180)
        caixa.pack(fill="both", expand=True, padx=12, pady=4)
        caixa.insert("1.0", env.texto_reforco)
        anexo = {"caminho": None}
        anexo_label = ctk.CTkLabel(win, text="Nenhuma imagem anexada.",
                                   font=("Helvetica", 11))
        anexo_label.pack(anchor="w", padx=12)

        def escolher_imagem():
            caminho = filedialog.askopenfilename(
                title="Escolher imagem",
                filetypes=[("Imagens", "*.png *.jpg *.jpeg *.gif *.webp"),
                           ("Todos os arquivos", "*.*")])
            if caminho:
                anexo["caminho"] = caminho
                import os
                anexo_label.configure(
                    text=f"Imagem: {os.path.basename(caminho)}")

        ctk.CTkButton(win, text="Anexar imagem",
                      command=escolher_imagem).pack(anchor="w", padx=12, pady=4)
        escolha = {"enviar": False, "texto": ""}

        def confirmar():
            # O texto tem que ser lido ANTES de destruir a janela
            # (depois, o widget nao existe mais e o .get estoura).
            escolha["texto"] = caixa.get("1.0", "end").strip()
            escolha["enviar"] = True
            win.destroy()
        botoes = ctk.CTkFrame(win, fg_color="transparent")
        botoes.pack(fill="x", padx=12, pady=10)
        ctk.CTkButton(botoes, text="Enviar para todos", command=confirmar,
                      fg_color="#4CAF50").pack(side="left", padx=4)
        ctk.CTkButton(botoes, text="Cancelar",
                      command=win.destroy).pack(side="left", padx=4)
        win.wait_window()
        if not escolha["enviar"]:
            return
        texto = escolha["texto"]
        imagem = anexo["caminho"]
        if not texto and not imagem:
            messagebox.showwarning("Nada para enviar",
                                   "Escreva uma mensagem ou anexe uma imagem.")
            return
        self.clear_status()
        def fn():
            driver = self._obter_driver()
            if not driver:
                return
            msg = EnviarMensagem(driver, db=self.db,
                                 rate_limiter=self.rate_limiter,
                                 voyager=self.voyager)
            msg.enviar_mensagem_ja_conversados(texto, imagem=imagem)
        self._executar_em_thread("Enviar p/ todos que já conversei", fn)

    def editar_mensagens(self):
        EditarMensagensWindow(self)

    def abrir_inbox(self):
        MensagensInboxWindow(self, self.db)

    # ---- menu conexoes --------------------------------------------------------
    def menu_conexoes(self):
        self.clear_container()
        ctk.CTkLabel(self.menu_container, text="> CONEXÕES",
                     text_color=self.colors["text_color"]).pack(pady=5)
        self.create_action_button(self.menu_container, "Verificar Conexões",
                                  self.verificar_conexoes, operacional=True,
                                  nome="btn_verificar_conexoes").pack(fill="x", pady=5)
        self.create_action_button(self.menu_container, "Conectar Perfis",
                                  self.novas_conexoes, operacional=True,
                                  nome="btn_conectar_perfis").pack(fill="x", pady=5)
        self.create_action_button(self.menu_container, "Voltar",
                                  self.load_main_menu, fg_color="#D1C4E9",
                                  nome="btn_voltar_conexoes").pack(fill="x", pady=20)

    def verificar_conexoes(self):
        """Voyager so se ja estiver pronta (silencioso, sem pedir li_at);
sem ela, vai de Selenium direto."""
        self.clear_status()
        voyager = self._obter_voyager(solicitar=False)
        def fn():
            nonlocal voyager
            driver = self.driver
            if voyager is None:
                driver = self._obter_driver()
                if not driver:
                    return
                # Chrome acabou de abrir: tenta de novo pegar os
                # cookies dele automaticamente (sem pedir para colar).
                voyager = self._obter_voyager(solicitar=False,
                                              atualizar_barra=False)
            from ConnectionManager import Controle_de_conexoes
            Controle_de_conexoes(driver, db=self.db,
                                 rate_limiter=self.rate_limiter,
                                 voyager=voyager).capturar_conexoes()
        self._executar_em_thread("Verificar Conexões", fn)

    def novas_conexoes(self):
        """Voyager so se ja estiver pronta (silencioso, sem pedir li_at);
sem ela, vai de Selenium direto. Antes de comecar, pergunta
QUAL filtro usar nos convites : Todos os Aprovados,
so Publicacao (curtidores) ou so Empresa (funcionarios).
: tambem por categoria (so TI, so Operacional...)."""
        origem, categoria = self._perguntar_origem_conexao()
        if origem is None:
            return  # cancelou
        self.clear_status()
        voyager = self._obter_voyager(solicitar=False)
        def fn():
            nonlocal voyager
            driver = self.driver
            if voyager is None:
                driver = self._obter_driver()
                if not driver:
                    return
                # Chrome acabou de abrir: tenta de novo pegar os
                # cookies dele automaticamente (sem pedir para colar).
                voyager = self._obter_voyager(solicitar=False,
                                              atualizar_barra=False)
            from Connection import ConectarPerfis
            ConectarPerfis(driver, db=self.db,
                           rate_limiter=self.rate_limiter,
                           voyager=voyager).conectar_perfis(
                               origem=origem, categoria=categoria)
        self._executar_em_thread("Conectar Perfis", fn)

    def _perguntar_origem_conexao(self):
        """Dialogo (thread principal) para escolher o filtro dos
convites. Retorna (origem, categoria): origem 'todos' |
'curtidor' | 'empresa' | 'categoria' | None; categoria so
vem preenchida quando a origem e 'categoria' ."""
        win = ctk.CTkToplevel(self)
        win.title("Conectar Perfis — escolher filtro")
        win.geometry("440x330")
        win.resizable(True, True)
        win.minsize(380, 280)
        win.transient(self)
        win.grab_set()
        escolha = {"origem": None, "categoria": None}
        ctk.CTkLabel(win, text="Enviar convites para quais perfis?",
                     font=("Helvetica", 13, "bold")).pack(pady=16)
        var = ctk.StringVar(value="todos")
        for valor, rotulo in [
                ("todos", "Todos os pendentes"),
                ("curtidor", "Só Publicação (curtidores)"),
                ("empresa", "Só Empresa (funcionários)"),
                ("categoria", "Por categoria (escolha abaixo)")]:
            ctk.CTkRadioButton(win, text=rotulo, variable=var,
                               value=valor).pack(anchor="w", padx=40, pady=4)
        from database import CATEGORIAS_CARGO
        combo = ctk.CTkComboBox(win, values=CATEGORIAS_CARGO, width=260)
        combo.pack(padx=40, pady=(8, 4), anchor="w")
        combo.set("TI / Sistemas")

        def confirmar():
            origem = var.get()
            escolha["origem"] = origem
            escolha["categoria"] = (combo.get() if origem == "categoria"
                                    else None)
            win.destroy()
        ctk.CTkButton(win, text="Confirmar", command=confirmar,
                      fg_color="#4CAF50").pack(pady=14)
        win.wait_window()
        return escolha["origem"], escolha["categoria"]

    # ---- observador / exportacao -------------------------------------
    def abrir_observador_sql(self):
        SqlObserverWindow(self, self.db)

    def exportar_csv_menu(self):
        CsvExportWindow(self, self.db)

    def exportar_sql_menu(self):
        destino = filedialog.asksaveasfilename(
            title="Exportar .SQL", defaultextension=".sql",
            filetypes=[("SQL", "*.sql")],
            initialdir=str(get_default_downloads_dir()),
            initialfile="octoreach_dump.sql")
        if destino:
            self.db.exportar_sql(destino)
            print(f"Dump .SQL salvo em: {destino}")


# ==========================================
# JANELAS AUXILIARES
# ==========================================

class UrlInputWindow(ctk.CTkToplevel):
    def __init__(self, parent, title, prompt):
        super().__init__(parent)
        self.title(title)
        self.geometry("500x200")
        self.resizable(True, True)
        self.minsize(400, 160)
        self.transient(parent)
        self.grab_set()
        self.result = None
        ctk.CTkLabel(self, text=prompt, font=("Helvetica", 12)).pack(pady=20)
        self.entry = ctk.CTkEntry(self, width=400)
        self.entry.pack(pady=10)
        self.entry.focus()

        def confirmar():
            url = self.entry.get().strip()
            if url and not url.startswith(("http://", "https://")):
                url = "https://" + url
            self.result = url
            self.destroy()
        ctk.CTkButton(self, text="Confirmar", command=confirmar,
                      fg_color="#4CAF50").pack(pady=10)


class CsvExportWindow(ctk.CTkToplevel):
    """Exportacao sob demanda: etapa (1 Captura, 2 Filtro, 3 Conexoes,
4 Mensagens), Tudo ou filtro atual do observador. Destino: Downloads."""

    def __init__(self, parent, db: Database, filtros=None):
        super().__init__(parent)
        self.db = db
        self.filtros = filtros or {}
        self.title("Exportar View para CSV")
        self.geometry("420x560")
        self.resizable(True, True)
        self.minsize(380, 400)
        self.transient(parent)
        self.grab_set()
        ctk.CTkLabel(self, text="Exportar View para CSV",
                     font=("Helvetica", 16, "bold"),
                     text_color=CORES["text_color"]).pack(pady=14)
        self.etapa_var = ctk.StringVar(value="tudo")
        for valor, rotulo in [
                ("captura", "1 — Captura (curtidores + empresa)"),
                ("filtro", "2 — Filtro e Extração (todos os perfis)"),
                ("conexoes", "3 — Conexões"),
                ("mensagens", "4 — Mensagens (Mensagem enviada)"),
                ("publicacao", "Publicação (curtidores)"),
                ("empresa", "Empresa (funcionários)"),
                ("conectados", "Conectados"),
                ("pode_enviar_msg", "Pode enviar msg"),
                ("aguardando_15_dias", "Aguardando 15 dias"),
                ("reforco_pronto", "Reforço pronto (15+ dias)"),
                ("tudo", "Tudo"),
                ("filtro_atual", "Filtro atual do Observador")]:
            ctk.CTkRadioButton(self, text=rotulo, variable=self.etapa_var,
                               value=valor).pack(anchor="w", padx=30, pady=3)

        def exportar():
            etapa = self.etapa_var.get()
            filtros = self.filtros if etapa == "filtro_atual" else None
            etapa_csv = None if etapa in ("tudo", "filtro", "filtro_atual") else etapa
            destino = filedialog.asksaveasfilename(
                title="Salvar CSV", defaultextension=".csv",
                filetypes=[("CSV", "*.csv")],
                initialdir=str(get_default_downloads_dir()),
                initialfile=f"octoreach_{etapa}.csv")
            if destino:
                self.db.exportar_view_para_csv(destino, filtros=filtros, etapa=etapa_csv)
                print(f"CSV exportado em: {destino}")
                messagebox.showinfo("Exportado", f"CSV salvo em:\n{destino}")
                self.destroy()
        ctk.CTkButton(self, text="Exportar CSV", command=exportar,
                      fg_color=CORES["success_green"],
                      hover_color=CORES["success_green_hover"],
                      corner_radius=15, font=("Helvetica", 14, "bold"),
                      height=30).pack(pady=16)


class EditarPerfilWindow(ctk.CTkToplevel):
    """Edita QUALQUER campo de um perfil : nome, headline, cargo, empresa, categoria, importancia,
status, tipo (origem) e observacao. E assim que ela muda
Bloqueado -> 'Mensagem enviada' ou 'Conectado' para testar o
envio de mensagem. A URL nao muda aqui (ela identifica o perfil);
para um link novo, use 'Novo perfil' no Observador."""

    def __init__(self, parent, db: Database, linha: dict, ao_salvar=None):
        super().__init__(parent)
        self.db = db
        self.linha = linha
        self.ao_salvar = ao_salvar
        self.title("Editar perfil")
        self.geometry("520x640")
        self.resizable(True, True)
        self.minsize(480, 560)
        self.transient(parent)
        self.grab_set()
        ctk.CTkLabel(self, text="Editar perfil",
                     font=("Helvetica", 16, "bold")).pack(pady=(14, 2))
        ctk.CTkLabel(self, text=linha.get("URL", ""),
                     font=("Helvetica", 11)).pack(pady=(0, 2))
        # : copiar o link do
        # LinkedIn do perfil ao clicar nele.
        self._botao_copiar = ctk.CTkButton(
            self, text="Copiar link do LinkedIn",
            command=self._copiar_link, fg_color=CORES["main_purple"],
            text_color=CORES["text_color"])
        self._botao_copiar.pack(pady=(0, 10))
        # : a janela nao tinha scroll e
        # o campo Observacao ficava cortado no fim, sem acesso. Agora
        # tudo rola dentro de um CTkScrollableFrame.
        frame = ctk.CTkScrollableFrame(self)
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.campos = {}
        from database import STATUS
        for rotulo, chave, tipo, valores in [
                ("Nome", "Nome", "texto", None),
                ("Headline", "Headline", "texto", None),
                ("Cargo atual", "Cargo_Atual", "texto", None),
                ("Empresa atual", "Empresa_Atual", "texto", None),
                ("Categoria (cargo)", "Categoria_Cargo", "combo",
                 ["", "Liderança", "Gestão", "Especialista", "Operacional",
                  "TI / Sistemas", "Comercial / Vendas", "Financeiro",
                  "RH", "Marketing", "Operações", "Jurídico"]),
                ("Status de conexão", "Status_Conexao", "combo",
                 list(STATUS)),
                ("Tipo (origem)", "Origem", "combo",
                 ["curtidor", "empresa", "conexao_monitorada", "manual"]),
                ("Observação", "Observacao", "texto", None)]:
            ctk.CTkLabel(frame, text=rotulo,
                         font=("Helvetica", 11, "bold")).pack(anchor="w", padx=20)
            valor = linha.get(chave, "") or ""
            if tipo == "combo":
                var = ctk.StringVar(value=valor)
                self.campos[chave] = var
                ctk.CTkComboBox(frame, variable=var, values=valores,
                                width=460).pack(padx=20, pady=(0, 8))
            else:
                entry = ctk.CTkEntry(frame, width=460)
                entry.insert(0, valor)
                entry.pack(padx=20, pady=(0, 8))
                self.campos[chave] = entry
        # Empregos separados : todos os cargos/empresas
        # da extracao Voyager — clicar abre o popup com a lista
        # completa (atuais e anteriores, com periodo).
        try:
            empregos = self.db.listar_experiencias(linha.get("URL", ""))
        except Exception:
            empregos = []
        ctk.CTkLabel(frame, text="Empregos",
                     font=("Helvetica", 11, "bold")).pack(anchor="w", padx=20)
        if empregos:
            atuais = [e for e in empregos if e.get("atual")]
            anteriores = [e for e in empregos if not e.get("atual")]
            ctk.CTkLabel(
                frame,
                text=f"{len(atuais)} cargo(s) atual(is) • "
                     f"{len(anteriores)} empresa(s) anterior(es)",
                font=("Helvetica", 11)).pack(anchor="w", padx=20)
            ctk.CTkButton(
                frame, text="Ver todas as empresas",
                command=lambda: EmpresasPerfilWindow(
                    self, linha.get("Nome", ""), empregos)).pack(
                        padx=20, pady=(4, 8), anchor="w")
        else:
            ctk.CTkLabel(
                frame,
                text="Sem empregos registrados — extraia o perfil pela "
                     "Voyager para trazer os cargos e empresas.",
                font=("Helvetica", 11)).pack(anchor="w", padx=20)

        def salvar():
            try:
                self.db.atualizar_perfil(
                    linha.get("URL", ""),
                    nome=self.campos["Nome"].get().strip(),
                    headline=self.campos["Headline"].get().strip(),
                    cargo_atual=self.campos["Cargo_Atual"].get().strip(),
                    empresa_atual=self.campos["Empresa_Atual"].get().strip(),
                    categoria_cargo=self.campos["Categoria_Cargo"].get(),
                    status_conexao=self.campos["Status_Conexao"].get(),
                    origem=self.campos["Origem"].get(),
                    motivo_erro=self.campos["Observacao"].get().strip())
            except Exception as e:
                messagebox.showerror("Não consegui salvar", str(e))
                return
            self.destroy()
            if self.ao_salvar:
                self.ao_salvar()

        ctk.CTkButton(self, text="Salvar", command=salvar,
                      fg_color=CORES["success_green"],
                      corner_radius=15, font=("Helvetica", 14, "bold"),
                      height=32).pack(pady=12)

    def _copiar_link(self):
        """: copiar o link do
LinkedIn deste perfil."""
        url = self.linha.get("URL", "")
        self.clipboard_clear()
        self.clipboard_append(url)
        self.update()
        self._botao_copiar.configure(text="Link copiado!")


class EmpresasPerfilWindow(ctk.CTkToplevel):
    """Popup com todos os empregos de um perfil : cargo, empresa e periodo de cada um — atuais
primeiro, depois os anteriores."""

    def __init__(self, parent, nome, empregos):
        super().__init__(parent)
        self.title(f"Empregos — {nome}")
        self.geometry("560x420")
        self.resizable(True, True)
        self.minsize(480, 300)
        self.transient(parent)
        ctk.CTkLabel(self, text=f"Empregos — {nome}",
                     font=("Helvetica", 14, "bold")).pack(pady=(14, 6))
        caixa = ctk.CTkTextbox(self)
        caixa.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        linhas = []
        for e in empregos:
            periodo = ""
            if e.get("inicio") or e.get("fim"):
                periodo = (f" ({e.get('inicio') or '?'} – "
                           f"{e.get('fim') or 'atual'})")
            marca = "Atual" if e.get("atual") else "Anterior"
            linhas.append(f"{marca}: {e.get('cargo') or '—'} — "
                         f"{e.get('empresa') or '—'}{periodo}")
        caixa.insert("1.0", "\n".join(linhas))
        caixa.configure(state="disabled")


class NovoPerfilWindow(ctk.CTkToplevel):
    """Adiciona um perfil por link :
cola a URL do perfil e, se quiser, o nome, o tipo e o status.
Serve para testar envio de mensagem com um perfil que nao veio
de captura nenhuma."""

    def __init__(self, parent, db: Database, ao_salvar=None):
        super().__init__(parent)
        self.db = db
        self.ao_salvar = ao_salvar
        self.title("Novo perfil")
        self.geometry("480x380")
        self.resizable(True, True)
        self.minsize(440, 340)
        self.transient(parent)
        self.grab_set()
        ctk.CTkLabel(self, text="Adicionar perfil por link",
                     font=("Helvetica", 16, "bold")).pack(pady=(14, 10))
        ctk.CTkLabel(self, text="URL do perfil (https://www.linkedin.com/in/...)",
                     font=("Helvetica", 11, "bold")).pack(anchor="w", padx=20)
        self.url_entry = ctk.CTkEntry(self, width=420)
        self.url_entry.pack(padx=20, pady=(0, 8))
        ctk.CTkLabel(self, text="Nome (opcional)",
                     font=("Helvetica", 11, "bold")).pack(anchor="w", padx=20)
        self.nome_entry = ctk.CTkEntry(self, width=420)
        self.nome_entry.pack(padx=20, pady=(0, 8))
        ctk.CTkLabel(self, text="Tipo (origem)",
                     font=("Helvetica", 11, "bold")).pack(anchor="w", padx=20)
        self.origem_var = ctk.StringVar(value="manual")
        ctk.CTkComboBox(self, variable=self.origem_var,
                        values=["manual", "curtidor", "empresa",
                                "conexao_monitorada"],
                        width=420).pack(padx=20, pady=(0, 8))
        ctk.CTkLabel(self, text="Status de conexão",
                     font=("Helvetica", 11, "bold")).pack(anchor="w", padx=20)
        self.status_var = ctk.StringVar(value="Não realizado")
        from database import STATUS
        ctk.CTkComboBox(self, variable=self.status_var,
                        values=list(STATUS), width=420).pack(padx=20, pady=(0, 8))

        def salvar():
            from config import normalizar_url_perfil
            url = normalizar_url_perfil(self.url_entry.get().strip())
            if not url or "/in/" not in url:
                messagebox.showwarning(
                    "URL inválida",
                    "Cole a URL de um perfil do LinkedIn "
                    "(https://www.linkedin.com/in/fulano/).")
                return
            try:
                self.db.upsert_perfil(
                    self.nome_entry.get().strip(), url,
                    origem=self.origem_var.get(),
                    status_conexao=self.status_var.get(),
                    vanity_name=url.rstrip("/").split("/in/")[-1].split("/")[0])
            except Exception as e:
                messagebox.showerror("Não consegui salvar", str(e))
                return
            self.destroy()
            if self.ao_salvar:
                self.ao_salvar()

        ctk.CTkButton(self, text="Adicionar", command=salvar,
                      fg_color=CORES["success_green"],
                      corner_radius=15, font=("Helvetica", 14, "bold"),
                      height=32).pack(pady=12)


def _reflow_linha(frame, itens):
    """: distribui os widgets em
linhas, quebrando quando nao cabem na largura atual do frame.
Itens: (widget, largura_aproximada). Usado pelo Observador e
pelo Inbox — nas duas janelas os botoes quebravam para fora da
tela quando ela diminuia a janela."""
    largura = frame.winfo_width()
    if largura <= 1:
        return
    linha = coluna = 0
    usado = 0
    for widget, larg in itens:
        if usado and usado + larg > largura:
            linha += 1
            coluna = 0
            usado = 0
        widget.grid(row=linha, column=coluna, padx=4, pady=2,
                    sticky="nw")
        coluna += 1
        usado += larg + 8


class SqlObserverWindow(ctk.CTkToplevel):
    """Observador SQL: vw_perfis_linkedin em Treeview + filtros + console
somente-leitura + Exportar CSV / Exportar .SQL.
Separacao : filtro por Origem (curtidor/empresa/
conexao_monitorada) e por Grupo — Publicacao, Empresa, Conectados,
Pode enviar msg, Aguardando 15 dias, Reforco pronto — e colunas
Ultima_Mensagem / Dias_Ultima_Msg / Observacao na lista."""

    COLUNAS = ["Nome", "URL", "Headline", "Cargo_Atual", "Empresa_Atual",
               "Empresa_Anterior", "Qtd_Cargos_Atuais", "Qtd_Empresas",
               "Categoria_Cargo",
               "Status_Conexao", "Origem", "Ultima_Mensagem",
               "Dias_Desde_Ultima_Mensagem", "Observacao"]

    # Rotulo que aparece no combo -> chave do grupo em database.py.
    GRUPO_ROTULO_PARA_CHAVE = {
        "": "",
        "Publicação (curtidores)": "publicacao",
        "Empresa (funcionários)": "empresa",
        "Conectados": "conectados",
        "Pode enviar msg": "pode_enviar_msg",
        "Aguardando 15 dias": "aguardando_15_dias",
        "Reforço pronto (15+ dias)": "reforco_pronto",
    }

    def __init__(self, parent, db: Database):
        super().__init__(parent)
        self.db = db
        self.title("Observador SQL & View")
        # Proporcao adaptativa : antes era fixa 1100x640
        # e, em monitor pequeno, a barra de filtros (busca + 5 combos
        # + botao) passava da borda e nao dava para escolher as opcoes.
        # Agora a janela nasce cabendo na tela, e a barra de filtros
        # rola para os lados quando nao cabe.
        largura = min(1100, self.winfo_screenwidth() - 40)
        altura = min(640, self.winfo_screenheight() - 80)
        self.geometry(f"{largura}x{altura}")
        self.resizable(True, True)
        self.minsize(560, 360)
        self.transient(parent)
        self.filtros: dict = {}
        # ( , video — "faca os textos se
        # organizarem quando a tela for menor, pq ela so some para os
        # lados"): a barra de filtros era um frame com rolagem
        # HORIZONTAL — numa janela menor, os filtros do fim (Tipo,
        # Grupo) sumiam para o lado e so apareciam rolando. Agora as
        # coluninhas QUEBRAM para a linha de baixo quando nao cabem
        # (_reflow_linha, no redimensionar da janela).
        self.topo = ctk.CTkFrame(self, fg_color="transparent")
        self.topo.pack(fill="x", padx=10, pady=8)
        self._colunas_filtro: list[tuple] = []
        # Rotulo ACIMA de cada filtro :
        # antes os combos nao tinham nome e nao dava para saber qual
        # era status, cargo, importancia ou tipo. Cada filtro mora
        # numa coluninha com o rotulo em cima.
        def _coluna(rotulo, largura=158):
            coluna = ctk.CTkFrame(self.topo, fg_color="transparent")
            ctk.CTkLabel(coluna, text=rotulo,
                         font=("Helvetica", 10, "bold"),
                         text_color=CORES["text_color"]).pack(anchor="w")
            self._colunas_filtro.append((coluna, largura))
            return coluna

        self.status_var = ctk.StringVar(value="")
        self.categoria_var = ctk.StringVar(value="")
        self.origem_var = ctk.StringVar(value="")
        self.grupo_var = ctk.StringVar(value="")
        self.busca_entry = ctk.CTkEntry(
            _coluna("Buscar", largura=268), width=260,
            placeholder_text="Buscar nome, empresa, URL...")
        self.busca_entry.pack()
        for rotulo, var, valores in [
                ("Status de conexão", self.status_var,
                 ["", "Não realizado",
                  "Enviado", "Conectado", "Bloqueado",
                  "Mensagem enviada", "Erro na conexão",
                  "Sem convite pendente"]),
                ("Cargo", self.categoria_var,
                 ["", "Liderança", "Gestão", "Especialista",
                  "Operacional", "TI / Sistemas",
                  "Comercial / Vendas", "Financeiro", "RH",
                  "Marketing", "Operações", "Jurídico"]),
                ("Tipo", self.origem_var,
                 ["", "curtidor", "empresa", "conexao_monitorada"]),
                ("Grupo", self.grupo_var,
                 list(self.GRUPO_ROTULO_PARA_CHAVE))]:
            ctk.CTkComboBox(_coluna(rotulo), variable=var, values=valores,
                            width=150).pack()
        self.topo.bind("<Configure>",
                       lambda _e: self._reflow_linha(
                           self.topo, self._colunas_filtro))
        self.after(50, lambda: self._reflow_linha(
            self.topo, self._colunas_filtro))
        # : o botao "Filtrar" saiu de
        # dentro da barra de filtros (ficava espremido no fim, depois
        # dos 5 combos) e foi para uma linha propria ABAIXO dos
        # filtros, junto com a caixa "Mostrar lixeira pelo filtro".
        linha_abaixo = ctk.CTkFrame(self, fg_color="transparent")
        linha_abaixo.pack(fill="x", padx=10, pady=(0, 8))
        ctk.CTkButton(linha_abaixo, text="Filtrar", command=self._recarregar,
                      fg_color=CORES["main_purple"],
                      text_color=CORES["text_color"]).pack(side="left", padx=4)
        self.mostrar_excluidos_var = ctk.BooleanVar(value=False)
        # : nao se chama mais
        # "excluidos" — e "lixeira pelo filtro".
        ctk.CTkCheckBox(linha_abaixo, text="Mostrar lixeira pelo filtro",
                        variable=self.mostrar_excluidos_var,
                        command=self._recarregar).pack(side="left", padx=12)
        # Barras de scroll da lista : antes a Treeview nao
        # tinha nenhuma — em monitor pequeno nao dava para descer a
        # lista nem para ver as colunas da direita. Agora tem barra
        # vertical (sobe/desce) e horizontal (vai para os lados).
        # Largura por coluna: o que precisa de espaco (URL, Headline)
        # tem mais; o que e curto (Dias) tem menos.
        larguras = {"Nome": 150, "URL": 220, "Headline": 180,
                    "Cargo_Atual": 140, "Empresa_Atual": 140,
                    "Empresa_Anterior": 140, "Categoria_Cargo": 110,
                    "Status_Conexao": 110,
                    "Origem": 110, "Ultima_Mensagem": 110,
                    "Dias_Desde_Ultima_Mensagem": 60, "Observacao": 160}
        tree_frame = ctk.CTkFrame(self, fg_color="transparent")
        tree_frame.pack(fill="both", expand=True, padx=10)
        self.tree = ttk.Treeview(tree_frame, columns=self.COLUNAS,
                                 show="headings")
        for col in self.COLUNAS:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=larguras.get(col, 120))
        vsb = ttk.Scrollbar(tree_frame, orient="vertical",
                            command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal",
                            command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set,
                            xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        self.resumo_label = ctk.CTkLabel(self, text="", font=("Helvetica", 11),
                                         justify="left")
        self.resumo_label.pack(pady=4)
        # : o resumo tambem sumia para o lado numa janela
        # menor — agora quebra de linha junto com a largura da janela.
        self.bind("<Configure>", self._ajustar_resumo)
        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.pack(fill="x", padx=10, pady=6)
        self._botoes_frame = botoes
        self._botoes_observador: list[tuple] = []
        # Exportar com as 2 opcoes num so botao: um clique pergunta
        # CSV ou SQL, em vez de dois botoes separados.
        for texto, comando, cor, larg in [
                ("Exportar...", self._exportar_escolha,
                 CORES["main_purple"], 140),
                ("Editar perfil", self._editar_selecionado,
                 CORES["main_purple"], 150),
                ("Novo perfil", self._novo_perfil,
                 CORES["main_purple"], 140),
                ("Atualizar", self._recarregar,
                 CORES["back_purple"], 120),
                # : copiar o link
                # do perfil selecionado, e excluir de uma vez todos
                # os excluidos que estao na tela (as URLs vao para a
                # lista de bloqueadas antes, para nao voltarem quando
                # curtirem outro post).
                ("Copiar link", self._copiar_link_selecionado,
                 CORES["main_purple"], 140),
                # : na lixeira, antes
                # de excluir, da para salvar o perfil e tirar ele
                # da lixeira (volta para a lista normal).
                ("Restaurar da lixeira", self._restaurar_da_lixeira,
                 CORES["main_purple"], 180),
                ("Excluir lixeira", self._excluir_excluidos,
                 "#B71C1C", 160)]:
            btn = ctk.CTkButton(botoes, text=texto, command=comando,
                                fg_color=cor,
                                text_color=(CORES["text_color"]
                                            if cor != "#B71C1C" else "white"))
            self._botoes_observador.append((btn, larg))
        botoes.bind("<Configure>",
                    lambda _e: self._reflow_linha(
                        botoes, self._botoes_observador))
        self.after(50, lambda: self._reflow_linha(
            botoes, self._botoes_observador))
        # Duplo clique na linha abre a edicao do perfil.
        self.tree.bind("<Double-1>", lambda _e: self._editar_selecionado())
        ctk.CTkLabel(self, text="Console SQL (somente leitura: SELECT / WITH / PRAGMA / EXPLAIN)",
                     font=("Helvetica", 11, "bold")).pack(anchor="w", padx=10)
        # Altura menor (60 em vez de 90): em monitor pequeno, sobra
        # mais espaco para a lista de perfis.
        self.console = ctk.CTkTextbox(self, height=60)
        self.console.pack(fill="x", padx=10, pady=4)
        self.console.insert("1.0", "SELECT * FROM vw_perfis_linkedin LIMIT 20;")
        ctk.CTkButton(self, text="Executar SQL", command=self._executar_sql,
                      fg_color=CORES["success_green"]).pack(pady=4)
        # ( — "arrume no sql e adicione
        # scroll"): o resultado tinha so 60px e nao crescia com a
        # janela — com 20 linhas, nao dava para ver nada nem rolar
        # direito. Agora cresce junto com a janela (e o CTkTextbox
        # ja tem rolagem propria para o resultado).
        self.sql_resultado = ctk.CTkTextbox(self, height=120)
        self.sql_resultado.pack(fill="both", expand=True, padx=10, pady=4)
        self._recarregar()

    def _filtros_atuais(self):
        f = {}
        if self.status_var.get():
            f["status"] = self.status_var.get()
        if self.categoria_var.get():
            f["categoria"] = self.categoria_var.get()
        if self.origem_var.get():
            f["origem"] = self.origem_var.get()
        grupo = self.GRUPO_ROTULO_PARA_CHAVE.get(self.grupo_var.get(), "")
        if grupo:
            f["grupo"] = grupo
        if self.busca_entry.get().strip():
            f["busca"] = self.busca_entry.get().strip()
        # : com a caixa marcada,
        # o Observador mostra SO os excluidos (para revisar e excluir
        # todos de uma vez); desmarcada, esconde os excluidos como
        # antes. Antes, marcada mostrava todo mundo junto.
        if self.mostrar_excluidos_var.get():
            f["somente_excluidos"] = True
        else:
            f["excluir_excluidos"] = True
        return f

    def _recarregar(self):
        self.filtros = self._filtros_atuais()
        linhas = self.db.buscar_view(self.filtros)
        for item in self.tree.get_children():
            self.tree.delete(item)
        for linha in linhas:
            self.tree.insert("", "end",
                             values=[linha.get(c, "") for c in self.COLUNAS])
        # : a parte de Alta/Media/Baixa
        # saiu inteira — o resumo conta so por categoria.
        resumo = self.db.resumo_cargo()
        self.resumo_label.configure(
            text=f"{len(linhas)} perfis  •  " +
                 "  |  ".join(f"{r['Categoria_Cargo'] or '—'}: {r['Total']}"
                             for r in resumo[:6]))

    @staticmethod
    def _reflow_linha(frame, itens):
        # A funcao agora vive no nivel do modulo (o Inbox usa a
        # mesma); o metodo fica como atalho para nao quebrar quem
        # ja chama janela._reflow_linha(...).
        return _reflow_linha(frame, itens)

    def _ajustar_resumo(self, _event=None):
        """O resumo quebra de linha junto com a janela ."""
        try:
            self.resumo_label.configure(
                wraplength=max(200, self.winfo_width() - 40))
        except Exception:
            pass

    def _exportar_csv(self):
        CsvExportWindow(self, self.db, filtros=self.filtros)

    def _exportar_sql(self):
        destino = filedialog.asksaveasfilename(
            title="Exportar .SQL", defaultextension=".sql",
            filetypes=[("SQL", "*.sql")],
            initialdir=str(get_default_downloads_dir()),
            initialfile="octoreach_dump.sql")
        if destino:
            self.db.exportar_sql(destino)
            messagebox.showinfo("Exportado", f"Dump salvo em:\n{destino}")

    def _exportar_escolha(self):
        """Um botao, duas opcoes : pergunta CSV ou SQL."""
        win = ctk.CTkToplevel(self)
        win.title("Exportar")
        win.geometry("320x180")
        win.resizable(False, False)
        win.transient(self)
        win.grab_set()
        ctk.CTkLabel(win, text="Exportar o quê?",
                     font=("Helvetica", 13, "bold")).pack(pady=14)
        var = ctk.StringVar(value="csv")
        ctk.CTkRadioButton(win, text="CSV (a view, com os filtros atuais)",
                           variable=var, value="csv").pack(anchor="w", padx=30, pady=4)
        ctk.CTkRadioButton(win, text="SQL (dump completo do banco)",
                           variable=var, value="sql").pack(anchor="w", padx=30, pady=4)

        def confirmar():
            escolha = var.get()
            win.destroy()
            if escolha == "csv":
                self._exportar_csv()
            else:
                self._exportar_sql()

        ctk.CTkButton(win, text="Exportar", command=confirmar,
                      fg_color=CORES["success_green"]).pack(pady=12)

    def _linha_selecionada(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Nada selecionado",
                                   "Clique numa linha da lista primeiro.")
            return None
        valores = self.tree.item(sel[0], "values")
        return dict(zip(self.COLUNAS, valores))

    def _editar_selecionado(self):
        linha = self._linha_selecionada()
        if linha:
            EditarPerfilWindow(self, self.db, linha, ao_salvar=self._recarregar)

    def _copiar_link_selecionado(self):
        """: copiar o link do
LinkedIn do perfil selecionado na lista."""
        linha = self._linha_selecionada()
        if not linha:
            return  # _linha_selecionada ja avisou
        url = linha.get("URL", "")
        self.clipboard_clear()
        self.clipboard_append(url)
        self.update()
        messagebox.showinfo("Link copiado", f"Link copiado:\n{url}")

    def _restaurar_da_lixeira(self):
        """: na lixeira, antes
de excluir, da para salvar o perfil e tirar ele da lixeira
— ele volta para a lista normal. Restaura so os
selecionados na lista."""
        if not self.mostrar_excluidos_var.get():
            messagebox.showwarning(
                "Marque 'Mostrar lixeira pelo filtro' primeiro",
                "Para restaurar, marque a caixa 'Mostrar lixeira "
                "pelo filtro' — aí a tela mostra SÓ os perfis da "
                "lixeira e dá para escolher quem volta.")
            return
        selecionados = self.tree.selection()
        if not selecionados:
            messagebox.showwarning(
                "Nada selecionado",
                "Selecione na lista quem você quer tirar da lixeira "
                "(pode selecionar mais de um).")
            return
        urls = []
        for item in selecionados:
            valores = self.tree.item(item)["values"]
            if not valores:
                continue
            linha = dict(zip(self.COLUNAS, valores))
            url = (linha.get("URL") or "").strip()
            if url:
                urls.append(url)
        if not urls:
            messagebox.showinfo("Nada para restaurar",
                                "Nenhum perfil selecionado com URL.")
            return
        restaurados = self.db.restaurar_excluidos(urls)
        messagebox.showinfo(
            "Restaurado da lixeira",
            f"{restaurados} perfil(is) tirado(s) da lixeira — "
            "voltaram para a lista normal.")
        self._recarregar()

    def _excluir_excluidos(self):
        """: excluir de uma vez
toda a lixeira que esta na tela. ANTES de apagar, as URLs
vao para a lista de bloqueadas do filtro — se a URL bater
numa captura futura, o perfil ja nasce excluido e nao volta
para a lista (a mesma pessoa curtindo varios posts)."""
        # TRAVA DE SEGURANCA : o botao so apaga o que
        # esta na tela — se a caixa "Mostrar lixeira" estiver
        # desmarcada, a tela mostra os perfis NORMAIS e o botao
        # apagaria eles. Sem essa trava, um clique errado apagava a
        # lista inteira de gente boa.
        if not self.mostrar_excluidos_var.get():
            messagebox.showwarning(
                "Marque 'Mostrar lixeira pelo filtro' primeiro",
                "Para excluir a lixeira, marque a caixa 'Mostrar "
                "lixeira pelo filtro' — aí a tela mostra SÓ eles e "
                "o botão apaga só eles.")
            return
        linhas = [self.tree.item(i)["values"]
                   for i in self.tree.get_children()]
        urls = []
        for valores in linhas:
            if not valores:
                continue
            linha = dict(zip(self.COLUNAS, valores))
            url = (linha.get("URL") or "").strip()
            if url:
                urls.append(url)
        if not urls:
            messagebox.showinfo("Nada para excluir",
                                "A lixeira está vazia.")
            return
        if not messagebox.askyesno(
                "Excluir lixeira",
                f"Excluir {len(urls)} perfil(is) da lixeira?\n\n"
                "As URLs vão para a lista de bloqueadas do filtro, "
                "para não voltarem quando curtirem outro post."):
            return
        from FilterProfile import FiltrarPerfis, normalizar_texto
        filtro = FiltrarPerfis(db=self.db)
        ja = {normalizar_texto(u)
              for u in filtro.strings_proibidas_urls}
        novas = [u for u in urls if normalizar_texto(u) not in ja]
        filtro.strings_proibidas_urls.extend(novas)
        filtro._salvar_filtros()
        apagados = self.db.excluir_perfis_por_urls(urls)
        messagebox.showinfo(
            "Lixeira excluída",
            f"{apagados} perfil(is) apagado(s) do banco.\n"
            f"{len(novas)} URL(s) adicionada(s) às bloqueadas.")
        self._recarregar()

    def _novo_perfil(self):
        NovoPerfilWindow(self, self.db, ao_salvar=self._recarregar)

    def _executar_sql(self):
        sql = self.console.get("1.0", "end").strip()
        try:
            cols, linhas = self.db.executar_select_somente_leitura(sql)
            self.sql_resultado.delete("1.0", "end")
            self.sql_resultado.insert("1.0", " | ".join(cols) + "\n")
            for linha in linhas:
                self.sql_resultado.insert(
                    "end", " | ".join(str(linha.get(c, "")) for c in cols) + "\n")
        except Exception as e:
            self.sql_resultado.delete("1.0", "end")
            self.sql_resultado.insert("1.0", f"Erro: {e}")


class FiltrosWindow(ctk.CTkToplevel):
    """TUDO numa tela só : antes eram
DUAS etapas pedindo a mesma informação — primeiro a tela "O que
você quer filtrar?" (escopo) e depois a janela de filtros com
abas. Agora uma única janela rolável: (1) o que vai para a
peneira — curtidores, empresa, todos ou por data; (2) filtro de
empresa — as empresas proibidas, editáveis (ex.: Empresa X — quem já
trabalhou lá, atual ou anterior, é rejeitado); (3) URLs
bloqueadas — o link do perfil; (4) aplicar. O filtro
aprova/rejeita só o lote escolhido, sem tocar no resto do banco
nem sobrescrever Enviado, Conectado, Bloqueado ou Mensagem
enviada. O filtro de nome saiu em :
só empresa e link do LinkedIn."""

    def __init__(self, parent):
        super().__init__(parent)
        self.db = parent.db
        self.title("Filtros de Perfis")
        self.geometry("700x680")
        self.resizable(True, True)
        self.minsize(560, 420)
        self.transient(parent)
        self.grab_set()
        from FilterProfile import FiltrarPerfis, escopo_para_filtro
        self.filtrador = FiltrarPerfis(db=parent.db)
        self._escopo_para_filtro = escopo_para_filtro
        self._onde, self._params = "", ()
        frame = ctk.CTkScrollableFrame(self)
        frame.pack(fill="both", expand=True, padx=10, pady=10)
        self._frame_filtros = frame
        # ( , video — "as palavras todas
        # elas perdem"): os textos das secoes tinham wraplength fixo
        # (620) e, com a janela menor, sumiam para os lados. Agora a
        # largura do texto acompanha a largura da janela.
        self._desc_labels = []
        # : o bind SEM
        # add="+" SUBSTITUIA o bind interno do CTkScrollableFrame
        # que atualiza a regiao de rolagem — a partir dai o canvas
        # nao tinha scrollregion, a roda do mouse nao rolava e ela
        # nao conseguia ver as secoes de baixo. Com add="+", os dois
        # convivem. O bind no canvas cobre o redimensionar (a largura
        # visivel e a do canvas, nao a do quadro interno).
        frame.bind("<Configure>", lambda _e: self._ajustar_largura_textos(),
                   add="+")
        frame._parent_canvas.bind(
            "<Configure>", lambda _e: self._ajustar_largura_textos(),
            add="+")
        # (o scroll CONTINUOU falhando no PC dela mesmo
        # com o add="+"): a roda agora tem um caminho proprio, que
        # nao depende do mecanismo interno da biblioteca — a janela
        # rola em qualquer versao dela. O "break" impede que o
        # evento chegue ao bind_all e role duas vezes. Em cima de
        # uma caixa de texto, a caixa rola sozinha (o bind dela ja
        # devolve "break" antes de chegar aqui).
        def _rolar_janela(event):
            try:
                canvas = self._frame_filtros._parent_canvas
                if getattr(event, "num", None) == 4:
                    canvas.yview_scroll(-1, "units")
                elif getattr(event, "num", None) == 5:
                    canvas.yview_scroll(1, "units")
                else:
                    canvas.yview_scroll(int(-event.delta / 120), "units")
            except Exception:
                pass
            return "break"
        self.bind("<MouseWheel>", _rolar_janela, add="+")
        self.bind("<Button-4>", _rolar_janela, add="+")
        self.bind("<Button-5>", _rolar_janela, add="+")
        self.after(50, self._ajustar_largura_textos)

        # 1) O que vai para a peneira.
        ctk.CTkLabel(frame, text="1. O que vai para a peneira",
                     font=("Helvetica", 14, "bold")).pack(anchor="w", padx=10, pady=(6, 2))
        desc1 = ctk.CTkLabel(frame, text="O filtro aprova/rejeita só o lote escolhido. "
                             "O resto do banco não é tocado.",
                             font=("Helvetica", 11), justify="left")
        desc1.pack(anchor="w", padx=10)
        self._desc_labels.append(desc1)
        self.escopo_var = ctk.StringVar(value="todos")
        for valor, rotulo in [
                ("todos", "Todos os perfis"),
                ("data", "Por data (capturados em...)"),
                ("ultimos_curtidores", "Últimos curtidores"),
                ("ultima_empresa", "Última empresa"),
                # : filtrar em cima de
                # uma categoria (TI, Operacional...) — nao so por
                # lote/data. "Quero ter um controle maior."
                ("categoria", "Por categoria"),
        ]:
            ctk.CTkRadioButton(frame, text=rotulo, variable=self.escopo_var,
                               value=valor,
                               command=self._atualizar_escopo).pack(
                                   anchor="w", padx=30, pady=3)
        from database import CATEGORIAS_CARGO
        self.categoria_combo = ctk.CTkComboBox(
            frame, values=list(CATEGORIAS_CARGO), width=220)
        self.categoria_combo.pack(padx=30, pady=6, anchor="w")
        self.categoria_combo.set("TI / Sistemas")
        from datetime import datetime
        hoje = datetime.now().strftime("%d-%m-%Y")
        self.data_entry = ctk.CTkEntry(
            frame, width=200, placeholder_text=f"DD-MM-AAAA (ex.: {hoje})")
        self.data_entry.pack(padx=30, pady=6, anchor="w")
        self.data_entry.insert(0, hoje)
        self.escopo_label = ctk.CTkLabel(frame, text="",
                                         font=("Helvetica", 12, "bold"),
                                         justify="left")
        self.escopo_label.pack(anchor="w", padx=10, pady=(2, 8))
        self._desc_labels.append(self.escopo_label)

        # 2) Filtro de empresa (proibidas — atual OU anterior).
        ctk.CTkLabel(frame, text="2. Filtro de empresa — empresas a excluir",
                     font=("Helvetica", 14, "bold")).pack(anchor="w", padx=10, pady=(6, 2))
        desc2 = ctk.CTkLabel(frame, text="Quem trabalha ou JÁ trabalhou numa dessas "
                             "empresas é rejeitado (ex.: Empresa X). Vale para empresa "
                             "atual e para empresas anteriores.",
                             font=("Helvetica", 11),
                             justify="left")
        desc2.pack(anchor="w", padx=10)
        self._desc_labels.append(desc2)
        self.empresas_box = ctk.CTkTextbox(frame, height=70)
        self.empresas_box.pack(fill="x", padx=10, pady=5)
        self._travar_scroll_textbox(self.empresas_box)
        self._atualizar_empresas()
        self.entry_empresa = ctk.CTkEntry(frame, placeholder_text="Digite o nome da empresa")
        self.entry_empresa.pack(fill="x", padx=10, pady=5)
        ctk.CTkButton(frame, text="Adicionar empresa",
                      command=self._adicionar_empresa).pack(padx=10, pady=5)

        # 3) URLs bloqueadas : quando
        # ela exclui os perfis que nao quer, bota a URL aqui — se a
        # URL bater, o perfil e excluido automaticamente na captura,
        # sem precisar refiltrar (a mesma pessoa curtindo varios
        # posts nao volta para a lista).
        ctk.CTkLabel(frame, text="3. URLs bloqueadas",
                     font=("Helvetica", 14, "bold")).pack(anchor="w", padx=10, pady=(6, 2))
        desc3 = ctk.CTkLabel(frame, text="Perfis com essas URLs (ou parte delas) "
                             "são excluídos automaticamente ao serem capturados.",
                             font=("Helvetica", 11),
                             justify="left")
        desc3.pack(anchor="w", padx=10)
        self._desc_labels.append(desc3)
        self.urls_box = ctk.CTkTextbox(frame, height=60)
        self.urls_box.pack(fill="x", padx=10, pady=5)
        self._travar_scroll_textbox(self.urls_box)
        self._atualizar_urls()
        self.entry_url = ctk.CTkEntry(frame, placeholder_text="Cole a URL do perfil (linkedin.com/in/...)")
        self.entry_url.pack(fill="x", padx=10, pady=5)
        ctk.CTkButton(frame, text="Adicionar URL",
                      command=self._adicionar_url).pack(padx=10, pady=5)
        ctk.CTkButton(frame, text="Salvar Filtros", fg_color="#4CAF50",
                      command=self._salvar).pack(pady=10)

        # 4) Aplicar.
        ctk.CTkLabel(frame, text="4. Aplicar filtro",
                     font=("Helvetica", 14, "bold")).pack(anchor="w", padx=10, pady=(6, 2))
        self.tipo_var = ctk.StringVar(value="todos")
        for valor, rotulo in [
                ("todos", "Todos os filtros"),
                ("empresa_atual", "Só Empresa Atual"),
                ("empresa_anterior", "Só Empresa Anterior"),
                # : faltava a
                # opcao de aplicar SO o filtro de URLs.
                ("url", "Só URLs")]:
            ctk.CTkRadioButton(frame, text=rotulo, variable=self.tipo_var,
                               value=valor).pack(anchor="w", padx=30, pady=3)
        self.resultado = ctk.CTkTextbox(frame, height=100)
        self.resultado.pack(fill="x", padx=10, pady=10)
        self._travar_scroll_textbox(self.resultado)
        ctk.CTkButton(frame, text="Aplicar Filtro", command=self._aplicar,
                      fg_color="#4CAF50", font=("Helvetica", 14, "bold"),
                      height=44).pack(fill="x", padx=10, pady=(0, 12))
        self._atualizar_escopo()

    def _ajustar_largura_textos(self, _event=None):
        """: os textos das
secoes nao podem ter largura fixa — com a janela menor,
as palavras sumiam para os lados. A largura do texto
acompanha a largura da janela (a largura VISIVEL, que e a
do canvas — o quadro interno pode ser mais largo que a
janela quando o texto nao cabe). Depois de ajustar, a
regiao de rolagem e refeita para o conteudo novo, senao a
roda do mouse para de descer ate as secoes de baixo."""
        try:
            larg = max(200, self._frame_filtros._parent_canvas.winfo_width() - 40)
            for rotulo in self._desc_labels:
                rotulo.configure(wraplength=larg)
            canvas = self._frame_filtros._parent_canvas

            def _refrescar_rolagem():
                try:
                    caixa = canvas.bbox("all")
                    if caixa:
                        canvas.configure(scrollregion=caixa)
                except Exception:
                    pass
            self.after(10, _refrescar_rolagem)
        except Exception:
            pass

    def _rotulo_escopo(self):
        tipo = self.escopo_var.get()
        return {"todos": "Todos os perfis",
                "data": f"Capturados em {self.data_entry.get().strip()}",
                "ultimos_curtidores": "Últimos curtidores",
                "ultima_empresa": "Última empresa",
                "categoria": f"Categoria: {self.categoria_combo.get()}"}[tipo]

    def _atualizar_escopo(self):
        from datetime import datetime
        tipo = self.escopo_var.get()
        data = None
        categoria = None
        if tipo == "data":
            texto = self.data_entry.get().strip().replace("/", "-")
            try:
                data = datetime.strptime(texto, "%d-%m-%Y").strftime("%d-%m-%Y")
            except ValueError:
                self.escopo_label.configure(
                    text="Aviso: Data inválida — use DD-MM-AAAA.")
                self._onde, self._params = "1 = 0", ()
                return
        if tipo == "categoria":
            categoria = self.categoria_combo.get()
        try:
            self._onde, self._params = self._escopo_para_filtro(
                tipo, data, categoria)
            n = len(self.db.listar_perfis(self._onde, self._params))
        except Exception:
            n = 0
        self.escopo_label.configure(
            text=f"Escopo: {self._rotulo_escopo()}  •  "
                 f"{n} perfil(is) na peneira")

    @staticmethod
    def _travar_scroll_textbox(box):
        """: a janela de filtros
e um CTkScrollableFrame e as caixas de texto dentro dela
tambem rolam — ao rolar o mouse em cima de uma caixa, as DUAS
mexiam ao mesmo tempo. Agora a roda do mouse em cima da caixa
rola SO a caixa (o evento nao sobe para a janela)."""
        def _rolar(event):
            if getattr(event, "num", None) == 4:
                box.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                box.yview_scroll(1, "units")
            else:
                box.yview_scroll(int(-event.delta / 120), "units")
            return "break"
        box.bind("<MouseWheel>", _rolar)
        box.bind("<Button-4>", _rolar)
        box.bind("<Button-5>", _rolar)

    def _atualizar_empresas(self):
        self.empresas_box.delete("1.0", "end")
        for e in self.filtrador.strings_proibidas_empresas:
            self.empresas_box.insert("end", f"• {e}\n")

    def _atualizar_urls(self):
        self.urls_box.delete("1.0", "end")
        for u in self.filtrador.strings_proibidas_urls:
            self.urls_box.insert("end", f"• {u}\n")

    def _adicionar_empresa(self):
        # : a comparacao de duplicado ignora caixa e
        # acento (o filtro ja ignora na hora de casar) — "ZTE" e
        # "zte" nao viram dois itens na lista.
        from FilterProfile import normalizar_texto
        v = self.entry_empresa.get().strip()
        ja = {normalizar_texto(e)
              for e in self.filtrador.strings_proibidas_empresas}
        if v and normalizar_texto(v) not in ja:
            self.filtrador.strings_proibidas_empresas.append(v)
            self._atualizar_empresas()
            self.entry_empresa.delete(0, "end")

    def _adicionar_url(self):
        # : normaliza (sem barra final, minuscula) — a
        # URL colada do navegador vem com barra e o banco guarda
        # sem; sem normalizar, o filtro de URL nunca casava.
        from config import normalizar_url_perfil
        from FilterProfile import normalizar_texto
        v = normalizar_url_perfil(self.entry_url.get())
        ja = {normalizar_texto(u)
              for u in self.filtrador.strings_proibidas_urls}
        if v and normalizar_texto(v) not in ja:
            self.filtrador.strings_proibidas_urls.append(v)
            self._atualizar_urls()
            self.entry_url.delete(0, "end")

    def _salvar(self):
        self.filtrador._salvar_filtros()
        messagebox.showinfo("Sucesso", "Filtros salvos com sucesso!")

    def _aplicar(self):
        self._atualizar_escopo()
        tipo = self.tipo_var.get()
        if tipo == "todos":
            stats = self.filtrador.aplicar_filtro_todos(
                onde=self._onde, params=self._params)
        else:
            stats = self.filtrador.aplicar_filtro_manual(
                tipo, onde=self._onde, params=self._params)
        self.resultado.delete("1.0", "end")
        self.resultado.insert(
            "1.0", f"FILTRO APLICADO — escopo: {self._rotulo_escopo()}\n\n"
                   f"passam: {stats['aprovados']} • "
                   f"removidos da lista: {stats['rejeitados']} • "
                   f"preservados: {stats['preservados']}")


class EditarMensagensWindow(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Editar Mensagens")
        self.geometry("700x600")
        self.resizable(True, True)
        self.minsize(560, 420)
        self.transient(parent)
        self.grab_set()
        from SendMenssage import EnviarMensagem
        self.menssage = EnviarMensagem(db=parent.db)
        self.notebook = ctk.CTkTabview(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)
        self.tab_base = self.notebook.add("Mensagem Base")
        self.tab_reforco = self.notebook.add("Mensagem de Reforço")
        self._setup_tab(self.tab_base, "base")
        self._setup_tab(self.tab_reforco, "reforco")

    def _setup_tab(self, tab, qual):
        ctk.CTkLabel(tab, text="Use {Nome} para personalizar a mensagem.",
                     font=("Helvetica", 11), justify="left").pack(pady=10, padx=20, anchor="w")
        texto_box = ctk.CTkTextbox(tab, height=300)
        texto_box.pack(fill="both", expand=True, padx=20, pady=10)
        atual = (self.menssage.visualizar_texto_salvo() if qual == "base"
                 else self.menssage.visualizar_texto_salvo_reforco())
        if atual != "Nenhum texto salvo":
            texto_box.insert("1.0", atual)
        if qual == "base":
            self.text_base = texto_box
        else:
            self.text_reforco = texto_box
        frame = ctk.CTkFrame(tab)
        frame.pack(fill="x", padx=20, pady=10)
        salvar = (lambda: self._salvar("base")) if qual == "base" else (lambda: self._salvar("reforco"))
        excluir = (lambda: self._excluir("base")) if qual == "base" else (lambda: self._excluir("reforco"))
        ctk.CTkButton(frame, text="Salvar", fg_color="#4CAF50",
                      command=salvar).pack(side="left", padx=5)
        ctk.CTkButton(frame, text="Excluir", fg_color="#F44336",
                      command=excluir).pack(side="left", padx=5)

    def _salvar(self, qual):
        box = self.text_base if qual == "base" else self.text_reforco
        texto = box.get("1.0", "end-1c")
        if texto.strip():
            if qual == "base":
                self.menssage.salvar_novo_texto(texto)
            else:
                self.menssage.salvar_novo_texto_reforco(texto)
            messagebox.showinfo("Sucesso", "Mensagem salva com sucesso!")
        else:
            messagebox.showerror("Erro", "Digite uma mensagem antes de salvar!")

    def _excluir(self, qual):
        if messagebox.askyesno("Confirmar", "Tem certeza que deseja excluir?"):
            box = self.text_base if qual == "base" else self.text_reforco
            if qual == "base":
                self.menssage.excluir_texto_anterior()
            else:
                self.menssage.excluir_texto_anterior_reforco()
            box.delete("1.0", "end")


def _como_lista(resposta):
    """A Voyager devolve as conversas/mensagens como lista ou como
dict com a lista dentro (conversations/results/elements/messages).
O formato exato varia por versao da lib — aceita os dois."""
    if isinstance(resposta, list):
        return resposta
    if isinstance(resposta, dict):
        for chave in ("conversations", "results", "elements", "messages",
                      "items", "data"):
            if isinstance(resposta.get(chave), list):
                return resposta[chave]
    return []


def _texto_data(valor):
    """Data da Voyager -> 'DD-MM-AAAA HH:MM'. Aceita ms desde epoch
(numero ou string) e string ISO 8601 — que e o que a lib devolve
em sentAt (Date -> JSON). Sem data valida, devolve (a coluna
fica vazia: 'se der para ver a data ponha, se não nem precisa')."""
    if valor in (None, ""):
        return ""
    try:
        from datetime import datetime, timezone
        texto = str(valor).strip()
        if "T" in texto:  # ISO 8601, ex.: 2026-01-15T14:30:00.000Z
            dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt.strftime("%d-%m-%Y %H:%M")
        numero = float(texto)
        if numero > 1e12:  # ms
            numero /= 1000
        # UTC, igual ao ramo ISO (o LinkedIn grava em UTC; a hora
        # local da maquina nao pode mudar a data da conversa).
        return datetime.fromtimestamp(numero, tz=timezone.utc).strftime("%d-%m-%Y %H:%M")
    except Exception:
        return ""


class MensagensInboxWindow(ctk.CTkToplevel):
    """Inbox do LinkedIn via Voyager :
lista as conversas (getMessagingInboxConversations) e mostra as
mensagens de cada uma (getMessages), com midia marcada como
VIDEO / IMAGE / FILE / AUDIO. Cruza cada participante com o
banco: mostra quem ja recebeu mensagem, quem pode receber e quem
ja pode receber o reforco (15+ dias) — para decidir para quem
disparar. As chamadas de rede rodam numa thread; a janela nunca
congela."""

    COLUNAS = ["Nome", "Última mensagem", "Data", "Status no banco"]

    def __init__(self, parent, db: Database):
        super().__init__(parent)
        self.db = db
        self.app = parent
        self.title("Inbox — Mensagens do LinkedIn")
        # : a janela era grande
        # demais e a area de mensagens nao descia ate o fim — agora
        # ela e menor e a caixa de mensagens cresce com a janela.
        self.geometry("860x640")
        self.resizable(True, True)
        self.minsize(620, 440)
        # Grade: as linhas fixas sempre cabem; a lista (2) e
        # os baloes (4) dividem o que sobra. Antes era pack —
        # o widget expansivel empacotado por ultimo engolia o
        # espaco e os botoes de baixo nem eram mapeados. A lista
        # tem peso maior e altura minima (e o que ela mais quer
        # ver) — sem isso, com a janela pequena, a lista sumia
        # para 2px e so os baloes ficavam.
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=3, minsize=80)
        self.grid_rowconfigure(4, weight=1, minsize=30)
        self.transient(parent)
        self.anexo_imagem = None
        self.conversas = []
        self.conversa_atual = None
        self.status_label = ctk.CTkLabel(self, text="Carregando inbox...",
                                         font=("Helvetica", 11))
        self.status_label.grid(row=0, column=0, sticky="w", padx=10, pady=(6, 2))
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.grid(row=1, column=0, sticky="ew", padx=10, pady=4)
        ctk.CTkButton(topo, text="Atualizar", command=self._carregar,
                      fg_color=CORES["main_purple"],
                      text_color=CORES["text_color"]).pack(side="left", padx=4)
        ctk.CTkLabel(topo, text="Clique numa conversa para ver as mensagens.",
                     font=("Helvetica", 11)).pack(side="left", padx=8)
        # ( , video — 'se eu diminuir
        # aqui, eu nao tenho acesso a todas as conversas'): o
        # bloco de envio fica sempre visivel (linhas 5-9 da
        # grade); a lista (2) e os baloes (4) dividem o que
        # sobra, em vez de engolirem o espaco dos botoes.
        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.grid(row=9, column=0, sticky="ew", padx=10, pady=(0, 6))
        self._botoes_conversa = []
        rotulo_conv = ctk.CTkLabel(botoes, text="Conversa:",
                                   font=("Helvetica", 11, "bold"))
        self._botoes_conversa.append((rotulo_conv, 70))
        self._botoes_conversa.append((ctk.CTkButton(
            botoes, text="Enviar mensagem",
            command=lambda: self._enviar("instantanea"),
            fg_color=CORES["main_purple"],
            text_color=CORES["text_color"]), 150))
        self._botoes_conversa.append((ctk.CTkButton(
            botoes, text="Enviar 1ª mensagem",
            command=lambda: self._enviar("base"),
            fg_color=CORES["success_green"]), 180))
        # : o rotulo mostra o intervalo de reforco atual
        # (7/15/30+ dias, escolhido no menu e guardado).
        from config import dias_reforco_sql
        dias_reforco = dias_reforco_sql(self.db)
        rotulo_reforco = (f"Enviar reforço ({dias_reforco} dias)"
                          if dias_reforco < 30 else
                          "Enviar reforço (30+ dias)")
        self._botoes_conversa.append((ctk.CTkButton(
            botoes, text=rotulo_reforco,
            command=lambda: self._enviar("reforco"),
            fg_color=CORES["success_green"]), 200))
        self._botoes_conversa.append((ctk.CTkButton(
            botoes, text="Anexar imagem",
            command=self._anexar_imagem), 140))
        self._botoes_conversa.append((ctk.CTkButton(
            botoes, text="Editar mensagens",
            command=lambda: self.app.editar_mensagens()), 150))
        botoes.bind("<Configure>",
                    lambda _e: _reflow_linha(botoes,
                                             self._botoes_conversa))
        self.after(50, lambda: _reflow_linha(botoes,
                                             self._botoes_conversa))
        # : quando ela diminuia
        # a janela, as fileiras de botoes sumiam para os lados e os
        # botoes de envio ficavam comidos embaixo. Agora as duas
        # fileiras quebram para a linha de baixo (_reflow_linha, o
        # mesmo do Observador) e nada some.
        massa = ctk.CTkFrame(self, fg_color="transparent")
        massa.grid(row=8, column=0, sticky="ew", padx=10, pady=(2, 2))
        self._botoes_massa = []
        rotulo_massa = ctk.CTkLabel(massa, text="Em massa:",
                                    font=("Helvetica", 11, "bold"))
        self._botoes_massa.append((rotulo_massa, 70))
        # Os comandos sao lambdas (nao acesso direto): o Inbox pode
        # ser aberto sem o app completo (ex.: nos testes, self.app
        # cai no master) e o acesso direto estouraria AttributeError
        # ja na construcao da janela.
        for texto, comando in [
                ("Todas as 1ªs mensagens", "enviar_novas"),
                ("Reforço em massa", "enviar_reforco"),
                ("Todas as mensagens", "enviar_todas"),
                ("Todos que já conversei", "enviar_ja_conversados")]:
            # O nome do metodo (nao a lambda): no loop, a lambda
            # capturaria sempre o ULTIMO comando.
            btn = ctk.CTkButton(
                massa, text=texto,
                command=lambda nome=comando: getattr(self.app, nome)(),
                fg_color=CORES["success_green"])
            self._botoes_massa.append((btn, len(texto) * 8 + 40))
        massa.bind("<Configure>",
                   lambda _e: _reflow_linha(massa, self._botoes_massa))
        self.after(50, lambda: _reflow_linha(massa, self._botoes_massa))
        # : o envio mora AQUI no
        # Inbox, em duas fileiras — em massa (para todo mundo) e para
        # a conversa selecionada. O reforco em massa pergunta os dias
        # (7/15/30), igual ao menu antigo.
        # : o rotulo do anexo fica FORA da grade enquanto
        # nao ha anexo (vazio, ele comia 28px). So aparece quando
        # ela anexa uma imagem (_anexar_imagem) e some depois do
        # envio (_apos_envio).
        self.anexo_label = ctk.CTkLabel(self, text="",
                                        font=("Helvetica", 11))
        # Envio : a Voyager NAO tem
        # envio — a lib so le. O envio usa o Chrome do app (Selenium,
        # o mesmo fluxo de EnviarMensagem): mensagem digitada na hora,
        # 1a mensagem (texto_base) ou reforco de 15 dias (texto_reforco,
        # editados em "Editar Mensagens").
        self.envio_label = ctk.CTkLabel(
            self, text="Enviar mensagem para: (clique numa conversa)",
            font=("Helvetica", 11, "bold"))
        self.envio_label.grid(row=5, column=0, sticky="w", padx=10)
        self.compor_box = ctk.CTkTextbox(self, height=32)
        self.compor_box.grid(row=6, column=0, sticky="ew", padx=10, pady=(2, 4))
        tree_frame = ctk.CTkFrame(self, fg_color="transparent")
        tree_frame.grid(row=2, column=0, sticky="nsew", padx=10, pady=4)
        # : a lista mostrava 10
        # linhas e, com a janela pequena, o conteudo passava de
        # 440px — o packer nem mapeava as fileiras de botoes de
        # baixo. Com 5 linhas visiveis (a lista rola), tudo cabe.
        self.tree = ttk.Treeview(tree_frame, columns=self.COLUNAS,
                                 show="headings", height=5)
        for col, larg in [("Nome", 200), ("Última mensagem", 340),
                          ("Data", 130), ("Status no banco", 240)]:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=larg)
        vsb = ttk.Scrollbar(tree_frame, orient="vertical",
                            command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal",
                            command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._mostrar_mensagens())
        ctk.CTkLabel(self, text="Mensagens da conversa",
                     font=("Helvetica", 11, "bold")).grid(row=3, column=0, sticky="w", padx=10)
        # ( , video — "um modo melhor de
        # visualizar essas msgs"): a conversa era um bloco de texto
        # corrido, sem separar quem falou. Agora sao BALOES, como no
        # chat do LinkedIn: as dela a direita (roxo) e as da outra
        # pessoa a esquerda (cinza), cada um com nome e data. A area
        # cresce com a janela e desce ate a ultima mensagem.
        # : a janela era curta
        # demais e os botoes de envio sumiam para baixo — a caixa de
        # mensagens tinha altura fixa de 170 e nao encolhia. Agora
        # ela comeca menor (90) e encolhe junto com a janela, e as
        # fileiras de botoes quebram para a linha de baixo.
        self.caixa_scroll = ctk.CTkScrollableFrame(self, height=90)
        self.caixa_scroll.grid(row=4, column=0, sticky="nsew", padx=10, pady=(0, 6))
        self._carregar()

    def _anexar_imagem(self):
        """: escolher uma imagem para
mandar junto na proxima mensagem desta conversa."""
        from tkinter import filedialog
        import os
        caminho = filedialog.askopenfilename(
            title="Escolher imagem",
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.gif *.webp"),
                       ("Todos os arquivos", "*.*")])
        if caminho:
            self.anexo_imagem = caminho
            self.anexo_label.configure(
                text=f"Imagem anexada: {os.path.basename(caminho)} "
                     "(vai junto na próxima mensagem)")
            self.anexo_label.grid(row=7, column=0, sticky="w", padx=10)

    # ---- carregamento (thread) ---------------------------------------
    def _carregar(self):
        self.status_label.configure(text="Carregando inbox...")
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._limpar_caixa()
        threading.Thread(target=self._carregar_thread, daemon=True).start()

    def _carregar_thread(self):
        try:
            app = self.app
            if app._obter_driver() is None:
                return self.after(0, lambda: self.status_label.configure(
                    text="Chrome não abriu — não consegui carregar o inbox."))
            voyager = app._obter_voyager(solicitar=True, atualizar_barra=False)
            if voyager is None:
                return self.after(0, lambda: self.status_label.configure(
                    text="Sem Voyager — faça login no LinkedIn no Chrome "
                         "do app e clique em Atualizar."))
            identifier = self._meu_identifier(voyager)
            if not identifier:
                return self.after(0, lambda: self.status_label.configure(
                    text="Não consegui descobrir seu identificador do "
                         "LinkedIn (getMe sem publicIdentifier)."))
            resposta = voyager.get_messaging_inbox_conversations(identifier)
            conversas = _como_lista(resposta)
            linhas = [self._linha_conversa(c) for c in conversas]
            self.after(0, lambda: self._mostrar_linhas(linhas))
        except Exception as e:
            # : um lambda dentro
            # de `after(0, ...)` NAO pode ler a variavel `e` do except
            # — o Python apaga `e` quando o bloco except termina, e o
            # lambda estoura NameError quando roda depois. Captura a
            # mensagem ANTES, numa variavel comum.
            msg = f"Erro ao carregar o inbox: {e}"
            self.after(0, lambda: self.status_label.configure(text=msg))

    def _meu_identifier(self, voyager) -> str:
        """publicIdentifier da propria conta (getMe), que o
getMessagingInboxConversations pede como `identifier`."""
        try:
            me = voyager.get_me() or {}
        except Exception:
            return ""
        if isinstance(me, dict):
            for chave in ("publicIdentifier", "vanityName"):
                if me.get(chave):
                    return str(me[chave])
            for sub in ("miniProfile", "profile", "member"):
                mini = me.get(sub)
                if isinstance(mini, dict):
                    for chave in ("publicIdentifier", "vanityName"):
                        if mini.get(chave):
                            return str(mini[chave])
        return ""

    def _linha_conversa(self, conversa: dict):
        # (3a parte — todas as linhas saiam "(sem nome)"):
        # a lib JA devolve a conversa limpa (organizeInbox): fullName,
        # headline, lastMessage {text, sentAt}, unreadCount — e NAO
        # tem "participants". A versao antiga procurava participants
        # e por isso nunca achava o nome. lastMessage.sentAt vem como
        # string ISO (Date -> JSON); _texto_data agora le ISO.
        nome = (conversa.get("fullName") or
                f"{conversa.get('firstName', '')} "
                f"{conversa.get('lastName', '')}".strip())
        if not nome:
            participantes = (conversa.get("participants")
                             or conversa.get("members") or [])
            if isinstance(participantes, dict):
                participantes = [participantes]
            for p in participantes:
                if not isinstance(p, dict):
                    continue
                nome = (p.get("name") or p.get("fullName") or
                        f"{p.get('firstName', '')} "
                        f"{p.get('lastName', '')}".strip() or
                        p.get("publicIdentifier") or p.get("vanityName") or "")
                if nome:
                    break
        nome = nome or "(sem nome)"
        nao_lidas = conversa.get("unreadCount") or 0
        if nao_lidas:
            nome = f"{nome} • {nao_lidas} não lida(s)"
        ultima = conversa.get("lastMessage") or {}
        if not isinstance(ultima, dict):
            ultima = {}
        texto = (ultima.get("text") or ultima.get("body") or
                 conversa.get("lastMessageText") or conversa.get("snippet") or "")
        data = _texto_data(ultima.get("sentAt") or ultima.get("createdAt")
                           or ultima.get("timestamp"))
        urn = conversa.get("urn") or conversa.get("entityUrn") or conversa.get("id") or ""
        status_banco, url = self._status_e_url_no_banco(nome)
        return {"nome": nome, "texto": str(texto)[:120], "data": data,
                "urn": urn, "url": url, "status_banco": status_banco}

    def _status_e_url_no_banco(self, nome: str) -> tuple[str, str]:
        """Cruza o participante com o banco pelo nome: ja recebeu msg?
pode receber? reforco pronto? Retorna (status, url do perfil)
— a URL e o que o envio usa para abrir o chat no Chrome."""
        nome_limpo = (nome or "").split(" • ")[0]
        if not nome_limpo or nome_limpo == "(sem nome)":
            return "—", ""
        try:
            linhas = self.db.buscar_view({"busca": nome_limpo})
        except Exception:
            return "—", ""
        if not linhas:
            return "Não está no banco", ""
        linha = linhas[0]
        url = linha.get("URL", "") or ""
        status = linha.get("Status_Conexao", "") or ""
        ultima = linha.get("Ultima_Mensagem", "") or ""
        dias = linha.get("Dias_Desde_Ultima_Mensagem")
        if status == "Mensagem enviada" and ultima:
            try:
                dias_n = int(dias) if dias not in (None, "") else 0
            except Exception:
                dias_n = 0
            # : o intervalo de reforco e o escolhido (7/15/30+),
            # nao mais fixo em 15 dias.
            from config import dias_reforco_sql
            dias_reforco = dias_reforco_sql(self.db)
            if dias_n >= dias_reforco:
                return f"Mensagem enviada ({ultima}) — REFORÇO PRONTO", url
            return (f"Mensagem enviada ({ultima}) — aguardando "
                    f"{dias_reforco} dias", url)
        if status == "Conectado" and not ultima:
            return "Conectado — PODE ENVIAR MSG", url
        if status == "Bloqueado":
            return "Bloqueado (snapshot antigo)", url
        if ultima:
            return f"{status} — última msg {ultima}", url
        return status or "—", url

    def _mostrar_linhas(self, linhas):
        self.conversas = linhas
        for linha in linhas:
            self.tree.insert("", "end", values=(
                linha["nome"], linha["texto"], linha["data"],
                linha["status_banco"]))
        self.status_label.configure(
            text=f"{len(linhas)} conversas — clique numa para ver as mensagens.")

    # ---- mensagens de uma conversa -------------------------------------
    def _mostrar_mensagens(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        if idx >= len(self.conversas):
            return
        self.conversa_atual = self.conversas[idx]
        nome = self.conversa_atual.get("nome", "")
        self.envio_label.configure(
            text=f"Enviar mensagem para: {nome}")
        urn = self.conversa_atual.get("urn", "")
        if not urn:
            self._mostrar_texto("Esta conversa não tem URN — não dá para buscar as mensagens.")
            return
        self._mostrar_texto("Carregando mensagens...")
        threading.Thread(target=self._carregar_mensagens_thread,
                         args=(urn,), daemon=True).start()

    # ---- envio (Selenium; a Voyager so le) ------------------------------
    def _enviar(self, tipo):
        conv = self.conversa_atual
        if not conv:
            messagebox.showwarning("Nenhuma conversa",
                                   "Clique numa conversa primeiro.")
            return
        url = conv.get("url") or ""
        if not url:
            messagebox.showwarning(
                "Sem link no banco",
                f"{conv.get('nome', '')} não está no banco — o envio "
                "abre o perfil dele no Chrome. Adicione o perfil por "
                "link no Observador SQL ('Novo perfil') e tente de novo.")
            return
        if tipo == "instantanea":
            texto = self.compor_box.get("1.0", "end-1c").strip()
            # : vale mandar so a imagem, sem texto.
            if not texto and not self.anexo_imagem:
                messagebox.showwarning("Mensagem vazia",
                                       "Digite a mensagem ou anexe uma imagem "
                                       "antes de enviar.")
                return
            tipo_msg = "instantanea"
        else:
            from SendMenssage import EnviarMensagem
            env = EnviarMensagem(db=self.db)
            texto = (env.texto_base if tipo == "base"
                     else env.texto_reforco)
            if not texto.strip():
                messagebox.showwarning(
                    "Texto vazio",
                    "O texto " + ("base" if tipo == "base" else "de reforço") +
                    " está vazio — edite em 'Editar Mensagens' no menu.")
                return
            tipo_msg = "primeira" if tipo == "base" else "reforco"
        self.envio_label.configure(text="Enviando... (aguardando o Chrome)")
        imagem = self.anexo_imagem
        threading.Thread(target=self._enviar_thread,
                         args=(conv, texto, tipo_msg, imagem), daemon=True).start()

    def _enviar_thread(self, conv, texto, tipo_msg, imagem=None):
        try:
            driver = self.app._obter_driver()
            if driver is None:
                return self.after(0, lambda: messagebox.showerror(
                    "Chrome não abriu", "Não consegui abrir o Chrome do app."))
            from SendMenssage import EnviarMensagem
            env = EnviarMensagem(driver=driver, db=self.db)
            nome = (conv.get("nome") or "").split(" • ")[0]
            driver.get(conv["url"])
            time.sleep(2)
            estado = env._abrir_compositor({"nome": nome})
            if estado != "compositor":
                return self.after(0, lambda: messagebox.showerror(
                    "Não consegui enviar",
                    "Não consegui abrir o compositor de mensagem no perfil."))
            resultado = env._enviar_texto({"nome": nome}, texto, imagem=imagem)
            if resultado != "enviada":
                return self.after(0, lambda: messagebox.showerror(
                    "Não consegui enviar", resultado))
            perfil = self.db.listar_perfis("url = ?", (conv["url"],))
            if perfil:
                self.db.upsert_perfil(nome, conv["url"],
                                      status_conexao="Mensagem enviada")
                self.db.registrar_mensagem(perfil[0]["id"], tipo_msg, texto)
            self.after(0, self._apos_envio)
        except Exception as e:
            # Mesmo bug do lambda/`e` : a mensagem e
            # capturada antes do lambda — foi esse NameError que a
            # viu no lugar do erro real do envio.
            msg = str(e)
            self.after(0, lambda: messagebox.showerror(
                "Não consegui enviar", msg))
        finally:
            try:
                env._fechar_chat()
            except Exception:
                pass

    def _apos_envio(self):
        self.compor_box.delete("1.0", "end")
        self.anexo_imagem = None
        self.anexo_label.configure(text="")
        self.anexo_label.grid_remove()
        self.envio_label.configure(
            text=f"Enviada para: "
                 f"{(self.conversa_atual or {}).get('nome', '')}")
        self._mostrar_mensagens()
        self._carregar()

    def _carregar_mensagens_thread(self, urn):
        try:
            voyager = self.app.voyager
            if voyager is None or not voyager.vivo():
                voyager = self.app._obter_voyager(solicitar=False,
                                                  atualizar_barra=False)
            if voyager is None:
                return self.after(0, lambda: self._mostrar_texto(
                    "Sem Voyager — faça login no LinkedIn no Chrome "
                    "do app e clique em Atualizar."))
            mensagens = _como_lista(voyager.get_messages(urn))
            self.after(0, lambda: self._mostrar_bolhas(mensagens))
        except Exception as e:
            # Mesmo bug do lambda/`e` : captura antes.
            msg = f"Erro ao carregar as mensagens: {e}"
            self.after(0, lambda: self._mostrar_texto(msg))

    def _limpar_caixa(self):
        """Esvazia a area de mensagens (os baloes sao widgets)."""
        for w in self.caixa_scroll.winfo_children():
            w.destroy()

    def _mostrar_texto(self, texto):
        """Aviso/status/erro na area de mensagens (uma linha so)."""
        self._limpar_caixa()
        ctk.CTkLabel(self.caixa_scroll, text=texto,
                     font=("Helvetica", 12), justify="left",
                     wraplength=600).pack(anchor="w", padx=10, pady=10)

    def _mostrar_bolhas(self, mensagens):
        """: a conversa em
BALOES, como no chat do LinkedIn — as dela a direita (roxo)
e as da outra pessoa a esquerda (cinza), cada uma com nome
e data. Antes era um bloco de texto corrido."""
        self._limpar_caixa()
        itens = self._extrair_mensagens(mensagens)
        if not itens:
            self._mostrar_texto("Nenhuma mensagem nesta conversa.")
            return
        for item in itens:
            eu = item["eu"]
            linha = ctk.CTkFrame(self.caixa_scroll, fg_color="transparent")
            linha.pack(fill="x", padx=6, pady=3)
            cor = CORES["main_purple"] if eu else "#3A3A3A"
            cor_texto = CORES["text_color"] if eu else "white"
            bolha = ctk.CTkFrame(linha, fg_color=cor, corner_radius=12)
            bolha.pack(side="right" if eu else "left", padx=4)
            cabecalho = item["remetente"] + (
                f"  •  {item['data']}" if item["data"] else "")
            ctk.CTkLabel(bolha, text=cabecalho,
                         font=("Helvetica", 10, "bold"),
                         text_color=cor_texto).pack(anchor="w", padx=10,
                                                    pady=(6, 0))
            ctk.CTkLabel(bolha, text=item["texto"] or "(sem texto)",
                         font=("Helvetica", 12), text_color=cor_texto,
                         wraplength=460, justify="left").pack(
                             anchor="w", padx=10, pady=(0, 6))
        # Desce ate a ultima mensagem quando a conversa abre.
        self.after(50, self._rolar_caixa_ate_fim)

    def _rolar_caixa_ate_fim(self):
        try:
            self.caixa_scroll._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def _extrair_mensagens(self, mensagens) -> list[dict]:
        """Parse das mensagens da lib para {remetente, eu, data,
texto}. A lib devolve {id, text, sentAt, media: {type, url,
...}, sender: {fullName, profilePicture, isSelf}} — da mais
recente para a mais antiga; aqui sai da mais antiga para a
mais recente, para ler a conversa. Usado pelos baloes e
pelo texto simples (_formatar_mensagens)."""
        itens = []
        for m in reversed(list(mensagens or [])):
            if not isinstance(m, dict):
                # Item cru (nao e dict): o texto simples mostra ele
                # sozinho, sem cabecalho (comportamento antigo).
                itens.append({"remetente": "—", "eu": False, "data": "",
                              "texto": str(m), "cru": True})
                continue
            remetente = "—"
            eu = False
            sender = m.get("sender")
            if isinstance(sender, dict):
                nome = sender.get("fullName") or ""
                if sender.get("isSelf"):
                    eu = True
                    remetente = f"{nome} (você)" if nome else "Você"
                else:
                    remetente = nome or "—"
            elif isinstance(sender, str):
                remetente = sender
            elif m.get("senderName"):
                remetente = str(m.get("senderName"))
            else:
                de = m.get("from")
                if isinstance(de, dict):
                    remetente = de.get("fullName") or de.get("name") or "—"
                elif de:
                    remetente = str(de)
            texto = m.get("text") or m.get("body") or m.get("message") or ""
            midia = m.get("media")
            if isinstance(midia, dict):
                tipo = str(midia.get("type") or "").upper()
                if tipo in ("VIDEO", "IMAGE", "FILE", "AUDIO"):
                    nome_arq = midia.get("fileName") or ""
                    texto = (f"[mídia: {tipo}"
                             + (f" — {nome_arq}" if nome_arq else "")
                             + "]" + (f" {texto}" if texto else ""))
                elif midia:
                    texto = "[mídia]" + (f" {texto}" if texto else "")
            data = _texto_data(m.get("sentAt") or m.get("createdAt")
                               or m.get("timestamp"))
            itens.append({"remetente": remetente, "eu": eu, "data": data,
                          "texto": texto})
        return itens

    def _formatar_mensagens(self, mensagens) -> str:
        # (3a parte — a caixa mostrava o dict cru do
        # remetente): o texto simples continua existindo (os testes
        # cobrem ele) — os baloes usam o mesmo parse
        # (_extrair_mensagens). Midia marcada pelo tipo.
        itens = self._extrair_mensagens(mensagens)
        if not itens:
            return "Nenhuma mensagem nesta conversa."
        linhas = []
        for item in itens:
            if item.get("cru"):
                linhas.append(item["texto"])
                continue
            cabecalho = item["remetente"] + (
                f"  •  {item['data']}" if item["data"] else "")
            linhas.append(f"{cabecalho}\n{item['texto']}"
                         if item["texto"] else cabecalho)
        return "\n\n".join(linhas)


class JanelaVisualizacao(ctk.CTkToplevel):
    def __init__(self, parent, title, texto):
        super().__init__(parent)
        self.title(title)
        self.geometry("600x400")
        self.resizable(True, True)
        self.minsize(480, 300)
        self.transient(parent)
        ctk.CTkLabel(self, text=texto, font=("Helvetica", 12),
                     justify="left", wraplength=550).pack(pady=20, padx=20)


if __name__ == "__main__":
    app = OctoReachApp()
    app.mainloop()
