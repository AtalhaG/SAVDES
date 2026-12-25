# SAVDES — Geliştirici Paneli (Sistem & Servis Yönetimi · Demo)

> **Demo / Prototip Notu:** Bu panel, SAVDES'in **Faz 1 çalışan demo** ortamındaki yerel servisleri yönetmek ve canlı sistem sağlığını izlemek için geliştirilmiş teknik kontrol arayüzüdür.

Geliştiricilerin SAVDES ekosistemindeki tüm bileşenleri (**Komuta Ekranı**, **Speech-to-SQL**, **Ollama**, **Kafka**, **Simülatör**, **Odoo**) tek merkezden izlemesi, yerel Python servislerini başlatıp durdurması, veritabanını tablo halinde görmesi ve canlı servis loglarını takip etmesi için tasarlanmış teknik yönetim panelidir.

> **Ayrım Notu:** Bu klasör (`gelistirici-paneli/`, port `5055`) **geliştiriciler ve sistem yönetimi** içindir. Son kullanıcı (komutan) ekranı için [`komuta-ekrani/`](../komuta-ekrani/README.md) (port `5080`) kullanılır.

## Mimari & Dosya Yapısı

```text
gelistirici-paneli/
├── app.py                  # Flask sunucusu (127.0.0.1:5055) ve REST API
├── config.py               # Merkezi servis kayıt defteri (yeni servis ekleme noktası)
├── services/
│   ├── health.py           # HTTP/TCP port sağlık kontrolü + yerel süreç/log yöneticisi
│   └── telemetry.py        # vehicles.db salt-okunur (mode=ro) filo & depo okuyucu
├── templates/
│   └── index.html          # Modüler sekmeli (Genel Bakış, Filo, Loglar, Modüller) arayüz
└── static/
    ├── css/style.css       # Harici CDN'siz, sade koyu tema tasarım
    └── js/dashboard.js     # Ayarlanabilir yenileme (5s/15s/30s), filtreleme, servis kontrolü
```

## Çalıştırma

Proje kök dizininde (`savdes/`):

```bash
source .venv/bin/activate
python gelistirici-paneli/app.py
```

Tarayıcıdan **`http://127.0.0.1:5055`** adresini açın.

## Geliştirmeye Açık Yapı (Yeni Modül Nasıl Eklenir?)

1. **Yeni Servis Ekleme:** `config.py` içindeki `SERVICES` listesine yeni bir sözlük (`id`, `name`, `port`, `check_type`, isteğe bağlı `command`) eklemeniz yeterlidir; kart ve sağlık kontrolü arayüzde otomatik görünür.
2. **Yeni Veri Kaynağı Ekleme:** `services/` altına yeni bir modül (ör. `kafka_metrics.py`, `odoo_client.py`) ekleyip `app.py` içinde bir `/api/...` rotasına bağlayın.
3. **Yeni Sekme Ekleme:** `templates/index.html` içine yeni bir `<button class="nav-item" data-view="...">` ve `<section class="view" id="view-...">` bloğu ekleyin.
