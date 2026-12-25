# SAVDES — Yerel Speech-to-SQL Motoru (Demo)

> **Demo / Prototip Notu:** Bu modül, SAVDES'in **Faz 1 çalışan demo** sürümündeki yerel Text-to-SQL ve sesli sorgulama çekirdeğidir. Şu an prototip amaçlı olarak SQLite (`vehicles.db`) ve tarayıcı Web Speech API / `edge-tts` ile çalışmaktadır; sonraki fazda tam çevrimdışı yerel ses hattı (`faster-whisper` + `Piper TTS`) ve ölçekli veri katmanına entegrasyon planlanmaktadır.

Doğal dilde (sesli veya yazılı) sorulan Türkçe taktik/lojistik soruları yerel yapay zeka ile SQL sorgusuna çeviren, salt-okunur veritabanında çalıştıran ve sonucu hem görsel tablo hem de doğal Türkçe seslendirme ile sunan sistem.

---

## Sistem Mimarisi ve Veri Akışı

```mermaid
flowchart LR
    U[Kullanıcı<br/>Ses / Metin] --> UI[ui.html<br/>Web Speech API]
    UI -->|HTTP /ask| API[api_server.py<br/>Flask]
    API --> LLM1[Ollama<br/>qwen3:8b think=False<br/>Text-to-SQL]
    LLM1 --> GUARD[SQL Doğrulama<br/>Sadece SELECT / WITH]
    GUARD --> DB[(SQLite mode=ro<br/>vehicles.db + dist_km)]
    DB -->|Hata varsa 1 retry| LLM1
    DB --> SUM[Özetleme & TTS Metni<br/>qwen3:8b think=False]
    SUM --> TTS[Edge Neural TTS<br/>MP3 Üretimi]
    TTS --> UI
```

### Adım Adım Akış
1. **Girdi (STT / Metin):** Web arayüzü tarayıcının **Web Speech API**'si ile (CLI ses modunda ise `faster-whisper` ile) konuşmayı Türkçe metne çevirir.
2. **Dinamik Prompt & Text-to-SQL:** `speech_sql.py`, başlangıçta veritabanındaki sabit değerleri (`vehicles.type`, `depots.name`, `depot_inventory.resource`, `decisions_log.actions`) ve örnek satırları okuyup şemaya gömer. `qwen3:8b` modeli `think=False` ve `temperature=0` ile hızlı ve deterministik SQL üretir.
3. **Güvenlik Katmanı & Çalıştırma:** Üretilen sorgunun yalnızca `SELECT` / `WITH` olduğu doğrulanır (`DROP`, `DELETE`, `UPDATE` vb. engellenir) ve SQLite üzerinde **salt-okunur (`mode=ro`)** çalıştırılır. SQL hatası oluşursa hata mesajı modele geri beslenerek **1 kez otomatik düzeltme (retry)** yapılır.
4. **Özetleme & Seslendirme:** Dönen satırlar kısa Türkçe özete dönüştürülür ve **Edge Neural TTS** ile MP3 olarak sentezlenip arayüzde çalınır.

---

## Teknoloji Tercihleri — Neden Bunları Kullandık?

| Bileşen | Seçilen Teknoloji | Neden Tercih Edildi? |
| :--- | :--- | :--- |
| **LLM (SQL & Özet)** | **Ollama + `qwen3:8b` (`think=False`)** | Tamamen **yerel (offline)** çalışır; veritabanı şeması ve sorgular dış sunuculara gönderilmez. 45 soruluk benchmark'ta **%97.8 Relaxed EX** doğruluğuna ve ~1.3 sn medyan gecikmeye ulaşır. `think=False` ile düşünme gecikmesi kapatılır; hem SQL hem özetlemede aynı model kullanılarak model takası (swap) maliyeti önlenir. |
| **Veritabanı** | **SQLite (`mode=ro`)** | Harici sunucu gerektirmez, tek dosya (`vehicles.db`) ile taşınabilirdir. Bağlantı `mode=ro` açılarak LLM kaynaklı olası yazma/silme riskleri işletim sistemi seviyesinde kapatılır. |
| **İş Kuralları** | **`vehicle_status` View** | Kalan hareket süresi (`hours_left`) ve kritik durum (`is_critical`) gibi iş mantıkları SQL görünümüne taşınmıştır. Böylece LLM'in karmaşık aritmetik hata yapma olasılığı düşer. |
| **Mesafe Hesabı** | **Python UDF (`dist_km`)** | Haversine formülü Python'da yazılıp `con.create_function("dist_km", 4, haversine_km)` ile SQLite'a eklenmiştir. LLM'in SQL içinde trigonometrik formül uydurması engellenir, tek fonksiyonla doğru km hesabı yapılır. |
| **Web & API** | **Flask + Tek Dosya `ui.html`** | Hafif, minimum bağımlılıklı ve hızlı kurulum sağlar. Sorgular arka plan thread'inde çalışırken arayüz `/status` üzerinden canlı durum (düşünüyor, SQL üretildi, ses hazır) takibi yapar. |
| **Konuşma Tanıma (STT)** | **Web Speech API / `faster-whisper`** | Web arayüzünde ek model indirmeden sıfır gecikmeyle gerçek zamanlı Türkçe transkripsiyon sunar. Terminal ses modunda ise tamamen çevrimdışı çalışabilen `faster-whisper` devrededir. |
| **Seslendirme (TTS)** | **Microsoft `edge-tts`** | Ek GPU maliyeti olmadan stüdyo kalitesinde doğal Türkçe ses (`tr-TR-AhmetNeural` / `tr-TR-EmelNeural`) üretir. |
| **Kalite / Test** | **`eval_sql.py` + `tests.json`** | Prompt veya model değişikliklerinde doğruluk kaybını ölçmek için, üretilen SQL ile referans (gold) SQL çıktılarının birebir eşleşmesini (execution accuracy) otomatik test eder. |

---

## Proje Yapısı

```text
speech-to-sql/
├── api_server.py     # Flask HTTP sunucusu (/ask, /status, /tts_audio, /set_voice)
├── speech_sql.py     # Ana pipeline: dinamik şema, Text-to-SQL, SQL guard, dist_km, özetleme, TTS
├── ui.html           # Taktik HUD arayüzü, Web Speech API ve ses oynatıcı
├── setup_db.py       # Örnek araç/depo veritabanını (vehicles.db) oluşturan script
├── vehicles.db       # SQLite veritabanı (vehicles, depots, depot_inventory, decisions_log, vehicle_status)
├── requirements.txt  # Python bağımlılıkları
└── test/
    ├── eval_sql.py          # Kapsamlı doğruluk ve model karşılaştırma aracı
    ├── tests.json           # 45 soruluk kategorize benchmark seti
    ├── benchmark_report.md  # Üretilen Markdown karşılaştırma raporu
    └── benchmark_results.json
```

---

## Hızlı Başlangıç

```bash
# 1. Proje kök dizininden sanal ortamı aktif et
source .venv/bin/activate

# 2. (İsteğe bağlı) Veritabanını sıfırdan oluştur
python speech-to-sql/setup_db.py

# 3. Web arayüzünü ve API sunucusunu başlat
python speech-to-sql/api_server.py
# Arayüz: http://localhost:5050  (Mikrofon için localhost üzerinden açın)
```

### Doğruluk Testini Çalıştırma
```bash
# Tek model testi:
python speech-to-sql/test/eval_sql.py --model qwen2.5-coder:7b

# İki modeli yan yana kıyaslama ve rapor üretme:
python speech-to-sql/test/eval_sql.py --models qwen2.5-coder:7b qwen3:8b
```
