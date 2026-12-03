@echo off
rem Open the FileMind dashboard (http://127.0.0.1:8765)
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python -m filemind serve --open %*
endlocal
