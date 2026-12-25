# Simülatör *(Planlanan Gelişmiş Faz)*

> **Durum:** **Faz 1 demo** aşamasında temel 10 araçlık telemetri akışı [`Kafka/demo_producer.py`](../Kafka/README.md) üzerinden sağlanmaktadır. Bu klasör sonraki fazda geliştirilecek yüksek hacimli ve senaryolu simülatör için ayrılmıştır.

## Planlanan Kapsam
- **Ani ve Yüksek Hacimli (Burst) Veri Üretimi:** Yüzlerce/binlerce araç ve yüksek frekanslı telemetri paketleriyle veri hattı ve veritabanı yük/stres testlerinin yapılması.
- **Dayanıklılık & Anomali Senaryoları:** Veri akışı kesintisi, gecikmeli/bozuk paketler, ani yakıt sızıntısı ve yoğun tüketim senaryolarıyla kayıpsız işleme hattının doğrulanması.
