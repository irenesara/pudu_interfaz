@echo off
title Panel T300 sin ADB (deja esta ventana abierta)
cd /d "%~dp0"
python -c "import paho.mqtt" 2>nul || python -m pip install paho-mqtt
python panel_t300.py --broker 10.10.70.180 --puerto 1883 --usuario "" --clave "" --pagina "Panel T300 sin ADB.html"
pause
