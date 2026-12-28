# SAVDES — Büyük Veri Kaynakları Envanteri (`DataSets/`)

Bu klasör, SAVDES projesinin **Faz 2 büyük veri akış hattı** (ani/yüksek hacimli burst veri işleme, veritabanını yormadan kayıpsız kayıt, çoklu kaynak entegrasyonu ve anomali tespiti) için toplanan ve profillenen **gerçek dünya veri setlerini** barındırır.

> **Git & Depolama Notu:** Ham veri dosyaları (~4,0 GB sıkıştırılmış / ~6,05 GB açık) `.gitignore` ile GitHub deposunun dışında tutulur; bu klasörde yalnızca bu dokümantasyon (`DataSets/README.md`) takip edilir. Aşağıdaki resmi bağlantılardan aynı veri setlerini indirip belirtilen klasör yapısına yerleştirebilirsiniz.

---

## Toplam Veri Yükü ve Çoklu Ortam Özeti

SAVDES büyük veri hattı; **3 farklı ortamdan (Kara, Deniz, Hava)**, **4 farklı dosya/sıkıştırma formatından (`CSV`, `XLSX`, `.csv.zst`, `.csv.xz`)** ve **3 farklı zaman damgası standardından** gelen heterojen akışları tek mimaride birleştirmek üzere tasarlanmıştır.

| Ortam | Veri Seti | Disk Boyutu | Açık (Ham) Boyut | Satır Sayısı | Platform / Kayıt | Format & Zaman Standardı |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Kara** | Michigan VED (`VED-master/`) | 3,0 GB | 2,98 GB | **22.436.808** | 384 araç *(54 hafta)* | `CSV` + `XLSX` · Göreli (`DayNum` + `ms`) |
| **Deniz** | NOAA MarineCadastre AIS 2026 | 661 MB | ~2,31 GB | **24.555.549** | 20.680 gemi *(3 gün)* | `.csv.zst` · ISO (`YYYY-MM-DD HH:MM:SS`) |
| **Hava** | OpenSky Network ADS-B (`opensky/`) | 329 MB | ~0,75 GB | **1.164.381** + 616.743 meta | 373 uçuş ID + 616K uçak DB | `.csv.xz` + `CSV` · Unix Epoch *(sn)* |
| **TOPLAM** | **3 Farklı Ortam (Müşterek)** | **~4,0 GB** | **~6,05 GB** | **~48,8 Milyon Satır** | **21.000+ aktif platform** | **4 format · 3 zaman standardı** |

*(Not: Faz 1 demoda kullanılan 10 araçlık sentetik SQLite veritabanı [`speech-to-sql/vehicles.db`](../speech-to-sql/README.md) bu klasörden bağımsız olarak korunmaktadır.)*

---

## 1. Kara Araçları — Michigan VED (Vehicle Energy Dataset)

* **Klasör:** `DataSets/VED-master/`
* **Kaynak & İndirme:** [https://github.com/gsoh/VED](https://github.com/gsoh/VED) *(IEEE Transactions on Intelligent Transportation Systems, 2020 — University of Michigan, Ann Arbor)*
* **Ölçek:** **54 haftalık dinamik CSV** (`VED_DynamicData_Part1/` + `VED_DynamicData_Part2/`, toplam **2,98 GB**, **22.436.808 satır**; tek bir haftalık dosyada ~489.414 satır / 258 aktif araç) + **2 statik Excel dosyası**.

### İçerik ve Sütun Yapısı
1. **Statik Araç Profilleri (2 Excel — 384 Araç):**
   * `VED_Static_Data_ICE&HEV.xlsx` (**357 araç:** `264 ICE` benzinli, `93 HEV` hibrit)
   * `VED_Static_Data_PHEV&EV.xlsx` (**27 araç:** `24 PHEV` şarjlı hibrit, `3 EV` elektrikli)
   * Sütunlar: `VehId`, araç/motor tipi, `Vehicle Class` (`Car`, `SUV`), motor hacmi, şanzıman, çekiş, `Generalized_Weight`.
2. **Dinamik Telemetri (54 CSV — 22 Sütun):**
   * **Kimlik & Zaman:** `DayNum`, `VehId`, `Trip`, `Timestamp(ms)`
   * **Konum & Hız:** `Latitude[deg]` (%100), `Longitude[deg]` (%100), `Vehicle Speed[km/h]` (%99,8)
   * **Motor & Yakıt Sensörleri:** `Engine RPM[RPM]` (%99,1), `MAF[g/sec]` (%81,7), `Absolute Load[%]` (%73,5), `Fuel Rate[L/hr]` (**%3,3**), `OAT[DegC]`, yakıt düzeltme (`Short/Long Term Fuel Trim`)
   * **Hibrit/Elektrikli:** `HV Battery SOC[%]` (%11,3), `HV Battery Current[A]`, `HV Battery Voltage[V]`, klima/ısıtıcı güç tüketimi.

### Tespit Edilen Gerçek Dünya Veri Özellikleri
* Çoğu aracın OBD-II portu doğrudan `Fuel Rate[L/hr]` üretmediği için (%96,7 `NaN`), akış zenginleştirme (*stream enrichment*) aşamasında `MAF[g/sec]` değerinden fizik formülüyle anlık yakıt tüketimi türetilir: `fuel_lph ≈ MAF * 0.3287 L/saat`.
* İki statik Excel dosyasında aynı kavram farklı sütun adlarıyla yer alır (`Vehicle Type` vs. `EngineType`) ve eksik değerler `'NO DATA'` metniyle gelir.

---

## 2. Deniz Araçları — NOAA MarineCadastre AIS (2026)

* **Dosyalar:** `DataSets/ais-2026-01-01.csv.zst`, `ais-2026-01-02.csv.zst`, `ais-2026-01-03.csv.zst`
* **Kaynak & İndirme:** [https://marinecadastre.gov/ais/](https://marinecadastre.gov/ais/) *(NOAA Office for Coastal Management — üyeliksiz doğrudan günlük `.csv.zst` arşivi; disk tasarrufu için ardışık 2–3 günlük dosya yeterlidir)*
* **Ölçek:** Diskte **661 MB** (`.csv.zst`), açıldığında **~2,31 GB**, toplam **24.555.549 satır** ve **20.680 benzersiz gemi**:
  * `ais-2026-01-01.csv.zst`: 8.497.825 satır (~0,80 GB açık · 17.123 gemi)
  * `ais-2026-01-02.csv.zst`: 7.661.124 satır (~0,72 GB açık · 17.478 gemi)
  * `ais-2026-01-03.csv.zst`: 8.396.600 satır (~0,79 GB açık · 17.311 gemi)

### İçerik ve Sütun Yapısı (17 Sütun)
* **Kimlik & Zaman:** `mmsi` (%100 — benzersiz gemi ID), `base_date_time` (%100 — ISO zaman damgası), `vessel_name` (%100), `call_sign` (%89,3), `imo` (%37,4)
* **Konum & Seyir:** `latitude` (%100), `longitude` (%100), `sog` (%99,8 — hız, knot), `cog` (%83,1 — rota açısı), `heading` (%51,9 — pruva yönü), `status` (%68,3 — seyir durumu)
* **Gemi & Kargo:** `vessel_type` (%99,4 — ör. `31` Çekici, `37` Yat/Gezi, `52` Römorkör, `60` Yolcu, `30` Balıkçı, `70` Kargo), `length` (%98,3), `width` (%97,2), `draft` (%57,9), `cargo` (%70,5), `transceiver` (%100)

### Teknik Not
* Python 3.15 standart kütüphanesindeki `compression.zstd` modülü ile `.csv.zst` dosyaları diske açılmadan doğrudan sıkıştırılmış halinden yüksek hızla okunup Kafka akışına beslenebilir.
* 20.680 eşzamanlı gemi ile **yüksek eşzamanlılık / ani yük (burst) stres testleri** için ana kaynağı oluşturur.

---

## 3. Hava Araçları — OpenSky Network (ADS-B & Küresel Uçak Veritabanı)

* **Klasör:** `DataSets/opensky/`
* **Kaynak & İndirme:**
  * Genel bilimsel veri portalı: [https://opensky-network.org/data/scientific](https://opensky-network.org/data/scientific)
  * Doğrudan S3 indirme havuzu: [https://s3.opensky-network.org/data-samples/](https://s3.opensky-network.org/data-samples/)
    * Metadata: `metadata/aircraft-database-complete-2025-08.csv`
    * Uçuş Telemetrisi *(Climbing Aircraft Dataset — R. Alligier & D. Gianazza, Transportation Research Part C)*: `publication-data/climbing-aircraft-dataset/trajs/E190_test.csv.xz` ve `E190_valid.csv.xz`
* **Ölçek:** Diskte **329 MB**, açıldığında **~0,75 GB**:
  * `aircraft-database-complete-2025-08.csv`: **103 MB** · **616.743 kayıtlı uçak** · 32 sütun
  * `E190_test.csv.xz`: 122 MB (~0,35 GB açık) · **630.796 satır** · 273 benzersiz `icao24`
  * `E190_valid.csv.xz`: 104 MB (~0,30 GB açık) · **533.585 satır** · 100 benzersiz `icao24`
  * **Toplam Uçuş Telemetrisi:** **1.164.381 satır** · **56 sütun**

### İçerik ve Sütun Yapısı
1. **Küresel Uçak Metadata (`aircraft-database-complete-2025-08.csv` — 32 Sütun):**
   * `icao24`, `registration`, `manufacturerName`, `model`, `typecode`, `operator`, `operatorIcao`, `country`, `engines`, `built`, `categoryDescription`, `adsb`, `modes`, `status`.
2. **Dinamik ADS-B Uçuş Telemetrisi (`.csv.xz` — 56 Sütun):**
   * **Kimlik & Zaman (%100):** `time` (Unix epoch saniye), `timestep`, `icao24`, `callsign`, `segment`, `modeltype`, `operator`, `fromICAO`, `toICAO`
   * **3D Konum & Uçuş Dinamiği (%100):** `lat`, `lon`, `baroaltitude` *(barometrik irtifa, m)*, `heading`, `velocity` *(m/s)*, `tas` *(gerçek hava hızı)*, `vertratecorr` *(tırmanma hızı)*, Kalman filtreli irtifa/hız ve **`outliers`** *(aykırı veri bayrağı)*
   * **Performans & Enerji (%82–89):** `distance_from_dep`, `trip_distance`, `massPast` *(tahmini kütle, kg)*, `mseEnergyRatePast`
   * **Atmosfer & Rüzgar (%100):** `u`, `v` *(rüzgar bileşenleri)*, `temp` *(Kelvin)* ve 1.000 m – 11.000 m arası irtifa sıcaklık profilleri (`temp1000kalman` … `temp11000kalman`).

### Tespit Edilen Gerçek Dünya Veri Özellikleri
* `aircraft-database-complete-2025-08.csv` dosyasında sütun adları tek tırnakla (`'icao24'`) sarılıdır ve bazı satırlarda 131 KB'ı aşan kirli alanlar bulunur (`csv.field_size_limit` ayarı + temizleme/DLQ gerektirir).
* `.csv.xz` dosyaları Python standart kütüphanesindeki `lzma` modülüyle diske açmadan doğrudan akışa okunabilir.

---

## Beklenen Yerel Klasör Yapısı

Verileri indirdikten sonra `savdes/DataSets/` altında şu şekilde konumlandırın:

```text
DataSets/
├── README.md
├── VED-master/
│   └── Data/
│       ├── VED_DynamicData_Part1/   # 22 haftalık CSV
│       ├── VED_DynamicData_Part2/   # 32 haftalık CSV
│       ├── VED_Static_Data_ICE&HEV.xlsx
│       └── VED_Static_Data_PHEV&EV.xlsx
├── ais-2026-01-01.csv.zst
├── ais-2026-01-02.csv.zst
├── ais-2026-01-03.csv.zst
└── opensky/
    ├── aircraft-database-complete-2025-08.csv
    ├── E190_test.csv.xz
    └── E190_valid.csv.xz
```
