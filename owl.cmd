@echo off
REM Atajo para Windows: "owl generate" ejecuta tasks.ps1 sin pelear con la ExecutionPolicy.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tasks.ps1" %*
