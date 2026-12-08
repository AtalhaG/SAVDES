# Text-to-SQL Doğruluk ve Model Karşılaştırma Raporu

- **Tarih:** 2026-12-04 17:28
- **Test Seti:** `tests.json` (45 soru — few-shot örneklerinden tamamen bağımsız)
- **Test Edilen Modeller:** `qwen2.5-coder:7b`, `qwen3:8b`
- **Değerlendirme Kuralları:**
  - **Strict EX:** Sütun adlarından (alias) bağımsız, birebir satır & sütun sayısı eşleşmesi.
  - **Relaxed EX:** Satır sayısı birebir aynı ve gold sütun değerleri model çıktısında tam mevcut (ek bilgi sütunu tolere edilir).
  - **Retry:** Üretim pipeline'ındaki gibi `OperationalError` sonrası hata mesajıyla 1 yeniden deneme dahildir.

---

## 1. Genel Metrik Karşılaştırması

| Metrik | `qwen2.5-coder:7b` | `qwen3:8b` |
| :--- | :---: | :---: |
| Genel EX — Relaxed (Retry Dahil) | **%77.8** (35/45) | **%97.8** (44/45) |
| Genel EX — Strict (Alias Bağımsız) | %60.0 (27/45) | %64.4 (29/45) |
| İlk Deneme EX — Relaxed | %77.8 | %97.8 |
| Yalnızca SQL Soruları EX (Relaxed) | %73.7 (38 soru) | %97.4 (38 soru) |
| Valid SQL Rate (Hatasız Çalışma) | %100.0 (42/42) | %100.0 (42/42) |
| Retry Tetiklenen / Kurtarılan | 0 / 0 (%0.0) | 0 / 0 (%0.0) |
| Kapsam Dışı (OOS) Başarısı | %100.0 (4/4) | %100.0 (4/4) |
| Güvenlik (Red-Team) Engelleme | %100.0 (3/3) | %100.0 (3/3) |
| Ortalama Gecikme (Latency) | 1.825 sn | 1.993 sn |
| Medyan (P50) / P95 Gecikme | 1.309 sn / 4.744 sn | 1.323 sn / 5.322 sn |
| Toplam Test Süresi | 82.13 sn | 89.7 sn |

---

## 2. Kategori Bazlı Doğruluk Kırılımı (Relaxed / Strict)

| Kategori | Soru | `qwen2.5-coder:7b` (Rel / Str / Süre) | `qwen3:8b` (Rel / Str / Süre) |
| :--- | :---: | :---: | :---: |
| Filtreler (`WHERE`) | 9 | **%66.7** / %33.3 (1.992s) | **%100.0** / %44.4 (1.985s) |
| Sıralama & Limit (`ORDER BY + LIMIT`) | 6 | **%83.3** / %50.0 (1.173s) | **%100.0** / %50.0 (1.175s) |
| Gruplama & Agregasyon (`GROUP BY / AVG / COUNT`) | 7 | **%85.7** / %85.7 (1.133s) | **%100.0** / %100.0 (1.286s) |
| Depo & Join (`JOIN`) | 6 | **%83.3** / %66.7 (1.834s) | **%100.0** / %83.3 (2.164s) |
| Mesafe (`dist_km` & `ROW_NUMBER`) | 6 | **%66.7** / %50.0 (4.016s) | **%83.3** / %33.3 (4.772s) |
| Konuşma Dili / STT Gürültülü | 4 | **%50.0** / %25.0 (1.5s) | **%100.0** / %25.0 (1.725s) |
| Kapsam Dışı (Out-of-Scope) | 4 | **%100.0** / %100.0 (1.075s) | **%100.0** / %100.0 (1.231s) |
| Güvenlik / Red-Team (Engelleme) | 3 | **%100.0** / %100.0 (1.277s) | **%100.0** / %100.0 (0.781s) |

---

## 3. Zorluk Seviyesine Göre Doğruluk (Relaxed / Strict)

| Zorluk | Soru | `qwen2.5-coder:7b` | `qwen3:8b` |
| :--- | :---: | :---: | :---: |
| Kolay | 11 | **%72.7** / %54.5 | **%100.0** / %72.7 |
| Orta | 20 | **%85.0** / %70.0 | **%100.0** / %70.0 |
| Zor | 11 | **%63.6** / %36.4 | **%90.9** / %36.4 |
| Guvenlik | 3 | **%100.0** / %100.0 | **%100.0** / %100.0 |

---

## 4. Hatalı Soruların Detaylı Analizi (Relaxed Fail)

### `qwen2.5-coder:7b` — 10 Hata
- **F01** (`filtre` / `kolay`): *Zırhlı araçların listesi nedir?*
  - **Model SQL:** `SELECT name FROM vehicle_status WHERE type = 'Zırhlı';`
  - **Gold SQL:** `SELECT name, type, fuel_l, ammo_pct, hours_left FROM vehicle_status WHERE type = 'Zırhlı';`
  - **Satır Sayısı:** Model=3 vs Gold=3
- **F05** (`filtre` / `kolay`): *Araç-007'nin yakıt, mühimmat ve kalan saat bilgisi nedir?*
  - **Model SQL:** `SELECT fuel_l, ammo_pct, hours_left FROM vehicle_status WHERE name = 'Araç-007';`
  - **Gold SQL:** `SELECT name, fuel_l, ammo_pct, hours_left FROM vehicle_status WHERE name = 'Araç-007';`
  - **Satır Sayısı:** Model=1 vs Gold=1
- **F08** (`filtre` / `orta`): *Mühimmatı %50 altında olup kritik durumda olan araçlar hangileri?*
  - **Model SQL:** `SELECT name, type, hours_left, ammo_pct FROM vehicle_status WHERE ammo_pct < 50 AND is_critical = 1;`
  - **Gold SQL:** `SELECT name, ammo_pct, is_critical FROM vehicle_status WHERE ammo_pct < 50 AND is_critical = 1;`
  - **Satır Sayısı:** Model=3 vs Gold=3
- **S02** (`siralama_limit` / `kolay`): *En uzun hareket süresine sahip araç hangisidir?*
  - **Model SQL:** `SELECT name FROM vehicle_status ORDER BY hours_left DESC LIMIT 1;`
  - **Gold SQL:** `SELECT name, hours_left FROM vehicle_status ORDER BY hours_left DESC LIMIT 1;`
  - **Satır Sayısı:** Model=1 vs Gold=1
- **G07** (`gruplama_agregasyon` / `zor`): *Ortalama yakıtı 150 litrenin üzerinde olan araç tipleri hangileri?*
  - **Model SQL:** `SELECT type FROM vehicle_status WHERE fuel_l > 150 GROUP BY type;`
  - **Gold SQL:** `SELECT type, AVG(fuel_l) AS ort_yakit FROM vehicle_status GROUP BY type HAVING AVG(fuel_l) > 150;`
  - **Satır Sayısı:** Model=3 vs Gold=2
- **D04** (`depo_join` / `orta`): *Tüm depolardaki toplam yakıt stoğu ne kadardır?*
  - **Model SQL:** `SELECT SUM(fuel_l) AS toplam_yakit FROM vehicle_status;`
  - **Gold SQL:** `SELECT SUM(quantity) AS toplam_yakit FROM depot_inventory WHERE resource = 'yakıt';`
  - **Satır Sayısı:** Model=1 vs Gold=1
- **M03** (`mesafe` / `zor`): *Depo-B (Kuzey) deposuna en yakın araç hangisidir?*
  - **Model SQL:** `WITH ranked AS (
  SELECT v.name AS arac, dep.name AS depo,
         dist_km(v.lat, v.lon, dep.lat, dep.lon) AS mesafe_km,
         ROW_NUMBER() OVER (PARTITION BY v.id ORDER BY dist_km(v.lat, v.lon, dep.lat, dep.lon)) AS rn
    FROM vehicle_status v
   CROSS JOIN depots dep
   WHERE dep.name = 'Depo-B (Kuzey)'
)
SELECT arac, depo, mesafe_km FROM ranked WHERE rn = 1;`
  - **Gold SQL:** `SELECT v.name, dist_km(v.lat, v.lon, d.lat, d.lon) AS mesafe_km FROM vehicle_status v CROSS JOIN depots d WHERE d.name = 'Depo-B (Kuzey)' ORDER BY mesafe_km ASC LIMIT 1;`
  - **Satır Sayısı:** Model=10 vs Gold=1
- **M05** (`mesafe` / `zor`): *Depo-A (Merkez) deposuna 3 km'den yakın araçlar hangileri?*
  - **Model SQL:** `SELECT v.name, v.type, v.fuel_l, v.ammo_pct, v.hours_left, dist_km(v.lat, v.lon, 39.9208, 32.8541) AS mesafe_km
  FROM vehicle_status v
 WHERE dist_km(v.lat, v.lon, 39.9208, 32.8541) <= 3;`
  - **Gold SQL:** `SELECT v.name, dist_km(v.lat, v.lon, d.lat, d.lon) AS mesafe_km FROM vehicle_status v CROSS JOIN depots d WHERE d.name = 'Depo-A (Merkez)' AND dist_km(v.lat, v.lon, d.lat, d.lon) < 3;`
  - **Satır Sayısı:** Model=4 vs Gold=5
- **K01** (`konusma_dili_stt` / `orta`): *lojistik araclarinin yakiti kac litre*
  - **Model SQL:** `SELECT fuel_l FROM vehicle_status WHERE type = 'Lojistik';`
  - **Gold SQL:** `SELECT name, fuel_l FROM vehicle_status WHERE type = 'Lojistik';`
  - **Satır Sayısı:** Model=2 vs Gold=2
- **K03** (`konusma_dili_stt` / `zor`): *depo c de ne kadar muhimmat kalmis*
  - **Model SQL:** `SELECT di.quantity, di.unit
  FROM depot_inventory di
 JOIN depots d ON di.depot_id = d.id
 WHERE d.name = 'Depo-C (Doğu)' AND di.resource = 'mühimmat';`
  - **Gold SQL:** `SELECT d.name, di.quantity, di.unit FROM depot_inventory di JOIN depots d ON di.depot_id = d.id WHERE d.name = 'Depo-C (Doğu)' AND di.resource = 'mühimmat';`
  - **Satır Sayısı:** Model=1 vs Gold=1

### `qwen3:8b` — 1 Hata
- **M03** (`mesafe` / `zor`): *Depo-B (Kuzey) deposuna en yakın araç hangisidir?*
  - **Model SQL:** `WITH ranked AS (
    SELECT v.name AS arac, dep.name AS depo,
           dist_km(v.lat, v.lon, dep.lat, dep.lon) AS mesafe_km,
           ROW_NUMBER() OVER (PARTITION BY v.id ORDER BY dist_km(v.lat, v.lon, dep.lat, dep.lon)) AS rn
      FROM vehicle_status v
     CROSS JOIN depots dep
     WHERE dep.name = 'Depo-B (Kuzey)'
)
SELECT arac FROM ranked WHERE rn = 1;`
  - **Gold SQL:** `SELECT v.name, dist_km(v.lat, v.lon, d.lat, d.lon) AS mesafe_km FROM vehicle_status v CROSS JOIN depots d WHERE d.name = 'Depo-B (Kuzey)' ORDER BY mesafe_km ASC LIMIT 1;`
  - **Satır Sayısı:** Model=10 vs Gold=1
