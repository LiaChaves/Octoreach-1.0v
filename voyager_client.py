"""Cliente Python da API Voyager via bridge Node.
Por que bridge e nao reimplementar os endpoints em Python?
README_api_voyager / AGENTS_api_voyager: a lib oficial do projeto e
TypeScript (@florydev/linkedin-api-voyager), com Client + SDUI
(postSduiAction, envelope flagship-web, legacyNumericMemberId etc.).
Reimplementar isso em Python duplicaria — e divergiria de — uma
superficie que muda sem aviso. O bridge usa a lib real; o Python so
orquestra, aplica RateLimiter e grava no SQLite.
- Cookies so em memoria (stdin do subprocesso, nunca argv/disco/log).
- Se Node ou o pacote nao existirem -> VoyagerUnavailable; o chamador
cai para o fallback Selenium + Shadow Root (nunca trava o app).
- SEM limite do app nas chamadas Voyager : o rate limit de 100/24h vale SO para os links
acessados pelo Chrome (Selenium). Atencao: sem o limite do app,
quem freia e o proprio LinkedIn — volume alto de chamadas Voyager
pode fazer a conta cair em verificacao/bloqueio mais rapido.
- Bridge em .cjs: o pacote e CommonJS e, no .exe onefile, o bridge e
extraido para uma pasta temporaria — em ESM o Node ignora NODE_PATH,
em CJS ele respeita; start aponta NODE_PATH para node_modules da
pasta do .exe e do projeto.
- Voyager VENDADA : em vez de depender
de `npm install` a cada build, a pasta `vendor/` guarda uma copia
do node_modules ja instalado (pacote + axios e dependencias) junto
do projeto. O build embute `vendor/` no .exe e o cliente procura o
pacote la PRIMEIRO, depois em node_modules. O `npm install` so roda
quando nao ha nem vendor/ nem node_modules — e, depois de baixar,
o build guarda a copia em vendor/ sozinho. `vendorize.bat` faz essa
copia a mao, uma vez, na maquina dela (o pacote vem do npm, com a
licenca MIT dele dentro da pasta copiada — nao se edita nada la)."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

BRIDGE = Path(__file__).resolve().parent / "voyager_bridge.cjs"


class VoyagerError(Exception):
    pass


class VoyagerUnavailable(VoyagerError):
    pass


class VoyagerAuthError(VoyagerError):
    pass


def normalizar_jsessionid(valor: str) -> str:
    """'\"ajax:123456\ -> '123456' (README: passar so o valor base)."""
    return (valor or "").strip().strip('"').removeprefix("ajax:")


def _sem_janela_console() -> int:
    """No Windows, o Node (e o npm) abririam uma janela de cmd toda
vez que o bridge subisse — nao e necessaria. CREATE_NO_WINDOW
esconde essa janela; fora do Windows, vale 0 (sem efeito)."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


class VoyagerClient:
    """Uso: with VoyagerClient(li_at, jsessionid, rate_limiter) as v: ..."""

    def __init__(self, li_at: str, jsessionid: str, rate_limiter=None,
                 node: str = "node", timeout: float = 60, cookie: str | None = None):
        if not li_at or not jsessionid:
            raise VoyagerAuthError("li_at e JSESSIONID sao obrigatorios.")
        self.li_at = li_at
        self.jsessionid = normalizar_jsessionid(jsessionid)
        # Cookie COMPLETO da sessao : a lib monta o header
        # `cookie` com os cookies CONGELADOS DO AUTOR (bcookie, lidc,
        # AMCV...) e so interpola li_at/JSESSIONID — o LinkedIn ve uma
        # sessao que nao fecha e devolve 302 mesmo com o LinkedIn
        # logado no Chrome. O bridge SUBSTITUI esse header pelo cookie
        # completo lido do Chrome dela (ou pelo minimo, sem ele).
        # NUNCA vai para log/disco: so para o stdin do bridge.
        self.cookie = (cookie or "").strip() or None
        self.rate_limiter = rate_limiter
        self.node = node
        self.timeout = timeout
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._next_id = 1
        # True quando o LinkedIn rejeitou os cookies (302/401): o
        # cliente fica morto ate a sessao ser renovada. O app descarta
        # esse cliente e le os cookies de novo do Chrome.
        self._sessao_morta = False

    def sessao_morta(self) -> bool:
        return self._sessao_morta

    def vivo(self) -> bool:
        """True se o processo do bridge ainda esta rodando. Depois de
um crash do Node (ou do .exe), o cliente fica com um proc
morto em memoria — o app descarta e sobe outro, em vez de
falhar toda operacao ate reiniciar o .exe ."""
        return self._proc is not None and self._proc.poll() is None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()

    @staticmethod
    def _pasta_meipass() -> Path | None:
        """Pasta temporaria onde o .exe onefile extrai os arquivos
embutidos (datas do .spec). None quando nao e .exe."""
        import sys
        if getattr(sys, "frozen", False):
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                return Path(meipass)
        return None

    @staticmethod
    def pasta_instalacao() -> Path:
        """Onde o 'npm install' tem que rodar para o .exe achar o
pacote: a pasta do OctoReach.exe (frozen) ou do projeto."""
        import sys
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parent

    @staticmethod
    def _bases_pacote() -> list[Path]:
        """Pastas onde o pacote pode estar: projeto, diretorio atual,
pasta do .exe (frozen) e _MEIPASS (embutido no .exe). Em cada
uma, o pacote pode estar em `vendor/` (copia vendada, ver
vendor/README.md) ou em `node_modules/` (npm install)."""
        import sys
        bases = [Path(__file__).resolve().parent, Path.cwd()]
        if getattr(sys, "frozen", False):
            bases.append(Path(sys.executable).resolve().parent)
        meipass = VoyagerClient._pasta_meipass()
        if meipass is not None:
            bases.append(meipass)
        return bases

    @staticmethod
    def pacote_instalado() -> bool:
        """True se node_modules/@florydev/linkedin-api-voyager existe
em alguma base — OU a copia vendada em vendor/@florydev/...
Checado ANTES de subir o bridge: sem ele o bridge morria com
MODULE_NOT_FOUND e o unico sintoma era 'Bridge Voyager
encerrado'. Agora o erro diz o que falta.
Correcao : o .exe dizia 'nao instalado' mesmo com
'npm install' feito na pasta do projeto, porque a checagem nao
olhava o _MEIPASS (onde o build novo embute o node_modules) e
a pasta do .exe (dist/) nao tinha node_modules — a API ficava
'numa pasta aleatoria', longe do exe."""
        for base in VoyagerClient._bases_pacote():
            for pasta in ("vendor", "node_modules"):
                if (base / pasta / "@florydev"
                        / "linkedin-api-voyager" / "package.json").exists():
                    return True
        return False

    @staticmethod
    def instalar_pacote(destino: Path | str | None = None,
                        timeout: float = 300) -> tuple[bool, str]:
        """Roda 'npm install' na pasta do .exe/projeto para instalar a
Voyager JUNTO do exe (botao 'Instalar Voyager' no menu).
Retorna (ok, mensagem). Nao e chamado sozinho: so quando a
usuario pede, ou quando o build ja embutiu o node_modules."""
        import subprocess
        destino = Path(destino) if destino else VoyagerClient.pasta_instalacao()
        npm = shutil.which("npm")
        if npm is None:
            return False, "npm nao encontrado no PATH. Instale o Node.js LTS."
        try:
            proc = subprocess.run(
                [npm, "install", "--no-audit", "--no-fund"],
                cwd=str(destino), capture_output=True, text=True,
                timeout=timeout, creationflags=_sem_janela_console())
        except Exception as e:
            return False, f"Falha ao rodar npm install: {e}"
        if VoyagerClient.pacote_instalado():
            return True, (f"Voyager instalada em {destino} "
                          "(node_modules/@florydev/linkedin-api-voyager).")
        detalhe = (proc.stderr or proc.stdout or "")[-300:]
        return False, f"npm install terminou sem instalar o pacote. {detalhe}"

    def _node_path(self) -> str:
        """Locais onde o Node (CJS) deve procurar node_modules.
O .exe onefile extrai o bridge para uma pasta temporaria, longe
do node_modules — por isso o bridge e .cjs (ESM ignora NODE_PATH)
e o Python aponta NODE_PATH para a pasta do .exe e do projeto.
Com o build novo, o node_modules vai EMBUTIDO no .exe e e
extraido para o _MEIPASS: ele entra primeiro na lista.
A copia vendada vem ANTES do
node_modules em cada base: e ela que dispensa o npm install."""
        import os
        bases = self._bases_pacote()
        # _MEIPASS primeiro (comportamento anterior): no .exe, o
        # pacote embutido vence qualquer copia na pasta do projeto.
        meipass = self._pasta_meipass()
        if meipass is not None:
            bases = [meipass] + [b for b in bases if b != meipass]
        candidatos = []
        for base in bases:
            for pasta in ("vendor", "node_modules"):
                candidatos.append(str(base / pasta))
        existentes = [c for c in dict.fromkeys(candidatos)
                      if Path(c).exists()]
        anterior = os.environ.get("NODE_PATH", "")
        return os.pathsep.join(existentes + ([anterior] if anterior else []))

    def start(self) -> None:
        if shutil.which(self.node) is None:
            raise VoyagerUnavailable(
                "Node.js nao encontrado no PATH. Instale o Node.js LTS "
                "(nodejs.org) e rode 'npm install' na pasta do OctoReach.")
        if not BRIDGE.exists():
            raise VoyagerUnavailable(f"Bridge nao encontrado: {BRIDGE}")
        if not self.pacote_instalado():
            raise VoyagerUnavailable(
                "Pacote @florydev/linkedin-api-voyager nao instalado. "
                "No build novo ele ja vem junto do .exe (pasta vendor/ "
                "embutida) — refaca o build com o build_dist.bat. Se "
                "ainda nao houver vendor/ nem node_modules, rode "
                "vendorize.bat (copia o que o npm install ja baixou) "
                "ou 'npm install' na pasta do OctoReach.")
        import os
        env = dict(os.environ)
        node_path = self._node_path()
        if node_path:
            env["NODE_PATH"] = node_path
        # (3a parte — o 'charmap' que quebrou a extracao):
        # text=True sem encoding usa o encoding do sistema — no
        # Windows, cp1252. O bridge (Node) escreve UTF-8; qualquer
        # acento/emoji/smart quote (ex.: byte 0x9d) estourava
        # charmap' codec can't decode byte 0x9d" ao ler o stdout,
        # derrubando o perfil inteiro (ou a secao) e virando mojibake
        # ("operaÃ§Ã£o") no Inbox. UTF-8 explicito nos dois lados.
        self._proc = subprocess.Popen(
            [self.node, str(BRIDGE)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1, env=env,
            encoding="utf-8", errors="replace",
            creationflags=_sem_janela_console())
        # init: cookies vao pelo stdin, nunca por argv nem arquivo.
        # O cookie completo (quando ha) vai junto — e o bridge que
        # troca o header `cookie` da instancia por ele .
        args_init = {"li_at": self.li_at, "JSESSIONID": self.jsessionid}
        if self.cookie:
            args_init["cookie"] = self.cookie
        resultado_init = self._call("init", args_init, _sem_rate=True)
        if isinstance(resultado_init, dict):
            modo = resultado_init.get("cookie_modo") or "?"
            print(f"Voyager iniciada (cookie {modo} — o cookie "
                  "congelado da lib nao e enviado).")
        # Valida a sessao UMA vez (getMe): se os cookies estiverem
        # mortos, o LinkedIn devolve 302 e o erro aparece AQUI — antes
        # de qualquer operacao — em vez de falhar perfil por perfil

        try:
            self._call("getMe", _sem_rate=True)
        except VoyagerAuthError:
            self.close()
            raise
        except Exception as e:
            print(f"Aviso: Não foi possível validar a sessão Voyager agora: {e}")

    def close(self) -> None:
        if self._proc:
            try:
                self._proc.stdin.close()
                self._proc.terminate()
                self._proc.wait(timeout=2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def _erro_bridge(self) -> str:
        """Motivo real da morte do bridge (stderr), se houver."""
        if self._proc is None:
            return "Bridge Voyager encerrado."
        try:
            err = self._proc.stderr.read() or ""
        except Exception:
            err = ""
        err = err.strip().splitlines()
        detalhe = err[-1][:300] if err else ""
        return ("Bridge Voyager encerrado." +
                (f" Detalhe: {detalhe}" if detalhe else ""))

    # Erros transitorios da lib : o
    # axios da lib tem timeout proprio de 15s ("timeout of 15000ms
    # exceeded"), as vezes o LinkedIn devolve pagina HTML de login/
    # desafio ("LinkedIn returned an HTML page ... instead of JSON")
    # e as vezes a resposta vem vazia ("Expecting value: line 1
    # column 1 (char 0)"). Sao falhas do MOMENTO, nao do perfil:
    # uma 2a tentativa, depois de 2s, costuma passar. Nao vale para
    # erro de autenticacao (302/401) — esse nao se repete.
    _TRANSIENTES = ("timeout", "expecting value", "html page")
    # Esperas entre as tentativas de erro transitorio .
    _ESPERAS_TRANSIENTES = (2, 5)

    def _call(self, op: str, args: dict | None = None, _sem_rate: bool = False):
        # Sem rate limit do app na Voyager : o limite de
        # 100/24h vale so para os links acessados pelo Chrome. O
        # rate_limiter continua aceito no construtor por compat, mas
        # nao e mais consultado aqui.
        # (erro — "LinkedIn returned an HTML
        # page instead of JSON" no getProfileSectionAbout da Luana,
        # mesmo depois da 1a tentativa): erro transitorio agora tem
        # 3 tentativas, com espera crescente (2s, 5s). O LinkedIn
        # devolve a pagina HTML quando o endpoint esta sendo
        # limitado no momento — espacar as tentativas resolve na
        # maioria dos casos. Erro de autenticacao continua falhando
        # rapido (sem retry). O perfil continua sendo salvo mesmo
        # que uma secao falhe — so aquela secao fica indisponivel.
        for tentativa in (1, 2, 3):
            if not self._proc or self._proc.poll() is not None:
                raise VoyagerUnavailable(self._erro_bridge())
            with self._lock:
                rid = self._next_id
                self._next_id += 1
                self._proc.stdin.write(json.dumps(
                    {"id": rid, "op": op, "args": args or {}}) + "\n")
                self._proc.stdin.flush()
                linha = self._proc.stdout.readline()
            if not linha:
                raise VoyagerUnavailable("Bridge Voyager sem resposta.")
            resp = json.loads(linha)
            if resp.get("ok"):
                return resp.get("result")
            erro = str(resp.get("error") or "erro Voyager")
            # Erro 302 = sessao morta : a mensagem da lib e
            # "LinkedIn authentication required (HTTP 302) -> ...", que
            # NAO continha "redirect"/"AuthRedirect"/"401" — por isso
            # caia como erro comum e a extracao falhava perfil por
            # perfil (69 erros seguidos) em vez de parar no primeiro
            # e avisar para renovar a sessao. Agora 302 e "authentication
            # required" tambem contam como erro de autenticacao, e o
            # cliente fica marcado como morto ate os cookies serem
            # renovados.
            erro_min = erro.lower()
            if ("authredirect" in erro_min
                    or "authentication required" in erro_min
                    or "401" in erro or "302" in erro
                    or "redirect" in erro_min):
                self._sessao_morta = True
                raise VoyagerAuthError(erro)
            if tentativa < 3 and any(t in erro_min for t in self._TRANSIENTES):
                espera = self._ESPERAS_TRANSIENTES[tentativa - 1]
                print(f"   {op}: falhou de forma transitória "
                      f"({erro[:60]}) — tentando de novo em {espera}s "
                      f"(tentativa {tentativa}/3)...")
                time.sleep(espera)
                continue
            raise VoyagerError(erro)
        raise VoyagerError("erro Voyager")

    # ---- API publica (nomes exatos do README) ---------------------------
    def get_me(self):
        return self._call("getMe")

    def get_user_mini_profile(self, vanity: str):
        return self._call("getUserMiniProfile", {"vanity": vanity})

    def get_professional_experiences(self, vanity: str):
        return self._call("getProfissionalExperiences", {"vanity": vanity})

    # Enriquecimento (skills/references/profiles.md da API Voyager):
    # identifier = publicIdentifier = o que vem depois de /in/ e
    # antes da proxima /. Todas recebem o mesmo identifier.
    def get_profile_section_about(self, vanity: str):
        return self._call("getProfileSectionAbout", {"vanity": vanity})

    def get_contact_info(self, vanity: str):
        return self._call("getContactInfo", {"vanity": vanity})

    def get_linkedin_skills(self, vanity: str):
        return self._call("getLinkedinSkills", {"vanity": vanity})

    def get_linkedin_education(self, vanity: str):
        return self._call("getLinkedinEducation", {"vanity": vanity})

    def get_linkedin_certifications(self, vanity: str):
        return self._call("getLinkedinCertifications", {"vanity": vanity})

    def get_company(self, slug: str):
        return self._call("getCompany", {"slug": slug})

    def get_company_entity_id(self, slug: str):
        return self._call("getCompanyEntityId", {"slug": slug})

    def search_company_people(self, company_id, offset=0, limit=25,
                              include_private_profiles=False):
        return self._call("searchCompanyPeople", {
            "companyId": company_id, "offset": offset, "limit": limit,
            "includePrivateProfiles": include_private_profiles})

    def get_my_connections(self, start=0, count=50):
        return self._call("getMyConnections", {"start": start, "count": count})

    def sent_invitation(self, start=0, count=50):
        return self._call("sentInvitation", {"start": start, "count": count})

    def send_connection_request(self, vanity_name: str, message: str | None = None):
        args = {"vanityName": vanity_name}
        if message:
            args["message"] = message
        return self._call("sendConnectionRequest", args)

    def get_messaging_inbox_conversations(self, identifier: str):
        return self._call("getMessagingInboxConversations", {"identifier": identifier})

    def get_messages(self, urn: str):
        return self._call("getMessages", {"urn": urn})

    # ---- helpers de paginacao (usados por GetBusiness/ConnectionManager) -
    def get_all_my_connections(self) -> list[dict]:
        """Pagina getMyConnections ate o fim. Retorna lista bruta."""
        out, start, count = [], 0, 50
        while True:
            pagina = self.get_my_connections(start=start, count=count) or {}
            itens = pagina.get("results") or pagina.get("connections") or []
            if isinstance(pagina, list):
                itens = pagina
            if not itens:
                break
            out.extend(itens)
            if len(itens) < count:
                break
            start += len(itens)
        return out

    @staticmethod
    def extrair_vanity(item) -> str:
        """Extrai vanity (/in/fulano) de item Voyager em varios formatos.
Regra da API Voyager (skills/references/profiles.md): o
identifier e o publicIdentifier — o que vem depois de
'/in/' e antes da proxima '/'. URL completa, URL com
parametros (?trk=...) ou vanity pura entram e sai so o
identifier limpo, que e o que getUserMiniProfile e as demais
funcoes esperam (o GraphQL filtra o included por ele)."""
        if isinstance(item, str):
            return (item.strip().rstrip("/").split("/in/")[-1]
                    .split("/")[0].split("?")[0].split("#")[0].strip())
        if isinstance(item, dict):
            for chave in ("vanityName", "publicIdentifier", "vanity"):
                if item.get(chave):
                    return str(item[chave])
            url = item.get("url") or item.get("profileUrl") or ""
            if "/in/" in url:
                return url.rstrip("/").split("/in/")[-1].split("/")[0].split("?")[0]
            perfil = item.get("profile") or item.get("member") or {}
            if isinstance(perfil, dict):
                return VoyagerClient.extrair_vanity(perfil)
        return ""

    # Alias com o nome que a documentacao da API usa.
    extrair_public_identifier = extrair_vanity
