@echo off
rem ============================================================
rem  SSTW (School Schedule Timer Widget) - 전체 빌드
rem  필요: Python 3.10+, pip, Inno Setup 6 (ISCC)
rem ============================================================
setlocal
cd /d "%~dp0"

echo [1/4] 아이콘 생성...
python app\make_icon.py
if errorlevel 1 goto :fail

echo [2/4] PyInstaller 설치 확인...
python -m pip install --quiet pyinstaller
if errorlevel 1 goto :fail

echo [3/4] exe 빌드...
python gen_ver.py build\file_version.txt
if errorlevel 1 goto :fail
python -m PyInstaller --noconfirm --onefile --windowed ^
    --icon "%~dp0assets\icon.ico" ^
    --version-file "%~dp0build\file_version.txt" ^
    --add-data "%~dp0assets\icon.ico;assets" ^
    --hidden-import memo --hidden-import collapse --hidden-import resize --hidden-import updater --hidden-import ime_fix --hidden-import dday --hidden-import neis --hidden-import comci --hidden-import alrimi ^
    --exclude-module ssl --exclude-module _ssl --exclude-module hashlib --exclude-module _hashlib ^
    --exclude-module unittest --exclude-module pydoc --exclude-module doctest ^
    --name SSTW ^
    --distpath dist --workpath build --specpath build ^
    app\schedule_timer.py
if errorlevel 1 goto :fail

echo [4/4] 설치 프로그램 빌드...
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo Inno Setup 6 를 찾을 수 없어요. https://jrsoftware.org/isdl.php 에서 설치해 주세요.
    goto :fail
)
"%ISCC%" installer.iss
if errorlevel 1 goto :fail

echo.
echo 완료: 상위 폴더(저장소 루트)\SSTW-설치.exe
exit /b 0

:fail
echo 빌드 실패.
exit /b 1
