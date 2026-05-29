@echo off
title VALORANT Dashboard v3.4.0_Beta
cd /d "%~dp0"
echo Starting VALORANT Dashboard v3.4.0_Beta...
if not exist .venv (
  py -m venv .venv
)
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
streamlit run app.py
pause
