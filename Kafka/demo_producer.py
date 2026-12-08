#!/usr/bin/env python3
"""
demo_producer.py - Kafka'yi anlamak icin basit uretici (producer)

3 arac her saniye yakit seviyesini 'demo.yakit' topic'ine gonderir.
  - key   = arac adi  -> ayni arac her zaman ayni partition'a gider
  - value = JSON mesaj (arac, yakit, tur)

Kullanim:
  python demo_producer.py        # 15 tur gonderir
  python demo_producer.py 40     # 40 tur gonderir
"""
import json
import random
import sys
import time

from confluent_kafka import Producer

TOPIC = "demo.yakit"
ARACLAR = {"Arac-1": 100.0, "Arac-2": 100.0, "Arac-3": 100.0}  # baslangic yakiti (litre)
TUR_SAYISI = int(sys.argv[1]) if len(sys.argv) > 1 else 15

# Kafka'ya baglanti: tek broker, kendi bilgisayarimizda
producer = Producer({"bootstrap.servers": "localhost:9092"})


def teslim_raporu(err, msg):
    """Kafka mesaji aldigini onayladiginda cagrilir (poll/flush sirasinda)."""
    if err is not None:
        print(f"  HATA: {err}")
    else:
        # Mesajin hangi partition'a ve hangi sira numarasina (offset) yazildigini gosterir
        print(f"  -> {msg.key().decode()}  partition={msg.partition()}  offset={msg.offset()}")


for tur in range(1, TUR_SAYISI + 1):
    print(f"Tur {tur}")
    for ad in ARACLAR:
        # Yakit her turda rastgele azalir
        ARACLAR[ad] = max(0.0, ARACLAR[ad] - random.uniform(2, 8))
        mesaj = {"arac": ad, "yakit_l": round(ARACLAR[ad], 1), "tur": tur}
        producer.produce(
            TOPIC,
            key=ad,                       # key'e gore partition secilir
            value=json.dumps(mesaj),
            callback=teslim_raporu,
        )
    producer.poll(0)                      # onay geri cagrilarini isle
    time.sleep(1)

producer.flush()                          # kuyrukta bekleyen her sey gidene kadar bekle
print("Bitti.")