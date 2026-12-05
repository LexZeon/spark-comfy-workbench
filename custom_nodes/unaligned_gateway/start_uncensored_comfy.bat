@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "COMFY_ROOT="
set "GATEWAY_PY="

rem Both delivered files must stay together. No weights or packages are installed.
if not exist "%~dp0__init__.py" goto missing_source
if not "%~1"=="" set "COMFY_ROOT=%~f1"
if defined COMFY_ROOT goto root_selected
if exist "%~dp0main.py" set "COMFY_ROOT=%~dp0"
if defined COMFY_ROOT goto root_selected
if exist "%~dp0ComfyUI\main.py" set "COMFY_ROOT=%~dp0ComfyUI"
if defined COMFY_ROOT goto root_selected
if exist "%~dp0..\..\main.py" set "COMFY_ROOT=%~dp0..\.."
if defined COMFY_ROOT goto root_selected
if exist "%LOCALAPPDATA%\Programs\SparkAI\ComfyUI\main.py" set "COMFY_ROOT=%LOCALAPPDATA%\Programs\SparkAI\ComfyUI"

:root_selected
if not defined COMFY_ROOT goto missing_root
if not exist "%COMFY_ROOT%\main.py" goto missing_root
if not exist "%COMFY_ROOT%\comfy\sd.py" goto missing_root
for %%I in ("%COMFY_ROOT%") do set "COMFY_ROOT=%%~fI"

if exist "%COMFY_ROOT%\..\envs\creative\Scripts\python.exe" set "GATEWAY_PY=%COMFY_ROOT%\..\envs\creative\Scripts\python.exe"
if defined GATEWAY_PY goto python_selected
if exist "%COMFY_ROOT%\..\python_embeded\python.exe" set "GATEWAY_PY=%COMFY_ROOT%\..\python_embeded\python.exe"
if defined GATEWAY_PY goto python_selected
if exist "%COMFY_ROOT%\.venv\Scripts\python.exe" set "GATEWAY_PY=%COMFY_ROOT%\.venv\Scripts\python.exe"
if defined GATEWAY_PY goto python_selected
if exist "%COMFY_ROOT%\venv\Scripts\python.exe" set "GATEWAY_PY=%COMFY_ROOT%\venv\Scripts\python.exe"
if defined GATEWAY_PY goto python_selected
for %%I in (python.exe) do set "GATEWAY_PY=%%~$PATH:I"

:python_selected
if not defined GATEWAY_PY goto missing_python
"%GATEWAY_PY%" -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 goto failed

rem Atomic code placement also creates custom_nodes\unaligned_gateway.
"%GATEWAY_PY%" "%~dp0__init__.py" --install "%COMFY_ROOT%"
if errorlevel 1 goto failed
set "GATEWAY_NODE=%COMFY_ROOT%\custom_nodes\unaligned_gateway\__init__.py"
if not exist "%COMFY_ROOT%\user\unaligned_gateway" mkdir "%COMFY_ROOT%\user\unaligned_gateway"
if errorlevel 1 goto failed

rem Observer has its own OS file lock. The companion PowerShell observer is
rem called below-normal by Python too. Historical passes never mean this new
rem patch has passed GPU validation; runtime-active requires its live endpoint.
start "" /b /belownormal "%GATEWAY_PY%" "%GATEWAY_NODE%" --observe "%COMFY_ROOT%" >>"%COMFY_ROOT%\user\unaligned_gateway\observer.jsonl" 2>&1
if errorlevel 1 goto failed
"%GATEWAY_PY%" "%GATEWAY_NODE%" --launch "%COMFY_ROOT%"
if errorlevel 1 goto failed
endlocal
exit /b 0

:missing_source
echo ERROR: The companion __init__.py is missing next to this batch file.
goto failed
:missing_root
echo ERROR: A ComfyUI root containing main.py and comfy\sd.py was not found.
goto failed
:missing_python
echo ERROR: The ComfyUI Python interpreter was not found.
:failed
echo ERROR: Gateway operation did not complete. No success or uncensoring is inferred.
pause
endlocal
exit /b 1
