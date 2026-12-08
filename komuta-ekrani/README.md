# SAVDES — Komuta Ekranı (Son Kullanıcı Arayüzü)

Komutanların ve saha karar vericilerinin tüm SAVDES bileşenlerini (**veritabanı**, **Kafka canlı olay akışı**, **otomatik ikmal öneri motoru** ve **Speech-to-SQL sesli asistanı**) tek bir sade, taktik ekrandan yönetmesi için tasarlanmış son kullanıcı arayüzüdür.

> **Ayrım Notu:** Bu klasör (`komuta-ekrani/`, port `5080`) **komutanların / son kullanıcıların** kullandığı operasyonel ekrandır. Servis başlatma/durdurma ve teknik log izleme için geliştiricilere özel [`gelistirici-paneli/`](../gelistirici-paneli/README.md) (port `5055`) kullanılır.

---

## Sistem Mimarisi ve Veri Akışı

```mermaid
flowchart LR
    DB[(vehicles.db<br/>mode=ro)] --> TAC[services/tactical.py<br/>Haversine + Öneri Motoru]
    K[(Kafka Broker :9092<br/>demo.yakit)] --> KF[services/kafka_feed.py<br/>Canlı Olay Köprüsü]
    LLM[speech_sql.py<br/>qwen3:8b + Edge-TTS] --> API[app.py<br/>Flask :5080]
    TAC --> API
    KF --> API
    API <-->|JSON + Audio| UI[index.html + komuta.js<br/>SVG Harita + Kararlar + AI]
```

---

## Dosya Yapısı ve Kod Özeti

```text
komuta-ekrani/
├── app.py                   # Flask sunucusu (:5080), REST API & Speech-to-SQL entegrasyonu
├── services/
│   ├── tactical.py          # Salt-okunur DB okuyucu, Haversine mesafe & ikmal öneri motoru
│   └── kafka_feed.py        # Arka plan Kafka dinleyici thread & canlı olay şeridi kuyruğu
├── templates/
│   └── index.html           # 5 bölgeli tek ekran komuta yerleşimi (Topbar, Şerit, Harita, Kararlar, AI Bar)
└── static/
    ├── css/style.css        # Koyu zeytin/antrasit taktik tema (harici CDN yok, %100 offline)
    └── js/komuta.js         # Gerçek (lat, lon) SVG harita, karar etkileşimi, Web Speech API & TTS
```

### Bileşen Detayları
1. **`services/tactical.py` (Öneri Motoru):**
   * `vehicles.db`'yi salt-okunur (`mode=ro`) açar; `vehicle_status`, `depots` ve `depot_inventory` tablolarını okur.
   * `is_critical = 1` olan araçlar için Haversine mesafesiyle (`haversine_km`) en yakın ve **stoğu yeterli** depoyu seçer:
     * `hours_left < 2` → yakıt ikmal önerisi (kalan dakika cinsinden en acil üstte).
     * `ammo_pct < 20` → mühimmat ikmal önerisi.
   * Komutanın **Onayla / Reddet / Geri al** kararlarını thread-safe (`Lock`) olarak tutar.
2. **`services/kafka_feed.py` (Canlı Olay Akışı):**
   * Arka planda daemon thread olarak `127.0.0.1:9092` (`demo.yakit`) topic'ini dinler ve son 60 saniyedeki mesaj hızını (`mesaj/dk`) hesaplar.
   * Kafka kapalıysa hata vermez; 8 saniyede bir bağlantıyı kontrol ederken ekranı veritabanı ve komutan karar olaylarıyla canlı tutar.
3. **`app.py` (Flask & Speech-to-SQL):**
   * `speech-to-sql/speech_sql.py` modülünü doğrudan içeri alır; kullanıcı sorusu geldiğinde arka plan thread'inde `qwen3:8b (think=False)` ile SQL çalıştırır ve `edge-tts` ile sesli özet üretir.
4. **`static/js/komuta.js` (Harita & Etkileşim):**
   * Veritabanındaki gerçek `(lat, lon)` koordinatlarını `820×420` SVG taktik ızgaraya yansıtır.
   * Normal araçlar yeşil nokta, kritik araçlar kırmızı halka, depolar beyaz kare, önerilen ikmal rotaları kesikli sarı çizgi olarak çizilir; onaylanan rotalar düz yeşile döner.
   * Araç veya depoya tıklandığında detay bilgi kartı açılır ve *"Asistana sor ↗"* ile tek tıkla AI'a sorulabilir.

---

## REST API Uç Noktaları

| Metod & Yol | Görev |
| :--- | :--- |
| `GET /` | SAVDES Komuta Ekranı arayüzünü sunar. |
| `GET /api/state` | KPI'lar, araç/depo verileri, ikmal önerileri ve canlı olay akışını döner. |
| `POST /api/decisions/<id>/<action>` | Öneriyi `approve`, `reject` veya `pending` (geri al) durumuna alır. |
| `POST /api/decisions/reset` | Tüm kararları bekleyen durumuna sıfırlar. |
| `POST /api/ask` | Doğal dildeki Türkçe soruyu arka planda Speech-to-SQL pipeline'ına gönderir. |
| `GET /api/ask/status` | Son AI sorgusunun durumunu, özet cevabını, SQL'ini ve tablo verisini döner. |
| `GET /api/tts_audio` | Üretilen Türkçe sesli yanıtı (`audio/mpeg`) sunar. |

---

## Çalıştırma

Proje kök dizininde (`savdes/`):

```bash
source .venv/bin/activate
python komuta-ekrani/app.py
```

Tarayıcıdan **`http://localhost:5080`** adresini açın.

> **Notlar:**
> * Mikrofon (Web Speech API) için Chrome/Edge tarayıcıda mutlaka `http://localhost:5080` üzerinden açın.
> * Sesli/yazılı AI sorguları için **Ollama**'nın açık olması gerekir (`qwen3:8b`).
> * Sunucu yalnızca yerel makineye açıktır (`127.0.0.1:5080`), harici CDN kullanmaz ve veritabanını salt-okunur açar.
