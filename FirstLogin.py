"""Autenticacao obrigatoria via cookies li_at + JSESSIONID ( sec. 3).
O que estava quebrado na 0.3v (e foi REMOVIDO):
- Digitar login/senha de LoginLinkedin.json em XPaths antigos.
- Dois metodos verificar_login com o mesmo nome (o 2o apagava o 1o).
- Salvar_login usava self.login_linkedin / self.senha_linkedin que
nunca existiam como atributos (NameError latente).
- ssl._create_unverified_context.
O que vale agora :
- Antes de qualquer operacao Voyager, verificar li_at + JSESSIONID
(em memoria ou lidos do Chrome ~/LinkedinUser via driver.get_cookies ).
- Sem cookies (ainda nao logou no Chrome do app): o app ESPERA o
login acontecer naquele Chrome — le os cookies dele a cada 2s ate
o li_at aparecer (ate 3 min) — e continua sozinho. Nada para
colar, nenhum botao para clicar.
- Normalizar JSESSIONID: remover aspas e prefixo ajax:.
- Bloqueio rigido: sem login no Chrome depois da espera -> API
Voyager bloqueada naquela operacao (tenta de novo depois).
- NUNCA gravar li_at, JSESSIONID ou senhas em SQLite, .csv, .json ou logs.
LoginLinkedin.json nao e mais lido nem escrito por este modulo.
- verificar_login chamava GET /voyager/api/me TODA vez, de um cliente
HTTP diferente (requests, UA Windows) do navegador onde a sessao
estava (Firefox, Linux). Reusar os cookies em outro cliente pode
fazer o LinkedIn invalidar a sessao — o LinkedIn "fechou"
(pediu senha de novo) logo depois de colar o li_at. Agora: cookies
ja validados uma vez (em memoria) ou lidos do Chrome controlado
(prova de login) NAO sao revalidados por rede; a validacao por rede
so acontece UMA vez, para cookies colados a mao. Se expirarem, a
propria chamada Voyager devolve 401 e a sessao e limpa ai.
- A janela de cookies era criada DENTRO da thread de trabalho
(Tkinter fora da thread principal trava/fecha o app — no video a
janela do OctoReach some depois de colar os cookies). Em
a janela de colar foi REMOVIDA de vez: a coleta e so automatica
(ler do Chrome + esperar o login nele), entao verificar_login
nao toca em Tk e pode rodar na thread de trabalho.
- Cookies do Firefox nao servem — sao o caminho mais curto para a
sessao daquele navegador cair. So vale o Chrome do app."""
from __future__ import annotations

import sys
import time

import requests

from voyager_client import VoyagerAuthError, normalizar_jsessionid

ME_URL = "https://www.linkedin.com/voyager/api/me"


def _user_agent() -> str:
    if sys.platform == "win32":
        so = "Windows NT 10.0; Win64; x64"
    elif sys.platform == "darwin":
        so = "Macintosh; Intel Mac OS X 10_15_7"
    else:
        so = "X11; Linux x86_64"
    return (f"Mozilla/5.0 ({so}) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


HEADERS_BASE = {
    "User-Agent": _user_agent(),
    "Accept": "application/json",
    "x-li-lang": "pt_BR",
}


def normalizar_cookies(li_at: str, jsessionid: str) -> tuple[str, str]:
    return (li_at or "").strip(), normalizar_jsessionid(jsessionid)


def validar_cookies(li_at: str, jsessionid: str, timeout: int = 15) -> bool:
    """Valida a sessao contra /voyager/api/me. False = expirada/invalida."""
    li_at, jsessionid = normalizar_cookies(li_at, jsessionid)
    if not li_at or not jsessionid:
        return False
    headers = dict(HEADERS_BASE)
    headers["csrf-token"] = f"ajax:{jsessionid}"
    headers["Cookie"] = f'li_at={li_at}; JSESSIONID="ajax:{jsessionid}"'
    try:
        resp = requests.get(ME_URL, headers=headers, timeout=timeout)
        return resp.status_code == 200
    except requests.RequestException:
        return False


def obter_cookies_do_driver(driver) -> tuple[str, str]:
    """Le li_at/JSESSIONID do Chrome controlado (perfil ~/LinkedinUser)."""
    li_at = jsessionid = ""
    try:
        for c in driver.get_cookies() or []:
            if c.get("name") == "li_at":
                li_at = c.get("value", "")
            elif c.get("name") == "JSESSIONID":
                jsessionid = c.get("value", "")
    except Exception:
        pass
    return normalizar_cookies(li_at, jsessionid)


def obter_cookie_completo_do_driver(driver) -> tuple[str | None, str]:
    """Monta o header `Cookie` COMPLETO com os cookies do Chrome
controlado . Por que: a lib, em src/core/config.ts,
envia os cookies CONGELADOS DO AUTOR (bcookie, li_sugr, AMCV,
_guid, lms_ads, lms_analytics, lidc...) junto com o li_at e o
JSESSIONID dela — o LinkedIn ve uma sessao que nao fecha (li_at
de um navegador, bcookie/lidc de outro, de meses atras) e devolve
302 mesmo com o LinkedIn logado no Chrome. O navegador funciona
porque manda o conjunto CONSISTENTE dele. Este header reproduz
exatamente esse conjunto: `nome=valor; nome2=valor2`, com aspas
nos valores que tem espaco/`;`/`,` (como o proprio navegador
faz — e o JSESSIONID ja vem com as aspas do Chrome). So vai para
o stdin do bridge; nunca para log, disco ou memoria do app.
Devolve (cookie, motivo): motivo e 'ok', 'sem_driver',
'leitura_falhou', 'sem_li_at' ou 'sem_cookies' — o motivo aparece
no Status quando cai para o cookie minimo, para nao adivinhar
no escuro por que o completo nao veio ."""
    if driver is None:
        return None, "sem_driver"
    try:
        brutos = driver.get_cookies() or []
    except Exception:
        return None, "leitura_falhou"
    partes: list[str] = []
    tem_li_at = False
    for c in brutos:
        nome = (c.get("name") or "").strip()
        valor = c.get("value") or ""
        if not nome or not valor:
            continue
        dominio = (c.get("domain") or "").strip().lower()
        if dominio and not dominio.lstrip(".").endswith("linkedin.com"):
            continue
        if nome == "li_at":
            tem_li_at = True
        if any(ch in valor for ch in (" ", ";", ",", "\t")) and not (
            len(valor) >= 2 and valor.startswith('"') and valor.endswith('"')
        ):
            valor = f'"{valor}"'
        partes.append(f"{nome}={valor}")
    if not tem_li_at:
        return None, "sem_li_at"
    if not partes:
        return None, "sem_cookies"
    return "; ".join(partes), "ok"


class LoginNoLinkedin:
    """Sessao em memoria. Nao persiste credencial alguma."""

    def __init__(self, driver=None):
        self.driver = driver
        self.li_at: str | None = None
        self.jsessionid: str | None = None
        # Cookie COMPLETO da sessao : capturado
        # JUNTO com li_at/JSESSIONID, no instante em que os cookies
        # sao lidos do Chrome — e o conjunto consistente do navegador.
        # Viaja com o par li_at/JSESSIONID: quem inicia a Voyager usa
        # este valor em vez de tentar ler o driver de novo depois
        # (na 1a versao, a leitura tardia voltava None sem motivo e o
        # bridge caia para o cookie minimo — que o LinkedIn rejeita
        # com 302). So vai para o stdin do bridge; nunca para log.
        self.cookie_completo: str | None = None

    @property
    def autenticado(self) -> bool:
        return bool(self.li_at and self.jsessionid)

    def definir_cookies(self, li_at: str, jsessionid: str,
                        cookie_completo: str | None = None) -> bool:
        li_at, jsessionid = normalizar_cookies(li_at, jsessionid)
        if not li_at or not jsessionid:
            return False
        self.li_at, self.jsessionid = li_at, jsessionid
        self.cookie_completo = (cookie_completo or "").strip() or None
        return True

    def aguardar_login_no_chrome(self, driver, timeout: float = 180,
                                 intervalo: float = 2) -> dict | None:
        """Espera fazer login no LinkedIn NO CHROME que o app
abriu: a cada 2s le os cookies dele ate o li_at aparecer (ou o
tempo acabar, padrao 3 min) e continua sozinha. Sem janela de
colar, sem botao — e o Chrome que ela ja esta olhando. Retorna
os cookies ou None. So usa o driver (Selenium): pode rodar na
thread de trabalho. Se o Chrome morrer/fechar no meio da
espera, desiste na hora (None)."""
        driver = driver or self.driver
        if driver is None:
            return None
        fim = time.time() + timeout
        while time.time() < fim:
            try:
                url_atual = driver.current_url or ""
            except Exception:
                return None  # Chrome morreu/fechou no meio da espera
            if "linkedin.com" not in url_atual:
                try:
                    driver.get("https://www.linkedin.com/")
                    time.sleep(2)
                except Exception:
                    return None
            li_at, jsessionid = obter_cookies_do_driver(driver)
            if li_at and jsessionid:
                print("Login detectado no Chrome — cookies lidos "
                      "automaticamente.")
                completo, _motivo = obter_cookie_completo_do_driver(driver)
                self.definir_cookies(li_at, jsessionid, completo)
                return {"li_at": li_at, "JSESSIONID": jsessionid}
            time.sleep(intervalo)
        return None

    def verificar_login(self, driver=None, esperar_login: bool = False,
                        timeout: float = 180, parent=None) -> dict | None:
        """Retorna {'li_at':..., 'JSESSIONID':...} valido, ou None (bloqueado).
1) cookies ja em memoria -> ja foram validados quando entraram;
NAO revalida por rede (evita invalidar a sessao do navegador).
2) cookies do driver (Chrome aberto e logado) -> o proprio login
no Chrome e a prova; NAO revalida por rede.
3) se esperar_login: aguarda o login no Chrome (poll, ate
`timeout`) — e o que substitui a janela de colar, removida
em . Sem login depois da espera = None: o chamador
NAO chama a Voyager.
Nunca abre janela Tk: pode rodar na thread de trabalho."""
        driver = driver or self.driver
        if self.autenticado:
            return {"li_at": self.li_at, "JSESSIONID": self.jsessionid}
        if driver is not None:
            # Leitura AUTOMATICA : os cookies sao do
            # dominio linkedin.com, entao o Chrome tem que estar NELE.
            # Se estiver em outra pagina (about:blank, etc.), navega
            # para o LinkedIn antes de ler — senao get_cookies
            # devolve vazio e o app pedia para colar a toa.
            try:
                url_atual = driver.current_url or ""
            except Exception:
                url_atual = ""
            if "linkedin.com" not in url_atual:
                try:
                    driver.get("https://www.linkedin.com/")
                    time.sleep(2)
                except Exception:
                    pass
            li_at, jsessionid = obter_cookies_do_driver(driver)
            if li_at and jsessionid:
                print("Cookies lidos automaticamente do Chrome "
                      "(sem precisar colar).")
                completo, motivo = obter_cookie_completo_do_driver(driver)
                if completo:
                    print(f"Cookie completo da sessão capturado "
                          f"({len(completo.split(';'))} cookies).")
                else:
                    print(f"Aviso: Cookie completo não veio ({motivo}) — "
                          "a Voyager vai tentar com o mínimo.")
                self.definir_cookies(li_at, jsessionid, completo)
                return {"li_at": li_at, "JSESSIONID": jsessionid}
        if esperar_login and driver is not None:
            return self.aguardar_login_no_chrome(driver, timeout=timeout)
        return None

    def exigir_cookies(self, driver=None, parent=None) -> dict:
        """Como verificar_login , mas levanta em vez de retornar None."""
        cookies = self.verificar_login(driver, esperar_login=True, parent=parent)
        if not cookies:
            raise VoyagerAuthError(
                "Sem cookies do LinkedIn: faça login no LinkedIn "
                "no Chrome do app — os cookies são lidos automaticamente.")
        return cookies

    def encerrar_sessao(self) -> None:
        self.li_at = None
        self.jsessionid = None
        self.cookie_completo = None

