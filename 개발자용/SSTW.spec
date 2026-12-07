# -*- mode: python ; coding: utf-8 -*-
# SSTW 빌드 설정 — 실행: python -m PyInstaller --noconfirm 개발자용\SSTW.spec
# (먼저 python 개발자용\gen_ver.py 개발자용\build\file_version.txt 로 버전 파일 생성)
#
# [v2.12.5] uac_admin=True 제거 — 관리자 권한을 강제하면 학교 PC(관리자 아님)에서
#   실행이 막히고, Windows 는 관리자 앱의 '자동 시작'도 조용히 막는다.
#   설치(installer.iss)도 PrivilegesRequired=lowest — 사용자 폴더에 설치하므로 관리자 불필요.
# 경로는 이 파일 위치(SPECPATH) 기준 — 특정 PC 폴더에 묶지 않는다.
import os

ROOT = SPECPATH
APP = os.path.join(ROOT, "app")
ICON = os.path.join(ROOT, "assets", "icon.ico")
VERFILE = os.path.join(ROOT, "build", "file_version.txt")

a = Analysis(
    [os.path.join(APP, "schedule_timer.py")],
    pathex=[APP],
    binaries=[],
    datas=[(ICON, "assets")],
    hiddenimports=["memo", "dialogs", "collapse", "resize", "updater", "ime_fix", "dday", "neis", "comci", "alrimi"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 용량 절감용 제외 목록 (앱 코드에서 쓰지 않는 것만 — 실행 경로 실측 확인)
    excludes=['ssl', '_ssl', 'lzma', '_lzma', 'bz2', '_bz2', 'tarfile', 'gzip', 'hashlib', '_hashlib',
              'decimal', '_decimal', 'shutil', 'tempfile', 'webbrowser', 'csv', 'zipfile', 'inspect',
              'traceback', 'dataclasses', 'http', 'email', 'urllib.request', 'xml', 'pydoc', 'unittest',
              'logging', 'multiprocessing', 'concurrent', 'sqlite3', 'lib2to3', 'compression.zstd'],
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
    name="SSTW",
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
    version=VERFILE,
    uac_admin=False,        # ← 관리자 권한 요구하지 않음 (학교 PC 필수)
    icon=[ICON],
)
