@echo off
rem Project PS5: double-click this file to open the menu.
rem To put it on your desktop: right-click it, Show more options, Send to, Desktop (create shortcut).
title Project PS5
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Project PS5 isn't set up on this laptop yet: the .venv folder is missing.
  echo Follow step 1 of the README's beginner section, then double-click PS5.bat again.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" manage.py menu
if errorlevel 1 pause
