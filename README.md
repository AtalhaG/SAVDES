# SAVDES

SAVDES projesi son kullanıcı, geliştirici ve arka plan servislerini net şekilde ayıran modüler yapıda organize edilmiştir:

```text
savdes/
├── komuta-ekrani/       # Son Kullanıcı (Komutan) taktik komuta arayüzü (:5080)
├── gelistirici-paneli/  # Geliştirici / DevOps servis yönetim ve log paneli (:5055)
├── speech-to-sql/       # Sesli / yazılı Türkçe sorguları SQL'e çeviren yerel AI motoru (:5050)
├── Kafka/               # Canlı araç telemetri akışı (sürekli Producer & Consumer)
├── odoo/                # Odoo ERP entegrasyonu ve özel modüller
└── simulator/           # Taktik / araç simülatörü
```

## Modüller

- **[komuta-ekrani/](komuta-ekrani/README.md)** *(Son Kullanıcı — `:5080`)*: Komutanlar için canlı saha haritası, yük dengelemeli ikmal karar kartları (atomik DB onay/geri al), Kafka canlı akışı ve entegre sesli AI sorgu ekranı.
- **[gelistirici-paneli/](gelistirici-paneli/README.md)** *(Geliştirici — `:5055`)*: Servis sağlığı takibi, tek tıkla başlat/durdur, filo/depo tablosu ve canlı log ekranı.
- **[speech-to-sql/](speech-to-sql/README.md)** *(AI Çekirdek — `:5050`)*: Ollama (`qwen3:8b`, `think=False`), salt-okunur SQLite (`dist_km`), 45 soruluk doğruluk testi (`test/eval_sql.py`) ve bağımsız HUD arayüzü.
- **[Kafka/](Kafka/README.md)**: Docker üzerinde çalışan Apache Kafka için 10 araçlık sürekli telemetri Producer/Consumer akışı ve WAL SQLite senkronu.
- **[odoo/](odoo/README.md)**: Odoo modülleri ve yapılandırmaları.
- **[simulator/](simulator/README.md)**: Simülasyon bileşenleri.
- **[SAVDES_Sistem_Kilavuzu.pdf](SAVDES_Sistem_Kilavuzu.pdf)**: Tüm klasör yapısını, Komuta Ekranı çalışma mantıklarını, onay/ret/geri al süreçlerini ve mimariyi anlatan kapsamlı PDF dokümanı.

## Hızlı Başlangıç

```bash
source .venv/bin/activate

# Komutan Arayüzü — Son Kullanıcı (http://localhost:5080)
python komuta-ekrani/app.py

# Geliştirici & Sistem Paneli (http://127.0.0.1:5055)
python gelistirici-paneli/app.py
```
