# SAVDES — Çalışan Prototip / Demo (Faz 1)

> **Proje Durumu — Demo / Kavram Kanıtı (PoC):** Bu depo, **SAYZEK-ATP** kapsamında geliştirilen SAVDES projesinin uçtan uca çalışan **ilk prototip (demo)** sürümünü içerir. Mevcut sürümde 10 araçlık simüle akış, yerel Text-to-SQL ve canlı komuta arayüzü kavram kanıtı olarak doğrulanmıştır.
>
> **Ana Odak (Sonraki Geliştirme Aşamaları):** Projenin temel mühendislik problemi; **yüksek hacimli ve ani (burst) veri akışının veritabanını yormadan, veri kaybı yaşanmadan (zero-loss) işlenmesi, kalıcı olarak kaydedilmesi ve karar destek / ERP bileşenlerine entegre edilmesidir.** Mevcut SQLite WAL + 10 sn toplu yazım hattı bu problemin küçük ölçekli başlangıç demosudur; sonraki fazda yüksek hacimli akış işleme, geri basınç (backpressure) yönetimi, toplu/zaman serisi depolama ve stres testleri eklenecektir.

SAVDES projesi son kullanıcı, geliştirici ve arka plan servislerini net şekilde ayıran modüler yapıda organize edilmiştir:

```text
savdes/
├── komuta-ekrani/       # Son Kullanıcı taktik komuta arayüzü (:5080) — Demo
├── gelistirici-paneli/  # Geliştirici / DevOps servis yönetim ve log paneli (:5055) — Demo
├── speech-to-sql/       # Sesli / yazılı Türkçe sorguları SQL'e çeviren yerel AI motoru (:5050) — Demo
├── Kafka/               # Canlı araç telemetri akışı (10 araçlık demo Producer & Consumer)
├── DataSets/            # Çoklu ortam gerçek büyük veri kaynakları envanteri (~48,8M satır · gitignored)
├── odoo/                # Odoo ERP entegrasyonu (Planlanan faz)
└── simulator/           # Yüksek hacimli / senaryolu telemetri simülatörü (Planlanan faz)
```

## Modüller

- **[komuta-ekrani/](komuta-ekrani/README.md)** *(Son Kullanıcı — `:5080`, Demo)*: Canlı saha haritası, yük dengelemeli ikmal karar kartları (atomik DB onay/geri al + kalıcı `decisions_log`), Kafka canlı akışı ve entegre sesli AI sorgu ekranı.
- **[gelistirici-paneli/](gelistirici-paneli/README.md)** *(Geliştirici — `:5055`, Demo)*: Servis sağlığı takibi, tek tıkla başlat/durdur, filo/depo tablosu ve canlı log ekranı.
- **[speech-to-sql/](speech-to-sql/README.md)** *(AI Çekirdek — `:5050`, Demo)*: Ollama (`qwen3:8b`, `think=False`), salt-okunur SQLite (`dist_km`, `decisions_log`), 45 soruluk doğruluk/güvenlik benchmark'ı (`test/eval_sql.py`) ve bağımsız test arayüzü.
- **[Kafka/](Kafka/README.md)** *(Akış Hattı — Demo)*: Docker üzerinde çalışan Apache Kafka (`localhost:9092`) için 10 araçlık sürekli telemetri Producer/Consumer akışı ve periyodik WAL SQLite senkronu.
- **[DataSets/](DataSets/README.md)** *(Gerçek Büyük Veri Envanteri — ~48,8M Satır / ~6,05 GB Açık Veri)*: Kara (**Michigan VED**), Deniz (**NOAA AIS 2026**) ve Hava (**OpenSky ADS-B + Uçak DB**) kaynaklarının şemaları, boyutları ve resmi indirme bağlantıları *(ham veri dosyaları `.gitignore` ile hariç tutulur)*.
- **[simulator/](simulator/README.md)** *(Planlanan)*: Ani yük (burst), yüksek mesaj hızı, veri kesintisi ve anomali senaryoları üretecek stres testi simülatörü.
- **[odoo/](odoo/README.md)** *(Planlanan)*: Onaylanan ikmal kararlarının Kafka üzerinden olay güdümlü olarak aktarılacağı ERP entegrasyon modülü.
- **[SAVDES_Sistem_Kilavuzu.pdf](SAVDES_Sistem_Kilavuzu.pdf)**: Demo sürümünün klasör yapısını, Komuta Ekranı çalışma mantıklarını, onay/ret/geri al süreçlerini ve mimarisini anlatan teknik kılavuz.

## Gerçek Büyük Veri Kaynakları (Faz 2 Hedef Yükü)

Projenin bir sonraki aşamasında sentetik 10 araçlık akış yerine, **3 farklı ortamdan (~48,8 milyon satır, ~6,05 GB ham veri)** gerçek sensör verileri kullanılacaktır *(detaylar, sütun analizleri ve indirme linkleri için [DataSets/README.md](DataSets/README.md))*:

| Ortam | Veri Seti | Açık Boyut | Satır Sayısı | Format & Zaman Standardı |
| :--- | :--- | :---: | :---: | :--- |
| **Kara** | [Michigan VED](https://github.com/gsoh/VED) | 2,98 GB | **22.436.808** | `CSV` + `XLSX` · Göreli (`DayNum` + `ms`) |
| **Deniz** | [NOAA MarineCadastre AIS 2026](https://marinecadastre.gov/ais/) | ~2,31 GB | **24.555.549** | `.csv.zst` · ISO (`YYYY-MM-DD HH:MM:SS`) |
| **Hava** | [OpenSky Network ADS-B](https://s3.opensky-network.org/data-samples/) | ~0,75 GB | **1.164.381** + 616.743 meta | `.csv.xz` + `CSV` · Unix Epoch (sn) |

## Demo vs. Hedef Büyük Veri Mimarisi

| Alan | Mevcut Demo (Faz 1) | Hedef Mimari (Sonraki Fazlar) |
| :--- | :--- | :--- |
| **Veri Akışı** | 10 araç, 15 sn aralıkla Kafka `demo.yakit` | Yüksek hacimli / ani (burst) çok kaynaklı akış, çoklu partition & backpressure kontrolü |
| **DB Yazımı & Kayıpsızlık** | Bellek önbelleği + 10 sn'de bir toplu SQLite WAL yazımı | DB'yi yormayan yüksek verimli toplu/akış yazımı, kayıpsız teslimat (at-least-once / idempotent + DLQ), zaman serisi / ölçekli DB |
| **Karar & Denetim** | Deterministik öneri + `decisions_log` kalıcı kaydı | Telemetri geçmişi (`telemetry_history`), anomali tespiti ve küresel optimizasyon (MILP) |
| **Doğal Dil & Ses** | Yerel `qwen3:8b` (SQL) + tarayıcı Web Speech / `edge-tts` | %100 çevrimdışı yerel STT (`faster-whisper`) + TTS (`Piper`) |
| **Kurumsal Entegrasyon** | Hazırlık aşamasında | Kafka → Odoo ERP olay güdümlü stok transferi |

## Hızlı Başlangıç (Demo)

Ön koşullar: Yerel **Ollama** (`qwen3:8b` modeli yüklü) ve Docker üzerinde çalışan **Apache Kafka** (`localhost:9092`).

```bash
source .venv/bin/activate

# (İsteğe bağlı) Demo veritabanını sıfırdan kur
python speech-to-sql/setup_db.py

# Komuta Arayüzü — Son Kullanıcı (http://localhost:5080)
python komuta-ekrani/app.py

# Geliştirici & Sistem Paneli (http://127.0.0.1:5055)
python gelistirici-paneli/app.py

# Demo telemetri akışı (15 sn aralıkla 10 araç)
python Kafka/demo_producer.py --interval 15
```
