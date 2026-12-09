"""Testes offline com mocks ( secao 7/9.4).
Nenhum teste toca no LinkedIn real, no Chrome ou na GUI. Um unico
teste roda o Node (bridge REAL contra uma lib FALSA, criada na
hora — nunca o pacote baixado do npm) para provar que o cookie
hardcoded da lib nao vai para o LinkedIn.
Rodar: python -m pytest -v tests/test_octoreach.py"""
import csv
import sys
import tempfile

import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import CORES  # noqa: E402
from database import Database, RateLimiter  # noqa: E402
from FilterProfile import classificar_cargo, normalizar_texto  # noqa: E402
from GetBusiness import extrair_slug, limpar_url_empresa  # noqa: E402
from GetLikers import normalizar_url_publicacao  # noqa: E402
from GetProfile import _extrair_empresa_atual_e_historico  # noqa: E402
from voyager_client import normalizar_jsessionid  # noqa: E402


def _db_tmp():
    tmp = tempfile.TemporaryDirectory()
    return Database(Path(tmp.name) / "teste.db"), tmp


def test_paleta_03v_intacta():
    assert CORES["bg_gradient_light"] == "#E3F2FD"
    assert CORES["main_purple"] == "#C3A6FF"
    assert CORES["text_color"] == "#5E4B8B"
    assert CORES["disabled_gray"] == "#B0BEC5"
    assert CORES["disabled_text"] == "#607D8B"


def test_url_publicacao_prefixo():
    assert normalizar_url_publicacao("linkedin.com/posts/x") == \
        "https://linkedin.com/posts/x"
    assert normalizar_url_publicacao("https://linkedin.com/posts/x") == \
        "https://linkedin.com/posts/x"


def test_url_empresa_sem_barra_dupla():
    assert limpar_url_empresa("https://www.linkedin.com/company/acme/about/") == \
        "https://www.linkedin.com/company/acme/people/"
    assert limpar_url_empresa("https://www.linkedin.com/company/acme/") == \
        "https://www.linkedin.com/company/acme/people/"
    assert limpar_url_empresa("https://www.linkedin.com/company/acme/people/") == \
        "https://www.linkedin.com/company/acme/people/"
    assert "//people/" not in limpar_url_empresa(
        "https://www.linkedin.com/company/acme/jobs/")
    assert extrair_slug("https://www.linkedin.com/company/acme/people/") == "acme"


def test_jsessionid_normalizado():
    assert normalizar_jsessionid('"ajax:123456"') == "123456"
    assert normalizar_jsessionid("ajax:123456") == "123456"
    assert normalizar_jsessionid("123456") == "123456"


def test_normalizar_texto_e_classificacao():
    # NFKD -> ASCII remove o travessao (comportamento 0.3v).
    assert normalizar_texto("Diretor Comercial — São Paulo") == \
        "diretor comercial  sao paulo"
    cat, imp, score = classificar_cargo("Diretor Comercial", "")
    assert (imp, score) == ("Alta", 3)
    _, imp2, score2 = classificar_cargo("Analista de Suporte", "")
    assert (imp2, score2) == ("Baixa", 1)


def test_view_e_csv(tmp_path):
    db, _tmp = _db_tmp()
    db.upsert_perfil("Ana Silva", "https://www.linkedin.com/in/ana-silva/",
                     origem="curtidor", status_conexao="Não realizado",
                     headline="Diretora de Vendas")
    db.upsert_perfil("Ana Silva", "https://www.linkedin.com/in/ana-silva/",
                     headline="Diretora de Vendas")  # upsert nao duplica
    linhas = db.buscar_view()
    assert len(linhas) == 1 and linhas[0]["Nome"] == "Ana Silva"
    destino = tmp_path / "view.csv"
    db.exportar_view_para_csv(destino)
    with destino.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    assert rows[0]["Nome"] == "Ana Silva"
    dump = tmp_path / "dump.sql"
    db.exportar_sql(dump)
    assert "vw_perfis_linkedin" in dump.read_text(encoding="utf-8")


def test_rate_limit_janela_deslizante():
    db, _tmp = _db_tmp()
    rl = RateLimiter(db)
    assert rl.restantes() == 100
    for _ in range(100):
        assert rl.registrar("teste")
    assert rl.restantes() == 0
    assert rl.registrar("teste") is False
    # Envelhece 101 registros em 25h: a cota volta (janela exata).
    with db.connect() as conn:
        conn.execute("UPDATE rate_limit_log SET timestamp='2000-01-01T00:00:00+00:00'")
    assert rl.restantes() == 100


def test_filtro_nunca_sobrescreve_protegidos(tmp_path):
    from FilterProfile import FiltrarPerfis
    db, _tmp = _db_tmp()
    db.upsert_perfil("Bloq", "https://www.linkedin.com/in/bloq",
                     status_conexao="Bloqueado", empresa_atual="BETA")
    db.upsert_perfil("Livre", "https://www.linkedin.com/in/livre",
                     status_conexao="Não realizado", empresa_atual="BETA")
    f = FiltrarPerfis(db=db, config_dir=tmp_path)
    f.strings_proibidas_empresas = ["BETA"]
    stats = f.aplicar_filtro_todos()
    perfis = {p["url"]: p for p in db.listar_perfis()}
    assert perfis["https://www.linkedin.com/in/bloq"]["status_conexao"] == "Bloqueado"
    # (sem Aprovado/Rejeitado): o filtro NAO muda o status —
    # a BETA continua 'Nao realizado', mas CONTA como excluida, e o
    # convite pula ela na hora (passa_no_filtro).
    assert perfis["https://www.linkedin.com/in/livre"]["status_conexao"] == "Não realizado"
    assert stats["rejeitados"] == 1
    assert stats["preservados"] == 1
    assert f.passa_no_filtro(perfis["https://www.linkedin.com/in/livre"]) is False


def test_snapshot_conexoes_bloqueado_vs_novo():
    from ConnectionManager import Controle_de_conexoes
    db, _tmp = _db_tmp()
    mgr = Controle_de_conexoes(db=db)
    stats1 = mgr._aplicar_snapshot([
        {"nome": "Antiga", "url": "https://www.linkedin.com/in/antiga/"}])
    assert stats1["primeiro_monitoramento"] is True
    assert stats1["bloqueadas_snapshot"] == 1
    stats2 = mgr._aplicar_snapshot([
        {"nome": "Antiga", "url": "https://www.linkedin.com/in/antiga/"},
        {"nome": "Nova", "url": "https://www.linkedin.com/in/nova/"}])
    assert stats2["primeiro_monitoramento"] is False
    assert stats2["novas"] == 1
    # URLs sao gravadas normalizadas (sem barra final, minusculas).
    perfis = {p["url"]: p for p in db.listar_perfis()}
    assert perfis["https://www.linkedin.com/in/antiga"]["status_conexao"] == "Bloqueado"
    assert perfis["https://www.linkedin.com/in/antiga"]["conexao_nova"] == 0
    assert perfis["https://www.linkedin.com/in/nova"]["status_conexao"] == "Conectado"
    assert perfis["https://www.linkedin.com/in/nova"]["conexao_nova"] == 1


def test_pendentes_reconciliados():
    """: a reconciliacao Voyager saiu junto com a listagem
(o 400 aparecia mesmo quando funcionava). Agora 'Enviado' vira
'Conectado' quando a pessoa aparece na lista do Selenium, e
quem nao aparece continua 'Enviado' — nao vira 'Sem convite
pendente' sozinho."""
    from ConnectionManager import Controle_de_conexoes
    db, _tmp = _db_tmp()
    db.upsert_perfil("Antiga", "https://www.linkedin.com/in/antiga/",
                     origem="conexao_monitorada",
                     status_conexao="Bloqueado", conexao_nova=0)
    db.upsert_perfil("Aceita", "https://www.linkedin.com/in/aceita/",
                     status_conexao="Enviado", vanity_name="aceita")
    db.upsert_perfil("Sumida", "https://www.linkedin.com/in/sumida/",
                     status_conexao="Enviado", vanity_name="sumida")
    mgr = Controle_de_conexoes(db=db)
    stats = mgr._aplicar_snapshot([
        {"nome": "Antiga", "url": "https://www.linkedin.com/in/antiga/"},
        {"nome": "Aceita", "url": "https://www.linkedin.com/in/aceita/"}])
    assert stats["enviados_aceitos"] == 1, stats
    perfis = {p["url"]: p for p in db.listar_perfis()}
    assert perfis["https://www.linkedin.com/in/aceita"]["status_conexao"] == "Conectado"
    assert perfis["https://www.linkedin.com/in/sumida"]["status_conexao"] == "Enviado"


def test_getprofile_experiencias():
    exps = [
        {"title": "Diretora", "companyName": "Acme",
         "timePeriod": {"end": None}},
        {"title": "Analista", "companyName": "Beta",
         "timePeriod": {"end": {"month": 1, "year": 2020}}},
    ]
    cargo, empresa, hist = _extrair_empresa_atual_e_historico(exps)
    assert (cargo, empresa) == ("Diretora", "Acme")
    assert hist == "Beta"


def test_console_sql_bloqueia_escrita():
    db, _tmp = _db_tmp()
    db.upsert_perfil("Ana", "https://www.linkedin.com/in/ana/")
    cols, linhas = db.executar_select_somente_leitura(
        "SELECT Nome FROM vw_perfis_linkedin")
    assert cols == ["Nome"] and linhas[0]["Nome"] == "Ana"
    for sql_ruim in ("DELETE FROM perfis_coletados",
                     "DROP TABLE perfis_coletados",
                     "UPDATE perfis_coletados SET nome='x'"):
        try:
            db.executar_select_somente_leitura(sql_ruim)
        except ValueError:
            continue
        raise AssertionError(f"SQL de escrita nao bloqueado: {sql_ruim}")


def test_firstlogin_validacao_mockada():
    from FirstLogin import validar_cookies
    resp = MagicMock(status_code=200)
    with patch("FirstLogin.requests.get", return_value=resp) as get:
        assert validar_cookies("li_at_x", "ajax:123") is True
        headers = get.call_args.kwargs["headers"]
        assert headers["csrf-token"] == "ajax:123"
        assert "li_at_x" in headers["Cookie"]
    resp.status_code = 401
    with patch("FirstLogin.requests.get", return_value=resp):
        assert validar_cookies("li_at_x", "123") is False
    assert validar_cookies("", "") is False


def test_openchrome_e_o_original_sem_alteracao():
    """Usar o OpenChrome ORIGINAL, sem nenhuma alteracao — o
arquivo original e o que vale. Testado por texto (nao importa
o modulo, que exige Selenium)."""
    raiz = Path(__file__).resolve().parent.parent
    atual = (raiz / "OpenChrome.py").read_text(encoding="utf-8")
    original = (Path.home() / "workspace" / "user" / "files"
                / "OpenChrome-a53456c8.py").read_text(encoding="utf-8")
    assert atual == original
    assert 'os.path.expanduser("~\\\\LinkedinUser")' in atual
    assert 'self.driver.get("https://linkedin.com/")' in atual
    assert "localizar_chrome" not in atual
    assert "chrome_status" not in atual
    assert "binary_location" not in atual
    # Main nao pode chamar o que o original nao tem.
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "abrir_chrome" not in main
    assert "Abrir Chrome no LinkedIn" not in main
    assert "fechar_programa(self.driver)" not in main


def test_firstlogin_memoria_e_driver_sem_revalidar_por_rede():
    """Cookies ja validados / lidos do Chrome nao disparam outro
GET /voyager/api/me — era isso que derrubava a sessao do Firefox."""
    from FirstLogin import LoginNoLinkedin
    login = LoginNoLinkedin()
    assert login.definir_cookies("li_at_x", "123") is True
    with patch("FirstLogin.requests.get") as get:
        assert login.verificar_login(esperar_login=True) == {
            "li_at": "li_at_x", "JSESSIONID": "123"}
        get.assert_not_called()
    login2 = LoginNoLinkedin()
    driver = MagicMock()
    driver.get_cookies.return_value = [
        {"name": "li_at", "value": "li_driver"},
        {"name": "JSESSIONID", "value": '"ajax:456"'},
    ]
    with patch("FirstLogin.requests.get") as get:
        assert login2.verificar_login(driver=driver,
                                       esperar_login=False) == {
            "li_at": "li_driver", "JSESSIONID": "456"}
        get.assert_not_called()


def test_firstlogin_silencioso_nao_pergunta_cookies():
    """esperar_login=False nunca espera nem abre janela (Capturar
Curtidores / Funcionarios / Conexoes nao podem pedir li_at)."""
    from FirstLogin import LoginNoLinkedin
    assert LoginNoLinkedin().verificar_login(
        driver=None, esperar_login=False) is None


def test_voyager_client_sem_pacote_erro_claro():
    """Sem node_modules, start diz 'npm install' — nao 'Bridge
Voyager encerrado'."""
    from voyager_client import VoyagerClient, VoyagerUnavailable
    cliente = VoyagerClient("li_at_x", "123")
    with patch.object(VoyagerClient, "pacote_instalado",
                      return_value=False):
        try:
            cliente.start()
        except VoyagerUnavailable as e:
            assert "npm install" in str(e)
        else:
            raise AssertionError("start() deveria falhar sem o pacote")


def test_bridge_sem_pacote_responde_erro_sem_morrer():
    """Bridge .cjs com require preguicoso: sem pacote, responde erro
legivel no init e continua vivo para a proxima linha."""
    import json
    import shutil
    import subprocess
    if shutil.which("node") is None:
        return
    bridge = Path(__file__).resolve().parent.parent / "voyager_bridge.cjs"
    proc = subprocess.Popen(
        ["node", str(bridge)], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env={"PATH": "/usr/bin:/bin", "NODE_PATH": "/tmp/inexistente"},
        cwd="/tmp")
    try:
        proc.stdin.write(json.dumps(
            {"id": 1, "op": "init", "li_at": "x", "JSESSIONID": "y"}) + "\n")
        proc.stdin.flush()
        resp = json.loads(proc.stdout.readline())
        assert resp["ok"] is False
        assert "npm install" in resp["error"]
        assert proc.poll() is None  # continua vivo, nao morreu no require
        proc.stdin.write(json.dumps({"id": 2, "op": "getMe"}) + "\n")
        proc.stdin.flush()
        resp2 = json.loads(proc.stdout.readline())
        assert resp2["ok"] is False
    finally:
        proc.stdin.close()
        proc.terminate()
        proc.wait(timeout=5)


def test_dist_empacota_selenium_chrome():
    """Erro : o .exe falhava com
'No module named selenium.webdriver.chrome.webdriver' porque o
Selenium 4.54+ carrega o Chrome por lazy import, invisivel ao
PyInstaller. A correcao tem 3 partes e as 3 tem que existir:
import explicito em Main.py, hiddenimports/collect-all no .spec,
e self-check que verifica isso no .exe (sys.frozen)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "import selenium.webdriver.chrome.webdriver" in main
    assert "import selenium_stealth" in main
    assert 'getattr(sys, "frozen", False)' in main
    spec = (raiz / "OctoReach.spec").read_text(encoding="utf-8")
    assert "selenium.webdriver.chrome.webdriver" in spec
    assert "collect_all('selenium')" in spec
    assert "voyager_bridge.cjs" in spec
    assert "package.json" in spec
    # Desde o .bat nao tem mais o comando longo: ele roda o
    # .spec (que tem tudo acima) — o comando longo comecou a quebrar o
    # cmd (bloco if com parenteses no echo). O .ps1 mantem o comando
    # por extenso, para quem prefere a linha de comando.
    bat = (raiz / "build_dist.bat").read_text(encoding="utf-8")
    assert "pyinstaller OctoReach.spec" in bat
    assert ".\\build_dist.bat" in bat  # PowerShell exige .\ na frente
    ps1 = (raiz / "build_dist.ps1").read_text(encoding="utf-8")
    assert "--collect-submodules selenium.webdriver.chrome" in ps1
    assert "selenium.webdriver.chrome.webdriver" in ps1
    assert "voyager_bridge.cjs" in ps1


def test_cards_nao_dependem_de_li():
    """Video : Capturar Curtidores e Funcionarios deram
'Total: 0 perfis' com os nomes visiveis na tela. Causa: JS_CARDS
so procurava <li> com a[href*='/in/'], mas no LinkedIn atual o
card de /company/totus/people/ e um <div> com
<a href='/in/vito-cobucci-neto-30118a379/'> e o nome dentro, e a
headline num <p> irmao — e o modal de Reacoes tambem nao usa <li>.
O JS novo busca por ancora e extrai nome + headline do card.
Teste real do JS (jsdom, com esse DOM) em tests/test_cards_jsdom.js."""
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "shadow_dom_utils.py").read_text(encoding="utf-8")
    js_cards = src.split("JS_CARDS = DEEP_JS")[1].split('"""')[1]
    assert 'a[href*="/in/"]' in js_cards
    assert "querySelectorAll('li')" not in js_cards
    assert "headline" in js_cards
    assert (raiz / "tests" / "test_cards_jsdom.cjs").exists()


def test_scroll_mira_container_com_cards_e_clica_ver_mais():
    """Scroll da 0.4v (ConnectionManager/GetBusiness) trazido para o
scroll_to_bottom usado por todos: o container tem que ser o que
contem os cards (JS_SCROLLABLE novo escolhe pelo n. de links
/in/), o clique em 'Exibir mais resultados' tem que achar o
<span> dentro do <button> (JS_CLICK_MORE), e o loop so para
quando nada cresce por 3 voltas — antes parava na 1a volta sem
mudanca de scrollTop, que e quando o botao 'ver mais' aparece.
Teste real do JS (jsdom) em tests/test_scroll_jsdom.cjs.
Aqui, com um driver falso, o loop: rola, manda PAGE_DOWN,
clica em ver mais e para sozinho quando nao ha progresso."""
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "shadow_dom_utils.py").read_text(encoding="utf-8")
    assert "JS_CLICK_MORE" in src
    assert "bestLinks" in src  # container escolhido pelos links /in/
    assert "PAGE_DOWN" in src
    assert "sem_progresso" in src

    from shadow_dom_utils import ShadowDomNavigator

    class ElFalso:
        def __init__(self):
            self.page_downs = 0

        def send_keys(self, tecla):
            self.page_downs += 1

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()
            self.altura = 1000
            self.clicou_mais = 0
            self.n_cards = 0

        def execute_script(self, js, *args):
            if "bestLinks" in js:
                return self.el
            if "scrollTop = arguments[0].scrollHeight" in js:
                if self.altura < 2500:  # carrega 3 voltas, depois acaba
                    self.altura += 500
                    self.n_cards += 8
                return self.altura
            if "scrollHeight" in js and "return arguments" in js:
                return self.altura
            if "exibir mais resultados" in js:
                self.clicou_mais += 1
                return True
            if "__octoNome" in js:  # JS_CARDS, via get_cards
                return [{"nome": f"P{i}", "url": f"https://www.linkedin.com/in/p{i}/"}
                        for i in range(self.n_cards)]
            return None

    driver = DriverFalso()
    nav = ShadowDomNavigator(driver)
    feitos = nav.scroll_to_bottom(max_scrolls=60, pausa=0)
    assert feitos >= 3, f"scroll parou cedo demais: {feitos} voltas"
    assert driver.el.page_downs == feitos, "PAGE_DOWN tem que ir em cada volta"
    assert driver.clicou_mais >= 1, "tem que tentar clicar em Exibir mais resultados"
    assert feitos < 60, "tem que parar sozinho quando nao ha mais progresso"
    # GetBusiness: Voyager com 0 tem que cair para o Selenium.
    business = (raiz / "GetBusiness.py").read_text(encoding="utf-8")
    assert "if not perfis:" in business
    assert "_capturar_selenium()" in business


def test_grupos_sql_separam_publicacao_empresa_conectados_e_15_dias(tmp_path):
    """Separacao pedida : dentro do SQL, o que foi capturado
de publicacao (curtidor), de empresa, os conectados, quem ja pode
enviar msg e quem esta esperando os 15 dias para mandar outra msg.
A view tambem expoe Ultima_Mensagem, Dias_Desde_Ultima_Mensagem
e Observacao (motivo_erro) — a 'observacao' separada na lista."""
    from database import Database
    db = Database(tmp_path / "grupos.db")
    db.upsert_perfil("Ana Curtidora", "https://www.linkedin.com/in/ana/",
                     origem="curtidor", status_conexao="Não realizado")
    db.upsert_perfil("Beto Empresa", "https://www.linkedin.com/in/beto/",
                     origem="empresa", status_conexao="Não realizado")
    db.upsert_perfil("Carla Conectada", "https://www.linkedin.com/in/carla/",
                     origem="curtidor", status_conexao="Conectado",
                     conexao_nova=1)
    pid_msg = db.upsert_perfil("Duda Msg Recente",
                               "https://www.linkedin.com/in/duda/",
                               origem="empresa", status_conexao="Mensagem enviada")
    pid_velha = db.upsert_perfil("Eva Msg Antiga",
                                 "https://www.linkedin.com/in/eva/",
                                 origem="curtidor", status_conexao="Mensagem enviada")
    import sqlite3
    from datetime import datetime, timedelta, timezone
    agora = datetime.now(timezone.utc)
    with db.connect() as conn:
        conn.execute("INSERT INTO mensagens_enviadas "
                     "(perfil_id, tipo_mensagem, texto_enviado, data_envio) "
                     "VALUES (?,?,?,?)",
                     (pid_msg, "primeira", "oi",
                      (agora - timedelta(days=5)).isoformat(timespec="seconds")))
        conn.execute("INSERT INTO mensagens_enviadas "
                     "(perfil_id, tipo_mensagem, texto_enviado, data_envio) "
                     "VALUES (?,?,?,?)",
                     (pid_velha, "primeira", "oi",
                      (agora - timedelta(days=20)).isoformat(timespec="seconds")))
    nomes = lambda grupo: sorted(p["Nome"] for p in db.buscar_view({"grupo": grupo}))
    assert nomes("publicacao") == ["Ana Curtidora", "Carla Conectada", "Eva Msg Antiga"]
    assert nomes("empresa") == ["Beto Empresa", "Duda Msg Recente"]
    assert nomes("conectados") == ["Carla Conectada"]
    assert nomes("pode_enviar_msg") == ["Carla Conectada"]
    assert nomes("aguardando_15_dias") == ["Duda Msg Recente"]
    assert nomes("reforco_pronto") == ["Eva Msg Antiga"]
    # Colunas novas na view + exportacao por grupo.
    linha = [p for p in db.buscar_view({"grupo": "aguardando_15_dias"})][0]
    assert linha["Dias_Desde_Ultima_Mensagem"] == 5
    assert "Observacao" in linha and "Ultima_Mensagem" in linha
    csv_path = tmp_path / "aguardando.csv"
    db.exportar_view_para_csv(csv_path, etapa="aguardando_15_dias")
    assert "Duda Msg Recente" in csv_path.read_text(encoding="utf-8-sig")
    assert "Eva Msg Antiga" not in csv_path.read_text(encoding="utf-8-sig")


def test_voyager_procura_pacote_no_meipass_e_instala_junto_do_exe(tmp_path, monkeypatch):
    """: o .exe dizia 'pacote nao instalado' mesmo com npm
install feito na pasta do projeto, porque a checagem nao olhava o
_MEIPASS (onde o build novo embute o node_modules)."""
    import sys
    from voyager_client import VoyagerClient
    pkg = (tmp_path / "node_modules" / "@florydev"
           / "linkedin-api-voyager" / "package.json")
    pkg.parent.mkdir(parents=True)
    pkg.write_text("{}", encoding="utf-8")
    assert VoyagerClient.pacote_instalado() is False
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert VoyagerClient.pacote_instalado() is True
    assert str(tmp_path / "node_modules") in VoyagerClient("x", "y")._node_path()


def test_self_check_grava_arquivo(tmp_path):
    """: 'dist\\OctoReach.exe --self-check' nao imprimiu
nada — o .exe e --noconsole e o print some. Agora o resultado vai
tambem para self_check.txt ao lado do .exe."""
    import shutil
    import subprocess
    raiz = Path(__file__).resolve().parent.parent
    copia = tmp_path / "proj"
    shutil.copytree(raiz, copia, ignore=shutil.ignore_patterns(
        "__pycache__", "*.db", "build", "dist", "node_modules", ".pytest_cache"))
    proc = subprocess.run([sys.executable, "Main.py", "--self-check"],
                          cwd=copia, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "SELF_CHECK_OK" in proc.stdout
    arquivo = copia / "self_check.txt"
    assert arquivo.exists()
    assert "SELF_CHECK_OK" in arquivo.read_text(encoding="utf-8")


def test_conectar_perfis_respeita_filtro_de_origem(tmp_path):
    """Em 'Conectar Perfis' escolhe o filtro (Todos /
Publicacao / Empresa) e so aqueles pendentes recebem convite.
(sem Aprovado): a fila e 'Nao realizado' e o filtro
de empresas proibidas e checado na hora."""
    from Connection import ConectarPerfis
    from database import Database
    db = Database(tmp_path / "conectar.db")
    db.upsert_perfil("Ana", "https://www.linkedin.com/in/ana/",
                     origem="curtidor", status_conexao="Não realizado")
    db.upsert_perfil("Beto", "https://www.linkedin.com/in/beto/",
                     origem="empresa", status_conexao="Não realizado")
    db.upsert_perfil("Beta", "https://www.linkedin.com/in/beta/",
                     origem="empresa", status_conexao="Não realizado",
                     empresa_atual="BETA")
    db.set_config_json("filtros", {"empresas": ["BETA"], "urls": []})

    class VoyagerFalso:
        def __init__(self):
            self.enviados = []

        def send_connection_request(self, vanity_name, message=None):
            self.enviados.append(vanity_name)

    voyager = VoyagerFalso()
    res = ConectarPerfis(db=db, voyager=voyager).conectar_perfis(origem="empresa")
    assert res["sucesso"] == 1 and voyager.enviados == ["beto"]
    assert db.listar_perfis("status_conexao = 'Enviado'")[0]["nome"] == "Beto"
    assert db.listar_perfis("status_conexao = 'Não realizado'")[0]["nome"] == "Ana"
    # O da BETA foi pulado pelo filtro ao vivo, sem virar Rejeitado.
    perfis = {p["nome"]: p for p in db.listar_perfis()}
    assert perfis["Beta"]["status_conexao"] == "Não realizado"


def test_build_dist_bat_nao_quebra_no_cmd():
    """: '.\\build_dist.bat' deu '... foi inesperado neste
momento' e nao rodou. Causa: o .bat tinha um bloco 'if (...)' com
um echo contendo parenteses — o cmd fecha o bloco no primeiro ')'
e o resto vira erro. O .bat novo nao tem bloco nenhum (so goto),
nao expande variavel no meio do comando do pyinstaller e builda
pelo .spec, que ja tem o comando completo."""
    import re
    raiz = Path(__file__).resolve().parent.parent
    bat = (raiz / "build_dist.bat").read_text(encoding="utf-8")
    assert not re.search(r"(?m)^\s*if\b.*\($", bat), "bloco if (...) no .bat"
    assert "%ADD_VOYAGER%" not in bat
    assert "pyinstaller OctoReach.spec" in bat
    assert "npm install" in bat
    assert "self_check.txt" in bat


def test_connection_antiduplicata_consulta_antes_do_fallback():
    from Connection import ConectarPerfis
    db, _tmp = _db_tmp()
    db.upsert_perfil("Ana", "https://www.linkedin.com/in/ana-silva/",
                     status_conexao="Não realizado", vanity_name="ana-silva")
    voyager = MagicMock()
    voyager.send_connection_request.side_effect = Exception("rede caiu depois do envio")
    voyager.sent_invitation.return_value = {"results": [{"vanityName": "ana-silva"}]}
    voyager.get_all_my_connections.return_value = []
    c = ConectarPerfis(driver=None, db=db, voyager=voyager)
    assert c._tentar_conectar({"nome": "Ana", "url": "https://www.linkedin.com/in/ana-silva/",
                               "vanity_name": "ana-silva"}) == "conectado"
    voyager.sent_invitation.assert_called()


def test_infos_removido_e_janela_redimensionavel():
    """: o botao 'Infos' travava quando
clicado — removido. O Observador SQL abre direto do menu
principal, e a exportacao (CSV ou SQL) fica dentro dele, num
unico botao com as 2 opcoes. A janela do .exe continua
redimensionavel (antes era fixa 340x680 e nao cabia em monitor
menor)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    # Menu principal: sem o botao Infos; Observador SQL direto nele.
    # (O comentario que explica a remocao menciona 'Infos', por isso
    # o teste procura o texto do botao, nao a palavra solta.)
    menu = main.split("def load_main_menu")[1].split("def clear_container")[0]
    assert "ℹ️ Infos" not in menu
    assert "btn_infos" not in menu
    assert "Observador SQL" in menu
    assert "def menu_infos" not in main
    # Exportacao: um botao com as 2 opcoes, dentro do Observador.
    assert "def _exportar_escolha" in main
    assert "CSV (a view, com os filtros atuais)" in main
    assert "SQL (dump completo do banco)" in main
    # Janela redimensionavel: altura respeita a tela, minsize, e as
    # janelas auxiliares tambem podem ser redimensionadas.
    assert "self.resizable(True, True)" in main
    assert "self.minsize(320, 420)" in main
    assert "winfo_screenheight()" in main
    # A unica janela fixa e o dialogozinho de escolha da exportacao
    # (320x180, CSV ou SQL) — a janela principal e todas as outras
    # sao redimensionaveis.
    assert main.count("resizable(False, False)") == 1
    trecho_exportar = main.split("def _exportar_escolha")[1].split(
        "\n    def ")[0]
    assert "resizable(False, False)" in trecho_exportar
    assert main.count("resizable(True, True)") >= 8


def test_vanity_e_public_identifier_apos_in_antes_da_barra():
    """API Voyager (skills/references/profiles.md): identifier =
publicIdentifier = o que vem depois de /in/ e antes da proxima /.
URL com ?trk=, com caminho extra ou vanity pura tem que sair
limpa — antes os call sites usavam split('/in/')[-1].strip('/')
e uma URL com query virava identifier invalido (causa provavel
dos 302 'LinkedIn authentication required' no video)."""
    from voyager_client import VoyagerClient
    extrair = VoyagerClient.extrair_vanity
    assert extrair("https://www.linkedin.com/in/fulano/") == "fulano"
    assert extrair("https://www.linkedin.com/in/fulano/?trk=public_post") == "fulano"
    assert extrair("https://www.linkedin.com/in/fulano/details/experience/") == "fulano"
    assert extrair("fulano") == "fulano"
    assert extrair({"vanityName": "ciclano"}) == "ciclano"
    assert extrair({"url": "https://www.linkedin.com/in/beltrano/?trk=x"}) == "beltrano"
    assert VoyagerClient.extrair_public_identifier(
        "https://www.linkedin.com/in/fulano/") == "fulano"


def test_conexoes_le_total_e_rola_ate_atingir():
    """: Verificar Conexoes parava em ~840 porque o scroll
tinha teto fixo de 80 voltas. Agora le o total escrito no topo
da pagina ('1.342 conexoes') e so para quando os cards chegarem
nele."""
    from shadow_dom_utils import ShadowDomNavigator
    from ConnectionManager import Controle_de_conexoes
    from database import Database
    import tempfile, time as _time

    TOTAL = 1342

    class ElFalso:
        def send_keys(self, tecla):
            pass

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()
            self.altura = 1000
            self.n_cards = 0
            self.voltas = 0

        def get(self, url):
            pass

        def execute_script(self, js, *args):
            if "maior" in js and "conex" in js:  # JS_TOTAL_CONEXOES
                return TOTAL
            if "bestLinks" in js:  # JS_SCROLLABLE
                return self.el
            if "scrollTop = arguments[0].scrollHeight" in js:
                self.voltas += 1
                if self.n_cards < TOTAL:  # carrega 10 por volta
                    self.altura += 500
                    self.n_cards = min(TOTAL, self.n_cards + 10)
                return self.altura
            if "scrollHeight" in js and "return arguments" in js:
                return self.altura
            if "exibir mais resultados" in js:  # JS_CLICK_MORE
                return False
            if "__octoNome" in js:  # JS_CARDS
                return [{"nome": f"P{i}",
                         "url": f"https://www.linkedin.com/in/p{i}/"}
                        for i in range(self.n_cards)]
            return None

    driver = DriverFalso()
    nav = ShadowDomNavigator(driver)
    assert nav.ler_total_conexoes() == TOTAL
    db, tmp = _db_tmp()
    controle = Controle_de_conexoes(driver=driver, db=db)
    # Sem dormir (o teste nao precisa esperar o LinkedIn de verdade).
    _orig_sleep = _time.sleep
    _time.sleep = lambda s: None
    try:
        conexoes = controle._coletar_selenium(pausa=0)
    finally:
        _time.sleep = _orig_sleep
    assert len(conexoes) == TOTAL, f"só capturou {len(conexoes)}/{TOTAL}"
    assert driver.voltas > 80, "teto de 80 voltas ainda esta limitando"


def test_getprofile_pula_bloqueado_e_enriquece(tmp_path):
    """: quem esta Bloqueado nao faz a captura completa
das informacoes (sao as conexoes antigas do snapshot, que nao
recebem o script). E a extracao enriquece o perfil com as secoes
da API Voyager (profiles.md): sobre, contato, skills, educacao,
certificacoes — todas com o mesmo identifier."""
    from GetProfile import ExtrairPerfil
    from database import Database
    db = Database(tmp_path / "extracao.db")
    db.upsert_perfil("Ana Normal", "https://www.linkedin.com/in/ana/",
                     origem="curtidor", status_conexao="Não realizado")
    db.upsert_perfil("Beto Bloqueado", "https://www.linkedin.com/in/beto/",
                     origem="conexao_monitorada", status_conexao="Bloqueado")

    class VoyagerFalso:
        def get_user_mini_profile(self, vanity):
            assert vanity == "ana", f"identifier errado: {vanity!r}"
            return {"name": "Ana Normal", "headline": "Dev"}
        def get_professional_experiences(self, vanity):
            return [{"companyName": "Acme", "title": "Dev",
                     "timePeriod": {"end": None}}]
        def get_profile_section_about(self, vanity):
            return {"text": "Sobre a Ana"}
        def get_contact_info(self, vanity):
            return {"email": "ana@exemplo.com"}
        def get_linkedin_skills(self, vanity):
            return [{"name": "Python"}, {"name": "SQL"}]
        def get_linkedin_education(self, vanity):
            return [{"schoolName": "USP", "degree": "Bacharel"}]
        def get_linkedin_certifications(self, vanity):
            return [{"name": "AWS"}]

    n = ExtrairPerfil(db=db, voyager=VoyagerFalso()).extrair_informacoes_perfis()
    assert n == 1
    ana = db.listar_perfis("url LIKE '%/in/ana%'")[0]
    assert ana["extraido_em"]
    assert ana["sobre"] == "Sobre a Ana"
    assert "ana@exemplo.com" in ana["contato"]
    assert "Python" in ana["skills"] and "SQL" in ana["skills"]
    assert "USP" in ana["educacao"]
    assert "AWS" in ana["certificacoes"]
    beto = db.listar_perfis("url LIKE '%/in/beto%'")[0]
    assert not beto["extraido_em"], "Bloqueado nao pode ser extraido"
    assert not beto["sobre"]


def test_bridge_tem_ops_de_enriquecimento():
    """As 5 secoes de profiles.md tem que existir no bridge .cjs e
no cliente Python, senao o GetProfile chama um op inexistente."""
    raiz = Path(__file__).resolve().parent.parent
    bridge = (raiz / "voyager_bridge.cjs").read_text(encoding="utf-8")
    cliente = (raiz / "voyager_client.py").read_text(encoding="utf-8")
    for op in ("getProfileSectionAbout", "getContactInfo",
               "getLinkedinSkills", "getLinkedinEducation",
               "getLinkedinCertifications"):
        assert op in bridge, f"op {op} faltando no bridge"
        assert op in cliente, f"metodo {op} faltando no cliente"


def test_curtidores_scroll_revertido_documento_inteiro():
    """: o
scroll com preferencia por dialogo parou de rolar o
modal de Reacoes. 2a parte (11 curtidores viraram 24): os cards
NAO voltam ao documento inteiro — vem SO de dentro do modal
(somente_dialogo=True), e o total do modal trava a captura. O
aviso antigo ("pode ter vindo gente do feed") virou CORTE: se
vier mais gente que o total, salva so os do modal. 3a parte
(prints dela): a preferencia por dialogo nunca engatou porque o
modal e um <dialog> NATIVO sem role="dialog" — o seletor era
'[role="dialog"]' e nunca casava. Com o seletor corrigido
(tag dialog + role + data-testid), o scroll VOLTA a preferir o
dialogo: rola a lazy-column dentro do modal, nao o feed atras.
Teste com driver falso: 8 no modal + 8 no feed -> 8 salvos."""
    import shadow_dom_utils
    import GetLikers
    from database import Database
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "shadow_dom_utils.py").read_text(encoding="utf-8")
    assert 'dialog, [role="dialog"], [data-testid="dialog"]' in src, \
        "o seletor do modal casa com a tag <dialog> nativa"
    assert "arguments[0]" in src, "JS_CARDS ainda aceita a raiz"
    assert "JS_SCROLLABLE_GERAL" in src, "existe o scroll antigo (geral)"
    likers_src = (raiz / "GetLikers.py").read_text(encoding="utf-8")
    assert "preferir_dialogo = True" in likers_src
    assert "usar_container = False" in likers_src
    assert "somente_dialogo = True" in likers_src
    assert "cortando para os" in likers_src, "o aviso virou corte no total"

    MODAL = [{"nome": f"Curti{i}", "url": f"https://www.linkedin.com/in/curti{i}/"}
             for i in range(8)]
    FEED = [{"nome": f"Feed{i}", "url": f"https://www.linkedin.com/in/feed{i}/"}
            for i in range(8)]

    class ElFalso:
        def send_keys(self, tecla):
            pass

        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

        def click(self):
            pass

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()
            self.dialogo = object()
            self.altura = 1000
            self.n_cards = 0

        def find_element(self, *args):
            return self.el

        def execute_script(self, js, *args):
            if "innerText" in js and 'role="dialog"' in js:
                return "Reações\nTodas as 8\n" + "\n".join(
                    c["nome"] for c in MODAL)
            if 'role="dialog"' in js:
                return self.dialogo
            if "bestLinks" in js:  # JS_SCROLLABLE / JS_SCROLLABLE_GERAL
                return self.el
            if "scrollTop = arguments[0].scrollHeight" in js:
                if self.n_cards < 8:
                    self.altura += 500
                    self.n_cards += 4
                return self.altura
            if "scrollHeight" in js and "return arguments" in js:
                return self.altura
            if "exibir mais resultados" in js:  # JS_CLICK_MORE
                return False
            if "__octoNome" in js:  # JS_CARDS
                if args and args[0] is self.dialogo:
                    return list(MODAL[:self.n_cards])
                return MODAL + FEED
            return None

    import tempfile
    db = Database(tempfile.mktemp(suffix=".db"))
    cap = GetLikers.CapturarCurtidores(driver=DriverFalso(), db=db)
    perfis = cap.capturar_curtidores()
    assert len(perfis) == 8, [p["Nome"] for p in perfis]
    assert all("Feed" not in p["Nome"] for p in perfis)
    assert len(db.listar_perfis()) == 8

def test_voyager_sem_limite_do_app_e_botao_instalar_removido():
    """: o limite de 100/24h vale SO para os links
acessados pelo Chrome — a Voyager nao tem mais limite do app.
E o botao 'Instalar Voyager junto do .exe' foi removido (a
Voyager ja vem embutida no .exe pelo build)."""
    raiz = Path(__file__).resolve().parent.parent
    cliente = (raiz / "voyager_client.py").read_text(encoding="utf-8")
    corpo_call = cliente.split("def _call")[1].split("def get_me")[0]
    assert "registrar" not in corpo_call, "Voyager nao pode mais registrar no rate limit"
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "ações Chrome (24h)" in main
    # O botao e o metodo sumiram (o comentario que documenta a
    # remocao pode continuar citando o nome antigo).
    assert 'nome="btn_instalar_voyager"' not in main
    assert "def instalar_voyager_menu" not in main


def test_bat_e_ps1_verificam_voyager_antes_de_baixar():
    """: o build so baixa a Voyager (npm install) quando
nao acha o pacote instalado — antes baixava toda vez."""
    raiz = Path(__file__).resolve().parent.parent
    bat = (raiz / "build_dist.bat").read_text(encoding="utf-8")
    assert r"node_modules\@florydev\linkedin-api-voyager\package.json" in bat
    assert "voyager_ok" in bat
    assert "pulando npm install" in bat
    ps1 = (raiz / "build_dist.ps1").read_text(encoding="utf-8")
    assert 'Test-Path "node_modules/@florydev/linkedin-api-voyager/package.json"' in ps1


def test_cookies_automaticos_e_espera_pelo_login_no_chrome():
    """: sem botao 'Sessao LinkedIn' e
sem janela de colar — a coleta e 100% automatica. Os cookies sao
lidos do Chrome; sem eles, o app ESPERA o login naquele Chrome
(poll a cada 2s) e continua sozinho. A janela de colar foi
removida (nao existe mais solicitar_cookies_usuario)."""
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "FirstLogin.py").read_text(encoding="utf-8")
    assert "def solicitar_cookies_usuario" not in src
    assert "SolicitarCookiesWindow" not in src
    assert "aguardar_login_no_chrome" in src

    from FirstLogin import LoginNoLinkedin
    import time as _time

    class DriverFalso:
        def __init__(self, url, logar_apos=0):
            self.current_url = url
            self.get_chamadas = []
            self.leituras = 0
            self.logar_apos = logar_apos

        def get(self, url):
            self.get_chamadas.append(url)
            self.current_url = url

        def get_cookies(self):
            self.leituras += 1
            if self.logar_apos is not None and self.leituras > self.logar_apos:
                return [{"name": "li_at", "value": "AAA"},
                        {"name": "JSESSIONID", "value": "BBB"}]
            return []

    _orig_sleep = _time.sleep
    _time.sleep = lambda s: None
    try:
        # Chrome ja no LinkedIn: le direto, sem navegar.
        login = LoginNoLinkedin()
        cookies = login.verificar_login(
            driver=DriverFalso("https://www.linkedin.com/feed/"),
            esperar_login=False)
        assert cookies == {"li_at": "AAA", "JSESSIONID": "BBB"}
        # Chrome em outra pagina: navega para o LinkedIn antes de ler.
        driver2 = DriverFalso("about:blank")
        login2 = LoginNoLinkedin()
        cookies2 = login2.verificar_login(driver=driver2,
                                          esperar_login=False)
        assert cookies2 == {"li_at": "AAA", "JSESSIONID": "BBB"}
        assert driver2.get_chamadas == ["https://www.linkedin.com/"]
        # Sem cookies: espera o login acontecer no Chrome (apos 2
        # leituras vazias, o usuario loga) e continua sozinho.
        driver3 = DriverFalso("https://www.linkedin.com/feed/",
                              logar_apos=2)
        login3 = LoginNoLinkedin()
        cookies3 = login3.verificar_login(driver=driver3,
                                          esperar_login=True, timeout=30)
        assert cookies3 == {"li_at": "AAA", "JSESSIONID": "BBB"}
        # Timeout sem login: desiste (None), sem abrir janela nenhuma.
        driver4 = DriverFalso("https://www.linkedin.com/feed/",
                              logar_apos=None)
        login4 = LoginNoLinkedin()
        assert login4.verificar_login(driver=driver4, esperar_login=True,
                                      timeout=0.01) is None
    finally:
        _time.sleep = _orig_sleep


def test_filtros_escopo_por_data_ultimos_curtidores_e_ultima_empresa():
    """: em Filtros, uma tela nova pergunta O QUE vai
para a peneira — por data, ultimos curtidores ou ultima empresa
— para filtrar quem NAO vai receber convite depois, sem tocar
nos lotes antigos."""
    from FilterProfile import FiltrarPerfis, escopo_para_filtro
    from database import Database
    assert escopo_para_filtro("todos") == ("", ())
    assert escopo_para_filtro("data", "05-12-2026") == (
        "data_captura = ?", ("05-12-2026",))
    onde, _ = escopo_para_filtro("ultimos_curtidores")
    assert "MAX(data_captura)" in onde and "origem = 'curtidor'" in onde
    onde, _ = escopo_para_filtro("ultima_empresa")
    assert "MAX(data_captura)" in onde and "origem = 'empresa'" in onde

    db, tmp = _db_tmp()
    db.upsert_perfil("Ana", "https://www.linkedin.com/in/ana/",
                     origem="curtidor", status_conexao="Não realizado",
                     data_captura="05-12-2026")
    db.upsert_perfil("Beto", "https://www.linkedin.com/in/beto/",
                     origem="curtidor", status_conexao="Não realizado",
                     data_captura="04-12-2026")
    db.upsert_perfil("Carla", "https://www.linkedin.com/in/carla/",
                     origem="empresa", status_conexao="Não realizado",
                     data_captura="05-12-2026")
    f = FiltrarPerfis(db=db)
    onde, params = escopo_para_filtro("ultimos_curtidores")
    stats = f.aplicar_filtro_todos(onde=onde, params=params)
    assert stats["aprovados"] + stats["rejeitados"] == 1, stats
    # (sem Aprovado/Rejeitado): o filtro classifica e
    # conta, mas o status continua 'Nao realizado'.
    assert db.listar_perfis("url LIKE '%/in/ana%'")[0]["status_conexao"] == "Não realizado"
    assert db.listar_perfis("url LIKE '%/in/beto%'")[0]["status_conexao"] == "Não realizado"
    assert db.listar_perfis("url LIKE '%/in/carla%'")[0]["status_conexao"] == "Não realizado"
    # Por data: so o lote daquele dia.
    onde, params = escopo_para_filtro("data", "04-12-2026")
    f.aplicar_filtro_todos(onde=onde, params=params)
    assert db.listar_perfis("url LIKE '%/in/beto%'")[0]["status_conexao"] == "Não realizado"
    assert db.listar_perfis("url LIKE '%/in/carla%'")[0]["status_conexao"] == "Não realizado"


def test_filtros_tudo_numa_tela_so():
    """: eram DUAS etapas pedindo a
mesma informacao — a tela 'O que você quer filtrar?' (escopo) e
depois a janela de filtros com abas. Agora e UMA tela so: o
escopo (curtidores/empresa/todos/data), o filtro de empresa
(proibidas, editavel), as URLs bloqueadas e aplicar. A tela de
escopo separada nao existe mais. : o filtro de
cargo/nome saiu — so empresa e URL."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "class EscolherEscopoFiltroWindow" not in main, \
        "a tela de escopo separada foi removida"
    assert "FiltrosWindow(self)" in main, \
        "abrir_filtros abre a janela unica direto"
    trecho = main.split("class FiltrosWindow")[1].split("class EditarMensagensWindow")[0]
    assert "Últimos curtidores" in trecho
    assert "Última empresa" in trecho
    assert "Por data (capturados em...)" in trecho
    assert "Filtro de empresa" in trecho
    assert "URLs bloqueadas" in trecho
    assert "Filtro de cargo" not in trecho
    assert "escopo_para_filtro" in trecho
    assert "CTkScrollableFrame" in trecho, "a janela unica rola"


def test_voyager_302_e_erro_de_autenticacao_e_marca_sessao_morta(monkeypatch):
    """: Voyager devolveu 302 em TUDO (Funcionarios e os
69 perfis de Curtidores, um por um). Causa do estrago: a mensagem
da lib — 'LinkedIn authentication required (HTTP 302)' — nao
continha 'redirect'/'AuthRedirect'/'401', entao caia como erro
comum e a extracao falhava perfil por perfil. Agora 302 e
'authentication required' contam como erro de autenticacao: o
start valida a sessao com getMe e morre no primeiro 302, e o
cliente fica marcado como morto para o app descarta-lo."""
    import io
    import json
    from unittest.mock import patch

    import voyager_client
    from voyager_client import VoyagerAuthError, VoyagerClient

    class ProcFalso:
        def __init__(self, respostas):
            self.stdin = io.StringIO()
            self.stdout = io.StringIO(
                "".join(json.dumps(r) + "\n" for r in respostas))
            self.stderr = io.StringIO("")
            self.fechado = False

        def poll(self):
            return None

        def terminate(self):
            self.fechado = True

        def wait(self, timeout=None):
            pass

        def kill(self):
            pass

    # 1) 302 ja no getMe do start : start levanta VoyagerAuthError.
    proc1 = ProcFalso([
        {"id": 1, "ok": True, "result": True},
        {"id": 2, "ok": False,
         "error": "LinkedIn authentication required (HTTP 302) -> "
                  "https://www.linkedin.com/voyager/"}])
    with patch.object(VoyagerClient, "pacote_instalado",
                      return_value=True), \
         patch.object(voyager_client.subprocess, "Popen",
                      return_value=proc1), \
         patch.object(voyager_client.shutil, "which",
                      return_value="/usr/bin/node"):
        cliente = VoyagerClient("li_at_x", "123")
        try:
            cliente.start()
        except VoyagerAuthError:
            pass
        else:
            raise AssertionError("start() deveria falhar com 302 no getMe")
        assert proc1.fechado, "start() tem que fechar o bridge ao morrer"

    # 2) 302 no meio da extracao: erro de autenticacao e sessao morta.
    proc2 = ProcFalso([
        {"id": 1, "ok": True, "result": True},
        {"id": 2, "ok": True, "result": {"miniProfile": {}}},
        {"id": 3, "ok": False,
         "error": "LinkedIn authentication required (HTTP 302) -> "
                  "https://www.linkedin.com/voyager/"}])
    with patch.object(VoyagerClient, "pacote_instalado",
                      return_value=True), \
         patch.object(voyager_client.subprocess, "Popen",
                      return_value=proc2), \
         patch.object(voyager_client.shutil, "which",
                      return_value="/usr/bin/node"):
        cliente = VoyagerClient("li_at_x", "123")
        cliente.start()
        assert not cliente.sessao_morta()
        try:
            cliente.get_user_mini_profile("fulano")
        except VoyagerAuthError:
            pass
        else:
            raise AssertionError("302 tinha que virar VoyagerAuthError")
        assert cliente.sessao_morta(), "cliente tem que ficar marcado morto"


def test_voyager_bridge_sem_janela_console():
    """: toda vez que a Voyager subia, abria uma janela de
cmd do Node.js. No Windows, o Popen (bridge) e o run (npm
install) agora passam CREATE_NO_WINDOW; fora do Windows, a
funcao devolve 0 (sem efeito)."""
    from voyager_client import _sem_janela_console
    assert isinstance(_sem_janela_console(), int)
    import sys
    if sys.platform != "win32":
        assert _sem_janela_console() == 0
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "voyager_client.py").read_text(encoding="utf-8")
    assert "creationflags=_sem_janela_console()" in src
    assert src.count("creationflags=_sem_janela_console()") >= 2


def test_observador_cabe_em_monitor_pequeno_com_scroll(tmp_path):
    """: no monitor pequeno, a tela de Observacao nao
deixava escolher as opcoes — a barra de filtros passava da
borda e a lista nao tinha scroll. Agora a janela nasce cabendo
na tela e a lista tem barra vertical e horizontal.
: a barra de filtros NAO rola mais para os lados
. Agora as coluninhas quebram para a linha de baixo
(_reflow_linha)."""
    import tkinter as tk

    import customtkinter as ctk
    from database import Database
    from Main import SqlObserverWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        janela = SqlObserverWindow(raiz_tk, db)
        janela.update_idletasks()
        largura_tela = janela.winfo_screenwidth()
        altura_tela = janela.winfo_screenheight()
        largura_jan = janela.winfo_width()
        altura_jan = janela.winfo_height()
        assert largura_jan <= largura_tela, "janela mais larga que a tela"
        assert altura_jan <= altura_tela, "janela mais alta que a tela"
        # Barra de filtros quebra em linhas (sem rolagem horizontal).
        raiz_projeto = Path(__file__).resolve().parent.parent
        src_main = (raiz_projeto / "Main.py").read_text(encoding="utf-8")
        trecho = src_main.split("class SqlObserverWindow")[1]
        assert "_reflow_linha" in trecho, \
            "a barra de filtros tem que quebrar em linhas"
        assert 'orientation="horizontal"' not in trecho.split(
            "class EditarPerfilWindow")[0], \
            "a barra de filtros nao rola mais para os lados"
        assert len(janela._colunas_filtro) == 5
        # A lista tem barra vertical e horizontal.
        from tkinter import ttk
        frame_arvore = janela.tree.master
        barras = [c for c in frame_arvore.winfo_children()
                  if isinstance(c, ttk.Scrollbar)]
        orientacoes = {str(b.cget("orient")) for b in barras}
        assert "vertical" in orientacoes, "falta scroll para cima/baixo"
        assert "horizontal" in orientacoes, "falta scroll para os lados"
        assert janela.tree.cget("yscrollcommand"), "tree sem yscroll"
        assert janela.tree.cget("xscrollcommand"), "tree sem xscroll"
        janela.destroy()
    finally:
        raiz_tk.destroy()


def _pacote_falso(base: Path, pasta: str):
    """Cria um pacote Voyager de mentira (so package.json) em
<base>/<pasta>/@florydev/linkedin-api-voyager/ — o bastante para
testar a resolucao, sem tocar no pacote real."""
    pkg = (base / pasta / "@florydev"
           / "linkedin-api-voyager" / "package.json")
    pkg.parent.mkdir(parents=True, exist_ok=True)
    pkg.write_text('{"name": "@florydev/linkedin-api-voyager"}',
                   encoding="utf-8")
    return pkg


def test_voyager_vendada_dispensa_npm_install(tmp_path, monkeypatch):
    """: a Voyager vendada em vendor/
dispensa o npm install — o cliente acha o pacote la, e o vendor/
vem ANTES do node_modules no NODE_PATH."""
    from voyager_client import VoyagerClient
    _pacote_falso(tmp_path, "vendor")
    _pacote_falso(tmp_path, "node_modules")
    monkeypatch.setattr(VoyagerClient, "_bases_pacote",
                        staticmethod(lambda: [tmp_path]))
    assert VoyagerClient.pacote_instalado() is True
    caminho = VoyagerClient("x", "y")._node_path()
    assert str(tmp_path / "vendor") in caminho
    assert caminho.index(str(tmp_path / "vendor")) < \
        caminho.index(str(tmp_path / "node_modules"))


def test_voyager_sem_vendor_nem_node_modules(tmp_path, monkeypatch):
    """Sem vendor/ e sem node_modules, pacote_instalado e False —
e o erro do start continua dizendo o que falta."""
    from voyager_client import VoyagerClient
    monkeypatch.setattr(VoyagerClient, "_bases_pacote",
                        staticmethod(lambda: [tmp_path]))
    assert VoyagerClient.pacote_instalado() is False


def test_botao_sessao_linkedin_removido_e_coleta_automatica():
    """: o botao 'Sessao LinkedIn' nao
existe mais — a coleta de cookies e automatica. 'Capturar Perfis
Curtidores' abre o Chrome ANTES de pedir a Voyager (era a ligacao
que faltava: sem o Chrome aberto, a leitura automatica nunca tinha
chance de acontecer e a tela so mostrava 'descontinuado').
Nenhuma mensagem fala mais em clicar no botao removido."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    get_profile = (raiz / "GetProfile.py").read_text(encoding="utf-8")
    first_login = (raiz / "FirstLogin.py").read_text(encoding="utf-8")
    assert "Sessão LinkedIn" not in main
    assert "Sessão LinkedIn" not in get_profile
    assert "Sessão LinkedIn" not in first_login
    assert "abrir_sessao" not in main
    assert "btn_sessao" not in main
    corpo = main.split("def capturar_perfis")[1].split("\n    def ")[0]
    assert "_obter_driver()" in corpo
    assert corpo.index("_obter_driver()") < corpo.index("_obter_voyager")


def test_build_usa_vendor_antes_de_baixar():
    """: o build verifica a vendor/ ANTES de pensar em
npm install, embute ela no .exe, e guarda a copia depois de
baixar (para os proximos builds nao precisarem baixar de novo)."""
    raiz = Path(__file__).resolve().parent.parent
    bat = (raiz / "build_dist.bat").read_text(encoding="utf-8")
    assert "vendor\\" in bat
    # A verificacao da vendor/ vem antes do npm install de verdade
    # (o cabecalho menciona npm install no texto — por isso compara
    # as linhas de comando, nao a primeira ocorrencia da frase).
    assert bat.index("if exist vendor\\@florydev") < \
        bat.index("call npm install")
    assert "xcopy" in bat and "node_modules vendor" in bat
    spec = (raiz / "OctoReach.spec").read_text(encoding="utf-8")
    assert "('vendor', 'vendor')" in spec
    ps1 = (raiz / "build_dist.ps1").read_text(encoding="utf-8")
    assert 'Test-Path "vendor' in ps1
    assert '"vendor;vendor"' in ps1
    vendorize = (raiz / "vendorize.bat").read_text(encoding="utf-8")
    assert "xcopy" in vendorize and "node_modules vendor" in vendorize
    assert (raiz / "vendor" / "README.md").exists()


def test_self_check_com_vendor_diz_voyager_ok(tmp_path):
    """Com a vendor/ presente, o self-check diz VOYAGER_OK (e nao
VOYAGER_FALTA) — o .exe acha o pacote embutido sem npm install."""
    import shutil
    import subprocess
    raiz = Path(__file__).resolve().parent.parent
    copia = tmp_path / "proj"
    shutil.copytree(raiz, copia, ignore=shutil.ignore_patterns(
        "__pycache__", "*.db", "build", "dist", "node_modules",
        ".pytest_cache"))
    _pacote_falso(copia, "vendor")
    proc = subprocess.run([sys.executable, "Main.py", "--self-check"],
                          cwd=copia, capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "SELF_CHECK_OK | VOYAGER_OK" in proc.stdout


def test_getlikers_scroll_revertido_so_nele():
    """: o scroll de pegar curtidores
parou de funcionar depois da preferencia por dialogo .
2a parte (11 curtidores viraram 24): os cards NAO voltam ao
documento inteiro — vem SO de dentro do modal
(somente_dialogo=True), senao o autor e os comentaristas do feed
entram na conta. 3a parte (prints dela): a preferencia por
dialogo nunca engatou porque o seletor '[role="dialog"]' nao
casava com o <dialog> nativo do LinkedIn — com o seletor
corrigido, o GetLikers VOLTA a preferir o dialogo no scroll
(rola a lista dentro do modal) e mantem os cards so do modal.
GetBusiness e ConnectionManager continuam com o comportamento
padrao (sem somente_dialogo)."""
    raiz = Path(__file__).resolve().parent.parent
    likers = (raiz / "GetLikers.py").read_text(encoding="utf-8")
    assert "nav.preferir_dialogo = True" in likers
    assert "nav.usar_container = False" in likers
    assert "nav.somente_dialogo = True" in likers
    business = (raiz / "GetBusiness.py").read_text(encoding="utf-8")
    assert "preferir_dialogo = False" not in business
    assert "somente_dialogo" not in business
    manager = (raiz / "ConnectionManager.py").read_text(encoding="utf-8")
    assert "preferir_dialogo = False" not in manager
    assert "somente_dialogo" not in manager
    shadow = (raiz / "shadow_dom_utils.py").read_text(encoding="utf-8")
    assert "JS_SCROLLABLE_GERAL" in shadow
    assert "self.preferir_dialogo = True" in shadow
    assert "self.usar_container = True" in shadow
    assert "self.somente_dialogo = False" in shadow
    assert 'dialog, [role="dialog"], [data-testid="dialog"]' in shadow


def test_limpar_url_empresa_tira_home():
    """: colar https://www.linkedin.com/company/devstarx/
home/ nao tirava o /home/ (a versao original tirava) e a URL
virava .../home/people/ — pagina que nao existe, captura vazia."""
    from GetBusiness import limpar_url_empresa, extrair_slug
    assert limpar_url_empresa(
        "https://www.linkedin.com/company/devstarx/home/") == \
        "https://www.linkedin.com/company/devstarx/people/"
    assert limpar_url_empresa(
        "https://www.linkedin.com/company/devstarx/home") == \
        "https://www.linkedin.com/company/devstarx/people/"
    assert limpar_url_empresa(
        "https://www.linkedin.com/company/devstarx/") == \
        "https://www.linkedin.com/company/devstarx/people/"
    assert extrair_slug(limpar_url_empresa(
        "https://www.linkedin.com/company/devstarx/home/")) == "devstarx"
    # Os outros fragmentos continuam sendo removidos.
    assert limpar_url_empresa(
        "https://www.linkedin.com/company/totus/about/") == \
        "https://www.linkedin.com/company/totus/people/"


def test_conexoes_param_quando_nao_cresce():
    """: o total da pagina e o ALVO do scroll,
mas o numero nunca fecha exato — no meio ha gente que excluiu a
propria conta. Se uma volta inteira nao trouxer ninguem novo, a
lista acabou: para por ali, sem queimar as 5 tentativas, e avisa
que a diferenca pode ser de contas excluidas."""
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "ConnectionManager.py").read_text(encoding="utf-8")
    assert "antes = len(conexoes)" in src
    assert "if len(conexoes) == antes:" in src
    assert "excluídas/desativadas" in src
    assert "o número nunca fecha exato" in src
    assert "ler_total_conexoes" in src


def test_infos_removido_observador_direto_exportar_duas_opcoes():
    """: o botao Infos travava quando
clicado — removido. O Observador SQL abre direto do menu
principal, e a exportacao fica dentro dele num unico botao com
as 2 opcoes (CSV ou SQL)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "def menu_infos" not in main
    assert "btn_infos" not in main
    assert "ℹ️ Infos" not in main
    assert '"Observador SQL"' in main
    assert "def _exportar_escolha" in main
    assert "CSV (a view, com os filtros atuais)" in main
    assert "SQL (dump completo do banco)" in main


def test_observador_rotulos_editar_e_novo_perfil(tmp_path):
    """: cada filtro tem o rotulo em
cima (status de conexao, cargo, importancia, tipo); da para
mudar o status de qualquer perfil (Bloqueado -> 'Mensagem
enviada' ou 'Conectado', para testar o envio) e qualquer campo;
e da para adicionar um perfil por link."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    trecho = main.split("class SqlObserverWindow")[1].split("class ")[0]
    # : o rotulo "Importância" saiu junto com a parte de
    # Alta/Media/Baixa inteira .
    for rotulo in ("Status de conexão", "Cargo", "Tipo",
                   "Grupo", "Buscar"):
        assert f'"{rotulo}"' in trecho, f"falta o rotulo {rotulo}"
    assert "Importância" not in trecho
    assert "class EditarPerfilWindow" in main
    assert "class NovoPerfilWindow" in main
    assert "Double-1" in trecho
    assert "def atualizar_perfil" in (raiz / "database.py").read_text(
        encoding="utf-8")

    from database import Database
    from config import normalizar_url_perfil
    db = Database(tmp_path / "teste.db")
    url = normalizar_url_perfil("https://www.linkedin.com/in/fulano-teste/")
    db.upsert_perfil("Fulano", url, origem="conexao_monitorada",
                     status_conexao="Bloqueado")
    # Bloqueado -> Mensagem enviada (teste de envio de msg).
    db.atualizar_perfil(url, status_conexao="Mensagem enviada")
    perfil = db.listar_perfis("url = ?", (url,))[0]
    assert perfil["status_conexao"] == "Mensagem enviada"
    # Qualquer campo muda (e vazio limpa o campo).
    db.atualizar_perfil(url, status_conexao="Conectado",
                        empresa_atual="Acme", motivo_erro="")
    perfil = db.listar_perfis("url = ?", (url,))[0]
    assert perfil["status_conexao"] == "Conectado"
    assert perfil["empresa_atual"] == "Acme"
    # Status invalido e recusado.
    import pytest
    with pytest.raises(ValueError):
        db.atualizar_perfil(url, status_conexao="Inventado")


def test_inbox_voyager_cruza_banco(tmp_path):
    """: usar getMessagingInboxConversations
+ getMessages para enriquecer a parte de mensagens — ver em lista
quem ja recebeu msg, se pode disparar para alguem ou mandar o
reforco. A janela existe, as ops existem no bridge e no cliente,
e o cruzamento com o banco marca reforco pronto (15+ dias)."""
    raiz = Path(__file__).resolve().parent.parent
    bridge = (raiz / "voyager_bridge.cjs").read_text(encoding="utf-8")
    assert "getMessagingInboxConversations" in bridge
    assert "getMessages" in bridge
    cliente = (raiz / "voyager_client.py").read_text(encoding="utf-8")
    assert "def get_messaging_inbox_conversations" in cliente
    assert "def get_messages" in cliente
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "class MensagensInboxWindow" in main
    # : o submenu de mensagens sumiu — o botao
    # do menu principal "Enviar Mensagens" abre o Inbox direto.
    assert "self.abrir_inbox" in main
    assert "REFORÇO PRONTO" in main

    import sqlite3
    from database import Database
    from Main import MensagensInboxWindow
    db = Database(tmp_path / "teste.db")
    url = "https://www.linkedin.com/in/fulano-teste/"
    pid = db.upsert_perfil("Fulano", url, origem="conexao_monitorada",
                           status_conexao="Mensagem enviada",
                           vanity_name="fulano-teste")
    # Mensagem enviada ha 20 dias -> reforco pronto.
    from datetime import datetime, timedelta
    antiga = (datetime.now() - timedelta(days=20)).strftime(
        "%Y-%m-%d %H:%M:%S")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO mensagens_enviadas "
            "(perfil_id, tipo_mensagem, texto_enviado, data_envio) "
            "VALUES (?,?,?,?)", (pid, "base", "oi", antiga))
    janela = MensagensInboxWindow.__new__(MensagensInboxWindow)
    janela.db = db
    status, url = janela._status_e_url_no_banco("Fulano")
    assert "REFORÇO PRONTO" in status, status
    assert url == "https://www.linkedin.com/in/fulano-teste", url
    # Conectado sem msg -> pode enviar.
    url2 = "https://www.linkedin.com/in/ciclano-teste/"
    db.upsert_perfil("Ciclano", url2, origem="conexao_monitorada",
                     status_conexao="Conectado", vanity_name="ciclano-teste")
    status, url = janela._status_e_url_no_banco("Ciclano")
    assert "PODE ENVIAR MSG" in status, status
    assert url == "https://www.linkedin.com/in/ciclano-teste", url
    # Midia marcada no formato REAL da lib: media: {type}, sender: {fullName, isSelf}.
    texto = janela._formatar_mensagens([
        {"sender": {"fullName": "Fulano", "isSelf": False},
         "text": "oi", "sentAt": "2025-12-06T05:46:40.000Z"},
        {"sender": {"fullName": "Mariana Souza", "isSelf": True},
         "text": "", "media": {"type": "VIDEO"},
         "sentAt": "2025-12-06T05:48:20.000Z"},
        {"sender": {"fullName": "Fulano", "isSelf": False},
         "text": "foto", "media": {"type": "IMAGE"},
         "sentAt": "2025-12-06T05:50:00.000Z"}])
    assert "[mídia: VIDEO]" in texto
    assert "[mídia: IMAGE]" in texto


def test_driver_morto_reabre_e_voyager_morta_descartada():
    """: depois do crash da empresa, o app nao operava mais
sem reiniciar o .exe — o driver morto e o cliente Voyager morto
ficavam guardados. Agora o _obter_driver testa o Chrome e abre
outro, e o _obter_voyager descarta o cliente morto (bridge
fechado ou sessao 302)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    trecho_driver = main.split("def _obter_driver")[1].split("\n    def ")[0]
    assert "current_url" in trecho_driver
    assert "O Chrome tinha morrido" in trecho_driver
    trecho_voyager = main.split("def _obter_voyager")[1].split("\n    def ")[0]
    assert "not self.voyager.vivo()" in trecho_voyager
    cliente = (raiz / "voyager_client.py").read_text(encoding="utf-8")
    assert "def vivo(self)" in cliente
    # vivo : proc vivo -> True; proc morto/ausente -> False.
    from voyager_client import VoyagerClient

    class ProcFalso:
        def __init__(self, codigo):
            self._codigo = codigo

        def poll(self):
            return self._codigo

    c = VoyagerClient("li_at_x", "123")
    assert c.vivo() is False  # nunca iniciou
    c._proc = ProcFalso(None)
    assert c.vivo() is True
    c._proc = ProcFalso(1)
    assert c.vivo() is False


def test_bridge_troca_cookie_hardcoded_pelo_cookie_do_chrome(tmp_path):
    """: a Voyager devolvia 302 em TUDO
mesmo com o LinkedIn LOGADO no Chrome — 'desconecta mesmo que o
linkedin nunca tenha saido'. Causa, lida no .rar da API que ela
mandou (src/core/config.ts): a lib monta o header `cookie` com
os cookies CONGELADOS DO AUTOR (bcookie, li_sugr, AMCV, _guid,
lms_ads, lidc...) e so interpola li_at/JSESSIONID — o proprio
AGENTS.md da lib admite 'config.ts hoje tem headers/cookies
hardcoded alem dos cookies fornecidos'. O LinkedIn recebe o
li_at dela com o bcookie/lidc de outro navegador, de meses
atras, e devolve 302. O bridge agora SUBSTITUI esse header:
cookie COMPLETO do Chrome (quando ha) ou o MINIMO
(li_at + JSESSIONID). Teste com a lib FALSA (stub): o bridge
REAL roda contra um pacote fingido que imita o comportamento da
lib (Client cria a instancia com o cookie hardcoded) e o
getMe devolve qual cookie a instancia esta usando."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node nao disponivel nesta maquina")
    raiz = Path(__file__).resolve().parent.parent
    bridge = raiz / "voyager_bridge.cjs"
    pacote = tmp_path / "node_modules" / "@florydev" / "linkedin-api-voyager"
    pacote.mkdir(parents=True)
    (pacote / "package.json").write_text(
        '{"name": "@florydev/linkedin-api-voyager", "main": "index.js"}',
        encoding="utf-8")
    (pacote / "index.js").write_text(
        '"use strict";\n'
        'let inst = null;\n'
        'function Client(c) {\n'
        '  inst = { defaults: { headers: { cookie: '
        '\'bcookie="v=2&DO_AUTOR"; li_sugr=DO_AUTOR; li_at=\' + c.li_at '
        '+ \';JSESSIONID="ajax:\' + c.JSESSIONID + \'"; lidc="b=DO_AUTOR"\' } } };\n'
        '  return inst;\n'
        '}\n'
        'async function getMe() {\n'
        '  return { cookie_usado: inst ? inst.defaults.headers.cookie : null };\n'
        '}\n'
        'module.exports = { Client, getMe };\n',
        encoding="utf-8")

    def rodar_bridge(entrada):
        import os
        env = dict(os.environ)
        env["NODE_PATH"] = str(tmp_path / "node_modules")
        proc = subprocess.run(
            [node, str(bridge)], input=entrada, capture_output=True,
            text=True, timeout=30, env=env)
        linhas = [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]
        assert proc.returncode == 0, proc.stderr[-500:]
        return linhas

    cookie_completo = ('li_at=LIAT_DELA; JSESSIONID="ajax:777"; '
                       'bcookie="v=2&DELA"; lidc="b=DELA"')
    # (3a parte — A causa do 302 desde o dia 1): o Python
    # manda os argumentos ANINHADOS em "args" (ver _call). O bridge
    # lia li_at/JSESSIONID/cookie NO TOPO de msg — sempre undefined
    # — e subia a sessao com li_at=undefined, 302 em tudo. O init
    # aqui vai no formato REAL do fio (args aninhado), nao no topo.
    linhas = rodar_bridge(
        json.dumps({"id": 1, "op": "init", "args": {
            "li_at": "LIAT_DELA", "JSESSIONID": '"ajax:777"',
            "cookie": cookie_completo}}) + "\n"
        + json.dumps({"id": 2, "op": "getMe"}) + "\n")
    assert linhas[0]["ok"] and linhas[0]["result"]["cookie_modo"] == "completo"
    assert linhas[0]["result"]["cookie_trocado"] is True
    assert linhas[1]["ok"]
    usado = linhas[1]["result"]["cookie_usado"]
    assert usado == cookie_completo, usado
    assert "DO_AUTOR" not in usado

    # Sem cookie completo: o minimo (li_at + JSESSIONID) — nunca o
    # hardcoded da lib.
    linhas = rodar_bridge(
        json.dumps({"id": 1, "op": "init", "args": {
            "li_at": "LIAT_DELA", "JSESSIONID": '"ajax:777"'}}) + "\n"
        + json.dumps({"id": 2, "op": "getMe"}) + "\n")
    assert linhas[0]["result"]["cookie_modo"] == "minimo"
    usado = linhas[1]["result"]["cookie_usado"]
    assert usado == 'li_at=LIAT_DELA; JSESSIONID="ajax:777"', usado
    assert "DO_AUTOR" not in usado

    # Init sem cookies nenhum: FALHA RAPIDO em vez de subir uma
    # sessao fantasma (li_at=undefined) que so daria 302 depois.
    linhas = rodar_bridge(
        json.dumps({"id": 1, "op": "init", "args": {}}) + "\n")
    assert linhas[0]["ok"] is False
    assert "li_at" in linhas[0]["error"]


def test_cookie_completo_do_driver():
    """: o cookie completo e o conjunto CONSISTENTE do
Chrome dela — o que o navegador manda e funciona. Monta
'nome=valor; ...', pula cookie sem nome/valor e de outro
dominio, poe aspas em valor com espaco/;/, e devolve None sem
driver ou sem li_at."""
    from FirstLogin import obter_cookie_completo_do_driver

    class DriverFalso:
        def __init__(self, cookies):
            self._cookies = cookies

        def get_cookies(self):
            return self._cookies

    assert obter_cookie_completo_do_driver(None) == (None, "sem_driver")
    assert obter_cookie_completo_do_driver(DriverFalso([])) == (None, "sem_li_at")
    cookie, motivo = obter_cookie_completo_do_driver(DriverFalso([
        {"name": "li_at", "value": "LIAT", "domain": ".linkedin.com"},
        {"name": "JSESSIONID", "value": '"ajax:777"',
         "domain": ".linkedin.com"},
        {"name": "bcookie", "value": "v=2&abc", "domain": ".linkedin.com"},
        {"name": "li_sugr", "value": "com espaco", "domain": ".linkedin.com"},
        {"name": "outro", "value": "x", "domain": ".google.com"},
        {"name": "", "value": "vazio", "domain": ".linkedin.com"},
    ]))
    assert motivo == "ok"
    assert cookie == ('li_at=LIAT; JSESSIONID="ajax:777"; bcookie=v=2&abc; '
                      'li_sugr="com espaco"')
    # Sem li_at nao ha sessao: None + motivo (o chamador cai no minimo).
    assert obter_cookie_completo_do_driver(DriverFalso([
        {"name": "bcookie", "value": "v=2&abc", "domain": ".linkedin.com"},
    ])) == (None, "sem_li_at")


def test_voyager_client_passa_cookie_completo_no_init(monkeypatch):
    """: o VoyagerClient tem que mandar o cookie completo
no init do bridge (e NAO mandar nada quando nao ha cookie —
o bridge cai para o minimo)."""
    import io
    import json
    from unittest.mock import patch

    import voyager_client
    from voyager_client import VoyagerClient

    class ProcFalso:
        def __init__(self, respostas):
            self.stdin = io.StringIO()
            self.stdout = io.StringIO(
                "".join(json.dumps(r) + "\n" for r in respostas))
            self.stderr = io.StringIO("")
            self.fechado = False

        def poll(self):
            return None

        def terminate(self):
            self.fechado = True

        def wait(self, timeout=None):
            pass

        def kill(self):
            pass

    respostas = [
        {"id": 1, "ok": True,
         "result": {"initialized": True, "cookie_modo": "completo",
                    "cookie_trocado": True}},
        {"id": 2, "ok": True, "result": {"miniProfile": {}}},
    ]
    proc = ProcFalso(respostas)
    with patch.object(VoyagerClient, "pacote_instalado",
                      return_value=True), \
         patch.object(voyager_client.subprocess, "Popen",
                      return_value=proc), \
         patch.object(voyager_client.shutil, "which",
                      return_value="/usr/bin/node"):
        cliente = VoyagerClient("LIAT", "777",
                                cookie='li_at=LIAT; bcookie="v=2&DELA"')
        cliente.start()
        linhas = [json.loads(l) for l in proc.stdin.getvalue().splitlines()]
        init = linhas[0]["args"]
        assert init["li_at"] == "LIAT"
        assert init["cookie"] == 'li_at=LIAT; bcookie="v=2&DELA"'

    proc2 = ProcFalso(respostas)
    with patch.object(VoyagerClient, "pacote_instalado",
                      return_value=True), \
         patch.object(voyager_client.subprocess, "Popen",
                      return_value=proc2), \
         patch.object(voyager_client.shutil, "which",
                      return_value="/usr/bin/node"):
        cliente = VoyagerClient("LIAT", "777")
        cliente.start()
        linhas = [json.loads(l) for l in proc2.stdin.getvalue().splitlines()]
        assert "cookie" not in linhas[0]["args"]


def test_voyager_client_e_bridge_falam_o_mesmo_protocolo(tmp_path, monkeypatch):
    """(3a parte — REGRESSAO do 302): o Python mandava o
init com os cookies em msg.args e o bridge lia msg.li_at no topo
— sempre undefined. Cada metade passava no seu teste isolado (o
cliente checava que mandava "args"; o bridge era testado com init
no topo) e a integracao real quebrava: a Voyager subia com
li_at=undefined e o LinkedIn devolvia 302 em tudo, desde a
primeira versao. Este teste roda o cliente REAL + o bridge REAL
contra uma lib FALSA e prova, de ponta a ponta, que o getMe
enxerga o li_at real e o cookie completo (nunca o congelado do
autor)."""
    import shutil

    import voyager_client
    from voyager_client import VoyagerClient

    node = shutil.which("node")
    if not node:
        pytest.skip("Node nao disponivel nesta maquina")
    pacote = tmp_path / "node_modules" / "@florydev" / "linkedin-api-voyager"
    pacote.mkdir(parents=True)
    (pacote / "package.json").write_text(
        '{"name": "@florydev/linkedin-api-voyager", "main": "index.js"}',
        encoding="utf-8")
    (pacote / "index.js").write_text(
        '"use strict";\n'
        'let recebido = null;\n'
        'let inst = null;\n'
        'function Client(c) {\n'
        '  recebido = c;\n'
        '  inst = { defaults: { headers: { cookie: '
        '\'bcookie="v=2&DO_AUTOR"; li_at=\' + c.li_at + \';JSESSIONID="ajax:\' + c.JSESSIONID + \'"\' } } };\n'
        '  return inst;\n'
        '}\n'
        'async function getMe() {\n'
        '  return { li_at_usado: recebido && recebido.li_at, '
        'jsessionid_usado: recebido && recebido.JSESSIONID, '
        'cookie_usado: inst ? inst.defaults.headers.cookie : null };\n'
        '}\n'
        'module.exports = { Client, getMe };\n',
        encoding="utf-8")

    monkeypatch.setattr(VoyagerClient, "pacote_instalado",
                        classmethod(lambda cls: True))
    monkeypatch.setattr(VoyagerClient, "_node_path",
                        lambda self: str(tmp_path / "node_modules"))
    cookie_completo = ('li_at=LIAT_DELA; JSESSIONID="ajax:777"; '
                       'bcookie="v=2&DELA"; lidc="b=DELA"')
    cliente = VoyagerClient("LIAT_DELA", "777", cookie=cookie_completo)
    try:
        cliente.start()
        me = cliente.get_me()
    finally:
        cliente.close()
    assert me["li_at_usado"] == "LIAT_DELA", me
    assert me["jsessionid_usado"] == "777", me
    assert me["cookie_usado"] == cookie_completo, me["cookie_usado"]
    assert "DO_AUTOR" not in me["cookie_usado"]
    assert "undefined" not in me["cookie_usado"]


def test_enriquecimento_le_educacao_do_profile_paged_e_ignora_na():
    """(3a parte — 'so veio a headline'): com o init
quebrado, nenhuma secao de enriquecimento chegava a rodar. Mas
havia mais um erro esperando: skills/educacao/certificacoes
voltam como ProfilePaged da lib — {"paging": {...}, "items":
[...]}. _educacao_texto so olhava "results"/"education" e a
educacao sempre saia vazia, mesmo com a API ok. E a lib devolve
"N/A" quando nao acha o Sobre — guardar "N/A" no banco fingiria
que o perfil tem texto."""
    from GetProfile import _educacao_texto, _texto
    assert _educacao_texto({
        "paging": {"total": 1},
        "items": [{"schoolName": "USP", "degreeName": "Bacharelado",
                   "fieldOfStudy": "Computacao"}]}) == \
        "USP - Bacharelado - Computacao"
    assert _educacao_texto({"results": [{"schoolName": "UFMG"}]}) == "UFMG"
    assert _educacao_texto({}) == ""
    assert _texto("N/A") == ""
    assert _texto("n/a") == ""
    assert _texto("  Sobre real  ") == "Sobre real"


def test_login_guarda_cookie_completo_junto_com_os_cookies():
    """(2a parte — o log dizia 'cookie minimo' sem dizer o
porquê): o cookie completo agora e capturado JUNTO com li_at /
JSESSIONID, no instante em que os cookies sao lidos do Chrome, e
guardado na sessao em memoria. Quem inicia a Voyager usa o valor
guardado — nao tenta ler o driver de novo depois (a leitura tardia
voltava None e o bridge caia para o minimo, que o LinkedIn rejeita
com 302). encerrar_sessao limpa os tres juntos."""
    from FirstLogin import LoginNoLinkedin

    class DriverFalso:
        current_url = "https://www.linkedin.com/feed/"

        def get_cookies(self):
            return [
                {"name": "li_at", "value": "LIAT", "domain": ".linkedin.com"},
                {"name": "JSESSIONID", "value": '"ajax:777"',
                 "domain": ".linkedin.com"},
                {"name": "bcookie", "value": "v=2&abc",
                 "domain": ".linkedin.com"},
            ]

    login = LoginNoLinkedin(driver=DriverFalso())
    cookies = login.verificar_login(driver=DriverFalso())
    assert cookies == {"li_at": "LIAT", "JSESSIONID": "777"}
    assert login.cookie_completo is not None
    assert "li_at=LIAT" in login.cookie_completo
    assert "bcookie=v=2&abc" in login.cookie_completo
    # 2a leitura: vem da memoria, e o completo continua guardado.
    assert login.verificar_login(driver=DriverFalso()) == cookies
    assert login.cookie_completo is not None
    login.encerrar_sessao()
    assert login.cookie_completo is None
    assert login.li_at is None


def test_extrair_total_reacoes_do_modal():
    """(2a parte): o total vinha 'não lido' porque o leitor
antigo so olhava o span da pagina. A fonte certa e o cabecalho do
modal ('Todas as 11')."""
    from GetLikers import extrair_total_reacoes
    assert extrair_total_reacoes("Reações\nTodas as 11\nAna") == 11
    assert extrair_total_reacoes("11 reações") == 11
    assert extrair_total_reacoes("1.342 reações") == 1342
    assert extrair_total_reacoes("8 reactions") == 8
    assert extrair_total_reacoes("100 curtidas") == 100
    assert extrair_total_reacoes("sem numero aqui") == 0
    assert extrair_total_reacoes("") == 0


def test_curtidores_traz_exatamente_o_total_do_modal(tmp_path):
    """: o post tinha 11
curtidores e a captura trouxe 24 — o modal tem 11, o feed atras
tem o autor e 12 comentaristas. Com o scroll geral (que funciona)
+ cards SO do modal + trava no total, tem que salvar 11, nem um
a mais. O driver falso devolve 11 cards pelo modal e 24 pelo
documento inteiro, para provar que o vazamento do feed acabou."""
    from database import Database
    from GetLikers import CapturarCurtidores
    from shadow_dom_utils import ShadowDomNavigator

    modal = [{"nome": f"Curti{i}",
              "url": f"https://www.linkedin.com/in/curti{i}/",
              "headline": ""} for i in range(11)]
    feed = [{"nome": f"Feed{i}",
             "url": f"https://www.linkedin.com/in/feed{i}/",
             "headline": ""} for i in range(13)]

    class ElFalso:
        def send_keys(self, tecla):
            pass

        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

        def click(self):
            pass

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()
            self.dialogo = object()
            self.altura = 1000

        def find_element(self, *args):
            return self.el

        def execute_script(self, js, *args):
            if "innerText" in js and 'role="dialog"' in js:
                return "Reações\nTodas as 11\n" + "\n".join(
                    c["nome"] for c in modal)
            if 'role="dialog"' in js:
                return self.dialogo
            if "bestLinks" in js:
                return self.el
            if "scrollTop = arguments[0].scrollHeight" in js:
                if self.altura < 2500:
                    self.altura += 500
                return self.altura
            if "scrollHeight" in js and "return arguments" in js:
                return self.altura
            if "exibir mais resultados" in js:
                return False
            if "__octoNome" in js:  # JS_CARDS
                if args and args[0] is self.dialogo:
                    return list(modal)
                return list(modal) + list(feed)
            return None

    db = Database(tmp_path / "curtidores.db")
    cap = CapturarCurtidores(driver=DriverFalso(), db=db)
    perfis = cap.capturar_curtidores()
    assert len(perfis) == 11, [p["Nome"] for p in perfis]
    assert all("Feed" not in p["Nome"] for p in perfis)
    assert len(db.listar_perfis()) == 11
    # E o documento inteiro, sem o escopo do modal, daria 24 — e o
    # vazamento que foi fechado.
    nav = ShadowDomNavigator(DriverFalso())
    nav.somente_dialogo = False
    nav.usar_container = False
    assert len(nav.get_cards()) == 24


def test_scroll_nao_varre_o_dom_a_cada_volta():
    """(2a parte — a captura de conexoes demorava 5+ min):
cada volta do scroll rodava TRES varreduras do documento inteiro
(achar o rolavel, clicar em 'ver mais', contar os cards) — numa
lista de 1.300 conexoes, cada uma leva segundos. Agora o rolavel
e achado uma vez e reusado, e o 'ver mais' + a contagem so rodam
quando a altura parou de crescer. Com 15 voltas de crescimento +
3 de parada: o rolavel e achado 2x, e 'ver mais'/cards 4x — nao
19x cada."""
    from shadow_dom_utils import ShadowDomNavigator

    class ElFalso:
        def send_keys(self, tecla):
            pass

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()
            self.altura = 1000
            self.n_cards = 0
            self.chamadas = {"rolavel": 0, "ver_mais": 0, "cards": 0}

        def execute_script(self, js, *args):
            if "bestLinks" in js:
                self.chamadas["rolavel"] += 1
                return self.el
            if "scrollTop = arguments[0].scrollHeight" in js:
                if self.altura < 8500:
                    self.altura += 500
                    self.n_cards += 8
                return self.altura
            if "scrollHeight" in js and "return arguments" in js:
                return self.altura
            if "exibir mais resultados" in js:
                self.chamadas["ver_mais"] += 1
                return False
            if "__octoNome" in js:
                self.chamadas["cards"] += 1
                return [{"nome": f"P{i}",
                         "url": f"https://www.linkedin.com/in/p{i}/"}
                        for i in range(self.n_cards)]
            return None

    driver = DriverFalso()
    nav = ShadowDomNavigator(driver)
    feitos = nav.scroll_to_bottom(max_scrolls=60, pausa=0)
    assert feitos == 19, feitos  # 15 crescendo + 3 sem progresso + 1
    # : o rolavel e reachado 1x por volta SEM progresso
    # (elemento recriado pelo LinkedIn) — 2 de base (voltas 0 e 10)
    # + 1 por volta parada. Continua longe de varrer a cada volta.
    assert driver.chamadas["rolavel"] <= 7, driver.chamadas
    assert driver.chamadas["ver_mais"] <= 4, driver.chamadas
    assert driver.chamadas["cards"] <= 4, driver.chamadas


def test_texto_data_le_iso_8601():
    """(Inbox sem data): a lib devolve sentAt como Date
-> JSON vira string ISO ('2026-12-07T14:30:00.000Z'). O
_texto_data so lia numero (ms) e devolvia a string crua — ou
nada. Agora le ISO e continua lendo ms; sem data, ."""
    from Main import _texto_data
    assert _texto_data("2026-12-07T14:30:00.000Z") == "07-12-2026 14:30"
    assert _texto_data("2026-12-07T14:30:00+00:00") == "07-12-2026 14:30"
    assert _texto_data(1796653800000) == "07-12-2026 14:30"
    assert _texto_data("1796653800000") == "07-12-2026 14:30"
    assert _texto_data(None) == ""
    assert _texto_data("") == ""
    assert _texto_data("lixo") == ""


def test_inbox_mostra_nome_data_e_msg_formatada(tmp_path):
    """: o Inbox funcionou, mas TODAS
as linhas saiam '(sem nome)', a Data vinha '—' e a caixa de
mensagens mostrava o dict cru do remetente. Causa: a lib JA
devolve a conversa limpa (organizeInbox: fullName, lastMessage
{text, sentAt}) e a mensagem limpa ({text, sentAt, media, sender:
{fullName, isSelf}}) — o codigo procurava 'participants',
'createdAt' e lia m['sender'] direto (o dict inteiro virava
texto). Teste com os formatos REAIS da lib."""
    import customtkinter as ctk
    from database import Database
    from Main import MensagensInboxWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        db.upsert_perfil("Ferrucio Junior",
                         "https://www.linkedin.com/in/ferrucio-junior/",
                         status_conexao="Conectado")
        janela = MensagensInboxWindow(raiz_tk, db)
        try:
            conversa = {
                "urn": "urn:li:msg_conversation:(urn:li:fsd_profile:ACoAAA,urn:li:fsd_profile:XYZ)",
                "identifier": "12345",
                "fullName": "Ferrucio Junior",
                "headline": "SDR na RD Station",
                "lastMessage": {"text": "Oi Mariana.",
                                "sentAt": "2026-12-07T14:30:00.000Z",
                                "isRead": True},
                "unreadCount": 0,
                "isGroup": False,
            }
            linha = janela._linha_conversa(conversa)
            assert linha["nome"] == "Ferrucio Junior", linha
            assert linha["texto"] == "Oi Mariana.", linha
            assert linha["data"] == "07-12-2026 14:30", linha
            assert linha["status_banco"].startswith("Conectado"), linha
            assert linha["url"] == "https://www.linkedin.com/in/ferrucio-junior", linha

            mensagens = [
                {"id": "m2", "text": "Oi Mariana.",
                 "sentAt": "2026-12-07T14:31:00.000Z", "media": None,
                 "sender": {"urn": "urn:li:fsd_profile:ACoAAA",
                            "fullName": "Ferrucio Junior",
                            "profilePicture": None, "isSelf": False}},
                {"id": "m1", "text": "Oi, tudo bem?",
                 "sentAt": "2026-12-07T14:28:00.000Z", "media": None,
                 "sender": {"urn": "urn:li:fsd_profile:EU",
                            "fullName": "Mariana Souza",
                            "profilePicture": None, "isSelf": True}},
                {"id": "m3", "text": None,
                 "sentAt": "2026-12-07T14:32:00.000Z",
                 "media": {"type": "VIDEO", "url": "https://x/video.mp4"},
                 "sender": {"urn": "urn:li:fsd_profile:ACoAAA",
                            "fullName": "Ferrucio Junior",
                            "profilePicture": None, "isSelf": False}},
            ]
            texto = janela._formatar_mensagens(mensagens)
            # Nada de dict cru na tela.
            assert "urn:li:fsd_profile" not in texto, texto
            assert "{'urn'" not in texto and '{"urn' not in texto, texto
            assert "Ferrucio Junior  •  07-12-2026 14:31" in texto, texto
            assert "Mariana Souza (você)  •  07-12-2026 14:28" in texto, texto
            assert "[mídia: VIDEO]" in texto, texto
            # Da mais antiga para a mais recente (ordem de leitura).
            assert texto.index("Oi, tudo bem?") < texto.index("Oi Mariana."), texto
        finally:
            janela.destroy()
    finally:
        raiz_tk.destroy()


def test_experiencias_separadas_no_sql(tmp_path):
    """: um perfil pode ter mais de um
cargo atual ao mesmo tempo e varias empresas anteriores. A tabela
`experiencias` guarda UM emprego por linha; a view expoe as
contagens (Qtd_Cargos_Atuais, Qtd_Empresas)."""
    from database import Database
    from GetProfile import _normalizar_experiencias

    db = Database(tmp_path / "teste.db")
    url = "https://www.linkedin.com/in/fulano/"
    db.upsert_perfil("Fulano", url)
    brutas = [
        {"title": "CEO", "companyName": "Empresa A",
         "timePeriod": {"start": {"year": 2023, "month": 1}}},
        {"title": "Consultor", "companyName": "Empresa B",
         "timePeriod": {"start": {"year": 2022, "month": 6}}},
        {"title": "Analista", "companyName": "ACME",
         "timePeriod": {"start": {"year": 2020, "month": 3},
                        "end": {"year": 2022, "month": 5}}},
    ]
    normalizadas = _normalizar_experiencias(brutas)
    assert len(normalizadas) == 3
    assert sum(1 for e in normalizadas if e["atual"]) == 2
    assert db.salvar_experiencias(url, normalizadas) == 3
    empregos = db.listar_experiencias(url)
    assert [e["empresa"] for e in empregos] == ["Empresa A", "Empresa B", "ACME"]
    assert empregos[0]["cargo"] == "CEO" and empregos[0]["atual"] is True
    assert empregos[2]["fim"] == "2022-05" and empregos[2]["atual"] is False
    # A view conta: 2 atuais, 3 no total.
    linha = db.buscar_view({"busca": "Fulano"})[0]
    assert linha["Qtd_Cargos_Atuais"] == 2, linha
    assert linha["Qtd_Empresas"] == 3, linha
    # Regravar substitui (nao duplica).
    assert db.salvar_experiencias(url, normalizadas[:1]) == 1
    assert len(db.listar_experiencias(url)) == 1


def test_conexoes_voyager_falha_cai_para_selenium(tmp_path):
    """( — 'nao foi pela api, pode deixar pelo
selenium mesmo que e melhor'): a listagem Voyager devolvia 400
e o erro aparecia no Status MESMO quando a operacao funcionava
(caia para o Selenium e completava). Verificar Conexoes agora
nem tenta a Voyager — vai direto para o Selenium, mesmo com a
Voyager disponivel. O 'Enviado' que aparece na lista vira
Conectado (aceito)."""
    from database import Database
    from ConnectionManager import Controle_de_conexoes

    db = Database(tmp_path / "teste.db")
    db.upsert_perfil("Pendente", "https://www.linkedin.com/in/pendente/",
                     status_conexao="Enviado")

    class VoyagerQuebra:
        def get_all_my_connections(self):
            raise AssertionError("a Voyager nao devia ser chamada aqui")

    controle = Controle_de_conexoes(driver=object(), db=db,
                                    voyager=VoyagerQuebra())

    def _selenium_ok():
        return [{"nome": "Nova", "url": "https://www.linkedin.com/in/nova/"},
                {"nome": "Pendente", "url": "https://www.linkedin.com/in/pendente/"}]

    controle._coletar_selenium = _selenium_ok
    stats = controle.monitorar_conexoes()
    assert stats["total_atuais"] == 2, stats
    # O 'Enviado' virou Conectado (aceito) e NAO 'Sem convite pendente'.
    linha = db.listar_perfis("url LIKE '%/in/pendente%'")[0]
    assert linha["status_conexao"] == "Conectado", linha


def test_call_tenta_de_novo_em_erro_transitorio(monkeypatch):
    """: 'timeout of 15000ms exceeded',
'Expecting value: line 1 column 1 (char 0)' e 'LinkedIn returned
an HTML page ... instead of JSON' sao falhas do MOMENTO — uma 2a
tentativa costuma passar. O _call tenta de novo UMA vez nesses
casos (e nunca em erro de autenticacao)."""
    import io
    import json
    from unittest.mock import patch

    import voyager_client
    from voyager_client import VoyagerClient

    class ProcFalso:
        def __init__(self, respostas):
            self.stdin = io.StringIO()
            self.stdout = io.StringIO(
                "".join(json.dumps(r) + "\n" for r in respostas))
            self.stderr = io.StringIO("")
            self.fechado = False

        def poll(self):
            return None

        def terminate(self):
            self.fechado = True

        def wait(self, timeout=None):
            pass

        def kill(self):
            pass

    # start consome 2 respostas (init + getMe de validacao); depois
    # vem o mini profile com erro transitorio e, na 2a tentativa, ok.
    respostas = [
        {"id": 1, "ok": True,
         "result": {"initialized": True, "cookie_modo": "completo",
                    "cookie_trocado": True}},
        {"id": 2, "ok": True, "result": {"miniProfile": {}}},
        {"id": 3, "ok": False, "error": "timeout of 15000ms exceeded"},
        {"id": 4, "ok": True, "result": {"miniProfile": {"name": "Ana"}}},
    ]
    proc = ProcFalso(respostas)
    with patch.object(VoyagerClient, "pacote_instalado",
                      return_value=True), \
         patch.object(voyager_client.subprocess, "Popen",
                      return_value=proc), \
         patch.object(voyager_client.shutil, "which",
                      return_value="/usr/bin/node"):
        cliente = VoyagerClient("LIAT", "777")
        cliente.start()
        me = cliente.get_user_mini_profile("ana")
        assert me == {"miniProfile": {"name": "Ana"}}, me
        linhas = [json.loads(l) for l in proc.stdin.getvalue().splitlines()]
        # init + getMe (start) + 2 tentativas do mini profile.
        ops = [l["op"] for l in linhas]
        assert ops.count("getUserMiniProfile") == 2, ops


def test_editar_perfil_tem_scroll_e_botao_empresas(tmp_path):
    """: a janela Editar perfil nao
tinha scroll e o campo Observacao ficava cortado no fim. Agora
rola (CTkScrollableFrame) e, quando ha mais de um emprego, tem
o botao 'Ver todas as empresas' que abre o popup."""
    import customtkinter as ctk
    from database import Database
    from Main import EditarPerfilWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        url = "https://www.linkedin.com/in/fulano/"
        db.upsert_perfil("Fulano", url, empresa_atual="Empresa A")
        db.salvar_experiencias(url, [
            {"cargo": "CEO", "empresa": "Empresa A", "inicio": "2023-01",
             "fim": "", "atual": True},
            {"cargo": "Analista", "empresa": "ACME", "inicio": "2020-03",
             "fim": "2022-05", "atual": False},
        ])
        linha = db.buscar_view({"busca": "Fulano"})[0]
        janela = EditarPerfilWindow(raiz_tk, db, linha)
        try:
            janela.update_idletasks()

            def todos(w):
                for c in w.winfo_children():
                    yield c
                    yield from todos(c)

            assert any(isinstance(c, ctk.CTkScrollableFrame)
                       for c in todos(janela)), "sem scroll na janela"
            textos = [str(c.cget("text")) for c in todos(janela)
                      if hasattr(c, "cget") and "text" in c.keys()]
            assert any("Ver todas as empresas" in t for t in textos), textos
        finally:
            janela.destroy()
    finally:
        raiz_tk.destroy()


def test_envio_usa_link_e_botao_do_overlay():
    """: o 'Enviar mensagem' do perfil e
um <a href=".../messaging/compose/?profileUrn=..."> (o texto esta
num <span> dentro), nao um <button aria-label> — por isso o
click_button_aria nunca achava e o reforco morria em silencio
('1 para recontatar', '0 enviadas'). E o botao de enviar do
overlay e button.msg-form__send-button — o click_by_text generico
('Enviar') pegava o link do perfil atras do overlay. Alem disso,
o compositor existe mesmo com historico (a caixa fica embaixo) —
o retorno 'historico' de _abrir_compositor nao existe mais."""
    raiz = Path(__file__).resolve().parent.parent
    nav = (raiz / "shadow_dom_utils.py").read_text(encoding="utf-8")
    assert "def click_enviar_mensagem" in nav
    assert 'a[href*="/messaging/compose"]' in nav
    assert "def click_send_button" in nav
    assert "button.msg-form__send-button" in nav
    assert "msg-form__contenteditable" in nav
    envio = (raiz / "SendMenssage.py").read_text(encoding="utf-8")
    assert 'return "historico"' not in envio
    assert "click_enviar_mensagem" in envio
    assert "click_send_button" in envio
    # O reforco avisa quando nao consegue abrir o compositor
    # (antes o `continue` era silencioso).
    assert "não consegui abrir o compositor" in envio


def test_lambda_after_nao_le_e_do_except(tmp_path):
    """: um lambda
dentro de after(0, ...) NAO pode ler a variavel `e` do except —
o Python apaga `e` quando o bloco except termina, e o lambda
estoura NameError quando roda depois. O erro REAL do envio sumia
e no lugar aparecia o traceback do Tkinter. O teste forca o
erro no _enviar_thread e exige que o messagebox receba a
mensagem do erro (antes da correcao, ele nunca era chamado)."""
    import time
    from unittest.mock import patch

    import customtkinter as ctk
    from database import Database
    from Main import MensagensInboxWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        janela = MensagensInboxWindow(raiz_tk, db)

        class AppFalso:
            def _obter_driver(self):
                raise RuntimeError("chrome falhou")

        janela.app = AppFalso()
        chamadas = []
        with patch("Main.messagebox.showerror",
                   side_effect=lambda t, m: chamadas.append((t, m))):
            janela._enviar_thread(
                {"nome": "Fulano",
                 "url": "https://www.linkedin.com/in/fulano/"},
                "oi", "primeira")
            for _ in range(20):
                raiz_tk.update()
                if chamadas:
                    break
                time.sleep(0.05)
        assert chamadas, "showerror nunca foi chamado — o lambda estourou antes"
        assert "chrome falhou" in chamadas[0][1], chamadas
    finally:
        raiz_tk.destroy()


def test_reforco_escolhe_dias(tmp_path):
    """: no envio de mensagem, escolhe
o intervalo do reforco — 7, 15 ou 30+ dias. Uma mensagem de ha
8 dias entra no reforco de 7 dias e fica fora do de 15."""
    from datetime import datetime, timedelta

    from database import Database
    from SendMenssage import EnviarMensagem

    db = Database(tmp_path / "t.db")
    pid = db.upsert_perfil("Ana", "https://www.linkedin.com/in/ana/",
                           status_conexao="Mensagem enviada")
    antiga = (datetime.now() - timedelta(days=8)).strftime(
        "%Y-%m-%d %H:%M:%S")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO mensagens_enviadas "
            "(perfil_id, tipo_mensagem, texto_enviado, data_envio) "
            "VALUES (?,?,?,?)", (pid, "primeira", "oi", antiga))

    class DriverFalso:
        def get(self, url):
            pass

    env = EnviarMensagem(driver=DriverFalso(), db=db, config_dir=tmp_path)
    env._contato_respondeu_voyager = lambda vanity: False
    env._abrir_compositor = lambda perfil: "compositor"
    env._enviar_texto = lambda perfil, texto: "enviada"
    res = env.enviar_mensagem_conexoes(dias=7)
    assert res["enviadas"] == 1, res
    res = env.enviar_mensagem_conexoes(dias=15)
    assert res["enviadas"] == 0, res
    res = env.enviar_mensagem_conexoes(dias=30)
    assert res["enviadas"] == 0, res


def test_status_aprovado_rejeitado_removidos(tmp_path):
    """: 'Aprovado'/'Rejeitado' nao
fazem sentido no fluxo — o filtro nao decide status. Um banco
antigo com esses status migra para 'Nao realizado' ao abrir, e
a fila de convites passa a ser os 'Nao realizado'."""
    from database import STATUS, Database

    assert "Aprovado" not in STATUS, STATUS
    assert "Rejeitado" not in STATUS, STATUS
    db = Database(tmp_path / "t.db")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO perfis_coletados (nome, url, status_conexao) "
            "VALUES (?,?,?)",
            ("Ana", "https://www.linkedin.com/in/ana/", "Aprovado"))
        conn.execute(
            "INSERT INTO perfis_coletados (nome, url, status_conexao) "
            "VALUES (?,?,?)",
            ("Beto", "https://www.linkedin.com/in/beto/", "Rejeitado"))
    db2 = Database(tmp_path / "t.db")
    perfis = {p["url"]: p for p in db2.listar_perfis()}
    assert perfis["https://www.linkedin.com/in/ana/"]["status_conexao"] == "Não realizado"
    assert perfis["https://www.linkedin.com/in/beto/"]["status_conexao"] == "Não realizado"
    with db2.connect() as conn:
        fila = conn.execute(
            "SELECT URL FROM vw_fila_priorizada_conexao").fetchall()
    assert len(fila) == 2, fila


def test_config_dias_reforco(tmp_path):
    """: o intervalo do reforco (7/15/30) fica guardado em
dias_reforco.txt e vira o padrao da proxima vez."""
    from config import carregar_dias_reforco, salvar_dias_reforco

    assert carregar_dias_reforco(tmp_path) == 15
    salvar_dias_reforco(7, tmp_path)
    assert carregar_dias_reforco(tmp_path) == 7
    salvar_dias_reforco(30, tmp_path)
    assert carregar_dias_reforco(tmp_path) == 30
    salvar_dias_reforco(99, tmp_path)
    assert carregar_dias_reforco(tmp_path) == 15


def test_scroll_reacha_rolavel_recriado():
    """: o post com 39 reacoes trouxe 32 — a ultima leva
nao carregava. Suspeita: o lazy-column do modal e re-renderizado
quando a leva carrega e o elemento guardado fica velho (a altura
'nao cresce' para sempre). Quando a altura para, o scroll reacha
o rolavel uma vez e rola de novo antes de declarar o fim."""
    raiz = Path(__file__).resolve().parent.parent
    nav = (raiz / "shadow_dom_utils.py").read_text(encoding="utf-8")
    trecho = nav.split("def scroll_to_bottom")[1].split("def rolar_ate_fim")[0]
    assert "el_novo" in trecho


def test_main_importa_time():
    """: 'name time is
not defined' — Main.py usava time.sleep(2) no _enviar_thread
sem importar time. O erro aparecia no lugar do envio (e, no zip
anterior, o crash do lambda escondia ate ele)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "import time" in main


def test_abrir_compositor_espera_compositor():
    """( : 'acredito que esteja clickando mt
rapido'): o clique abre o overlay, mas a pagina navega e o
compositor demora a renderizar — checar 0,8s depois era cedo
demais e o reforco desistia com 'nao consegui abrir o
compositor'. Agora espera o compositor aparecer por ate 10s e,
se nao abrir, clica de novo uma vez."""
    raiz = Path(__file__).resolve().parent.parent
    envio = (raiz / "SendMenssage.py").read_text(encoding="utf-8")
    trecho = envio.split("def _abrir_compositor")[1].split("def _enviar_texto")[0]
    assert "compositor_aberto()" in trecho
    assert "range(20)" in trecho  # ate 10s, de 0,5s em 0,5s
    assert trecho.count("click_enviar_mensagem") >= 2  # 2a tentativa


def test_observador_botao_filtrar_abaixo_dos_filtros():
    """: o botao 'Filtrar' ficava
espremido no fim da barra de filtros, depois dos 5 combos.
Agora ele mora numa linha propria ABAIXO dos filtros, junto com
a caixa 'Mostrar lixeira pelo filtro'."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "coluna_btn" not in main
    assert "Mostrar lixeira pelo filtro" in main
    assert "excluir_excluidos" in main


def test_filtro_remove_da_lista(tmp_path):
    """: a ideia do filtro e REMOVER —
quem cai nas listas (ex.: trabalhou na BETA) nao aparece mais
no Observador. Nada e apagado: o perfil ganha excluido=1, some
da lista por padrao e volta a aparecer com a caixa 'Mostrar
excluidos' ou quando a lista muda. Protegidos (Bloqueado) nao
sao excluidos."""
    from database import Database
    from FilterProfile import FiltrarPerfis

    db = Database(tmp_path / "t.db")
    db.upsert_perfil("Ana", "https://www.linkedin.com/in/ana/",
                     status_conexao="Não realizado", empresa_atual="BETA")
    db.upsert_perfil("Beto", "https://www.linkedin.com/in/beto/",
                     status_conexao="Não realizado", empresa_atual="Acme")
    db.upsert_perfil("Bloq", "https://www.linkedin.com/in/bloq/",
                     status_conexao="Bloqueado", empresa_atual="BETA")
    f = FiltrarPerfis(db=db, config_dir=tmp_path)
    f.strings_proibidas_empresas = ["BETA"]
    stats = f.aplicar_filtro_todos()
    assert stats["rejeitados"] == 1 and stats["aprovados"] == 1, stats
    # O upsert normaliza a URL (tira a barra final).
    perfis = {p["url"]: p for p in db.listar_perfis()}
    assert perfis["https://www.linkedin.com/in/ana"]["excluido"] == 1
    assert perfis["https://www.linkedin.com/in/beto"]["excluido"] == 0
    assert perfis["https://www.linkedin.com/in/bloq"]["excluido"] == 0
    # A Ana some da lista por padrao e volta com a caixa marcada.
    visiveis = [r["URL"] for r in db.buscar_view({"excluir_excluidos": True})]
    assert "https://www.linkedin.com/in/ana" not in visiveis
    assert "https://www.linkedin.com/in/beto" in visiveis
    todos = [r["URL"] for r in db.buscar_view({})]
    assert "https://www.linkedin.com/in/ana" in todos
    # Tirou a BETA da lista e rodou de novo: a Ana volta.
    f.strings_proibidas_empresas = []
    f.aplicar_filtro_todos()
    perfis = {p["url"]: p for p in db.listar_perfis()}
    assert perfis["https://www.linkedin.com/in/ana"]["excluido"] == 0
    # O manual (por coluna) tambem remove.
    f.strings_proibidas_empresas = ["BETA"]
    stats = f.aplicar_filtro_manual("empresa_atual")
    assert stats["rejeitados"] == 1, stats
    perfis = {p["url"]: p for p in db.listar_perfis()}
    assert perfis["https://www.linkedin.com/in/ana"]["excluido"] == 1


def test_menu_capturar_perfis_renomeado():
    """: 'Capturar Perfis Curtidores'
virou so 'Capturar Perfis' e foi para a ultima etapa, acima dos
Filtros (a extracao vem depois da captura)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "Capturar Perfis Curtidores" not in main
    assert '"Capturar Perfis"' in main
    i_func = main.index('"Capturar Funcionários"')
    i_perf = main.index('"Capturar Perfis"')
    i_filt = main.index('"Filtros"')
    assert i_func < i_perf < i_filt


# ---- Rodada -------------------------------


def test_verificar_conexoes_para_no_topo():
    """: Verificar Conexoes rolava a
lista INTEIRA (1.342) e recapturava tudo, com risco de duplicar.
Agora olha as 5 primeiras do topo: se as 5 ja estao no banco
como conexao, ninguem novo conectou e a operacao para sem rolar
nada. O total informado continua sendo o da pagina."""
    from ConnectionManager import Controle_de_conexoes
    from database import Database
    import tempfile, time as _time

    TOTAL = 1342

    class ElFalso:
        def send_keys(self, tecla):
            pass

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()
            self.altura = 1000
            self.voltas = 0

        def get(self, url):
            pass

        def execute_script(self, js, *args):
            if "maior" in js and "conex" in js:  # JS_TOTAL_CONEXOES
                return TOTAL
            if "__octoNome" in js:  # JS_CARDS: as 5 do topo
                return [{"nome": f"P{i}",
                         "url": f"https://www.linkedin.com/in/p{i}/"}
                        for i in range(5)]
            return None

    db, tmp = _db_tmp()
    for i in range(5):
        db.upsert_perfil(f"P{i}", f"https://www.linkedin.com/in/p{i}/",
                         origem="conexao_monitorada",
                         status_conexao="Conectado", conexao_nova=1)
    controle = Controle_de_conexoes(driver=DriverFalso(), db=db)
    _orig_sleep = _time.sleep
    _time.sleep = lambda s: None
    try:
        conexoes = controle._coletar_selenium(pausa=0)
        stats = controle.monitorar_conexoes()
    finally:
        _time.sleep = _orig_sleep
    assert len(conexoes) == 5, conexoes
    assert controle._parou_no_topo is True
    assert controle.driver.voltas == 0, "rolou a lista mesmo sem novidade"
    assert stats["novas"] == 0, stats
    assert stats["total_atuais"] == TOTAL, stats


def test_verificar_conexoes_capta_so_as_novas():
    """: se alguma das 5 do topo e nova,
capta SO as novas — para de rolar quando encontra 5 conhecidas
em seguida, sem recapturar o resto."""
    from ConnectionManager import Controle_de_conexoes
    from database import Database
    import tempfile, time as _time

    TOTAL = 1342

    class ElFalso:
        def send_keys(self, tecla):
            pass

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()
            self.altura = 1000
            self.n_cards = 5  # as 5 do topo ja carregadas
            self.voltas = 0

        def get(self, url):
            pass

        def execute_script(self, js, *args):
            if "maior" in js and "conex" in js:
                return TOTAL
            if "bestLinks" in js:  # JS_SCROLLABLE
                return self.el
            if "scrollTop = arguments[0].scrollHeight" in js:
                self.voltas += 1
                if self.n_cards < 15:  # so cresce enquanto carrega
                    self.altura += 500
                    self.n_cards = min(15, self.n_cards + 10)
                return self.altura
            if "scrollHeight" in js and "return arguments" in js:
                return self.altura
            if "exibir mais resultados" in js:
                return False
            if "__octoNome" in js:  # JS_CARDS
                # 2 novas no topo, depois so conhecidas.
                urls = ["n1", "n2"] + [f"p{i}" for i in range(5, 20)]
                return [{"nome": u,
                         "url": f"https://www.linkedin.com/in/{u}/"}
                        for u in urls[:self.n_cards]]
            return None

    db, tmp = _db_tmp()
    for i in range(5, 20):
        db.upsert_perfil(f"P{i}", f"https://www.linkedin.com/in/p{i}/",
                         origem="conexao_monitorada",
                         status_conexao="Conectado", conexao_nova=1)
    driver = DriverFalso()
    controle = Controle_de_conexoes(driver=driver, db=db)
    _orig_sleep = _time.sleep
    _time.sleep = lambda s: None
    try:
        conexoes = controle._coletar_selenium(pausa=0)
    finally:
        _time.sleep = _orig_sleep
    urls = [c["url"] for c in conexoes]
    assert "https://www.linkedin.com/in/n1" in urls
    assert "https://www.linkedin.com/in/n2" in urls
    assert len(conexoes) == 15, f"capturou {len(conexoes)} (devia parar em 15)"
    # Um trecho curto de scroll (o scroll_to_bottom interno para
    # sozinho quando a altura para de crescer), nao 200 voltas ate o
    # fim da lista de 1.342.
    assert driver.voltas <= 6, f"rolou {driver.voltas} voltas"


def test_filtro_case_insensitive():
    """: 'ZTE' esta na lista em
maiusculo, mas no perfil vem 'zte'; 'consulting' na lista e
'Consultor' na headline — o filtro tem que casar em qualquer
caixa. (O _atingido ja normaliza; o teste trava isso.)"""
    from FilterProfile import FiltrarPerfis
    db, tmp = _db_tmp()
    f = FiltrarPerfis(db=db, config_dir=Path(tmp.name))
    f.strings_proibidas_empresas = ["ZTE", "CONSULT", "BETA"]
    assert f._rejeitado_por_filtro(
        {"nome": "A", "url": "https://www.linkedin.com/in/a/",
         "empresa_atual": "zte corporation",
         "historico_empresas": "", "headline": ""})
    assert f._rejeitado_por_filtro(
        {"nome": "B", "url": "https://www.linkedin.com/in/b/",
         "empresa_atual": "", "historico_empresas": "",
         "headline": "Consultor de TI"})
    assert f._rejeitado_por_filtro(
        {"nome": "C", "url": "https://www.linkedin.com/in/c/",
         "empresa_atual": "Beta", "historico_empresas": "",
         "headline": ""})
    assert not f._rejeitado_por_filtro(
        {"nome": "D", "url": "https://www.linkedin.com/in/d/",
         "empresa_atual": "Acme", "historico_empresas": "",
         "headline": "Analista"})
    # A lista padrao vem vazia: cada um cadastra as empresas que
    # nao quer abordar (um termo casa com parte do nome, entao vale
    # tambem um pedaco generico, como "CONSULT").
    from config import FILTROS_PADRAO
    assert FILTROS_PADRAO["empresas"] == []


def test_classificador_ti():
    """: 'Programador' e 'Desenvolvedor'
ficavam sem categoria (o 'dev' so casa com 'developer', e
'programador' nao tinha regra) — agora sao TI. A empresa tambem
classifica: 'tecnologia' no nome = TI. O nivel continua mandando
antes da area ('Gerente' = Gestao; 'Analista de infra' segue
Operacional, como ela disse que faz sentido)."""
    from FilterProfile import classificar_cargo
    assert classificar_cargo("Programador", "")[0] == "TI / Sistemas"
    assert classificar_cargo("Desenvolvedor", "")[0] == "TI / Sistemas"
    assert classificar_cargo("Programador na VPL", "")[0] == "TI / Sistemas"
    assert classificar_cargo(
        "Analista de infraestrutura e segurança", "")[0] == "Operacional"
    assert classificar_cargo("Gerente", "", "Tech Solutions")[0] == "Gestão"
    assert classificar_cargo("", "", "Solux Tecnologia")[0] == "TI / Sistemas"
    assert classificar_cargo("", "", "Consulting Group")[0] == "TI / Sistemas"


def test_escopo_categoria():
    """: filtrar em cima de uma
categoria (TI, Operacional...) — nao so por lote/data. 'Quero ter
um controle maior desses filtros.'"""
    from FilterProfile import FiltrarPerfis, escopo_para_filtro
    onde, params = escopo_para_filtro("categoria", categoria="TI / Sistemas")
    assert onde == "categoria_cargo = ?" and params == ("TI / Sistemas",)
    db, tmp = _db_tmp()
    db.upsert_perfil("TI", "https://www.linkedin.com/in/ti/",
                     status_conexao="Não realizado", empresa_atual="Acme")
    db.upsert_perfil("Op", "https://www.linkedin.com/in/op/",
                     status_conexao="Não realizado", empresa_atual="Acme")
    db.upsert_perfil("TI", "https://www.linkedin.com/in/ti/",
                     categoria_cargo="TI / Sistemas")
    db.upsert_perfil("Op", "https://www.linkedin.com/in/op/",
                     categoria_cargo="Operacional")
    f = FiltrarPerfis(db=db, config_dir=Path(tmp.name))
    f.strings_proibidas_empresas = []
    stats = f.aplicar_filtro_todos(onde=onde, params=params)
    assert stats["aprovados"] == 1, stats  # so o de TI foi peneirado


def test_excluir_excluidos_e_somente_excluidos():
    """: com a caixa marcada, o
Observador mostra SO os excluidos; e da para excluir todos de
uma vez (com as experiencias junto)."""
    db, tmp = _db_tmp()
    db.upsert_perfil("A", "https://www.linkedin.com/in/a/",
                     status_conexao="Não realizado", excluido=1)
    db.upsert_perfil("B", "https://www.linkedin.com/in/b/",
                     status_conexao="Não realizado", excluido=1)
    db.upsert_perfil("C", "https://www.linkedin.com/in/c/",
                     status_conexao="Não realizado", excluido=0)
    pid_a = db.listar_perfis("url LIKE '%/in/a%'")[0]["id"]
    db.salvar_experiencias("https://www.linkedin.com/in/a/",
                           [{"cargo": "Dev", "empresa": "Acme",
                             "inicio": "", "fim": "", "atual": 1}])
    so_excluidos = db.buscar_view({"somente_excluidos": True})
    assert {r["URL"] for r in so_excluidos} == {
        "https://www.linkedin.com/in/a", "https://www.linkedin.com/in/b"}
    assert db.buscar_view({"excluir_excluidos": True})[0]["URL"] == \
        "https://www.linkedin.com/in/c"
    apagados = db.excluir_perfis_por_urls(
        ["https://www.linkedin.com/in/a", "https://www.linkedin.com/in/b"])
    assert apagados == 2
    assert db.listar_perfis("url LIKE '%/in/a%'") == []
    assert db.listar_experiencias("https://www.linkedin.com/in/a") == []
    assert len(db.listar_perfis()) == 1


def test_url_bloqueada():
    """: a URL bloqueada casa por
substring (a URL inteira ou so o vanity) — e a captura ja marca
excluido=1 na hora (ver GetLikers/GetBusiness)."""
    from FilterProfile import FiltrarPerfis
    db, tmp = _db_tmp()
    f = FiltrarPerfis(db=db, config_dir=Path(tmp.name))
    f.strings_proibidas_urls = ["https://www.linkedin.com/in/fulano/"]
    assert f.url_bloqueada("https://www.linkedin.com/in/fulano/")
    assert not f.url_bloqueada("https://www.linkedin.com/in/ciclano/")
    raiz = Path(__file__).resolve().parent.parent
    assert "url_bloqueada" in (raiz / "GetLikers.py").read_text(encoding="utf-8")
    assert "url_bloqueada" in (raiz / "GetBusiness.py").read_text(encoding="utf-8")


def test_conectar_por_categoria():
    """: ao clicar em Conectar Perfis,
poder escolher 'so o operacional, so o TI, e por ai vai'."""
    from Connection import ConectarPerfis
    db, tmp = _db_tmp()
    db.upsert_perfil("TI", "https://www.linkedin.com/in/ti/",
                     status_conexao="Não realizado",
                     categoria_cargo="TI / Sistemas")
    db.upsert_perfil("Op", "https://www.linkedin.com/in/op/",
                     status_conexao="Não realizado",
                     categoria_cargo="Operacional")
    tentados = []
    c = ConectarPerfis(driver=object(), db=db)
    c._tentar_conectar = lambda p: tentados.append(p["url"]) or "conectado"
    c.rate_limiter.registrar = lambda *a, **k: True
    stats = c.conectar_perfis(categoria="TI / Sistemas")
    assert tentados == ["https://www.linkedin.com/in/ti"], tentados
    assert stats["sucesso"] == 1, stats


def test_enviar_para_quem_ja_conversou():
    """: botao novo — mandar mensagem
para TODOS com quem ela ja conversou (status 'Mensagem enviada',
sem filtro de dias, diferente do reforco)."""
    from SendMenssage import EnviarMensagem
    db, tmp = _db_tmp()
    db.upsert_perfil("Velho", "https://www.linkedin.com/in/velho/",
                     status_conexao="Mensagem enviada")
    db.upsert_perfil("Novo", "https://www.linkedin.com/in/novo/",
                     status_conexao="Conectado", conexao_nova=1)
    db.upsert_perfil("Bloq", "https://www.linkedin.com/in/bloq/",
                     status_conexao="Bloqueado")

    class DriverFalso:
        def get(self, url):
            pass

    enviados = []
    env = EnviarMensagem(driver=DriverFalso(), db=db, config_dir=Path(tmp.name))
    env._abrir_compositor = lambda p: "compositor"
    env._enviar_texto = lambda p, t, imagem=None: enviados.append(p["url"]) or "enviada"
    env._fechar_chat = lambda: None
    import time as _time
    _orig_sleep = _time.sleep
    _time.sleep = lambda s: None
    try:
        stats = env.enviar_mensagem_ja_conversados("Oie {Nome}, tudo bem?")
    finally:
        _time.sleep = _orig_sleep
    assert enviados == ["https://www.linkedin.com/in/velho"], enviados
    assert stats["enviadas"] == 1, stats


def test_anexar_arquivo():
    """: mandar imagem alem de texto —
o anexo vai pelo <input type=file> do compositor."""
    from shadow_dom_utils import ShadowDomNavigator

    class ElFalso:
        def __init__(self):
            self.arquivos = []

        def send_keys(self, caminho):
            self.arquivos.append(caminho)

    class DriverFalso:
        def __init__(self):
            self.el = ElFalso()

        def execute_script(self, js, *args):
            return self.el

    driver = DriverFalso()
    nav = ShadowDomNavigator(driver)
    assert nav.anexar_arquivo("/tmp/foto.png") is True
    assert driver.el.arquivos == ["/tmp/foto.png"]
    raiz = Path(__file__).resolve().parent.parent
    envio = (raiz / "SendMenssage.py").read_text(encoding="utf-8")
    assert "imagem" in envio and "anexar_arquivo" in envio


def test_inbox_e_menu_mensagens():
    """: 'Enviar Mensagens' abre o Inbox
direto; o envio mora DENTRO do Inbox — em massa (1as, reforco,
todas, todos que ja conversei) e para a conversa (com anexo de
imagem). A janela ficou menor e a caixa de mensagens desce ate
o fim."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "def menu_mensagens" not in main
    assert '"Enviar Mensagens",\n                                  self.abrir_inbox' in main
    inbox = main.split("class MensagensInboxWindow")[1].split("class ")[0]
    assert 'self.geometry("860x640")' in inbox
    for rotulo in ["Todas as 1ªs mensagens", "Reforço em massa",
                   "Todas as mensagens", "Todos que já conversei",
                   "Anexar imagem", "Editar mensagens"]:
        assert rotulo in inbox, rotulo
    # : a caixa virou baloes — a rolagem ate o fim agora
    # e yview_moveto no canvas do CTkScrollableFrame.
    assert "yview_moveto(1.0)" in inbox
    assert "_mostrar_bolhas" in inbox


def test_filtros_window_urls_categoria_e_scroll():
    """: a janela de filtros ganhou a
secao de URLs bloqueadas, o escopo por categoria e o conserto
do scroll duplo (a caixa rolava junto com a janela)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    filtros = main.split("class FiltrosWindow")[1].split("class ")[0]
    assert "URLs bloqueadas" in filtros
    assert "Adicionar URL" in filtros
    assert "Por categoria" in filtros
    assert "_travar_scroll_textbox" in filtros
    assert "somente_excluidos" in main
    assert "Excluir lixeira" in main
    assert "Copiar link do LinkedIn" in main
    assert "Copiar link" in main


def test_getbusiness_nao_usa_cache_velho_de_urls():
    """: o GetBusiness guardava o FiltrarPerfis num cache
por id(db) — se bloqueasse uma URL na janela de
Filtros e capturasse funcionarios na mesma sessao, o cache
velho nao via a URL nova. Agora cada captura le a lista na
hora."""
    from GetBusiness import _filtro_urls_bloqueadas
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "GetBusiness.py").read_text(encoding="utf-8")
    assert "_FILTRO_URLS" not in src
    db, tmp = _db_tmp()
    assert _filtro_urls_bloqueadas(db) is not _filtro_urls_bloqueadas(db)


def test_excluir_excluidos_trava_sem_a_caixa_marcada():
    """: o botao 'Excluir lixeira' apaga o que esta na
tela — sem a caixa marcada, a tela mostra os perfis NORMAIS e
um clique apagaria eles. A trava recusa antes de tocar no
banco."""
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "Main.py").read_text(encoding="utf-8")
    corpo = src.split("def _excluir_excluidos")[1].split("def ")[0]
    assert "mostrar_excluidos_var.get()" in corpo
    assert "showwarning" in corpo


# ---- Rodada -------


def test_excluir_perfis_limpa_filhas_fk():
    """'Excluir lixeira' apaga as tres tabelas filhas antes do
perfil, na mesma transacao: quem tinha mensagem enviada ou
vinculo com empresa travava o DELETE com 'FOREIGN KEY
constraint failed' e o perfil ficava no banco."""
    db, tmp = _db_tmp()
    url = "https://www.linkedin.com/in/fulano/"
    pid = db.upsert_perfil("Fulano", url, status_conexao="Não realizado",
                           excluido=1)
    db.salvar_experiencias(url, [{"cargo": "Dev", "empresa": "Acme",
                                  "inicio": "", "fim": "", "atual": 1}])
    empresa_id = db.upsert_empresa("acme", nome="Acme",
                                   url="https://www.linkedin.com/company/acme/")
    db.vincular_funcionario(empresa_id, pid)
    db.registrar_mensagem(pid, "base", "oi")
    assert db.excluir_perfis_por_urls([url]) == 1
    assert db.listar_perfis() == []
    assert db.listar_experiencias(url) == []
    with db.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM mensagens_enviadas WHERE perfil_id = ?",
            (pid,)).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM empresa_funcionarios WHERE perfil_id = ?",
            (pid,)).fetchone()[0] == 0


def test_filtro_em_lote_160():
    """( — 'fiz o filtro completo de 160 pessoas
e travou'): cada upsert abria uma conexao e dava commit
sozinho, 160 vezes na thread do Tk. Agora o filtro junta tudo
e grava num unico commit — e o upsert unitario nem e chamado."""
    from FilterProfile import FiltrarPerfis
    db, tmp = _db_tmp()
    for i in range(160):
        db.upsert_perfil(f"P{i}", f"https://www.linkedin.com/in/p{i}/",
                         status_conexao="Não realizado",
                         empresa_atual="BETA" if i % 2 else "Acme",
                         cargo_atual="Programador")
    chamadas = {"unitario": 0, "lote": 0}
    _orig_upsert = db.upsert_perfil
    _orig_lote = db.upsert_perfis_em_lote
    db.upsert_perfil = lambda *a, **k: chamadas.__setitem__(
        "unitario", chamadas["unitario"] + 1) or _orig_upsert(*a, **k)
    db.upsert_perfis_em_lote = lambda itens: chamadas.__setitem__(
        "lote", chamadas["lote"] + 1) or _orig_lote(itens)
    f = FiltrarPerfis(db=db, config_dir=Path(tmp.name))
    f.strings_proibidas_empresas = ["BETA"]
    stats = f.aplicar_filtro_todos()
    assert stats["aprovados"] == 80 and stats["rejeitados"] == 80, stats
    assert chamadas["unitario"] == 0, chamadas
    assert chamadas["lote"] == 1, chamadas
    linhas = db.buscar_view({})
    assert all(r["Categoria_Cargo"] == "TI / Sistemas" for r in linhas)
    assert sum(1 for r in linhas if r["Excluido"] == 1) == 80


def test_resumo_cargo_sem_importancia():
    """( — 'tire a parte de alta baixa e media
inteira'): o resumo do Observador conta so por categoria."""
    db, tmp = _db_tmp()
    db.upsert_perfil("A", "https://www.linkedin.com/in/a/",
                     categoria_cargo="TI / Sistemas")
    db.upsert_perfil("B", "https://www.linkedin.com/in/b/",
                     categoria_cargo="TI / Sistemas")
    db.upsert_perfil("C", "https://www.linkedin.com/in/c/",
                     categoria_cargo="Operacional")
    resumo = db.resumo_cargo()
    assert {r["Categoria_Cargo"]: r["Total"] for r in resumo} == {
        "TI / Sistemas": 2, "Operacional": 1}, resumo
    assert all("Importancia" not in r for r in resumo)
    assert not hasattr(db, "resumo_cargo_importancia")


def test_observador_sem_importancia_e_sql_com_scroll():
    """: sem combo 'Importância', sem coluna
'Importancia' na lista, sem '/Baixa' no resumo; e o resultado
do console SQL cresce com a janela (antes tinha 60px e nao
dava para ver nem rolar o resultado)."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    obs = main.split("class SqlObserverWindow")[1].split("class ")[0]
    assert "Importância" not in obs
    assert '"Importancia"' not in obs
    assert "importancia_var" not in obs
    assert "resumo_cargo()" in obs
    assert "resumo_cargo_importancia" not in main
    assert 'self.sql_resultado = ctk.CTkTextbox(self, height=120)' in obs
    assert 'self.sql_resultado.pack(fill="both", expand=True' in obs
    edit = main.split("class EditarPerfilWindow")[1].split("class ")[0]
    assert "Importância" not in edit


def test_captura_completa_removida():
    """( — 'tire o botão de captura completa
leads e deixe o restante'): o botao e os metodos sumiram; o
resto do menu (Curtidores, Funcionarios, Perfis, Filtros)
continua igual."""
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "Captura Completa Leads" not in main
    assert "def captura_completa" not in main
    assert "_apos_captura_completa" not in main
    assert "btn_captura_completa" not in main
    for rotulo in ["Capturar Curtidores", "Capturar Funcionários",
                   "Capturar Perfis", "Filtros"]:
        assert f'"{rotulo}"' in main, rotulo


def test_inbox_baloes(tmp_path):
    """( , video — 'um modo melhor de visualizar
essas msgs'): a conversa era um bloco de texto corrido. Agora
sao baloes: as dela a direita (roxo), as da outra pessoa a
esquerda (cinza), com nome e data em cada um."""
    import customtkinter as ctk
    from database import Database
    from Main import MensagensInboxWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        janela = MensagensInboxWindow(raiz_tk, db)
        msgs = [  # formato REAL da lib: mais recente primeiro
            {"text": "Oi Mariana", "sentAt": "2026-12-08T15:02:00.000Z",
             "sender": {"fullName": "Giovane Anjos", "isSelf": False}},
            {"text": "Oie, obrigada por conectar!",
             "sentAt": "2026-12-08T14:00:00.000Z",
             "sender": {"fullName": "Mariana Souza", "isSelf": True}},
            {"text": "", "sentAt": "2026-12-08T13:00:00.000Z",
             "media": {"type": "IMAGE"},
             "sender": {"fullName": "Giovane Anjos", "isSelf": False}},
        ]
        itens = janela._extrair_mensagens(msgs)
        # Ordem de leitura: mais antiga primeiro.
        assert [i["remetente"] for i in itens] == [
            "Giovane Anjos", "Mariana Souza (você)",
            "Giovane Anjos"], itens
        assert [i["eu"] for i in itens] == [False, True, False]
        # A mais antiga primeiro: a imagem (13h) vem antes da
        # resposta dela (14h) e do "Oi " (15h).
        assert "[mídia: IMAGE]" in itens[0]["texto"]
        janela._mostrar_bolhas(msgs)
        raiz_tk.update()
        # 3 linhas de balao (uma por mensagem).
        linhas = janela.caixa_scroll.winfo_children()
        assert len(linhas) == 3, len(linhas)
        # O texto simples continua igual (nao quebrou o formato).
        texto = janela._formatar_mensagens(msgs)
        assert "Mariana Souza (você)" in texto
        assert "[mídia: IMAGE]" in texto
    finally:
        raiz_tk.destroy()


def test_getlikers_activity_id():
    """( — post feed/update dando erro): a URL
/feed/update/urn:li:activity:ID/ abre o FEED, com varios posts
— o clique generico no botao de reacoes pegava o primeiro post
da pagina, nao o dela. Agora o clique mira no post certo pelo
URN da atividade."""
    from GetLikers import extrair_activity_id
    assert extrair_activity_id(
        "https://www.linkedin.com/feed/update/urn:li:activity:7449400321992216576/"
    ) == "7449400321992216576"
    assert extrair_activity_id(
        "https://www.linkedin.com/posts/fulano_titulo-activity-7449400321992216576-abc/"
    ) == "7449400321992216576"
    assert extrair_activity_id("https://www.linkedin.com/in/fulano/") == ""
    raiz = Path(__file__).resolve().parent.parent
    src = (raiz / "GetLikers.py").read_text(encoding="utf-8")
    assert "JS_CLICAR_REACOES_DO_POST" in src
    assert "data-urn" in src


def test_total_likes_mira_no_post_certo():
    """: com URL feed/update, o _total_likes clica no
botao de reacoes DO POST (pelo URN) antes de tentar o botao
generico — e se nao achar botao nenhum, avisa em vez de rolar
60 voltas a toa com total 0."""
    from GetLikers import CapturarCurtidores

    class DriverFalso:
        def __init__(self):
            self.scripts = []

        def execute_script(self, js, *args):
            self.scripts.append(js)
            if "data-urn" in js:
                assert args[0] == "7449400321992216576", args
                return "ok"
            if "querySelector('dialog" in js:
                return "Todas as 11 reações"
            return None

    db, tmp = _db_tmp()
    cap = CapturarCurtidores(driver=DriverFalso(), db=db)
    cap.url_publicacao = ("https://www.linkedin.com/feed/update/"
                          "urn:li:activity:7449400321992216576/")
    assert cap._total_likes() == 11
    assert any("data-urn" in js for js in cap.driver.scripts)


# ---- Rodada -------


def test_filtro_sem_nome(tmp_path):
    """( — 'em filtro tire o filtro do nome e
deixe so de empresa e link do linkedin'): a lista de nomes
proibidos saiu. Um nome que estava na lista salva antiga NAO
rejeita mais ninguem; empresa e URL continuam rejeitando."""
    import json
    from FilterProfile import FiltrarPerfis

    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "filtros_config.json").write_text(json.dumps(
        {"empresas": ["BETA"], "nomes": ["Fulano"], "urls": []}),
        encoding="utf-8")
    db, tmp = _db_tmp()
    f = FiltrarPerfis(db=db, config_dir=cfg)
    assert not hasattr(f, "strings_proibidas_nomes")
    # Nome sozinho nao rejeita mais.
    assert f.passa_no_filtro({"nome": "Fulano Silva",
                              "url": "https://www.linkedin.com/in/fulano/"})
    # Empresa e URL continuam rejeitando.
    assert not f.passa_no_filtro({"nome": "Outro",
                                  "url": "https://www.linkedin.com/in/outro/",
                                  "empresa_atual": "BETA"})
    f.strings_proibidas_urls = ["https://www.linkedin.com/in/bloqueado/"]
    assert not f.passa_no_filtro({"nome": "Outro",
                                  "url": "https://www.linkedin.com/in/bloqueado/"})
    # Salvar nao regrava a chave "nomes" — e agora salva no SQL,
    # nao mais no arquivo.
    f._salvar_filtros()
    salvo = db.get_config_json("filtros")
    assert "nomes" not in salvo
    assert salvo["empresas"] == ["BETA"]
    # A janela de filtros nao tem mais a secao de nomes nem a
    # opcao "So Nome".
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    janela = main.split("class FiltrosWindow")[1].split("class ")[0]
    assert "Adicionar nome" not in janela
    assert "Só Nome" not in janela
    assert "3. URLs bloqueadas" in janela
    assert "4. Aplicar filtro" in janela


def test_snapshot_curtidor_vira_conexao():
    """: o curtidor
era a conexao mais recente do LinkedIn, mas continuava "Nao
realizado" no banco — o snapshot nao tinha ramo para ele. Por
isso a operacao coletou 95 e disse "0 novas", e o top-5 da
proxima vez falharia de novo. Agora curtidor/funcionario que
aparece na lista de conexoes vira "Conectado" e conta como
nova (na primeira vez, vira "Bloqueado", como o resto do
snapshot inicial)."""
    from ConnectionManager import Controle_de_conexoes
    db, tmp = _db_tmp()
    # Ja houve um monitoramento: o snapshot existe.
    db.upsert_perfil("Antiga", "https://www.linkedin.com/in/antiga/",
                     origem="conexao_monitorada", status_conexao="Bloqueado",
                     conexao_nova=0)
    db.upsert_perfil("Giovane Anjos",
                     "https://www.linkedin.com/in/giovane-anjos/",
                     origem="curtidor", status_conexao="Não realizado")
    controle = Controle_de_conexoes(db=db, driver=None)
    stats = controle._aplicar_snapshot([
        {"url": "https://www.linkedin.com/in/antiga/", "nome": "Antiga"},
        {"url": "https://www.linkedin.com/in/giovane-anjos/",
         "nome": "Giovane Anjos"},
    ])
    assert stats["novas"] == 1, stats
    # A URL e guardada normalizada (sem barra final).
    perfil = db.listar_perfis(
        "url = 'https://www.linkedin.com/in/giovane-anjos'")[0]
    assert perfil["status_conexao"] == "Conectado", perfil
    assert perfil["conexao_nova"] == 1
    # Na primeira vez, o mesmo caso vira "Bloqueado".
    db2, tmp2 = _db_tmp()
    db2.upsert_perfil("Giovane Anjos",
                      "https://www.linkedin.com/in/giovane-anjos/",
                      origem="curtidor", status_conexao="Não realizado")
    controle2 = Controle_de_conexoes(db=db2, driver=None)
    stats2 = controle2._aplicar_snapshot([
        {"url": "https://www.linkedin.com/in/giovane-anjos/",
         "nome": "Giovane Anjos"},
    ])
    assert stats2["primeiro_monitoramento"] is True
    assert stats2["bloqueadas_snapshot"] == 1, stats2
    perfil2 = db2.listar_perfis(
        "url = 'https://www.linkedin.com/in/giovane-anjos'")[0]
    assert perfil2["status_conexao"] == "Bloqueado", perfil2


def test_observador_reflow_janela_menor(tmp_path):
    """( , video — 'faca os textos se organizarem
quando a tela for menor, pq ela so some para os lados'): numa
janela estreita, os filtros do fim (Tipo, Grupo) e os botoes
do fim (Excluir excluidos) sumiam para o lado. Agora quebram
para a linha de baixo, e o resumo quebra de linha junto com a
janela."""
    import customtkinter as ctk
    from database import Database
    from Main import SqlObserverWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        janela = SqlObserverWindow(raiz_tk, db)
        janela.geometry("560x600")
        raiz_tk.update()
        # Forca o reflow com a largura real da janela estreita.
        janela._reflow_linha(janela.topo, janela._colunas_filtro)
        janela._reflow_linha(janela._botoes_frame,
                             janela._botoes_observador)
        janela._ajustar_resumo()
        linhas_filtro = {w.grid_info()["row"]
                         for w, _l in janela._colunas_filtro}
        assert max(linhas_filtro) >= 1, linhas_filtro
        linhas_botoes = {w.grid_info()["row"]
                         for w, _l in janela._botoes_observador}
        assert max(linhas_botoes) >= 1, linhas_botoes
        assert 200 <= janela.resumo_label.cget("wraplength") <= 560
        # Na largura cheia, tudo volta para uma linha so.
        janela.geometry("1100x640")
        raiz_tk.update()
        janela._reflow_linha(janela.topo, janela._colunas_filtro)
        janela._reflow_linha(janela._botoes_frame,
                             janela._botoes_observador)
        assert {w.grid_info()["row"]
                for w, _l in janela._colunas_filtro} == {0}
        assert {w.grid_info()["row"]
                for w, _l in janela._botoes_observador} == {0}
    finally:
        raiz_tk.destroy()


def test_call_tenta_tres_vezes_erro_transitorio(monkeypatch):
    """: erro transitorio agora tem 3 tentativas, com espera
crescente (2s, 5s)."""
    import io
    import json
    from unittest.mock import patch

    import voyager_client
    from voyager_client import VoyagerClient

    class ProcFalso:
        def __init__(self, respostas):
            self.stdin = io.StringIO()
            self.stdout = io.StringIO(
                "".join(json.dumps(r) + "\n" for r in respostas))
            self.stderr = io.StringIO("")

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            pass

        def kill(self):
            pass

    html = ("LinkedIn returned an HTML page (918919 bytes) instead of JSO")
    respostas = [
        {"id": 1, "ok": True,
         "result": {"initialized": True, "cookie_modo": "completo",
                    "cookie_trocado": True}},
        {"id": 2, "ok": True, "result": {"miniProfile": {}}},
        {"id": 3, "ok": False, "error": html},
        {"id": 4, "ok": False, "error": html},
        {"id": 5, "ok": True, "result": {"miniProfile": {"name": "Ana"}}},
    ]
    proc = ProcFalso(respostas)
    with patch.object(VoyagerClient, "pacote_instalado",
                      return_value=True), \
         patch.object(voyager_client.subprocess, "Popen",
                      return_value=proc), \
         patch.object(voyager_client.shutil, "which",
                      return_value="/usr/bin/node"):
        cliente = VoyagerClient("LIAT", "777")
        cliente.start()
        me = cliente.get_user_mini_profile("ana")
        assert me == {"miniProfile": {"name": "Ana"}}, me
        linhas = [json.loads(l) for l in proc.stdin.getvalue().splitlines()]
        ops = [l["op"] for l in linhas]
        assert ops.count("getUserMiniProfile") == 3, ops


# ---- Rodada -------


def test_lixeira_restaurar_da_lixeira(tmp_path):
    """: na lixeira, o botao 'Restaurar
da lixeira' tira os selecionados da lixeira (excluido=0) e
eles voltam para a lista normal. O nome mudou: nao e mais
'excluidos', e 'lixeira' — caixa 'Mostrar lixeira pelo filtro'
e botao 'Excluir lixeira'."""
    db, tmp = _db_tmp()
    url = "https://www.linkedin.com/in/fulano/"
    db.upsert_perfil("Fulano", url, status_conexao="Não realizado",
                     excluido=1)
    assert db.restaurar_excluidos([url]) == 1
    assert db.listar_perfis("excluido = 1") == []
    assert len(db.listar_perfis()) == 1
    # Restaurar de novo nao conta nada (ja nao esta na lixeira).
    assert db.restaurar_excluidos([url]) == 0
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    assert "Mostrar lixeira pelo filtro" in main
    assert "Restaurar da lixeira" in main
    assert "Excluir lixeira" in main
    assert "Excluir excluídos" not in main
    assert "Mostrar excluídos pelo filtro" not in main


def test_sem_emoji_na_interface():
    """: os emojis apareciam como quadrado no Tk dela
(o 1 com quadrado no titulo das secoes, o disquete no 'Salvar
Filtros'). Nenhum arquivo do app pode ter emoji/simbolo
pictografico em texto de tela ou log — so letras (com acento),
bullet, travessao e reticencias. OpenChrome.py fica fora: e o
arquivo original dela, byte-exato, e nao e editado."""
    import unicodedata

    raiz = Path(__file__).resolve().parent.parent
    ruins = []
    for p in sorted(raiz.rglob("*.py")):
        if "referencia_funcional" in str(p) or "tests" in str(p):
            continue
        if p.name == "OpenChrome.py":
            continue
        for i, linha in enumerate(p.read_text(encoding="utf-8")
                                  .splitlines(), 1):
            for c in linha:
                if ord(c) > 127 and \
                        not unicodedata.category(c).startswith("L") and \
                        c not in "•—–…«»“”‘’§£":
                    # § e £ sao Latin-1 comuns e mostram certo; o
                    # unico uso e o comentario de mojibake em
                    # voyager_client.py (exemplo de texto corrompido).
                    ruins.append(f"{p.name}:{i}: U+{ord(c):04X} {c!r}")
    assert not ruins, "\n".join(ruins)


def test_config_tudo_no_sql(tmp_path):
    """: filtros, textos e dias do reforco vivem na tabela
config do banco, nao mais em arquivos soltos. Na primeira vez,
os arquivos antigos sao importados para o SQL; depois disso,
salvar nao toca mais nos arquivos."""
    import json

    from FilterProfile import FiltrarPerfis
    from SendMenssage import EnviarMensagem
    from config import TEXTO_BASE_PADRAO

    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "filtros_config.json").write_text(json.dumps(
        {"empresas": ["BETA"], "urls": ["https://www.linkedin.com/in/x/"]}),
        encoding="utf-8")
    (cfg / "texto_base.txt").write_text("Oi {Nome}, tudo bem?",
                                        encoding="utf-8")
    (cfg / "dias_reforco.txt").write_text("7", encoding="utf-8")
    db, tmp = _db_tmp()
    # 1a abertura: migra do arquivo para o SQL. A URL vem
    # normalizada (sem barra final, como o banco guarda).
    f = FiltrarPerfis(db=db, config_dir=cfg)
    assert f.strings_proibidas_empresas == ["BETA"]
    assert f.strings_proibidas_urls == ["https://www.linkedin.com/in/x"]
    assert db.get_config_json("filtros")["empresas"] == ["BETA"]
    env = EnviarMensagem(db=db, config_dir=cfg)
    assert env.texto_base == "Oi {Nome}, tudo bem?"
    assert env.dias_reforco == 7
    assert db.get_config("texto_base") == "Oi {Nome}, tudo bem?"
    assert db.get_config("dias_reforco") == "7"
    # Apaga os arquivos: o app continua lendo do SQL.
    for nome in ("filtros_config.json", "texto_base.txt",
                 "dias_reforco.txt"):
        (cfg / nome).unlink()
    f2 = FiltrarPerfis(db=db, config_dir=cfg)
    assert f2.strings_proibidas_empresas == ["BETA"]
    env2 = EnviarMensagem(db=db, config_dir=cfg)
    assert env2.texto_base == "Oi {Nome}, tudo bem?"
    assert env2.dias_reforco == 7
    # Salvar vai para o SQL e NAO recria os arquivos.
    f2.strings_proibidas_empresas.append("ZTE")
    f2._salvar_filtros()
    env2.salvar_novo_texto("Novo texto")
    from config import salvar_dias_reforco_sql
    salvar_dias_reforco_sql(db, 30)
    assert db.get_config_json("filtros")["empresas"] == ["BETA", "ZTE"]
    assert db.get_config("texto_base") == "Novo texto"
    assert db.get_config("dias_reforco") == "30"
    assert not list(cfg.iterdir())
    # Sem nada em lugar nenhum: volta o padrao.
    db2, tmp2 = _db_tmp()
    env3 = EnviarMensagem(db=db2, config_dir=tmp_path / "vazio")
    assert env3.texto_base == TEXTO_BASE_PADRAO
    assert env3.dias_reforco == 15


def test_aplicar_filtro_so_urls(tmp_path):
    """: a secao 'Aplicar filtro' ganhou a opcao
'So URLs' — aplica SO o filtro de URLs, sem tocar em empresa."""
    from FilterProfile import FiltrarPerfis

    db, tmp = _db_tmp()
    db.upsert_perfil("Ana", "https://www.linkedin.com/in/ana/",
                     status_conexao="Não realizado",
                     empresa_atual="BETA")
    db.upsert_perfil("Beto", "https://www.linkedin.com/in/beto/",
                     status_conexao="Não realizado",
                     empresa_atual="Acme")
    f = FiltrarPerfis(db=db, config_dir=tmp_path / "config")
    f.strings_proibidas_empresas = ["BETA"]
    f.strings_proibidas_urls = ["https://www.linkedin.com/in/beto/"]
    # So URLs: a Ana (BETA) passa — a empresa nao conta aqui.
    stats = f.aplicar_filtro_manual("url")
    assert stats["aprovados"] == 1, stats
    assert stats["rejeitados"] == 1, stats
    assert db.listar_perfis("excluido = 1")[0]["nome"] == "Beto"
    assert db.listar_perfis("excluido = 0")[0]["nome"] == "Ana"
    raiz = Path(__file__).resolve().parent.parent
    main = (raiz / "Main.py").read_text(encoding="utf-8")
    janela = main.split("class FiltrosWindow")[1].split("class ")[0]
    assert '("url", "Só URLs")' in janela


def test_filtros_textos_quebram_janela_menor(tmp_path):
    """: os
textos das secoes tinham largura fixa (620) e sumiam para os
lados. Agora a largura acompanha a janela."""
    import customtkinter as ctk
    from Main import FiltrosWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        raiz_tk.db = db
        janela = FiltrosWindow(raiz_tk)
        janela.geometry("560x600")
        raiz_tk.update()
        janela._ajustar_largura_textos()
        for rotulo in janela._desc_labels:
            assert rotulo.cget("wraplength") <= 560, rotulo.cget("text")
        # E numa janela larga, o texto usa a largura toda.
        janela.geometry("900x700")
        raiz_tk.update()
        janela._ajustar_largura_textos()
        for rotulo in janela._desc_labels:
            assert rotulo.cget("wraplength") > 620, rotulo.cget("text")
    finally:
        raiz_tk.destroy()


def test_filtros_scroll_roda_do_mouse(tmp_path):
    """: a janela de
Filtros abria, ela diminuia e a roda do mouse nao rolava mais.
Causa: o bind do _ajustar_largura_textos no CTkScrollableFrame
era SEM add="+" e SUBSTITUIA o bind interno do CustomTkinter
que atualiza a regiao de rolagem — o canvas ficava sem
scrollregion e a roda nao tinha para onde rolar. Agora o bind
soma (add="+") e a regiao e refeita ao ajustar os textos."""
    import customtkinter as ctk
    from Main import FiltrosWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        raiz_tk.db = db
        janela = FiltrosWindow(raiz_tk)
        # Ela diminuia a janela para o minimo (560 de largura).
        janela.geometry("560x500")
        raiz_tk.update()
        raiz_tk.update_idletasks()
        canvas = janela._frame_filtros._parent_canvas
        regiao = canvas.cget("scrollregion")
        assert regiao, "canvas sem scrollregion — a roda nao rola"
        partes = [float(v) for v in str(regiao).split()]
        assert partes[3] > canvas.winfo_height(), regiao
        assert canvas.yview() != (0.0, 1.0), canvas.yview()
        # A roda para baixo em cima de um rotulo desce a janela.
        antes = canvas.yview()[0]
        janela._desc_labels[2].event_generate("<Button-5>")
        raiz_tk.update()
        assert canvas.yview()[0] > antes, canvas.yview()
        # E da para chegar no fim (secao 4, Aplicar Filtro).
        canvas.yview_moveto(1.0)
        raiz_tk.update()
        assert canvas.yview()[1] == 1.0, canvas.yview()
    finally:
        raiz_tk.destroy()


def test_inbox_botoes_quebram_janela_menor(tmp_path):
    """no Inbox, as fileiras de botoes sumiam para os lados e os
botoes de envio ficavam comidos embaixo. Agora as fileiras
quebram para a linha de baixo e a caixa de mensagens encolhe
junto com a janela."""
    import customtkinter as ctk
    from Main import MensagensInboxWindow

    raiz_tk = ctk.CTk()
    try:
        db = Database(tmp_path / "teste.db")
        orig = MensagensInboxWindow._carregar
        MensagensInboxWindow._carregar = lambda self: None
        try:
            janela = MensagensInboxWindow(raiz_tk, db)
        finally:
            MensagensInboxWindow._carregar = orig
        janela.geometry("620x440")
        raiz_tk.update()
        janela.update_idletasks()
        from Main import _reflow_linha
        _reflow_linha(janela._botoes_massa[0][0].master,
                      janela._botoes_massa)
        _reflow_linha(janela._botoes_conversa[0][0].master,
                      janela._botoes_conversa)
        linhas_massa = {w.grid_info()["row"]
                        for w, _l in janela._botoes_massa}
        assert max(linhas_massa) >= 1, linhas_massa
        linhas_conv = {w.grid_info()["row"]
                       for w, _l in janela._botoes_conversa}
        assert max(linhas_conv) >= 1, linhas_conv
        # A caixa de mensagens e a lista nao tem mais altura fixa
        # grande — tudo cabe no minimo da janela (620x440): a lista
        # nao some (grade com peso maior e altura minima — o quadro
        # tem pady 4, entao mede ~70 com minsize 80) e as duas
        # fileiras de botoes estao mapeadas.
        assert janela.caixa_scroll.cget("height") < 170
        assert janela.compor_box.cget("height") < 64
        assert janela.tree.cget("height") <= 5
        assert janela.tree.master.winfo_height() >= 70
        assert janela._botoes_massa[0][0].master.winfo_ismapped()
        assert janela._botoes_conversa[0][0].master.winfo_ismapped()
        botoes = janela._botoes_conversa[0][0].master
        assert (botoes.winfo_y() + botoes.winfo_height()
                <= janela.winfo_height())
    finally:
        raiz_tk.destroy()
