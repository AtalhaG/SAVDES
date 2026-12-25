# Kafka — Canlı Araç Telemetri Akışı (Demo Producer & Consumer)

> **Demo / Prototip Notu:** Bu klasördeki `demo_producer.py` ve `demo_consumer.py` betikleri, olay güdümlü akış mimarisini doğrulamak için hazırlanmış **10 araçlık Faz 1 demo** bileşenleridir. Projenin ana hedefi olan **ani/yüksek hacimli (burst) veri akışında veritabanını yormadan ve veri kaybı olmadan kayıt/entegrasyon** (çoklu partition, backpressure, yüksek hızlı toplu yazım, DLQ ve ölçekli depolama) bir sonraki geliştirme fazında bu çekirdek üzerine inşa edilecektir.

SAVDES projesinde araçlardan gelen canlı telemetri verilerinin (yakıt, mühimmat, GPS konumu) **Apache Kafka** üzerinden nasıl üretildiğini, saklandığını ve hem **Komuta Ekranı** hem de bağımsız tüketici servisleri tarafından kayıpsız biçimde nasıl işlendiğini sağlayan modüldür.

---

## Mimari ve Veri Akışı

```mermaid
flowchart LR
    P[demo_producer.py<br/>10 Araçlık Simülatör] -->|JSON + key=arac<br/>localhost:9092| K[(Docker: Kafka Broker<br/>Topic: demo.yakit)]
    K -->|group.id: savdes-komuta-ekrani| UI[komuta-ekrani/<br/>Canlı Harita + 10s WAL DB Yazıcı]
    K -->|group.id: grup-a| C1[demo_consumer.py<br/>Terminal İzleme / --write-db]
```

### Neden Bu Mimari?
* **Docker (Kafka Broker):** Kurulum karmaşası olmadan izole bir Kafka sunucusunu `localhost:9092` üzerinde ayağa kaldırır; mesajları diskte sıralı saklar.
* **Simülatör Rolündeki Producer:** `demo_producer.py` fiziksel araç sensörlerini taklit eder. Yarın yerine gerçek GPS/yakıt sensörleri bağlansa bile tüketici (Consumer) tarafında kod değişikliği gerekmez.
* **Kayıpsız & Çoklu Tüketim:** Bir tüketici servis kapansa bile veriler Kafka'da bekler; açıldığında kaldığı `offset`'ten devam eder. Aynı veri akışı farklı tüketici grupları (Komuta Ekranı, terminal izleyicisi, ileride Odoo entegrasyonu) tarafından birbirini etkilemeden okunabilir.

---

## Dosyalar

### 1. `demo_producer.py` (Sürekli 10 Araçlık Telemetri Simülatörü)
* Başlangıçta `speech-to-sql/vehicles.db`'deki gerçek **10 aracı (`Araç-001` … `Araç-010`)** yükler.
* Belirlenen aralıklarla (varsayılan **15 sn**, `--interval 30` ile değiştirilebilir) yakıt tüketimi, mühimmat kullanımı ve operasyon bölgesinde devriye GPS hareketi (`lat`, `lon`) üreterek siz durdurana kadar (`Ctrl+C` veya Geliştirici Paneli → **Durdur**) kesintisiz çalışır.
* **Komutan İkmali Senkronu:** Her tur başında `vehicles.db`'yi kontrol eder; komutan Komuta Ekranı'ndan bir araca ikmal onayladıysa yeni dolu seviyeyi otomatik algılar ve oradan tüketmeye devam eder. *(Producer tek başına depo stoğundan düşüm yapmaz.)*
* Her mesajı `demo.yakit` topic'ine UTF-8 JSON formatında gönderir:
  ```json
  {"arac": "Araç-003", "yakit_l": 24.5, "muhimmat_pct": 15.0, "lat": 39.9112, "lon": 32.8315, "tur": 1, "ikmal": false, "ts": "14:30:00"}
  ```
* **`key=arac`:** Aynı araca ait mesajların her zaman aynı **partition**'a düşmesini (sıra garantisi) sağlar.
* **`SIGINT` / `SIGTERM` + `flush()`:** Durdurma komutu geldiğinde parçalı uyku anında sonlanır ve `flush()` ile kuyrukta bekleyen mesajlar kaybolmadan kapanır.

### 2. `demo_consumer.py` (Sürekli Veri Tüketici)
* `demo.yakit` topic'ine abone olur ve siz durdurana kadar `poll(1.0)` ile bloke bekleyerek minimum CPU kullanımıyla mesajları çeker.
* **`auto.offset.reset: "earliest"`:** İlk kez bağlanan bir grup tüm geçmiş mesajları en baştan (`offset=0`) okur; daha önce okuyan bir grup ise kaldığı offset'ten devam eder.
* **İsteğe Bağlı DB Yazımı (`--write-db`):** Komuta Ekranı kapalıyken de gelen verileri düzenli aralıklarla (`--flush-sec 10`) `vehicles.db`'ye WAL modunda yazabilir.
* **Uyarı & İkmal Takibi:** `yakit_l < 30.0` olduğunda `<-- DUSUK YAKIT`, ikmal yapıldığında `<-- IKMAL YAPILDI` etiketi basar.
* **`SIGINT` / `SIGTERM` + `consumer.close()`:** Hem `Ctrl+C` hem de Geliştirici Paneli üzerinden durdurulduğunda grubu düzgün kapatır ve son işlenen offset'i Kafka'ya kaydeder.

---

## Temel Kavramlar

| Kavram | Açıklama |
| :--- | :--- |
| **Topic (`demo.yakit`)** | Olayların toplandığı kanal adı. |
| **Partition** | Paralel işleme için topic'in bölündüğü şeritler. |
| **Key (`arac`)** | Mesajın hangi partition'a gideceğini belirleyen anahtar (aynı araç → aynı şerit → sıra korunur). |
| **Offset** | Her partition içindeki artan kalıcı mesaj sıra numarası (`0, 1, 2...`). |
| **Consumer Group (`group.id`)** | Aynı gruptaki consumer'lar partition'ları paylaşır; farklı gruplar tüm mesajların kendi kopyasını bağımsız okur. |

---

## Çalıştırma

### Ön Koşullar
* Docker üzerinde Kafka broker'ın `localhost:9092` portunda çalışıyor olması.
* Python ortamında `confluent-kafka` paketinin kurulu olması (`pip install confluent-kafka`).

### Komutlar

**1. Terminal — Producer başlat (varsayılan 15 sn aralıkla sürekli; isteğe bağlı `--interval 30` veya `--turns 10`):**
```bash
source .venv/bin/activate
python Kafka/demo_producer.py --interval 15
```

**2. Terminal — Bağımsız Consumer başlat (isteğe bağlı `--write-db` ile DB yazımı açılabilir):**
```bash
source .venv/bin/activate
python Kafka/demo_consumer.py grup-a
# Komuta ekranı kapalıyken DB'ye de yazmak için:
python Kafka/demo_consumer.py grup-b --write-db
```
