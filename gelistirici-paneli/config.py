"""
config.py — SAVDES Geliştirici Paneli Merkezi Yapılandırması
========================================================
Yeni bir modül veya servis eklemek için SERVICES listesine
bir kayıt eklemeniz yeterlidir.
"""

import os
import sys

PANEL_DIR = os.path.dirname(os.path.abspath(__file__))
SAVDES_ROOT = os.path.dirname(PANEL_DIR)

# Proje sanal ortamı (yoksa aktif Python yorumlayıcısı)
_VENV_PY = os.path.join(SAVDES_ROOT, ".venv", "bin", "python")
PYTHON_BIN = _VENV_PY if os.path.exists(_VENV_PY) else sys.executable

# Veritabanı yolu (salt-okunur)
VEHICLES_DB = os.path.join(SAVDES_ROOT, "speech-to-sql", "vehicles.db")

# Geliştirici Paneli sunucu ayarları (yerel güvenlik için 127.0.0.1)
PANEL_HOST = "127.0.0.1"
PANEL_PORT = 5055

# ── SAVDES Servis ve Modül Kayıt Defteri ─────────────────────────────────────
# Yeni servis eklerken:
#   - id: benzersiz servis anahtarı
#   - check_type: "http" | "tcp" | "process" | "planned"
#   - command: geliştirici panelinden başlatılabilen Python/CLI komutu (opsiyonel)
SERVICES = [
    {
        "id": "komuta-ekrani",
        "name": "SAVDES Komuta Ekranı",
        "category": "Son Kullanıcı UI",
        "description": "Komutanlar için canlı saha haritası, ikmal kararları, Kafka akışı ve sesli AI ekranı.",
        "host": "127.0.0.1",
        "port": 5080,
        "check_type": "http",
        "health_url": "http://127.0.0.1:5080/api/state",
        "open_url": "http://localhost:5080",
        "manageable": True,
        "command": [PYTHON_BIN, "-u", os.path.join(SAVDES_ROOT, "komuta-ekrani", "app.py")],
        "cwd": os.path.join(SAVDES_ROOT, "komuta-ekrani"),
    },
    {
        "id": "speech-to-sql",
        "name": "Speech-to-SQL API",
        "category": "Yapay Zeka",
        "description": "Sesli ve yazılı Türkçe sorguları SQLite sorgusuna çeviren TACS arayüzü.",
        "host": "127.0.0.1",
        "port": 5050,
        "check_type": "http",
        "health_url": "http://127.0.0.1:5050/status",
        "open_url": "http://localhost:5050",
        "manageable": True,
        "command": [PYTHON_BIN, "-u", os.path.join(SAVDES_ROOT, "speech-to-sql", "api_server.py")],
        "cwd": os.path.join(SAVDES_ROOT, "speech-to-sql"),
    },
    {
        "id": "ollama",
        "name": "Ollama LLM Motoru",
        "category": "Yapay Zeka",
        "description": "Yerel qwen3:8b modeli ile çevrimdışı Text-to-SQL ve özetleme motoru.",
        "host": "127.0.0.1",
        "port": 11434,
        "check_type": "http",
        "health_url": "http://127.0.0.1:11434/api/tags",
        "open_url": None,
        "manageable": False,
        "command": None,
        "cwd": SAVDES_ROOT,
    },
    {
        "id": "kafka-broker",
        "name": "Kafka Broker (Docker)",
        "category": "Veri Akışı",
        "description": "Canlı araç telemetri mesajlarını saklayan ve dağıtan olay kuyruğu.",
        "host": "127.0.0.1",
        "port": 9092,
        "check_type": "tcp",
        "health_url": None,
        "open_url": None,
        "manageable": False,
        "command": None,
        "cwd": SAVDES_ROOT,
    },
    {
        "id": "kafka-consumer",
        "name": "Kafka Consumer (Grup A)",
        "category": "Veri Akışı",
        "description": "demo.yakit topic'ini dinler ve düşük yakıt uyarılarını izler.",
        "host": None,
        "port": None,
        "check_type": "process",
        "health_url": None,
        "open_url": None,
        "manageable": True,
        "command": [PYTHON_BIN, "-u", os.path.join(SAVDES_ROOT, "Kafka", "demo_consumer.py"), "grup-a"],
        "cwd": os.path.join(SAVDES_ROOT, "Kafka"),
    },
    {
        "id": "kafka-producer",
        "name": "Telemetri Simülatörü (Demo)",
        "category": "Simülasyon",
        "description": "Her 15 sn'de bir yakıt verisi üretip durdurulana kadar Kafka'ya akıtır.",
        "host": None,
        "port": None,
        "check_type": "process",
        "health_url": None,
        "open_url": None,
        "manageable": True,
        "command": [PYTHON_BIN, "-u", os.path.join(SAVDES_ROOT, "Kafka", "demo_producer.py"), "--interval", "15"],
        "cwd": os.path.join(SAVDES_ROOT, "Kafka"),
    },
    {
        "id": "odoo",
        "name": "Odoo ERP",
        "category": "Lojistik & ERP",
        "description": "Envanter, bakım ve ikmal süreçleri için ERP entegrasyon katmanı.",
        "host": "127.0.0.1",
        "port": 8069,
        "check_type": "tcp",
        "health_url": None,
        "open_url": "http://localhost:8069",
        "manageable": False,
        "command": None,
        "cwd": os.path.join(SAVDES_ROOT, "odoo"),
    },
]

SERVICES_BY_ID = {s["id"]: s for s in SERVICES}
