# Kafka — Canlı Araç Telemetri Akışı (Producer & Consumer)

SAVDES projesinde araçlardan gelen canlı telemetri verilerinin (yakıt seviyesi vb.) **Apache Kafka** üzerinden nasıl üretildiğini, saklandığını ve birden fazla bağımsız servis tarafından kayıpsız biçimde nasıl tüketildiğini gösteren modüldür.

---

## Mimari ve Veri Akışı

```mermaid
flowchart LR
    P[demo_producer.py<br/>Araç Simülatörü] -->|JSON + key=arac<br/>localhost:9092| K[(Docker: Kafka Broker<br/>Topic: demo.yakit)]
    K -->|group.id: grup-a| C1[demo_consumer.py<br/>Grup A: İzleme / Uyarı]
    K -->|group.id: grup-b| C2[demo_consumer.py<br/>Grup B: Bağımsız Tüketici]
```

### Neden Bu Mimari?
* **Docker (Kafka Broker):** Kurulum karmaşası olmadan izole bir Kafka sunucusunu `localhost:9092` üzerinde ayağa kaldırır; mesajları diskte sıralı saklar.
* **Simülatör Rolündeki Producer:** `demo_producer.py` fiziksel araç sensörlerini taklit eder. Yarın yerine gerçek GPS/yakıt sensörleri bağlansa bile tüketici (Consumer) tarafında kod değişikliği gerekmez.
* **Kayıpsız & Çoklu Tüketim:** Bir tüketici servis kapansa bile veriler Kafka'da bekler; açıldığında kaldığı `offset`'ten devam eder. Aynı veri akışı farklı tüketici grupları (ör. veritabanı yazıcı, alarm servisi, Odoo entegrasyonu) tarafından birbirini etkilemeden okunabilir.

---

## Dosyalar

### 1. `demo_producer.py` (Sürekli Veri Üretici / Simülatör)
* `Arac-1`, `Arac-2`, `Arac-3` için `100.0 L` başlangıç yakıtıyla belirlenen aralıklarla (varsayılan **15 sn**, `--interval 30` ile değiştirilebilir) rastgele `2–8 L` tüketim simüle eder ve siz durdurana kadar (`Ctrl+C` veya Geliştirici Paneli → **Durdur**) kesintisiz çalışır.
* Yakıt `10 L` altına düştüğünde gerçekçi sürekli akış için otomatik ikmal (`100.0 L`, `"ikmal": true`) yapılır.
* Her mesajı `demo.yakit` topic'ine JSON formatında gönderir:
  ```json
  {"arac": "Arac-1", "yakit_l": 94.3, "tur": 1, "ikmal": false, "ts": "14:30:00"}
  ```
* **`key=ad`:** Aynı araca ait mesajların her zaman aynı **partition**'a düşmesini (sıra garantisi) sağlar.
* **`SIGINT` / `SIGTERM` + `flush()`:** Durdurma komutu geldiğinde parçalı uyku anında sonlanır ve `flush()` ile kuyrukta bekleyen mesajlar kaybolmadan kapanır.

### 2. `demo_consumer.py` (Sürekli Veri Tüketici)
* `demo.yakit` topic'ine abone olur ve siz durdurana kadar `poll(1.0)` ile bloke bekleyerek minimum CPU kullanımıyla mesajları çeker.
* **`auto.offset.reset: "earliest"`:** İlk kez bağlanan bir grup tüm geçmiş mesajları en baştan (`offset=0`) okur; daha önce okuyan bir grup ise kaldığı offset'ten devam eder.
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

**1. Terminal — Consumer başlat:**
```bash
source .venv/bin/activate
python Kafka/demo_consumer.py grup-a
```

**2. Terminal — Producer başlat (varsayılan 15 sn aralıkla sürekli; isteğe bağlı `--interval 30` veya `--turns 10`):**
```bash
source .venv/bin/activate
python Kafka/demo_producer.py --interval 15
# Daha düşük yük için 30 sn aralıkla:
python Kafka/demo_producer.py --interval 30
```

**Farklı bir tüketici grubuyla tüm geçmişi baştan okumak için:**
```bash
python Kafka/demo_consumer.py grup-b
```

---

## Çıktıları Okuma

**Producer çıktısı:**
```text
Tur 1
  -> Arac-1  partition=0  offset=0
  -> Arac-2  partition=0  offset=1
  -> Arac-3  partition=0  offset=2
```
* `-> Arac-1 partition=0 offset=0`: Kafka'nın mesajı sağlam teslim alıp `partition=0`, `offset=0` adresine yazdığının onayıdır. *(Asenkron çalışma nedeniyle onaylar bir sonraki turun altında görünebilir, normaldir.)*

**Consumer çıktısı:**
```text
[grup-a] dinleniyor... (Ctrl+C ile cik)
[grup-a] partition=0 offset=0 Arac-1: 95.4 L
...
[grup-a] partition=0 offset=36 Arac-1: 27.8 L   <-- DUSUK YAKIT
```
* Producer ve Consumer'daki `partition` + `offset` değerlerinin eşleşmesi, mesajların eksiksiz ve sıralı aktığını gösterir.
* Aynı grupla (`grup-a`) yeniden başlatıldığında eski mesajların tekrar basılmaması normaldir; Kafka grubun en son okuduğu offset'i hatırlar.
