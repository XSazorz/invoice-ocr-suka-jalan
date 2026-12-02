@echo off
cd /d "%~dp0"
rem Pakai interpreter yang memiliki PaddleOCR. Ubah WEB_PYTHON bila perlu, contoh:
rem   set WEB_PYTHON=C:\Python311\python.exe
if "%WEB_PYTHON%"=="" set WEB_PYTHON=python
echo Menjalankan website di http://127.0.0.1:8000  (tekan Ctrl+C untuk berhenti)
"%WEB_PYTHON%" -m uvicorn web.app:app --host 127.0.0.1 --port 8000
echo.
pause
