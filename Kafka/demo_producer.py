#!/usr/bin/env python3
"""
demo_producer.py - Kafka surekli arac yakit telemetri ureticisi (simulasyon)

3 arac belirlenen araliklarla (varsayilan 15 sn) yakit seviyesini 'demo.yakit'
topic'ine gonderir. Siz durdurana kadar (Ctrl+C veya Gelistirici Paneli -> Durdur)
kesintisiz calisir. Yakit kritik esigin altina inince otomatik ikmal yapilir.

Kullanim:
  python demo_producer.py                 # 15 sn aralikla surekli calisir
  python demo_producer.py --interval 30   # 30 sn aralikla surekli calisir
  python demo_producer.py --turns 10      # Sadece 10 tur gonderip durur
"""
import argparse
import json
import random
import signal
import sys
import time
from datetime import datetime

from confluent_kafka import Producer

TOPIC = "demo.yakit"
ARACLAR = {"Arac-1": 100.0, "Arac-2": 100.0, "Arac-3": 100.0}  # baslangic yakiti (litre)
IKMAL_ESIK_L = 10.0

_running = True


def _handle_stop(signum, _frame):
    global _running
    _running = False


def teslim_raporu(err, msg):
    """Kafka mesaji aldigini onayladiginda cagrilir (poll/flush sirasinda)."""
    if err is not None:
        print(f"  HATA: {err}", flush=True)
    else:
        print(
            f"  -> {msg.key().decode()}  partition={msg.partition()}  offset={msg.offset()}",
            flush=True,
        )


def interruptible_sleep(seconds: float):
    """Durdurma sinyali geldiginde beklemeden aninda cikabilmek icin parcali uyku."""
    end = time.monotonic() + seconds
    while _running and time.monotonic() < end:
        time.sleep(min(0.5, max(0.0, end - time.monotonic())))


def main():
    parser = argparse.ArgumentParser(description="Kafka surekli yakit telemetri ureticisi")
    parser.add_argument(
        "--interval", type=float, default=15.0,
        help="Turlar arasi bekleme suresi (saniye, varsayilan: 15)"
    )
    parser.add_argument(
        "--turns", type=int, default=0,
        help="Maksimum tur sayisi (0 = siz durdurana kadar surekli)"
    )
    parser.add_argument(
        "--broker", type=str, default="localhost:9092",
        help="Kafka broker adresi (varsayilan: localhost:9092)"
    )
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    producer = Producer({"bootstrap.servers": args.broker})
    mod = "surekli" if args.turns <= 0 else f"{args.turns} tur"
    print(
        f"[Producer] Basladi | topic={TOPIC} | aralik={args.interval}s | mod={mod} (Ctrl+C ile durdur)",
        flush=True,
    )

    tur = 0
    try:
        while _running:
            tur += 1
            zaman = datetime.now().strftime("%H:%M:%S")
            print(f"[{zaman}] Tur {tur}", flush=True)

            for ad in ARACLAR:
                ikmal = False
                yeni_yakit = ARACLAR[ad] - random.uniform(2, 8)
                if yeni_yakit <= IKMAL_ESIK_L:
                    ARACLAR[ad] = 100.0
                    ikmal = True
                else:
                    ARACLAR[ad] = yeni_yakit

                mesaj = {
                    "arac": ad,
                    "yakit_l": round(ARACLAR[ad], 1),
                    "tur": tur,
                    "ikmal": ikmal,
                    "ts": zaman,
                }
                producer.produce(
                    TOPIC,
                    key=ad,
                    value=json.dumps(mesaj),
                    callback=teslim_raporu,
                )

            producer.poll(0)

            if args.turns > 0 and tur >= args.turns:
                break

            interruptible_sleep(args.interval)
    finally:
        print("[Producer] Kapaniyor, bekleyen mesajlar gonderiliyor...", flush=True)
        producer.flush(timeout=5.0)
        print("[Producer] Temiz sekilde durduruldu.", flush=True)


if __name__ == "__main__":
    main()
