#!/usr/bin/env python3
"""
app.py — SAVDES Geliştirici & Sistem Paneli
======================================
Çalıştır:
    python gelistirici-paneli/app.py
Arayüz:
    http://127.0.0.1:5055
"""

import os
import sys
from datetime import datetime
from flask import Flask, jsonify, render_template

PANEL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PANEL_DIR)

from config import PANEL_HOST, PANEL_PORT, SERVICES_BY_ID
from services.health import get_all_services_status, process_manager
from services.telemetry import get_fleet_telemetry

app = Flask(
    __name__,
    template_folder=os.path.join(PANEL_DIR, "templates"),
    static_folder=os.path.join(PANEL_DIR, "static"),
)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/favicon.ico")
def favicon():
    return "", 204


@app.route("/api/overview")
def api_overview():
    services = get_all_services_status()
    telemetry = get_fleet_telemetry()
    online_count = sum(1 for s in services if s["status"] == "online")
    return jsonify({
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "services": services,
        "online_count": online_count,
        "total_services": len(services),
        "telemetry": telemetry,
    })


@app.route("/api/services/<service_id>/start", methods=["POST"])
def api_service_start(service_id: str):
    if service_id not in SERVICES_BY_ID:
        return jsonify({"ok": False, "message": "Servis bulunamadı."}), 404
    ok, msg = process_manager.start(service_id)
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)


@app.route("/api/services/<service_id>/stop", methods=["POST"])
def api_service_stop(service_id: str):
    if service_id not in SERVICES_BY_ID:
        return jsonify({"ok": False, "message": "Servis bulunamadı."}), 404
    ok, msg = process_manager.stop(service_id)
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)


@app.route("/api/services/<service_id>/logs")
def api_service_logs(service_id: str):
    if service_id not in SERVICES_BY_ID:
        return jsonify({"ok": False, "logs": []}), 404
    return jsonify({
        "ok": True,
        "service_id": service_id,
        "running": process_manager.is_running(service_id),
        "logs": process_manager.get_logs(service_id),
    })


if __name__ == "__main__":
    print(f"🛠️  SAVDES Geliştirici Paneli: http://{PANEL_HOST}:{PANEL_PORT}")
    app.run(host=PANEL_HOST, port=PANEL_PORT, debug=False, threaded=True)
