@echo off
where.exe py.exe >nul 2>&1
if errorlevel 1 goto python
py -3 "%~dp0t3node.py" t3listen %*
exit /b %ERRORLEVEL%
:python
python "%~dp0t3node.py" t3listen %*
exit /b %ERRORLEVEL%
