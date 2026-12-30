@echo off
rem One-command build: packages Leaf.exe and smoke-tests it. Options: -Test, -NoSmoke.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build.ps1" %*
exit /b %errorlevel%
