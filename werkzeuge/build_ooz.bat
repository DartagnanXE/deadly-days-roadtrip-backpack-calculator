@echo off
rem Baut rechner\bin\ooz.dll aus rechner\ooz (GPLv3) mit den Visual Studio Build Tools (x64).
setlocal
set ROOT=%~dp0..
set VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set VS=%%i
if not defined VS (echo Visual Studio Build Tools nicht gefunden & exit /b 1)
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
if not exist "%ROOT%\rechner\bin" mkdir "%ROOT%\rechner\bin"
set OBJ=%TEMP%\ooz_obj
if not exist "%OBJ%" mkdir "%OBJ%"
cl /nologo /O2 /LD /MT /EHsc /DNDEBUG /Fo"%OBJ%\\" "%ROOT%\ooz\kraken_lib.cpp" "%ROOT%\ooz\lzna.cpp" "%ROOT%\ooz\bitknit.cpp" /link /OUT:"%ROOT%\rechner\bin\ooz.dll" /IMPLIB:"%OBJ%\ooz.lib" || exit /b 1
echo OK %ROOT%\rechner\bin\ooz.dll
