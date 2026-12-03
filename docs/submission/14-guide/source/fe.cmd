@echo off
rem Runs one npm command in the clean clone's frontend, with Node 24 first on PATH.
set PATH=C:\mtv\node24;%PATH%
cd /d C:\mtv\docwork\14-guide\clean\frontend
call npm %*
exit /b %ERRORLEVEL%
