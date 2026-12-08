#!/usr/bin/env python3
"""
demo_consumer.py - Kafka surekli yakit telemetri tuketicisi (consumer)

'demo.yakit' topic'ini siz durdurana kadar (Ctrl+C veya Gelistirici Paneli -> Durdur)
kesintisiz dinler. Mesaj beklerken poll(1.0) bloke ederek minimum CPU kullanir.
Yakit 30 litrenin altina inince uyari, ikmal yapildiginda bilgi verir.

Kullanim (grup adini arguman olarak ver):
  python demo_consumer.py grup-a
  python demo_consumer.py grup-b
"""
import json
import signal
import sys

from confluent_kafka import Consumer, KafkaException

TOPIC = "demo.yakit"
GRUP = sys.argv[1] if len(sys.argv) > 1 else "grup-a"
ESIK_L = 30.0

_running = True


def _handle_stop(signum, _frame):
    global _running
    _running = False


def main():
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    consumer = Consumer({
        "bootstrap.servers": "localhost:9092",
        "group.id": GRUP,                  # ayni gruptaki tuketiciler partition'lari paylasir
        "auto.offset.reset": "earliest",   # grup ilk kez geliyorsa en bastan oku
    })
    consumer.subscribe([TOPIC])
    print(f"[{GRUP}] dinleniyor... (topic={TOPIC}, Ctrl+C ile cik)", flush=True)

    try:
        while _running:
            msg = consumer.poll(1.0)       # en fazla 1 sn bloke bekle (dusuk CPU)
            if msg is None:
                continue
            if msg.error():
                raise KafkaException(msg.error())

            veri = json.loads(msg.value().decode("utf-8"))
            zaman = veri.get("ts", "")
            zaman_str = f"[{zaman}] " if zaman else ""
            satir = (
                f"[{GRUP}] {zaman_str}partition={msg.partition()} offset={msg.offset()} "
                f"{veri['arac']}: {veri['yakit_l']} L"
            )
            if veri.get("ikmal"):
                satir += "   <-- IKMAL YAPILDI"
            elif veri["yakit_l"] < ESIK_L:
                satir += "   <-- DUSUK YAKIT"
            print(satir, flush=True)
    finally:
        print(f"[{GRUP}] kapaniyor, offset kaydediliyor...", flush=True)
        consumer.close()                   # gruptan duzgun ayril, offset'i kaydet
        print(f"[{GRUP}] temiz sekilde durduruldu.", flush=True)


if __name__ == "__main__":
    main()
