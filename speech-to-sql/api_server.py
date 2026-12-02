"""
Flask API — speech_sql pipeline'ını HTTP üzerinden sunar.
Microsoft Edge Neural TTS entegreli (Stüdyo kalitesinde Türkçe Doğal Ses).
Çalıştır: python api_server.py
Arayüz:   http://localhost:5050
"""

import threading, os, sys, time, asyncio
from flask import Flask, request, jsonify, send_from_directory, send_file
from flask_cors import CORS
import edge_tts

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
import speech_sql as pipeline

app = Flask(__name__, static_folder=BASE_DIR)
CORS(app)

AUDIO_FILE = "/tmp/tacs_last_response.mp3"

# ── Durum ────────────────────────────────────────────────────────────────────
state = {
    "status":      "idle",
    "last_q":      "",
    "last_a":      "",     # görsel özet
    "last_tts":    "",     # sesli özet (kısa)
    "audio_ready": False,
    "audio_ts":    0,
    "last_sql":    "",
    "cols":        [],
    "rows":        [],
    "row_count":   0,
    "error":       None,
    "voice":       "tr-TR-AhmetNeural",  # 'tr-TR-AhmetNeural' veya 'tr-TR-EmelNeural'
}
lock = threading.Lock()

def set_state(**kw):
    with lock:
        state.update(kw)

async def synthesize_neural_speech(text: str, voice: str):
    """Edge Neural TTS ile ultra-doğal Türkçe MP3 üretir."""
    if not text:
        return
    comm = edge_tts.Communicate(text, voice)
    await comm.save(AUDIO_FILE)

# ── Rotalar ──────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "ui.html")

@app.route("/favicon.ico")
def favicon():
    return "", 204

@app.route("/status")
def get_status():
    with lock:
        return jsonify(dict(state))

@app.route("/set_voice", methods=["POST"])
def set_voice():
    data = request.get_json(force=True) or {}
    v = data.get("voice", "tr-TR-AhmetNeural")
    set_state(voice=v)
    return jsonify({"ok": True, "voice": v})

@app.route("/tts_audio")
def tts_audio():
    if os.path.exists(AUDIO_FILE):
        return send_file(AUDIO_FILE, mimetype="audio/mpeg", as_attachment=False)
    return "No audio", 404

@app.route("/ask", methods=["POST"])
def ask():
    data     = request.get_json(force=True)
    question = (data.get("question") or "").strip()
    if not question:
        return jsonify({"error": "Soru boş olamaz"}), 400

    def run():
        set_state(status="thinking", last_q=question,
                  last_a="", last_tts="", last_sql="",
                  audio_ready=False,
                  cols=[], rows=[], row_count=0, error=None)

        # SQL üretildiğinde canlı güncelle
        original_t2s = pipeline.text_to_sql
        def patched_t2s(q, error_hint=""):
            sql = original_t2s(q, error_hint)
            set_state(last_sql=sql)
            return sql
        pipeline.text_to_sql = patched_t2s

        try:
            result = pipeline.run_pipeline(question, speak=False)
        except Exception as e:
            result = {"error": str(e), "answer": f"Hata: {e}",
                      "tts": "Bir hata oluştu.", "cols": [], "rows": [],
                      "sql": "", "row_count": 0}
        finally:
            pipeline.text_to_sql = original_t2s

        if isinstance(result, dict):
            tts_text = result.get("tts", "")
            ans_text = result.get("answer", "")
            
            # Doğal Türkçe Neural Ses Üret (Edge-TTS)
            voice_choice = state.get("voice", "tr-TR-AhmetNeural")
            audio_ok = False
            if tts_text:
                try:
                    asyncio.run(synthesize_neural_speech(tts_text, voice_choice))
                    audio_ok = True
                except Exception as ex:
                    print("Edge-TTS hatası:", ex)

            set_state(
                status="idle",
                last_a=ans_text,
                last_tts=tts_text,
                audio_ready=audio_ok,
                audio_ts=int(time.time() * 1000),
                cols=result.get("cols", []),
                rows=result.get("rows", []),
                row_count=result.get("row_count", 0),
                error=result.get("error"),
            )
        else:
            set_state(status="idle", last_a=str(result), last_tts=str(result),
                      audio_ready=False, cols=[], rows=[], row_count=0)

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"ok": True})

if __name__ == "__main__":
    print("🚀 API sunucusu: http://localhost:5050")
    app.run(host="0.0.0.0", port=5050, debug=False, threaded=True)
