@echo off
chcp 65001 >nul
cd /d %~dp0
where python >nul 2>nul && python batch_media.py %* || py batch_media.py %*
pause
