import os
import subprocess
import ssl
import tkinter as tk
from selenium import webdriver
from selenium_stealth import stealth
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
#Evitar erro de SSL

ssl._create_default_https_context = ssl._create_unverified_context

class NavegadorLinkedInWindows:
    def __init__(self):
        self.driver = None
        self.perfil_dir = None
        self.tamanho_janela = (1100, 800)
    
    def configurar_chrome(self):
        """Localiza o Chrome e baixa/configura os drivers necessários"""
        print("Configurando Chrome...")
        
        # Tentar encontrar o Chrome em locais comuns do Windows
        caminhos_chrome = [
            "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
            "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
            os.path.expanduser("~\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe")
        ]
        
        chrome_path = None
        for caminho in caminhos_chrome:
            if os.path.exists(caminho):
                chrome_path = caminho
                print(f"Chrome encontrado em: {chrome_path}")
                break
        
        if not chrome_path:
            # Tentar encontrar via registro do Windows
            try:
                result = subprocess.run(
                    ['reg', 'query', '~\\~\\Microsoft\\Windows\\CurrentVersion\\App Paths\\chrome.exe', '/ve'],
                    capture_output=True, text=True
                )
                if result.returncode == 0:
                    for line in result.stdout.split('\n'):
                        if 'REG_SZ' in line:
                            chrome_path = line.split('REG_SZ')[1].strip()
                            print(f"Chrome encontrado via registro: {chrome_path}")
                            break
            except:
                pass
        
        if not chrome_path:
            print("Chrome não encontrado. Tentando usar o Chrome padrão do sistema...")
        
        # Configurar diretório do perfil
        self.perfil_dir = os.path.expanduser("~\\LinkedinUser")
        if not os.path.exists(self.perfil_dir):
            os.makedirs(self.perfil_dir)
            print(f"Diretório do perfil criado: {self.perfil_dir}")
        
        # Baixar e configurar o ChromeDriver automaticamente
        try:
            driver_path = ChromeDriverManager().install()
            print(f"ChromeDriver configurado em: {driver_path}")
            return True
        except Exception as e:
            print(f"Erro ao configurar ChromeDriver: {e}")
            return False
    
    def abrir_linkedin(self):
        """Abre o Chrome no LinkedIn com o diretório LinkedinUser"""
        
        try:
            if not self.configurar_chrome():
                print("Falha na configuração do Chrome")
                return False
            
            print("Abrindo LinkedIn...")
            
            # Configurar opções do Chrome
            options = Options()
            
            # Definir diretório do perfil
            options.add_argument(f"--user-data-dir={self.perfil_dir}")
            options.add_argument(f"--window-size={self.tamanho_janela}")
            
            # Configurações para evitar detecção
            options.add_argument("--disable-blink-features=AutomationControlled")
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option("useAutomationExtension", False)
            options.add_argument("--disable-webrtc")
            options.add_argument("--disable-features=WebRtcHideLocalIpsWithMdns")
            options.add_argument("--disable-extensions")
            options.add_argument("--use-fake-ui-for-media-stream")
            options.add_argument("--disable-infobars")
            

            # Inicializar driver
            try:
                service = Service(ChromeDriverManager().install())
                self.driver = webdriver.Chrome(service=service, options=options)
            except Exception as e:
                print(f"Erro com webdriver_manager: {e}")
                print("Tentando sem webdriver_manager...")
                service = Service()
                self.driver = webdriver.Chrome(service=service, options=options)

            
            # Scripts stealth adicionais
            self.driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            
            stealth(self.driver,
                    languages=["pt-BR"],
                    vendor="Google Inc.",
                    platform="Win32",
                    webgl_vendor="Intel Inc.",
                    renderer="Intel Iris OpenGL Engine",
                    fix_hairline=True,
                    )

            # Abrir LinkedIn
            self.driver.get("https://linkedin.com/")
            print("Pronto para uso.")
            
            return self.driver
            
        except Exception as e:
            print(f"Erro ao abrir LinkedIn: {e}")
            return None
    def obter_resolucao_tela(self):
        """Obtém a resolução da tela do usuário e define o tamanho ideal para o Chrome"""
        try:
            # Cria uma janela Tkinter temporária para detectar resolução
            root = tk.Tk()
            root.withdraw()  # Esconde a janela
            
            # Obtém a resolução da tela
            largura_tela = root.winfo_screenwidth()
            altura_tela = root.winfo_screenheight()
            
            # Define tamanhos baseados na resolução
            if largura_tela >= 1920 and altura_tela >= 1080:
                # Full HD ou superior - usa tamanho confortável
                self.tamanho_app = "1100,800"
            elif largura_tela >= 1600 and altura_tela >= 900:
                # HD+ - tamanho um pouco menor
                self.tamanho_app = "900,600"
            elif largura_tela >= 1366 and altura_tela >= 768:
                # Laptops comuns
                self.tamanho_app = "700,400"
            else:
                # Resoluções menores
                self.tamanho_app = "500,100"
            
            root.destroy()
            return True
            
        except Exception as e:
            print(f"⚠️ Erro ao obter resolução: {e}")
            # Usa tamanho padrão
            self.tamanho_app = "1260,968"
            return False
    
    def fechar_programa(self):
        """Fecha o Chrome e encerra o programa"""
        print("Fechando programa...")
        
        if self.driver:
            try:
                self.driver.quit()
                print("Navegador fechado.")
            except Exception as e:
                print(f"Erro ao fechar navegador: {e}")
        
