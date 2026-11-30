@echo off
REM Builds MyiMathsAI as a Windows app.   Usage:  build_exe.bat          (normal, no console window)
REM                                               build_exe.bat console  (shows a console - use this to see errors)
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
  echo Create the virtual environment first - see README step 1.
  pause & exit /b 1
)
call .venv\Scripts\activate.bat

pip install pyinstaller || (pause & exit /b 1)

set MODE=--windowed
if /I "%1"=="console" set MODE=

pyinstaller --noconfirm --clean --name MyiMathsAI %MODE% ^
  --collect-all customtkinter --collect-all playwright ^
  --collect-all sympy --collect-all mpmath ^
  --hidden-import anthropic ^
  main.py || (echo BUILD FAILED & pause & exit /b 1)

REM Editable files live NEXT TO the exe
xcopy /E /I /Y config dist\MyiMathsAI\config >nul
if not exist dist\MyiMathsAI\.env copy .env dist\MyiMathsAI\.env >nul 2>&1
if not exist dist\MyiMathsAI\.env copy .env.example dist\MyiMathsAI\.env >nul

echo.
echo DONE.  Your app is in:  dist\MyiMathsAI\MyiMathsAI.exe
echo Keep the whole MyiMathsAI folder together. Edit dist\MyiMathsAI\.env for your API key.
pause
