@echo off
cd /d "%~dp0.."
call .venv\Scripts\activate
python scripts\crawl_reviews_store.py --domain pecron.com --max-pages 20
pause
