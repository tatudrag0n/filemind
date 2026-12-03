@echo off
rem FileMind CLI launcher for Windows.
rem Usage: filemind.cmd plan --ai always   /   filemind.cmd models
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python -m filemind %*
endlocal
