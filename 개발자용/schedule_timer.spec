# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app/schedule_timer.py'],
    pathex=['app'],
    binaries=[],
    datas=[('assets/icon.ico', 'assets')],
    hiddenimports=['memo', 'collapse', 'resize', 'updater', 'ime_fix', 'dday', 'neis', 'schedule_timer'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['ssl', '_ssl', 'hashlib', '_hashlib', 'unittest', 'pydoc', 'doctest'],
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
    name='schedule_timer',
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
    icon=['assets/icon.ico'],
)
