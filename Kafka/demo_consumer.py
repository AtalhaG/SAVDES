#!/usr/bin/env python3
"""
demo_consumer.py - Kafka surekli arac telemetri tuketicisi (consumer)

'demo.yakit' topic'ini siz durdurana kadar (Ctrl+C veya Gelistirici Paneli -> Durdur)
kesintisiz dinler. Istege bagli --write-db bayragi ile verileri duzenli araliklarla
vehicles.db'ye de yazar (komuta-ekrani zaten kendi icinde DB yazimini yapar).

Kullanim:
  python Kafka/demo_consumer.py grup-a
  python Kafka/demo_consumer.py grup-b --write-db
"""
import argparse
import json
import os
import re
import signal
import sqlite3
import time
from datetime import datetime

from confluent_kafka import Consumer, KafkaException

TOPIC = "demo.yakit"
ESIK_L = 30.0
KAFKA_DIR = os.path.dirname(os.path.abspath(__file__))
SAVDES_ROOT = os.path.dirname(KAFKA_DIR)
VEHICLES_DB = os.path.join(SAVDES_ROOT, "speech-to-sql", "vehicles.db")

_running = True


def _handle_stop(signum, _frame):
    global _running
    _running = False


def normalize_vehicle_name(name: str) -> str:
    """Eski 'Arac-1' formatini 'Araç-001' ile eslestirir."""
    m = re.match(r"^Ara[cç]-(\d+)$", str(name).strip(), re.IGNORECASE)
    if m:
        return f"Araç-{int(m.group(1)):03d}"
    return str(name).strip()


def flush_batch_to_db(dirty: dict[str, dict]):
    if not dirty or not os.path.exists(VEHICLES_DB):
        return
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    con = sqlite3.connect(VEHICLES_DB, timeout=5.0)
    try:
        con.execute("PRAGMA journal_mode=WAL;")
        con.execute("PRAGMA busy_timeout=5000;")
        for name, v in dirty.items():
            fields = ["fuel_l = ?", "updated_at = ?"]
            params = [v["yakit_l"], now_iso]
            if "muhimmat_pct" in v and v["muhimmat_pct"] is not None:
                fields.append("ammo_pct = ?")
                params.append(v["muhimmat_pct"])
            if "lat" in v and "lon" in v and v["lat"] is not None and v["lon"] is not None:
                fields.extend(["lat = ?", "lon = ?"])
                params.extend([v["lat"], v["lon"]])
            params.append(name)
            con.execute(f"UPDATE vehicles SET {', '.join(fields)} WHERE name = ?", params)
        con.commit()
    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser(description="Kafka arac telemetri tuketicisi")
    parser.add_argument("group", nargs="?", default="grup-a", help="Consumer group adi (varsayilan: grup-a)")
    parser.add_argument("--broker", type=str, default="localhost:9092", help="Kafka broker adresi")
    parser.add_argument("--write-db", action="store_true", help="Gelen verileri duzenli araliklarla vehicles.db'ye yaz")
    parser.add_argument("--flush-sec", type=float, default=10.0, help="DB yazma araligi (saniye)")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    consumer = Consumer({
        "bootstrap.servers": args.broker,
        "group.id": args.group,
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([TOPIC])
    db_info = f" | DB yazma AKTIF ({args.flush_sec}s)" if args.write_db else ""
    print(f"[{args.group}] dinleniyor... (topic={TOPIC}{db_info}, Ctrl+C ile cik)", flush=True)

    dirty: dict[str, dict] = {}
    last_flush = time.monotonic()

    try:
        while _running:
            msg = consumer.poll(1.0)
            now_m = time.monotonic()

            if args.write_db and dirty and (now_m - last_flush >= args.flush_sec):
                try:
                    flush_batch_to_db(dirty)
                    print(f"[{args.group}] 💾 {len(dirty)} arac veritabanina yazildi.", flush=True)
                    dirty.clear()
                    last_flush = now_m
                except Exception as e:
                    print(f"[{args.group}] ⚠️ DB yazma hatasi: {e}", flush=True)

            if msg is None:
                continue
            if msg.error():
                raise KafkaException(msg.error())

            veri = json.loads(msg.value().decode("utf-8"))
            arac = normalize_vehicle_name(veri.get("arac", "Araç"))
            yakit = veri.get("yakit_l", 0.0)
            ammo = veri.get("muhimmat_pct")
            zaman = veri.get("ts", "")
            zaman_str = f"[{zaman}] " if zaman else ""
            ammo_str = f" | Mühimmat: %{ammo}" if ammo is not None else ""

            satir = (
                f"[{args.group}] {zaman_str}partition={msg.partition()} offset={msg.offset()} "
                f"{arac}: {yakit} L{ammo_str}"
            )
            if veri.get("ikmal"):
                satir += "   <-- IKMAL YAPILDI"
            elif yakit < ESIK_L:
                satir += "   <-- DUSUK YAKIT"
            print(satir, flush=True)

            if args.write_db:
                dirty[arac] = veri
    finally:
        if args.write_db and dirty:
            try:
                flush_batch_to_db(dirty)
            except Exception:
                pass
        print(f"[{args.group}] kapaniyor, offset kaydediliyor...", flush=True)
        consumer.close()
        print(f"[{args.group}] temiz sekilde durduruldu.", flush=True)


if __name__ == "__main__":
    main()
