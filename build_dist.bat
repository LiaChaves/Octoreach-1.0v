@echo off
REM Build do OctoReach.exe — rode DENTRO da pasta OctoReach-corrigido:
REM   .\build_dist.bat
REM (no PowerShell, com .\ na frente; no cmd, build_dist.bat sozinho.)
REM
REM O que ele faz:
REM   1) usa a Voyager VENDADA (pasta vendor\) se ela existir — ai
REM      nao roda npm install nenhum; senao, usa o node_modules se
REM      ele existir; senao, roda "npm install" uma vez e GUARDA a
REM      copia em vendor\ para os proximos builds nao precisarem
REM      baixar de novo (o zip novo nao apaga a pasta vendor\ quando
REM      voce extrai por cima da mesma pasta);
REM   2) roda "pyinstaller OctoReach.spec", que tem exatamente o mesmo
REM      conteudo do comando longo: o comando original + os acrescimos
REM      que faltavam (hidden-imports do Selenium, collect-all, bridge
REM      da Voyager e vendor\/node_modules embutido no .exe).
REM Depois: dist\OctoReach.exe --self-check
REM   Tem que dar SELF_CHECK_OK e VOYAGER_OK. O resultado tambem fica
REM   em dist\self_check.txt, porque o .exe nao tem console.
REM
REM Por que o .bat antigo quebrou: ele tinha um bloco "if (...)" com
REM um echo contendo parenteses — o cmd fecha o bloco no primeiro ")"
REM e o resto do arquivo vira erro "... foi inesperado neste momento".
REM Este .bat nao tem bloco nenhum, so goto — nao tem como quebrar assim.
REM O .ps1 continua existindo, mas o PowerShell bloqueia script sem
REM assinatura digital: so rode ele com Bypass, ou use este .bat.

REM Primeiro VERIFICA se a Voyager ja esta
REM vendada (vendor\@florydev\linkedin-api-voyager\package.json) ou
REM instalada (node_modules\...). Se estiver em qualquer uma, pula o
REM npm install — o build fica mais rapido e nao baixa tudo de novo
REM a toa. So baixa quando nao achar nenhuma. Depois de baixar, o
REM build GUARDA a copia em vendor\ (xcopy) para os proximos builds
REM nao precisarem de npm install nem de ter a API aberta.
if exist vendor\@florydev\linkedin-api-voyager\package.json goto voyager_ok
if exist node_modules\@florydev\linkedin-api-voyager\package.json goto guardar_vendor
where npm >nul 2>&1
if %ERRORLEVEL% NEQ 0 goto sem_npm
echo Voyager nao encontrada - baixando com npm install...
call npm install --no-audit --no-fund
goto guardar_vendor
:sem_npm
echo AVISO: npm nao encontrado - o .exe vai sem a Voyager embutida.
echo Instale o Node.js LTS e rode o build de novo.
goto apos_npm
:guardar_vendor
echo Guardando copia da Voyager em vendor\ para os proximos builds...
xcopy /E /I /Y node_modules vendor >nul
if exist vendor\@florydev\linkedin-api-voyager\package.json goto voyager_ok
echo AVISO: nao consegui guardar a copia em vendor\ - o build segue com node_modules.
goto apos_npm
:voyager_ok
echo Voyager ja instalada - pulando npm install.
:apos_npm

echo.
echo Gerando o .exe com pyinstaller OctoReach.spec...
pyinstaller OctoReach.spec --clean --noconfirm

echo.
echo Se o build terminou sem erro, confirme com:
echo   dist\OctoReach.exe --self-check
echo Tem que dar SELF_CHECK_OK e VOYAGER_OK. O resultado tambem fica
echo em dist\self_check.txt. Se der SELF_CHECK_FAIL, copie a linha -
echo ela diz qual modulo faltou empacotar.
pause
