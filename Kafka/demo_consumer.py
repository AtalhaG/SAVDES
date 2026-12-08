#!/usr/bin/env python3
"""
demo_consumer.py - Kafka'yi anlamak icin basit tuketici (consumer)

'demo.yakit' topic'ini okur, her mesajin partition ve offset bilgisini yazdirir,
yakit 30 litrenin altina inince uyari verir.

Kullanim (grup adini arguman olarak ver):
  python demo_consumer.py grup-a
  python demo_consumer.py grup-b
"""
import json
import sys

from confluent_kafka import Consumer, KafkaException

TOPIC = "demo.yakit"
GRUP = sys.argv[1] if len(sys.argv) > 1 else "grup-a"
ESIK_L = 30.0

consumer = Consumer({
    "bootstrap.servers": "localhost:9092",
    "group.id": GRUP,                  # ayni gruptaki tuketiciler partition'lari paylasir
    "auto.offset.reset": "earliest",   # grup ilk kez geliyorsa en bastan oku
})
consumer.subscribe([TOPIC])
print(f"[{GRUP}] dinleniyor... (Ctrl+C ile cik)")

try:
    while True:
        msg = consumer.poll(1.0)       # en fazla 1 sn bekle
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())

        veri = json.loads(msg.value().decode("utf-8"))
        satir = (f"[{GRUP}] partition={msg.partition()} offset={msg.offset()} "
                 f"{veri['arac']}: {veri['yakit_l']} L")
        if veri["yakit_l"] < ESIK_L:
            satir += "   <-- DUSUK YAKIT"
        print(satir)
except KeyboardInterrupt:
    pass
finally:
    consumer.close()                   # grubdan duzgun ayril, offset'i kaydetw