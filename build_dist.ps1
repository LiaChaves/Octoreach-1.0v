# Build do OctoReach.exe — versão PowerShell do build_dist.bat.
# ATENÇÃO: o PowerShell, na política padrão, BLOQUEIA script .ps1
# sem assinatura digital ("não está assinado digitalmente"). Por isso
# o .\build_dist.ps1 deu erro em 05/12/2026. Use um destes jeitos:
#   powershell -ExecutionPolicy Bypass -File .\build_dist.ps1
# ou simplesmente o .bat (não sofre esse bloqueio):
#   .\build_dist.bat
# Rodar DENTRO da pasta OctoReach-corrigido, com o venv ativado e com
#   pip install -r requirements.txt
# já feito (o npm install roda sozinho aqui embaixo).
# Depois: dist\OctoReach.exe --self-check  (tem que dar SELF_CHECK_OK;
# o resultado também fica em dist\self_check.txt)
#
# É o comando da Lilian + os acréscimos que faltavam (sem eles, o .exe
# falha em Captura Completa com "No module named
# 'selenium.webdriver.chrome.webdriver'"). O OctoReach.spec tem
# exatamente o mesmo conteúdo — este .ps1 é só o comando por extenso.

$stealthJs = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\Lib\site-packages\selenium_stealth\js"

# Voyager junto do .exe (05/12/2026, vendada em 07/12/2026):
# primeiro VERIFICA se já está vendada (vendor/) ou instalada
# (node_modules); só baixa (npm install) se não achar nenhuma.
# Depois de baixar, guarda a cópia em vendor/ para os próximos
# builds não precisarem de npm install nem da API aberta.
if (Test-Path "vendor/@florydev/linkedin-api-voyager/package.json") {
  Write-Host "Voyager já vendada — pulando npm install."
} elseif (Test-Path "node_modules/@florydev/linkedin-api-voyager/package.json") {
  Write-Host "Voyager instalada — guardando cópia em vendor/ e pulando npm install."
  Copy-Item -Recurse -Force "node_modules" "vendor"
} elseif (Get-Command npm -ErrorAction SilentlyContinue) {
  Write-Host "Voyager não encontrada — baixando com npm install..."
  npm install --no-audit --no-fund
  if (Test-Path "node_modules/@florydev/linkedin-api-voyager/package.json") {
    Write-Host "Guardando cópia da Voyager em vendor/ para os próximos builds."
    Copy-Item -Recurse -Force "node_modules" "vendor"
  }
} else {
  Write-Host "AVISO: npm não encontrado — o .exe vai sem a Voyager embutida."
}
$voyagerData = @()
if (Test-Path "vendor") { $voyagerData += @("--add-data", "vendor;vendor") }
if (Test-Path "node_modules") { $voyagerData += @("--add-data", "node_modules;node_modules") }

pyinstaller --onefile --noconsole --name "OctoReach" --icon=icon.ico `
  --add-data "icon.ico;." `
  --add-data "config;config" `
  --add-data "voyager_bridge.cjs;." `
  --add-data "package.json;." `
  @voyagerData `
  --add-data "$stealthJs;selenium_stealth\js" `
  --hidden-import selenium.webdriver.chrome.webdriver `
  --hidden-import selenium.webdriver.chromium.webdriver `
  --hidden-import selenium.webdriver.remote.webdriver `
  --hidden-import selenium_stealth `
  --hidden-import webdriver_manager.chrome `
  --hidden-import OpenChrome --hidden-import GetLikers `
  --hidden-import GetProfile --hidden-import GetBusiness `
  --hidden-import FilterProfile --hidden-import SendMenssage `
  --hidden-import Connection --hidden-import ConnectionManager `
  --hidden-import FirstLogin --hidden-import shadow_dom_utils `
  --hidden-import voyager_client `
  --collect-all selenium --collect-all selenium_stealth `
  --collect-all webdriver_manager --collect-all customtkinter `
  --collect-submodules selenium.webdriver.chrome `
  --collect-submodules selenium.webdriver.chromium `
  --collect-submodules selenium.webdriver.common `
  --collect-submodules selenium.webdriver.remote `
  Main.py

Write-Host ""
Write-Host "Se o build terminou sem erro, confirme com:"
Write-Host "  dist\OctoReach.exe --self-check"
Write-Host "Tem que imprimir SELF_CHECK_OK. Se der SELF_CHECK_FAIL, copie a"
Write-Host "linha — ela diz qual modulo faltou empacotar."
