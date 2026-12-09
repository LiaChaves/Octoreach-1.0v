"""Gera o instalador autonomo do OctoReach: UM arquivo .bat so.
A quer mandar SO o .bat para outro PC e, ao dar
dois cliques nele, ter o OctoReach.exe pronto la — sem mandar o zip,
sem copiar pasta. O .bat carrega o projeto embutido (zip em base64)
depois do marcador ___PAYLOAD___ e, ao rodar:
1) extrai o projeto para uma pasta OctoReach ao lado do .bat;
2) cria a pasta do Chrome (LinkedinUser) em %USERPROFILE%;
3) acha o Python 3.13 (py -3.13, py -3 ou python);
4) instala as dependencias (requirements.txt + pyinstaller);
5) roda o build_dist.bat (ele mesmo resolve npm/Voyager);
6) roda o self-check e mostra onde ficou o .exe.
O banco de dados (octoreach.db) e criado na primeira abertura do
programa, dentro da pasta OctoReach, junto com o .exe — rodar o
.bat de novo por cima nao apaga o banco nem a pasta vendor/."""
import base64
import pathlib
import zipfile

# Pasta do repositorio (a pasta acima de tools/) e o instalador
# gerado ao lado dela. Rode: python tools/gerar_instalador.py
PROJETO = pathlib.Path(__file__).resolve().parent.parent
SAIDA = PROJETO.parent / "Instalar-OctoReach.bat"

EXCLUIR_ARQUIVOS = {
    "octoreach.db", "self_check.txt",
}
EXCLUIR_DIRS = {
    "dist", "build", "__pycache__", ".git", "tests",
    ".pytest_cache", "tools",
}


def montar_zip() -> bytes:
    import io
    buf = io.BytesIO()

    def fora(p: pathlib.Path) -> bool:
        # p vem absoluto do rglob — o filtro usa o caminho RELATIVO.
        rel = p.relative_to(PROJETO)
        if rel.parts[0] in EXCLUIR_DIRS:
            return True
        if p.name in EXCLUIR_ARQUIVOS or p.suffix == ".pyc":
            return True
        return "__pycache__" in rel.parts

    arquivos = sorted(
        p for p in PROJETO.rglob("*") if p.is_file() and not fora(p))
    assert len(arquivos) == 27, f"esperava 27 arquivos, achei {len(arquivos)}"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in arquivos:
            z.write(p, p.relative_to(PROJETO).as_posix())
    return buf.getvalue()


CABECALHO = r"""@echo off
REM ============================================================
REM  OctoReach - instalador autonomo (um arquivo so)
REM
REM  Como usar: copie este .bat para o outro PC e de dois cliques.
REM  Ele cria a pasta OctoReach ao lado dele, extrai o programa,
REM  cria a pasta LinkedinUser do Chrome, instala as dependencias
REM  e gera o OctoReach.exe.
REM
REM  O banco de dados (octoreach.db) fica salvo dentro da pasta
REM  OctoReach, junto com o .exe - e criado na primeira vez que
REM  voce abrir o programa. Rodar este .bat de novo por cima nao
REM  apaga o banco nem a pasta vendor.
REM
REM  A primeira vez demora alguns minutos (baixa as dependencias
REM  e gera o .exe). No meio, o build pede para apertar uma tecla
REM  uma vez - e normal, aperta Enter e ele continua.
REM ============================================================
setlocal
cd /d "%~dp0"
set "PASTA=%~dp0OctoReach"
echo.
echo  [1/6] Extraindo o OctoReach para %PASTA% ...
if not exist "%PASTA%" mkdir "%PASTA%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$bat='%~f0'; $txt=[IO.File]::ReadAllLines($bat); $i=[Array]::IndexOf($txt,'___PAYLOAD___'); if ($i -lt 0) { exit 1 }; $b64=($txt[($i+1)..($txt.Length-1)] -join ''); $zip=[IO.Path]::Combine([IO.Path]::GetTempPath(),'OctoReach.zip'); [IO.File]::WriteAllBytes($zip,[Convert]::FromBase64String($b64)); Expand-Archive -Force -Path $zip -DestinationPath '%PASTA%'"
if errorlevel 1 (
  echo  ERRO: nao consegui extrair o programa. Me manda o que apareceu acima.
  pause
  exit /b 1
)
echo  [2/6] Criando a pasta do Chrome (LinkedinUser) ...
if not exist "%USERPROFILE%\LinkedinUser" mkdir "%USERPROFILE%\LinkedinUser"
echo        Pasta criada: %USERPROFILE%\LinkedinUser
echo  [3/6] Procurando o Python 3.13 ...
set "PY="
py -3.13 --version >nul 2>&1 && set "PY=py -3.13"
if not defined PY py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY (
  echo  ERRO: Python nao encontrado. Instale o Python 3.13 em python.org
  echo  (marque "Add Python to PATH" na instalacao) e rode este .bat de novo.
  pause
  exit /b 1
)
echo        Usando: %PY%
for /f "delims=" %%S in ('%PY% -c "import sysconfig; print(sysconfig.get_path('scripts'))"') do set "PATH=%%S;%PATH%"
echo  [4/6] Instalando dependencias do Python (pode demorar) ...
cd /d "%PASTA%"
%PY% -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo  ERRO: a instalacao das dependencias falhou. Verifique a internet
  echo  e rode este .bat de novo.
  pause
  exit /b 1
)
%PY% -m pip install -q pyinstaller
if errorlevel 1 (
  echo  ERRO: nao consegui instalar o PyInstaller. Verifique a internet
  echo  e rode este .bat de novo.
  pause
  exit /b 1
)
echo  [5/6] Gerando o OctoReach.exe (o build resolve o Node/Voyager sozinho) ...
call build_dist.bat
if errorlevel 1 (
  echo  ERRO: a geracao do .exe falhou. Me manda o que apareceu acima.
  pause
  exit /b 1
)
echo  [6/6] Checagem rapida do .exe ...
dist\OctoReach.exe --self-check
echo.
echo  Pronto! O executavel esta em:
echo  %PASTA%\dist\OctoReach.exe
echo.
echo  O banco de dados (octoreach.db) e criado na primeira abertura,
echo  dentro da pasta OctoReach, junto com o .exe.
echo  A pasta do Chrome (LinkedinUser) ja foi criada em %USERPROFILE%.
echo  Na primeira abertura, entre no LinkedIn no Chrome que o programa
echo  abrir (perfil LinkedinUser) e pronto.
pause
exit /b 0

___PAYLOAD___
"""


def main():
    dados_zip = montar_zip()
    b64 = base64.b64encode(dados_zip).decode("ascii")
    linhas = [b64[i:i + 76] for i in range(0, len(b64), 76)]
    conteudo = CABECALHO + "\n".join(linhas) + "\n"
    # ASCII puro + CRLF: o cmd nao engole BOM e o PowerShell le as
    # linhas do payload sem surpresa.
    SAIDA.write_bytes(conteudo.encode("ascii").replace(b"\n", b"\r\n"))
    print(f"instalador: {SAIDA} ({SAIDA.stat().st_size} bytes, "
          f"{len(linhas)} linhas de payload, zip {len(dados_zip)} bytes)")


if __name__ == "__main__":
    main()
