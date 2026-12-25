from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_submodules,
)

datas = []
hiddenimports = []

for package in (
    'exchange_calendars',
    'DrissionPage',
    'openpyxl',
):
    datas += collect_data_files(package)
    hiddenimports += collect_submodules(package)

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    module_collection_mode={
        'services.comparison': 'pyz+py',
    },
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ETF_Downloader_v2',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='ETF_Downloader_v2',
)
