# SAVDES

SAVDES projesi 3 ana modül altında organize edilmiştir:

```text
savdes/
├── speech-to-sql/   # Sesli / yazılı Türkçe sorguları SQL'e çeviren yerel AI asistanı (TACS)
├── odoo/            # Odoo ERP entegrasyonu ve özel modüller
└── simulator/       # Taktik / araç simülatörü
```

## Modüller

- **[speech-to-sql/](speech-to-sql/README.md):** Ollama (`qwen2.5-coder:7b`), salt-okunur SQLite (`dist_km`), Flask API ve Web HUD arayüzü ile Speech-to-SQL sistemi.
- **[odoo/](odoo/README.md):** Odoo modülleri ve yapılandırmaları.
- **[simulator/](simulator/README.md):** Simülasyon bileşenleri.

## Hızlı Başlangıç (Speech-to-SQL)

```bash
source .venv/bin/activate
python speech-to-sql/api_server.py
# Arayüz: http://localhost:5050
```
