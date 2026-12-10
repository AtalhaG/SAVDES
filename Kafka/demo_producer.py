#!/usr/bin/env python3
"""
demo_producer.py - Kafka surekli arac telemetri ureticisi (simulasyon)

vehicles.db'deki gercek 10 araci (Araç-001 .. Araç-010) baslangic durumu olarak
yukler ve belirlenen araliklarla (varsayilan 15 sn) yakit, muhimmat ve GPS
konumu degisimlerini 'demo.yakit' topic'ine gonderir.

Siz durdurana kadar (Ctrl+C veya Gelistirici Paneli -> Durdur) kesintisiz calisir.

Kullanim:
  python Kafka/demo_producer.py                 # 15 sn aralikla surekli calisir
  python Kafka/demo_producer.py --interval 30   # 30 sn aralikla surekli calisir
  python Kafka/demo_producer.py --turns 10      # Sadece 10 tur gonderip durur
"""
import argparse
import json
import os
import random
import signal
import sqlite3
import time
from datetime import datetime

from confluent_kafka import Producer

TOPIC = "demo.yakit"
KAFKA_DIR = os.path.dirname(os.path.abspath(__file__))
SAVDES_ROOT = os.path.dirname(KAFKA_DIR)
VEHICLES_DB = os.path.join(SAVDES_ROOT, "speech-to-sql", "vehicles.db")

# Ankara operasyon bolgesi sinirlari (haritada gorunur kalmasi icin)
LAT_MIN, LAT_MAX = 39.898, 39.972
LON_MIN, LON_MAX = 32.818, 32.922

DEFAULT_FLEET = [
    {"name": "Araç-001", "fuel_l": 120.0, "consumption_lph": 30.0, "ammo_pct": 25.0, "lat": 39.9208, "lon": 32.8541},
    {"name": "Araç-002", "fuel_l": 350.0, "consumption_lph": 50.0, "ammo_pct": 70.0, "lat": 39.9334, "lon": 32.8597},
    {"name": "Araç-003", "fuel_l": 30.0,  "consumption_lph": 20.0, "ammo_pct": 15.0, "lat": 39.9100, "lon": 32.8300},
    {"name": "Araç-004", "fuel_l": 500.0, "consumption_lph": 25.0, "ammo_pct": 100.0,"lat": 39.9450, "lon": 32.8800},
    {"name": "Araç-005", "fuel_l": 70.0,  "consumption_lph": 45.0, "ammo_pct": 40.0, "lat": 39.9000, "lon": 32.8700},
    {"name": "Araç-006", "fuel_l": 60.0,  "consumption_lph": 12.0, "ammo_pct": 85.0, "lat": 39.9550, "lon": 32.8400},
    {"name": "Araç-007", "fuel_l": 200.0, "consumption_lph": 28.0, "ammo_pct": 18.0, "lat": 39.9250, "lon": 32.9000},
    {"name": "Araç-008", "fuel_l": 280.0, "consumption_lph": 55.0, "ammo_pct": 55.0, "lat": 39.9150, "lon": 32.8900},
    {"name": "Araç-009", "fuel_l": 150.0, "consumption_lph": 30.0, "ammo_pct": 100.0,"lat": 39.9380, "lon": 32.8200},
    {"name": "Araç-010", "fuel_l": 15.0,  "consumption_lph": 10.0, "ammo_pct": 60.0, "lat": 39.9600, "lon": 32.8650},
]

_running = True


def _handle_stop(signum, _frame):
    global _running
    _running = False


def load_fleet_from_db() -> list[dict]:
    """Baslangic arac durumlarini vehicles.db'den okur (yoksa varsayilan liste)."""
    if not os.path.exists(VEHICLES_DB):
        return [dict(v) for v in DEFAULT_FLEET]
    try:
        con = sqlite3.connect(f"file:{VEHICLES_DB}?mode=ro", uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT name, fuel_l, consumption_lph, ammo_pct, lat, lon FROM vehicles ORDER BY id ASC"
        ).fetchall()
        con.close()
        if rows:
            return [dict(r) for r in rows]
    except Exception:
        pass
    return [dict(v) for v in DEFAULT_FLEET]


def sync_commander_resupplies(fleet: list[dict]):
    """Komutan panelden ikmal onayladiysa DB'deki yeni dolu degerleri simule edilen filoya alir."""
    if not os.path.exists(VEHICLES_DB):
        return
    try:
        con = sqlite3.connect(f"file:{VEHICLES_DB}?mode=ro", uri=True, timeout=3.0)
        rows = {
            r[0]: (float(r[1]), float(r[2]))
            for r in con.execute("SELECT name, fuel_l, ammo_pct FROM vehicles")
        }
        con.close()
    except Exception:
        return

    for v in fleet:
        if v["name"] not in rows:
            continue
        db_fuel, db_ammo = rows[v["name"]]
        if db_fuel > v["fuel_l"] + 5.0:
            print(f"  ⛽ [Komutan ikmali] {v['name']} yakıt: {v['fuel_l']:.1f} -> {db_fuel:.1f} L", flush=True)
            v["fuel_l"] = db_fuel
        if db_ammo > v["ammo_pct"] + 5.0:
            print(f"  🎯 [Komutan ikmali] {v['name']} mühimmat: %{v['ammo_pct']:.1f} -> %{db_ammo:.1f}", flush=True)
            v["ammo_pct"] = db_ammo


def teslim_raporu(err, msg):
    """Kafka mesaji aldigini onayladiginda cagrilir (poll/flush sirasinda)."""
    if err is not None:
        print(f"  HATA: {err}", flush=True)
    else:
        print(
            f"  -> {msg.key().decode('utf-8')}  partition={msg.partition()}  offset={msg.offset()}",
            flush=True,
        )


def interruptible_sleep(seconds: float):
    """Durdurma sinyali geldiginde beklemeden aninda cikabilmek icin parcali uyku."""
    end = time.monotonic() + seconds
    while _running and time.monotonic() < end:
        time.sleep(min(0.5, max(0.0, end - time.monotonic())))


def main():
    parser = argparse.ArgumentParser(description="Kafka surekli arac telemetri ureticisi")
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

    fleet = load_fleet_from_db()
    # Her arac icin makul dolum kapasitesi
    tank_cap = {v["name"]: max(120.0, round(v["consumption_lph"] * 7, 1)) for v in fleet}

    producer = Producer({"bootstrap.servers": args.broker})
    mod = "surekli" if args.turns <= 0 else f"{args.turns} tur"
    print(
        f"[Producer] Basladi | {len(fleet)} arac | topic={TOPIC} | aralik={args.interval}s | mod={mod}",
        flush=True,
    )

    tur = 0
    try:
        while _running:
            tur += 1
            sync_commander_resupplies(fleet)
            zaman = datetime.now().strftime("%H:%M:%S")
            print(f"[{zaman}] Tur {tur}", flush=True)

            for v in fleet:
                ad = v["name"]
                ikmal = False

                # Tuketim hizina orantili yakit dususu (~10-15 dk operasyon adimi)
                burn = v["consumption_lph"] * random.uniform(0.12, 0.25)
                yeni_yakit = v["fuel_l"] - burn
                if yeni_yakit <= 8.0:
                    v["fuel_l"] = tank_cap[ad]
                    ikmal = True
                else:
                    v["fuel_l"] = yeni_yakit

                # Hafif muhimmat kullanimi (ara sira) ve kritik altinda ikmal
                if random.random() < 0.35:
                    v["ammo_pct"] = max(0.0, v["ammo_pct"] - random.uniform(1.0, 4.0))
                if v["ammo_pct"] <= 5.0:
                    v["ammo_pct"] = 90.0
                    ikmal = True

                # Haritada gorunur devriye hareketi
                v["lat"] = min(LAT_MAX, max(LAT_MIN, v["lat"] + random.uniform(-0.0022, 0.0022)))
                v["lon"] = min(LON_MAX, max(LON_MIN, v["lon"] + random.uniform(-0.0025, 0.0025)))

                mesaj = {
                    "arac": ad,
                    "yakit_l": round(v["fuel_l"], 1),
                    "muhimmat_pct": round(v["ammo_pct"], 1),
                    "lat": round(v["lat"], 4),
                    "lon": round(v["lon"], 4),
                    "tur": tur,
                    "ikmal": ikmal,
                    "ts": zaman,
                }
                producer.produce(
                    TOPIC,
                    key=ad.encode("utf-8"),
                    value=json.dumps(mesaj, ensure_ascii=False).encode("utf-8"),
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
