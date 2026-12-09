# -*- mode: python ; coding: utf-8 -*-
# Build do .exe — EQUIVALENTE ao comando da Lilian, com os acréscimos
# que faltavam (sem eles, o .exe falha em Captura Completa com
# "No module named 'selenium.webdriver.chrome.webdriver'"):
#
#   pyinstaller --onefile --noconsole --name "OctoReach" --icon=icon.ico ^
#     --add-data "icon.ico;." ^
#     --add-data "config;config" ^
#     --add-data "C:\Users\Lilian Chaves\AppData\Local\Programs\Python\Python313\Lib\site-packages\selenium_stealth\js;selenium_stealth\js" ^
#     --add-data "voyager_bridge.cjs;." ^
#     --add-data "package.json;." ^
#     --hidden-import selenium.webdriver.chrome.webdriver ^
#     --hidden-import selenium.webdriver.chromium.webdriver ^
#     --hidden-import selenium.webdriver.remote.webdriver ^
#     --hidden-import selenium_stealth ^
#     --hidden-import webdriver_manager.chrome ^
#     --hidden-import OpenChrome --hidden-import GetLikers ^
#     --hidden-import GetProfile --hidden-import GetBusiness ^
#     --hidden-import FilterProfile --hidden-import SendMenssage ^
#     --hidden-import Connection --hidden-import ConnectionManager ^
#     --hidden-import FirstLogin --hidden-import shadow_dom_utils ^
#     --hidden-import voyager_client ^
#     --collect-all selenium --collect-all selenium_stealth ^
#     --collect-all webdriver_manager --collect-all customtkinter ^
#     Main.py
#
# Jeito recomendado (mesmo resultado, sem digitar tudo):
#   pyinstaller OctoReach.spec --clean --noconfirm
#   dist\OctoReach.exe --self-check   (tem que dar SELF_CHECK_OK;
#   no .exe o self-check tambem verifica se o Selenium foi empacotado)
#
# Build leve (AGENTE.MD secao 9): meta ate ~40 MB, sem pandas/numpy.
# Gerar SEMPRE a partir de um venv limpo com so o requirements.txt.
# Nao embutir Chrome nem ChromeDriver (resolvido em execucao).
# O selenium_stealth/js vem por collect_data_files (mesmo efeito do
# --add-data do comando acima, sem depender do caminho absoluto da
# maquina dela).

import os

from PyInstaller.utils.hooks import collect_all, collect_data_files

_datas = [('icon.ico', '.'), ('config', 'config'),
          ('voyager_bridge.cjs', '.'), ('package.json', '.')]
# Voyager JUNTO do .exe (05/12/2026, vendada em 07/12/2026): o
# build_dist.bat roda 'npm install' antes (so quando nao ha copia),
# e o node_modules inteiro vai embutido no .exe (~5 MB). O .exe
# extrai ele para a pasta temporaria (_MEIPASS) e o voyager_client.py
# procura o pacote la primeiro — nao precisa mais rodar 'npm install'
# na pasta do .exe, nem deixar a API 'numa pasta aleatoria'. Sem
# node_modules (build sem npm install), o .exe cai para o fallback
# Selenium e o botao 'Instalar Voyager' instala depois.
# VENDADA (07/12/2026): a pasta vendor/ guarda a mesma copia do
# node_modules junto do projeto (feita por vendorize.bat, uma vez).
# Se ela existir, vai embutida no lugar do node_modules — e o build
# nem precisa do npm install. O cliente procura vendor/ ANTES de
# node_modules, em cada base (projeto, .exe, _MEIPASS).
if os.path.isdir('vendor'):
    _datas.append(('vendor', 'vendor'))
if os.path.isdir('node_modules'):
    _datas.append(('node_modules', 'node_modules'))
_datas += collect_data_files('selenium_stealth')

_binaries, _datas_selenium, _hidden_selenium = collect_all('selenium')
_binaries2, _datas_stealth, _hidden_stealth = collect_all('selenium_stealth')
_binaries3, _datas_wdm, _hidden_wdm = collect_all('webdriver_manager')
_binaries4, _datas_ctk, _hidden_ctk = collect_all('customtkinter')

a = Analysis(
    ['Main.py'],
    pathex=[],
    binaries=_binaries + _binaries2 + _binaries3 + _binaries4,
    datas=_datas + _datas_selenium + _datas_stealth + _datas_wdm + _datas_ctk,
    hiddenimports=[
        # Causa do erro 05/12/2026: sem estes, o exe nao acha o modulo
        # do Chrome do Selenium em tempo de execucao.
        'selenium.webdriver.chrome.webdriver',
        'selenium.webdriver.chromium.webdriver',
        'selenium.webdriver.remote.webdriver',
        'selenium.webdriver.common.by',
        'selenium.webdriver.common.keys',
        'selenium.webdriver.support.ui',
        'selenium.webdriver.support.expected_conditions',
        'selenium_stealth',
        'webdriver_manager.chrome',
        'webdriver_manager.core.download_manager',
        'webdriver_manager.core.driver_cache',
        # Modulos do projeto (importados dentro de funcoes no Main.py;
        # explicitos para o PyInstaller nao deixar nenhum de fora).
        'OpenChrome', 'GetLikers', 'GetProfile', 'GetBusiness',
        'FilterProfile', 'SendMenssage', 'Connection', 'ConnectionManager',
        'FirstLogin', 'shadow_dom_utils', 'voyager_client',
        'database', 'config',
    ] + _hidden_selenium + _hidden_stealth + _hidden_wdm + _hidden_ctk,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pandas', 'numpy', 'scipy', 'matplotlib', 'torch', 'tensorflow',
        'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'IPython', 'pytest',
        'notebook', 'jupyter', 'sklearn', 'PIL.ImageQt',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='OctoReach',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
