#!/usr/bin/env python3
"""
app.py — SAVDES Komuta Ekranı (Son Kullanıcı / Komutan Arayüzü)
===============================================================
- Canlı saha haritası (vehicles.db gerçek koordinatları + Haversine)
- Otomatik kritik ikmal öneri motoru (Onayla / Reddet)
- Kafka canlı telemetri akışı (varsa bağlanır, yoksa DB ile kesintisiz çalışır)
- Entegre Speech-to-SQL (qwen3:8b think=False + Edge Neural TTS)

Çalıştır:
    python komuta-ekrani/app.py
Arayüz:
    http://localhost:5080
"""

import asyncio
import os
import sys
import threading
import time
from flask import Flask, jsonify, render_template, request, send_file

KOMUTA_DIR = os.path.dirname(os.path.abspath(__file__))
SAVDES_ROOT = os.path.dirname(KOMUTA_DIR)
SPEECH_DIR = os.path.join(SAVDES_ROOT, "speech-to-sql")

sys.path.insert(0, KOMUTA_DIR)
sys.path.insert(0, SPEECH_DIR)

import edge_tts
import speech_sql as pipeline
from services.kafka_feed import live_feed
from services.tactical import tactical_engine

HOST = "127.0.0.1"
PORT = 5080
AUDIO_FILE = "/tmp/savdes_komuta_tts.mp3"

app = Flask(
    __name__,
    template_folder=os.path.join(KOMUTA_DIR, "templates"),
    static_folder=os.path.join(KOMUTA_DIR, "static"),
)

# ── AI Sorgu Durumu ──────────────────────────────────────────────────────────
ai_lock = threading.Lock()
ai_state = {
    "status": "idle",      # idle | thinking
    "question": "",
    "answer": "",
    "tts": "",
    "sql": "",
    "cols": [],
    "rows": [],
    "row_count": 0,
    "error": None,
    "audio_ready": False,
    "audio_ts": 0,
    "voice": "tr-TR-AhmetNeural",
}


def _set_ai(**kw):
    with ai_lock:
        ai_state.update(kw)


async def _synthesize_tts(text: str, voice: str):
    if not text:
        return
    comm = edge_tts.Communicate(text, voice)
    await comm.save(AUDIO_FILE)


# Başlangıç olaylarını doldur ve Kafka dinleyicisini başlat
live_feed.seed_initial_events(tactical_engine.get_snapshot())
live_feed.start()


# ── Rotalar ──────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/favicon.ico")
def favicon():
    return "", 204


@app.route("/api/state")
def api_state():
    snap = tactical_engine.get_snapshot(live_overrides=live_feed.get_live_overrides())
    feed = live_feed.get_feed()
    return jsonify({
        **snap,
        "feed": feed,
    })


@app.route("/api/decisions/<decision_id>/<action>", methods=["POST"])
def api_decision_action(decision_id: str, action: str):
    if action not in ("approve", "reject", "pending"):
        return jsonify({"ok": False, "error": "Geçersiz işlem"}), 400

    # Onay veya geri alma öncesi bekleyen Kafka güncellemelerini DB'ye işle
    if action in ("approve", "pending"):
        live_feed.flush_to_db()

    status_map = {"approve": "approved", "reject": "rejected", "pending": "pending"}
    rec = tactical_engine.set_decision(
        decision_id,
        status_map[action],
        live_overrides=live_feed.get_live_overrides(),
    )
    if not rec:
        return jsonify({"ok": False, "error": "Öneri bulunamadı"}), 404

    if "new_fuel_l" in rec or "new_ammo_pct" in rec:
        live_feed.sync_vehicle_after_resupply(
            rec["vehicle_name"],
            fuel_l=rec.get("new_fuel_l"),
            ammo_pct=rec.get("new_ammo_pct"),
        )

    if action == "approve":
        unit_short = "L" if rec["resource"] == "yakıt" else "adet"
        kalan = rec.get("new_depot_stock")
        kalan_txt = f" · {rec['depot_short']} kalan: {int(kalan):,}".replace(",", ".") + f" {unit_short}" if kalan is not None else ""
        live_feed.push_event(
            f"İkmal onaylandı: {rec['vehicle_name']} ← {rec['depot_short']} ({rec['amount_text']}{kalan_txt})",
            level="ok",
            source="komuta",
        )
    elif action == "reject":
        live_feed.push_event(
            f"Öneri reddedildi: {rec['vehicle_name']} → {rec['depot_short']}",
            level="warn",
            source="komuta",
        )
    elif action == "pending" and rec.get("reverted"):
        live_feed.push_event(
            f"İkmal geri alındı: {rec['vehicle_name']} / {rec['depot_short']} stoğu iade edildi",
            level="info",
            source="komuta",
        )

    return jsonify({"ok": True, "decision": rec})


@app.route("/api/decisions/reset", methods=["POST"])
def api_decisions_reset():
    tactical_engine.reset_decisions()
    live_feed.push_event("İkmal önerileri sıfırlandı", level="info", source="komuta")
    return jsonify({"ok": True})


@app.route("/api/ask", methods=["POST"])
def api_ask():
    data = request.get_json(force=True) or {}
    question = (data.get("question") or "").strip()
    if not question:
        return jsonify({"ok": False, "error": "Soru boş olamaz"}), 400

    def _run():
        _set_ai(
            status="thinking",
            question=question,
            answer="",
            tts="",
            sql="",
            cols=[],
            rows=[],
            row_count=0,
            error=None,
            audio_ready=False,
        )
        try:
            # Bekleyen canlı Kafka güncellemelerini sorgudan hemen önce DB'ye yaz
            live_feed.flush_to_db()
            result = pipeline.run_pipeline(question, speak=False)
        except Exception as e:
            result = {
                "error": str(e),
                "answer": f"Sorgu işlenemedi: {e}",
                "tts": "Sorgu işlenirken bir hata oluştu.",
                "cols": [],
                "rows": [],
                "sql": "",
                "row_count": 0,
            }

        tts_text = result.get("tts", "")
        voice = ai_state.get("voice", "tr-TR-AhmetNeural")
        audio_ok = False
        if tts_text:
            try:
                asyncio.run(_synthesize_tts(tts_text, voice))
                audio_ok = True
            except Exception:
                audio_ok = False

        _set_ai(
            status="idle",
            answer=result.get("answer", ""),
            tts=tts_text,
            sql=result.get("sql", ""),
            cols=result.get("cols", []),
            rows=result.get("rows", []),
            row_count=result.get("row_count", 0),
            error=result.get("error"),
            audio_ready=audio_ok,
            audio_ts=int(time.time() * 1000),
        )

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/ask/status")
def api_ask_status():
    with ai_lock:
        return jsonify(dict(ai_state))


@app.route("/api/tts_audio")
def api_tts_audio():
    if os.path.exists(AUDIO_FILE):
        return send_file(AUDIO_FILE, mimetype="audio/mpeg", as_attachment=False)
    return "No audio", 404


if __name__ == "__main__":
    print(f"🎖️  SAVDES Komuta Ekranı: http://localhost:{PORT}")
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
