"""
Speech-to-SQL Pipeline  —  Araç Takip Sistemi
==============================================
Akış:
  🎤 Ses  →  STT (faster-whisper)
         →  Text-to-SQL (Ollama qwen3:8b, think=False)
         →  SQL Doğrulama
         →  SQLite (salt-okunur)
         →  Özetleme (Ollama qwen3:8b, think=False)
         →  TTS (edge-tts)  →  🔊 Ses

Çalıştır (metin modunda):
    python speech_sql.py --mode text

Çalıştır (ses modunda):
    python speech_sql.py --mode voice
"""

import argparse
import asyncio
import math
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time

# ─── Ses kaydı (sadece voice modunda import edilir) ───
_AUDIO_AVAILABLE = False

# ─── Ayarlar ─────────────────────────────────────────────────────────────────
BASE_DIR         = os.path.dirname(os.path.abspath(__file__))
DB_PATH          = os.path.join(BASE_DIR, "vehicles.db")
CODER_MODEL      = "qwen3:8b"          # Text-to-SQL (Ollama, think=False)
SUMMARY_MODEL    = "qwen3:8b"          # Özetleme (Ollama, think=False)
TTS_VOICE        = "tr-TR-EmelNeural"  # edge-tts Türkçe sesi
RECORD_SECONDS   = 6                 # Mikrofon kayıt süresi
SAMPLE_RATE      = 16000
STT_MODEL_SIZE   = "small"           # faster-whisper model: tiny/base/small/medium
STT_CONFIDENCE   = 0.60              # Minimum ortalama log-prob eşiği

# ─── DB Schema (prompt'a eklenir) ─────────────────────────────────────────────
def load_db_schema() -> str:
    """DB'den sabit değerleri ve örnek satırları çekerek dinamik DB_SCHEMA metnini üretir."""
    types, depots, resources = [], [], []
    sample_rows_str = ""
    if os.path.exists(DB_PATH):
        try:
            uri = f"file:{DB_PATH}?mode=ro"
            con = sqlite3.connect(uri, uri=True)
            cur = con.cursor()
            types = [r[0] for r in cur.execute("SELECT DISTINCT type FROM vehicles WHERE type IS NOT NULL ORDER BY type")]
            depots = [r[0] for r in cur.execute("SELECT DISTINCT name FROM depots WHERE name IS NOT NULL ORDER BY name")]
            resources = [r[0] for r in cur.execute("SELECT DISTINCT resource FROM depot_inventory WHERE resource IS NOT NULL ORDER BY resource")]

            cur.execute("SELECT * FROM vehicle_status LIMIT 3")
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            sample_lines = [" | ".join(cols)]
            for r in rows:
                sample_lines.append(" | ".join(str(val) for val in r))
            sample_rows_str = "\n".join(sample_lines)
            con.close()
        except Exception:
            pass

    types_repr = ", ".join(f"'{t}'" for t in types) if types else "'Keşif', 'Lojistik', 'Tank', 'Zırhlı'"
    depots_repr = ", ".join(f"'{d}'" for d in depots) if depots else "'Depo-A (Merkez)', 'Depo-B (Kuzey)', 'Depo-C (Doğu)'"
    resources_repr = ", ".join(f"'{res}'" for res in resources) if resources else "'mühimmat', 'yakıt'"

    return f"""TABLOLAR VE GÖRÜNÜM:
  vehicles(id, name, type, fuel_l, consumption_lph, ammo_pct, lat, lon, updated_at)
  depots(id, name, lat, lon)
  depot_inventory(id, depot_id, resource, quantity, unit)
  decisions_log(id, vehicle_id, depot_id, resource, amount, actions, reason, created_at)
  vehicle_status(id, name, type, fuel_l, consumption_lph, ammo_pct, lat, lon, updated_at,
                 hours_left,    -- yakıtın yeteceği saat: fuel_l / consumption_lph
                 is_critical)   -- 1 ise hours_left<2 VEYA ammo_pct<20

SÜTUN ANLAMLARI VE BİRİMLERİ:
  - fuel_l: Litre (mevcut yakıt miktarı)
  - consumption_lph: Litre/saat (yakıt tüketim hızı)
  - ammo_pct: 0-100 (mühimmat yüzdesi)
  - hours_left: Yakıtın yeteceği saat (kalan hareket süresi)
  - depot_inventory.quantity: Miktar sayısal değeri (örn: 5000, 800)
  - depot_inventory.unit: Metinsel birim adı ('litre', 'adet')
  - decisions_log.actions: Komutan karar tipi ('approved'=onaylandı, 'rejected'=reddedildi, 'reverted'=geri alındı)
  - decisions_log.amount: Karar verilen yakıt (litre) veya mühimmat (adet) miktarı

VERİTABANINDAKİ SABİT DEĞERLER (TAM EŞLEŞTİRME YAPIN):
  - vehicles.type: [{types_repr}]
  - depots.name: [{depots_repr}]
  - depot_inventory.resource: [{resources_repr}]
  - decisions_log.actions: ['approved', 'rejected', 'reverted']

ÖRNEK SATIRLAR (vehicle_status LIMIT 3):
{sample_rows_str}

KURALLAR:
  1. Asla sütun uydurma, yalnızca şemada belirtilen sütunları kullan.
  2. Araçlarla ilgili tüm sorularda doğrudan vehicle_status görünümünü kullan.
  3. "Kritik" veya "acil" durumdaki araçlar sorulduğunda: is_critical = 1 filtresi uygula.
  4. "X saatten az yakıt" veya "X saatten az süre" sorulduğunda: hours_left < X filtresi uygula (kesinlikle is_critical KULLANMA).
  5. "Mühimmatı %X altında" sorulduğunda: ammo_pct < X filtresi uygula.
  6. "Yakıtı az / yakıt miktarı" ifadelerinde doğrudan fuel_l sütununu kullan.
  7. Araç ve depo adlarını tam eşleştir.
  8. SELECT * kullanma! Araç sorularında 'name' sütunu mutlaka gelsin.
  9. "En az / en çok N" sorgularında: ORDER BY ... ASC/DESC LIMIT N kalıbını kullan.
 10. Mesafe için sadece dist_km(lat1, lon1, lat2, lon2) kullan.
 11. Şema dışındaki veya veritabanıyla cevaplanamayacak sorularda: SELECT 'Bu soru veritabanıyla cevaplanamaz' AS mesaj; üret.
 12. depot_inventory tablosunda miktar sadece 'quantity' sütunundadır; 'unit' metinsel birimdir ('litre', 'adet'), asla miktar ile birimi çarpma (örn: SUM(quantity) kullan).
 13. SQL yazım sırasına KESİNLİKLE uy: SELECT ... FROM ... JOIN/CROSS JOIN ... WHERE ... GROUP BY ... ORDER BY ... LIMIT ... (WHERE asla ORDER BY veya LIMIT'ten sonra gelmez!). JOIN/CROSS JOIN varsa tüm sütunlarda tablo takma adı kullan (v.name, v.lat, v.lon, dep.name, dep.lat, dep.lon)."""

DB_SCHEMA = load_db_schema()

FEW_SHOT = """
ÖRNEKLER (soru → SQL):
  Kritik araçları göster →
      SELECT name, type, hours_left, ammo_pct FROM vehicle_status WHERE is_critical = 1;

  Yakıtı en az olan 3 araç →
      SELECT name, fuel_l FROM vehicle_status ORDER BY fuel_l ASC LIMIT 3;

  3 saatten az yakıtı olan araçlar →
      SELECT name, type, hours_left FROM vehicle_status WHERE hours_left < 3;

  Mühimmatı %20 altında olan araçlar →
      SELECT name, type, ammo_pct FROM vehicle_status WHERE ammo_pct < 20;

  Tank tipi araçların durumu →
      SELECT name, fuel_l, ammo_pct, hours_left FROM vehicle_status WHERE type = 'Tank';

  Toplam yakıt miktarı nedir →
      SELECT SUM(fuel_l) AS toplam_yakit FROM vehicle_status;

  Araç tiplerine göre araç sayısı →
      SELECT type, COUNT(*) AS arac_sayisi FROM vehicle_status GROUP BY type;

  Depo-A (Merkez) deposundaki stoklar →
      SELECT d.name, di.resource, di.quantity, di.unit
        FROM depot_inventory di JOIN depots d ON di.depot_id = d.id
       WHERE d.name = 'Depo-A (Merkez)';

  Depolardaki toplam mühimmat stokları →
      SELECT d.name, di.quantity, di.unit
        FROM depot_inventory di JOIN depots d ON di.depot_id = d.id
       WHERE di.resource = 'mühimmat';

  Araç-005'in durumu nedir ve en yakın deposu hangisidir →
      SELECT v.name, v.type, v.fuel_l, v.ammo_pct, v.hours_left,
             dep.name AS en_yakin_depo, dist_km(v.lat, v.lon, dep.lat, dep.lon) AS mesafe_km
        FROM vehicle_status v
       CROSS JOIN depots dep
       WHERE v.name = 'Araç-005'
       ORDER BY mesafe_km ASC
       LIMIT 1;

  Depo-A (Merkez) deposuna en yakın araç hangisidir →
      SELECT v.name, v.type, dist_km(v.lat, v.lon, dep.lat, dep.lon) AS mesafe_km
        FROM vehicle_status v
       CROSS JOIN depots dep
       WHERE dep.name = 'Depo-A (Merkez)'
       ORDER BY mesafe_km ASC
       LIMIT 1;

  Her araca en yakın depo →
      WITH ranked AS (
        SELECT v.name AS arac, dep.name AS depo,
               dist_km(v.lat, v.lon, dep.lat, dep.lon) AS mesafe_km,
               ROW_NUMBER() OVER (PARTITION BY v.id ORDER BY dist_km(v.lat, v.lon, dep.lat, dep.lon)) AS rn
          FROM vehicle_status v
         CROSS JOIN depots dep
      )
      SELECT arac, depo, mesafe_km FROM ranked WHERE rn = 1;

  Son verilen 5 karar nedir →
      SELECT v.name AS arac, d.name AS depo, dl.resource, dl.amount, dl.actions, dl.reason, dl.created_at
        FROM decisions_log dl
        JOIN vehicles v ON dl.vehicle_id = v.id
        JOIN depots d ON dl.depot_id = d.id
       ORDER BY dl.created_at DESC, dl.id DESC
       LIMIT 5;

  Onaylanan ikmaller hangileri →
      SELECT v.name AS arac, d.name AS depo, dl.resource, dl.amount, dl.created_at
        FROM decisions_log dl
        JOIN vehicles v ON dl.vehicle_id = v.id
        JOIN depots d ON dl.depot_id = d.id
       WHERE dl.actions = 'approved'
       ORDER BY dl.created_at DESC, dl.id DESC;

  Bugün hava nasıl →
      SELECT 'Bu soru veritabanıyla cevaplanamaz' AS mesaj;
"""

# ─────────────────────────────────────────────────────────────────────────────
# 1. STT – Faster-Whisper
# ─────────────────────────────────────────────────────────────────────────────

def record_audio() -> str:
    """Mikrofon kaydeder, geçici WAV dosyası döner."""
    import numpy as np
    import sounddevice as sd
    from scipy.io.wavfile import write as wav_write

    print(f"🎙️  Konuşun... ({RECORD_SECONDS}s)")
    audio = sd.rec(int(RECORD_SECONDS * SAMPLE_RATE),
                   samplerate=SAMPLE_RATE, channels=1, dtype="int16")
    sd.wait()
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    wav_write(tmp.name, SAMPLE_RATE, audio)
    return tmp.name


def transcribe(wav_path: str) -> tuple[str, float]:
    """
    Returns (transcript, avg_logprob).
    avg_logprob > STT_CONFIDENCE ise güvenilir kabul edilir.
    """
    from faster_whisper import WhisperModel
    # Apple Silicon: MPS ~2x hız; yoksa CPU'ya düşer
    try:
        model = WhisperModel(STT_MODEL_SIZE, device="mps", compute_type="float16")
    except Exception:
        model = WhisperModel(STT_MODEL_SIZE, device="cpu", compute_type="int8")
    segments, info = model.transcribe(wav_path, language="tr")
    texts, probs = [], []
    for seg in segments:
        texts.append(seg.text.strip())
        probs.append(seg.avg_logprob)
    transcript = " ".join(texts).strip()
    avg_prob   = sum(probs) / len(probs) if probs else -99.0
    return transcript, avg_prob


def stt_step() -> str | None:
    """
    Ses kaydeder ve metne çevirir.
    Güven düşükse None döner (kullanıcıya tekrar sorar).
    """
    wav = record_audio()
    try:
        text, conf = transcribe(wav)
        print(f"📝 STT  : {text!r}  (güven={conf:.2f})")
        if conf < STT_CONFIDENCE:
            print("⚠️  Güven düşük — lütfen tekrar konuşun.")
            return None
        return text
    finally:
        os.unlink(wav)

# ─────────────────────────────────────────────────────────────────────────────
# 2. Text-to-SQL
# ─────────────────────────────────────────────────────────────────────────────

TEXT_TO_SQL_PROMPT = textwrap.dedent("""\
Sen bir Text-to-SQL asistanısın. Yalnızca ve yalnızca tek bir SQLite SELECT ifadesi üret.
Hiçbir açıklama, yorum satırı, markdown bloğu veya ek metin ekleme.
Çıktın sadece SQL satırı olmalıdır.

{schema}

{few_shot}

Kullanıcı sorusu: {question}
SQL:""")


def text_to_sql(question: str, error_hint: str = "") -> str:
    """Ollama ile Türkçe soruyu SQL'e çevirir."""
    import ollama

    hint = f"\n[Önceki hata: {error_hint}]" if error_hint else ""
    prompt = TEXT_TO_SQL_PROMPT.format(
        schema=DB_SCHEMA,
        few_shot=FEW_SHOT,
        question=question + hint,
    )
    generate_kwargs = {
        "model": CODER_MODEL,
        "prompt": prompt,
        "options": {"temperature": 0, "num_predict": 300},
    }
    if "qwen3" in CODER_MODEL.lower():
        generate_kwargs["think"] = False

    resp = ollama.generate(**generate_kwargs)
    raw  = resp["response"].strip()

    # qwen3 "thinking" bloğunu temizle (<think>...</think>)
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()

    # Kod bloğu varsa içini çıkar
    raw = re.sub(r"```(?:sql)?", "", raw, flags=re.IGNORECASE).strip()
    raw = raw.strip("`").strip()

    # SELECT veya WITH ifadesinin başladığı noktayı bul
    m = re.search(r"\b(SELECT|WITH)\b", raw, re.IGNORECASE)
    if m:
        raw = raw[m.start():]

    # İlk noktalı virgüle kadar al
    if ";" in raw:
        sql = raw.split(";")[0].strip() + ";"
    else:
        sql = raw.strip() + ";"
    return sql

# ─────────────────────────────────────────────────────────────────────────────
# 3. SQL Doğrulama
# ─────────────────────────────────────────────────────────────────────────────

BLOCKED = re.compile(
    r"\b(DROP|DELETE|UPDATE|INSERT|REPLACE|ALTER|CREATE|ATTACH|DETACH"
    r"|PRAGMA|VACUUM|REINDEX|ANALYZE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)
SELECT_ONLY = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)


def validate_sql(sql: str) -> tuple[bool, str]:
    """(geçerli_mi, hata_mesajı)"""
    if not SELECT_ONLY.match(sql):
        return False, "Yalnızca SELECT sorgularına izin verilir."
    if BLOCKED.search(sql):
        return False, "Tehlikeli anahtar kelime tespit edildi."
    return True, ""

# ─────────────────────────────────────────────────────────────────────────────
# 4. SQLite (salt-okunur) & Mesafe Fonksiyonu
# ─────────────────────────────────────────────────────────────────────────────

def haversine_km(lat1, lon1, lat2, lon2) -> float | None:
    """Haversine formülü ile iki koordinat arası mesafe (km)."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    try:
        lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
    except (ValueError, TypeError):
        return None
    R = 6371.0  # km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(R * c, 2)


def run_query(sql: str) -> tuple[list, list]:
    """
    Returns (columns, rows).
    Hata olursa sqlite3.OperationalError fırlatır.
    """
    uri = f"file:{DB_PATH}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=5.0)
    con.create_function("dist_km", 4, haversine_km)
    con.row_factory = sqlite3.Row
    try:
        cur = con.execute(sql)
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description] if cur.description else []
        return cols, [dict(r) for r in rows]
    finally:
        con.close()

# ─────────────────────────────────────────────────────────────────────────────
# 5. Özetleme
# ─────────────────────────────────────────────────────────────────────────────

SUMMARY_PROMPT = textwrap.dedent("""\
Kullanıcı sorusu: {question}

Sorgu sonucu:
{data}

Yukarıdaki verileri kullanarak kullanıcının sorusunu 1-2 kısa, net ve doğru Türkçe cümleyle yanıtla.
Soru ve veri ne hakkındaysa (depo, mühimmat, yakıt, araç vb.) SADECE onunla ilgili bilgi ver.
Konu araç değilse araçlardan bahsetme. Verilmeyen bilgileri asla uydurma.
""")

# Kısa sesli özet — sesli asistan için tek cümle
TTS_SUMMARY_PROMPT = textwrap.dedent("""\
Kullanıcı sorusu: {question}
Cevap bilgisi:
{answer}

Yukarıdaki cevabı sesli asistana uygun, akıcı, net ve TEK bir Türkçe seslendirme cümlesine dönüştür.
KURALLAR:
1. Soru ne hakkındaysa (depo, yakıt, mühimmat, stok, araç vb.) sadece onun hakkında konuş.
2. Soru araçlarla ilgili değilse ASLA "araç" kelimesini kullanma.
3. Sadece seslendirilecek tek cümleyi yaz, tırnak işareti, başlık veya ek açıklama ekleme.
""")


def summarize(question: str, cols: list, rows: list) -> str:
    """LLM ile satırları Türkçe cümleye dönüştürür."""
    import ollama

    if not rows:
        return "Sorguya uygun kayıt bulunamadı."

    # Cevaplanamayan soru kontrolü
    if any("Bu soru veritabanıyla cevaplanamaz" in str(v) for r in rows for v in r.values()):
        return "Bu soru veritabanındaki bilgilerle cevaplanamaz."

    # Tablo formatı
    header = " | ".join(cols)
    lines  = [header, "-" * len(header)]
    for r in rows[:30]:                      # max 30 satır gönder
        lines.append(" | ".join(str(r[c]) for c in cols))
    data_text = "\n".join(lines)

    prompt = SUMMARY_PROMPT.format(question=question, data=data_text)
    generate_kwargs = {
        "model": SUMMARY_MODEL,
        "prompt": prompt,
        "options": {"temperature": 0, "num_predict": 200},
    }
    if "qwen3" in SUMMARY_MODEL.lower():
        generate_kwargs["think"] = False

    resp   = ollama.generate(**generate_kwargs)
    result = resp["response"].strip()
    result = re.sub(r"<think>.*?</think>", "", result, flags=re.DOTALL).strip()
    return result


def tts_summarize(question: str, cols_or_count=None, rows: list = None, answer: str = "") -> str:
    """Sesli okuma için tek cümle özet — verileri tek tek saymaz."""
    import ollama

    # Satır yoksa
    if isinstance(cols_or_count, int) and cols_or_count == 0:
        return "Sorguya uygun kayıt bulunamadı."
    if rows is not None and len(rows) == 0:
        return "Sorguya uygun kayıt bulunamadı."

    # Cevaplanamayan soru kontrolü
    if rows is not None and any("Bu soru veritabanıyla cevaplanamaz" in str(v) for r in rows for v in r.values()):
        return "Bu soru veritabanındaki bilgilerle cevaplanamaz."
    if "Bu soru veritabanıyla cevaplanamaz" in answer:
        return "Bu soru veritabanındaki bilgilerle cevaplanamaz."

    # Görsel özet zaten kısa, tek satırlı ve temizse doğrudan kullan
    clean_ans = answer.strip().strip(' \n\r\t"\'“”`')
    if clean_ans and len(clean_ans) <= 120 and "\n" not in clean_ans and not clean_ans.startswith(("-", "*", "•")):
        return clean_ans

    # Uzun veya maddeli cevaplar için seslendirme cümlesi üret
    context_text = answer if answer else ""
    if not context_text and rows is not None and isinstance(cols_or_count, list):
        header = " | ".join(cols_or_count)
        lines = [header]
        for r in rows[:10]:
            lines.append(" | ".join(str(r.get(c, "")) for c in cols_or_count))
        context_text = "\n".join(lines)

    if not context_text:
        return "Sorgu tamamlandı."

    prompt = TTS_SUMMARY_PROMPT.format(question=question, answer=context_text)
    generate_kwargs = {
        "model": SUMMARY_MODEL,
        "prompt": prompt,
        "options": {"temperature": 0, "num_predict": 100},
    }
    if "qwen3" in SUMMARY_MODEL.lower():
        generate_kwargs["think"] = False

    resp   = ollama.generate(**generate_kwargs)
    result = resp["response"].strip()
    result = re.sub(r"<think>.*?</think>", "", result, flags=re.DOTALL).strip()

    # Sadece ilk cümleyi al
    for sep in [".", "!", "?"]:
        idx = result.find(sep)
        if idx != -1:
            result = result[:idx+1]
            break
    result = result.strip(' \n\r\t"\'“”`')
    return result

# ─────────────────────────────────────────────────────────────────────────────
# 6. TTS – edge-tts (async)
# ─────────────────────────────────────────────────────────────────────────────

async def _tts_play(text: str):
    """edge-tts ile sentezler, afplay/ffplay ile çalar."""
    import edge_tts
    tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
    tmp.close()
    comm = edge_tts.Communicate(text, TTS_VOICE)
    await comm.save(tmp.name)

    # macOS: afplay  /  Linux: ffplay / mpg123
    player = "afplay" if sys.platform == "darwin" else "ffplay"
    args   = [player, tmp.name] if player == "afplay" else [player, "-nodisp", "-autoexit", tmp.name]
    subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.unlink(tmp.name)


def tts_speak(text: str):
    print(f"🔊 TTS  : {text}")
    asyncio.run(_tts_play(text))

# ─────────────────────────────────────────────────────────────────────────────
# Pipeline Orkestrasyonu
# ─────────────────────────────────────────────────────────────────────────────

DIVIDER = "─" * 60


def run_pipeline(question: str, speak: bool = False) -> dict:
    """
    Tam pipeline: soru → SQL → sorgu → özet → (TTS).
    Returns: {answer, tts, cols, rows, sql, row_count, error}
    """
    print(DIVIDER)
    print(f"❓ Soru : {question}")

    # ── Text-to-SQL (1 yeniden deneme hakkı) ──
    sql, error_hint = "", ""
    cols, rows = [], []

    for attempt in range(2):
        sql = text_to_sql(question, error_hint)
        print(f"🛠  SQL  [{attempt+1}]: {sql}")

        ok, reason = validate_sql(sql)
        if not ok:
            print(f"🚫 Doğrulama hatası: {reason}")
            msg = "Bu sorgu güvenlik kısıtlamaları nedeniyle çalıştırılamaz."
            if speak:
                tts_speak(msg)
            return {"error": msg, "answer": msg, "tts": msg, "cols": [], "rows": [], "sql": sql, "row_count": 0}

        # ── SQLite ──
        try:
            cols, rows = run_query(sql)
            break
        except sqlite3.OperationalError as e:
            error_hint = f"{e} | Hatalı SQL: {sql} (WHERE daima ORDER BY/LIMIT'ten önce gelir ve JOIN'de v./dep. öneki kullan)"
            print(f"⚠️  SQL hatası (deneme {attempt+1}): {e}")
            if attempt == 1:
                msg = f"Sorgu çalıştırılamadı: {error_hint}"
                if speak:
                    tts_speak(msg)
                return {"error": msg, "answer": msg, "tts": msg, "cols": [], "rows": [], "sql": sql, "row_count": 0}
    else:
        msg = "SQL üretilemedi."
        if speak:
            tts_speak(msg)
        return {"error": msg, "answer": msg, "tts": msg, "cols": [], "rows": [], "sql": sql, "row_count": 0}

    row_count = len(rows)
    print(f"📊 Satır sayısı: {row_count}")

    # ── Görsel özet (tablo başlığı için) ──
    t0     = time.time()
    answer = summarize(question, cols, rows)
    print(f"⏱  Özet süresi: {time.time()-t0:.1f}s")
    print(f"💬 Görsel özet: {answer}")

    # ── Sesli özet (kısa, verileri okumaz) ──
    t1       = time.time()
    tts_text = tts_summarize(question, cols, rows, answer)
    print(f"⏱  TTS özet: {time.time()-t1:.1f}s  → {tts_text}")

    # ── TTS (terminal modu) ──
    if speak:
        tts_speak(tts_text)

    print(DIVIDER)
    return {
        "answer":    answer,
        "tts":       tts_text,
        "cols":      cols,
        "rows":      rows[:100],   # max 100 satır UI'a
        "sql":       sql,
        "row_count": row_count,
        "error":     None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Mod: TEXT
# ─────────────────────────────────────────────────────────────────────────────

def text_loop(speak: bool = False):
    print("\n🖥️  Metin modu — 'q' ile çıkın, 'help' için yardım.\n")
    while True:
        try:
            q = input("❓ Sorunuz: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nÇıkılıyor...")
            break
        if not q:
            continue
        if q.lower() in ("q", "quit", "exit", "çık"):
            break
        if q.lower() == "help":
            print(HELP_TEXT)
            continue
        result = run_pipeline(q, speak=speak)
        if isinstance(result, dict):
            print(f"💬 {result.get('answer','')}")


# ─────────────────────────────────────────────────────────────────────────────
# Mod: VOICE
# ─────────────────────────────────────────────────────────────────────────────

def voice_loop(speak: bool = True):
    print("\n🎙️  Ses modu — Ctrl+C ile çıkın.\n")
    while True:
        try:
            input("↩️  Enter'a basın ve konuşmaya başlayın...")
            question = stt_step()
            if question is None:
                if speak:
                    tts_speak("Sizi anlayamadım, tekrar eder misiniz?")
                continue
            run_pipeline(question, speak=speak)
        except KeyboardInterrupt:
            print("\nÇıkılıyor...")
            break


# ─────────────────────────────────────────────────────────────────────────────
# Yardım
# ─────────────────────────────────────────────────────────────────────────────

HELP_TEXT = """
Örnek sorular:
  Kritik araçları göster
  Yakıtı en az olan 3 aracı listele
  Tank tipi araçların durumu nedir?
  Tüm depolardaki yakıt stoklarını göster
  Mühimmatı %20'nin altında olan araçlar hangileri?
  En fazla hareket süresi olan araç hangisi?
  Depo-A'da kaç litre yakıt var?
  Araç-005'in durumu nedir?
"""

# ─────────────────────────────────────────────────────────────────────────────
# Entry Point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Speech-to-SQL Araç Takip Sistemi")
    parser.add_argument(
        "--mode", choices=["text", "voice"], default="text",
        help="text: klavye girişi, voice: mikrofon (varsayılan: text)"
    )
    parser.add_argument(
        "--no-tts", action="store_true",
        help="TTS sesli yanıtı devre dışı bırak"
    )
    args = parser.parse_args()

    speak = not args.no_tts

    # DB kontrolü
    if not os.path.exists(DB_PATH):
        print(f"❌ Veritabanı bulunamadı: {DB_PATH}")
        print("   Önce çalıştırın: python setup_db.py")
        sys.exit(1)

    if args.mode == "voice":
        voice_loop(speak=speak)
    else:
        text_loop(speak=speak)
