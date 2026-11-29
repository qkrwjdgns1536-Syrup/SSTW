@echo off
setlocal
set EXE=%LOCALAPPDATA%\Programs\SSTW\SSTW.exe
:wait
timeout /t 1 /nobreak >nul
tasklist /fi "imagename eq SSTW.exe" 2>nul | find /i "SSTW.exe" >nul
if not errorlevel 1 goto wait
del /f /q "%EXE%" >nul 2>&1
copy /y "%~dp0SSTW-setup.exe" "%TEMP%\SSTW-setup.exe" >nul
"%TEMP%\SSTW-setup.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /LOG="%TEMP%\iss291.log"
if exist "%EXE%" (start "" "%EXE%") else (cmd /C start "" "%~dp0SSTW-setup.exe")
del /f /q "%~dp0SSTW-setup.exe" >nul 2>&1
