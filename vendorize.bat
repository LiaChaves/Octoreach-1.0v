@echo off
REM vendorize.bat — guarda a Voyager JUNTO do OctoReach, uma vez.
REM
REM O que faz: copia a pasta node_modules (que o "npm install" ja
REM baixou) para vendor\, dentro do projeto. Depois disso:
REM   - o build_dist.bat NAO roda mais npm install (ele ve a vendor\
REM     e pula);
REM   - o .exe embute a vendor\ e roda sem precisar de npm, nem de
REM     ter a pasta da API aberta;
REM   - a vendor\ viaja junto do projeto: ao extrair um zip novo POR
REM     CIMA da mesma pasta, ela continua la (a extracao nao apaga
REM     arquivos que nao estao no zip).
REM
REM Rode DENTRO da pasta OctoReach-corrigido:
REM   .\vendorize.bat
REM (no PowerShell, com .\ na frente; no cmd, vendorize.bat sozinho.)
REM
REM Se ainda nao rodou npm install, rode antes:
REM   npm install --no-audit --no-fund
REM
REM A copia inclui o pacote @florydev/linkedin-api-voyager (licenca
REM MIT, arquivo LICENSE dentro da pasta copiada) e as dependencias
REM dele (axios etc.) — sem elas o bridge nao sobe. Nao edite nada
REM dentro de vendor\: o .exe usa a copia como ela veio do npm.

if not exist node_modules\@florydev\linkedin-api-voyager\package.json goto sem_node
echo Copiando node_modules para vendor\ ...
xcopy /E /I /Y node_modules vendor >nul
if exist vendor\@florydev\linkedin-api-voyager\package.json goto ok
echo AVISO: a copia nao terminou como esperado - confira a pasta vendor\.
goto fim
:sem_node
echo Nao achei o pacote em node_modules\@florydev\linkedin-api-voyager.
echo Rode antes: npm install --no-audit --no-fund
echo (dentro desta pasta, OctoReach-corrigido)
goto fim
:ok
echo OK: Voyager vendada em vendor\@florydev\linkedin-api-voyager.
echo A partir de agora o build_dist.bat pula o npm install.
:fim
pause
