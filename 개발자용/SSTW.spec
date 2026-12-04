# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/qkrwj/.deepai-code/dev/sstw/개발자용/app/schedule_timer.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Users/qkrwj/.deepai-code/dev/sstw/개발자용/assets/icon.ico', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['ssl', '_ssl', 'lzma', '_lzma', 'bz2', '_bz2', 'tarfile', 'gzip', 'hashlib', '_hashlib', 'decimal', '_decimal', 'shutil', 'tempfile', 'webbrowser', 'csv', 'zipfile', 'inspect', 'traceback', 'dataclasses', 'http', 'email', 'urllib.request', 'xml', 'pydoc', 'unittest', 'logging', 'multiprocessing', 'concurrent', 'sqlite3', 'lib2to3', 'compression.zstd'],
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
    name='SSTW',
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
    version='C:/Users/qkrwj/.deepai-code/dev/sstw/개발자용/build/file_version.txt',
    uac_admin=True,
    icon=['C:/Users/qkrwj/.deepai-code/dev/sstw/개발자용/assets/icon.ico'],
)
