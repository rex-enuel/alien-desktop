# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['alien_operational_app.py'],
    pathex=['/c/Users/Hp extra/Desktop/AlienbotDashboard/source'],
    binaries=[],
    datas=[
        ('/c/Users/Hp extra/Desktop/AlienbotDashboard/logs', 'logs'),
    ],
    hiddenimports=[
        'MetaTrader5',
        'numpy',
        'market_data_collector',
        'market_analysis_engine',
        'position_monitor',
        'alien_safety',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'test',
        'unittest',
        'email',
        'http',
        'urllib',
        'xml',
        'pydoc_data',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='AlienBot',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)