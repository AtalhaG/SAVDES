# SAVDES — Komuta Ekranı (Son Kullanıcı Arayüzü · Demo)

> **Demo / Prototip Notu:** Bu arayüz, SAVDES projesinin uçtan uca akışını göstermek için geliştirilmiş **Faz 1 çalışan demo** bileşenidir. Şu an 10 araçlık simüle akış ve SQLite WAL (10 sn periyodik toplu yazım) üzerinde çalışır; sonraki fazda yüksek hacimli/ani veri akışına uygun ölçekli depolama ve akış hattına bağlanacak şekilde tasarlanmıştır.

Komutanların ve saha karar vericilerinin tüm SAVDES bileşenlerini (**SQLite WAL veritabanı**, **Kafka canlı telemetri akışı**, **yük dengelemeli ikmal öneri motoru** ve **Speech-to-SQL sesli asistanı**) tek bir sade, taktik ekrandan yönetmesi için tasarlanmış son kullanıcı arayüzüdür.

> **Ayrım Notu:** Bu klasör (`komuta-ekrani/`, port `5080`) **komutanların / son kullanıcıların** kullandığı operasyonel ekrandır. Servis başlatma/durdurma ve teknik log izleme için geliştiricilere özel [`gelistirici-paneli/`](../gelistirici-paneli/README.md) (port `5055`) kullanılır.

---

## Sistem Mimarisi ve Veri Akışı

```mermaid
flowchart LR
    K[(Kafka Broker :9092<br/>demo.yakit)] --> KF[services/kafka_feed.py<br/>Canlı Bellek + 10s WAL DB Yazıcı]
    KF <-->|WAL Okuma/Yazma| DB[(vehicles.db)]
    DB --> TAC[services/tactical.py<br/>Haversine + Yük Dengeleme<br/>+ Atomik İkmal İşlemi]
    LLM[speech_sql.py<br/>qwen3:8b + Edge-TTS] --> API[app.py<br/>Flask :5080]
    TAC <--> API
    KF --> API
    API <-->|JSON + Audio| UI[index.html + komuta.js<br/>SVG Harita + Kararlar + AI]
```

---

## Dosya Yapısı ve Kod Özeti

```text
komuta-ekrani/
├── app.py                   # Flask sunucusu (:5080), REST API & Speech-to-SQL entegrasyonu
├── services/
│   ├── tactical.py          # DB okuyucu, Haversine + yük dengelemeli öneri motoru & atomik ikmal
│   └── kafka_feed.py        # Arka plan Kafka dinleyici, anlık panel senkronu & 10s WAL DB yazıcı
├── templates/
│   └── index.html           # 5 bölgeli tek ekran komuta yerleşimi (Topbar, Şerit, Harita, Kararlar, AI Bar)
└── static/
    ├── css/style.css        # Koyu zeytin/antrasit taktik tema (harici CDN yok, %100 offline)
    └── js/komuta.js         # Gerçek (lat, lon) SVG harita, karar etkileşimi, Web Speech API & TTS
```

### Bileşen Detayları ve Çalışma Mantığı

1. **`services/tactical.py` (Öneri Motoru & Atomik Onay İşlemleri):**
   * `vehicles.db`'yi okuyup bellekteki canlı Kafka güncellemeleriyle birleştirir (`hours_left`, `is_critical`, en yakın depo anlık hesaplanır).
   * **Aciliyet Öncelikli Atama:** Kritik araçlar (`hours_left < 2` veya `ammo_pct < 20`) kalan süre/mühimmat aciliyetine göre sıralanır; en acil araç ilk seçimi yapar.
   * **Orantılı Stok Eşiği (`ihtiyaç × 2`):** Sabit eşikler yerine aracın gerçek ihtiyacının 2 katı güvenlik payı kontrol edilir; böylece Depo-B (yakıt) ve Depo-C (mühimmat) yakın araçlara aktif hizmet verebilir.
   * **Depo Yük Dengeleme:** Bir depoya birden fazla araç yönlendiğinde her ek araç için `+2,8 km` yoğunluk cezası eklenerek filo **Depo-A, Depo-B ve Depo-C** arasında dengelenir; gerekçe metninde sebebi açıkça gösterilir.
   * **Gerçek Onay & Geri Al (Atomik SQLite WAL):**
     * **Onayla:** Bekleyen Kafka verileri DB'ye işlenir, ardından tek transaction içinde seçilen deponun `depot_inventory` stoğundan düşülür, aracın `vehicles` yakıt/mühimmatı artırılır ve karar `decisions_log` tablosuna (`approved`) kalıcı kaydedilir.
     * **Reddet:** Öneri kaldırılır, deponun yoğunluk kotası anında serbest kalır ve karar `decisions_log` tablosuna (`rejected`) kaydedilir.
     * **Geri Al:** Onaylanmış işlem veritabanında birebir tersine çevrilir (stok depoya iade edilir, araç eski değerine döner) ve `decisions_log` tablosuna (`reverted`) işlenir.
2. **`services/kafka_feed.py` (Canlı Olay Akışı & Periyodik DB Yazımı):**
   * Arka planda `127.0.0.1:9092` (`demo.yakit`) topic'ini dinler; gelen yakıt/mühimmat/GPS güncellemelerini **anında** harita ve KPI'lara yansıtır.
   * Disk yükünü düşük tutmak için değişen araçları **her 10 saniyede bir** (ve AI sorgusu veya komutan onayı öncesi anında) tek bir SQLite WAL transaction'ı ile `vehicles.db`'ye yazar.
   * Kafka kapalıysa hata vermez; periyodik olarak bağlantıyı kontrol ederken ekranı veritabanı ve komutan karar olaylarıyla canlı tutar.
3. **`app.py` (Flask & Speech-to-SQL):**
   * `speech-to-sql/speech_sql.py` modülünü doğrudan içeri alır; soru geldiğinde önce bekleyen Kafka verilerini DB'ye yazar, sonra arka plan thread'inde `qwen3:8b (think=False)` ile SQL çalıştırıp `edge-tts` sesli özetini üretir.
4. **`static/js/komuta.js` (Taktik Harita & Etkileşim):**
   * Veritabanındaki gerçek `(lat, lon)` koordinatlarını `820×420` SVG taktik ızgaraya yansıtır ve 3 saniyede bir canlı yeniler.
   * Normal araçlar yeşil nokta, kritik araçlar kırmızı halka, depolar beyaz kare, önerilen ikmal rotaları kesikli sarı çizgi olarak çizilir; onaylanan rotalar düz yeşile döner.
   * Araç veya depoya tıklandığında detay bilgi kartı açılır ve *"Asistana sor ↗"* ile tek tıkla AI'a sorulabilir.

---

## REST API Uç Noktaları

| Metod & Yol | Görev |
| :--- | :--- |
| `GET /` | SAVDES Komuta Ekranı arayüzünü sunar. |
| `GET /api/state` | KPI'lar, canlı araç/depo verileri, ikmal önerileri ve olay akışını döner. |
| `POST /api/decisions/<id>/<action>` | Öneriyi `approve` (gerçek DB ikmali), `reject` veya `pending` (geri al/iade) durumuna alır. |
| `POST /api/decisions/reset` | Tüm karar durumlarını sıfırlar. |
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
> * Sunucu yalnızca yerel makineye açıktır (`127.0.0.1:5080`), harici CDN kullanmaz ve SQLite WAL moduyla kilitlenmeden çalışır.
