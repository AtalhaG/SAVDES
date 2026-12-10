"""
kafka_feed.py — Canlı Olay Akışı, Panel Senkronu & Periyodik SQLite DB Yazıcı
=============================================================================
- Kafka broker (localhost:9092) ayaktaysa 'demo.yakit' topic'inden gelen canlı
  mesajları arka planda dinler.
- Gelen araç verilerini (yakıt, mühimmat, konum) ANINDA belleğe alıp Komuta
  Ekranı harita/KPI/önerilerine yansıtır.
- Sistem yükünü düşük tutmak için değişen araçları düzenli aralıklarla
  (varsayılan 10 sn) tek bir SQLite WAL transaction'ı ile vehicles.db'ye yazar.
- Kafka kapalıysa çökmeden yerel veritabanı/komutan olaylarıyla çalışır.
"""

import atexit
import json
import os
import re
import socket
import sqlite3
import threading
import time
from collections import deque
from datetime import datetime

KOMUTA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAVDES_ROOT = os.path.dirname(KOMUTA_DIR)
VEHICLES_DB = os.path.join(SAVDES_ROOT, "speech-to-sql", "vehicles.db")


def normalize_vehicle_name(name: str) -> str:
    """Eski 'Arac-1' formatını veritabanındaki 'Araç-001' ile eşleştirir."""
    m = re.match(r"^Ara[cç]-(\d+)$", str(name).strip(), re.IGNORECASE)
    if m:
        return f"Araç-{int(m.group(1)):03d}"
    return str(name).strip()


class LiveEventFeed:
    def __init__(
        self,
        broker: str = "127.0.0.1:9092",
        topic: str = "demo.yakit",
        db_flush_interval: float = 10.0,
    ):
        self.broker = broker
        self.topic = topic
        self.db_flush_interval = db_flush_interval

        self._lock = threading.Lock()
        self._db_lock = threading.Lock()
        self._events: deque[dict] = deque(maxlen=30)
        self._msg_timestamps: deque[float] = deque(maxlen=400)
        self._live_vehicles: dict[str, dict] = {}
        self._dirty_vehicles: dict[str, dict] = {}

        self._kafka_connected = False
        self._last_event_time = time.time()
        self._last_db_sync: str | None = None
        self._db_flush_count = 0
        self._started = False

        atexit.register(self.flush_to_db)

    def seed_initial_events(self, snapshot: dict):
        """Başlangıçta ekran boş kalmasın diye gerçek DB durumundan ilk olayları yazar."""
        now = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            if self._events:
                return
            for v in snapshot.get("vehicles", []):
                if v.get("is_critical") == 1:
                    if v["hours_left"] < 2:
                        text = f"{v['name']} yakıt kritik seviyede ({v['hours_left']} sa)"
                        level = "danger"
                    else:
                        text = f"{v['name']} mühimmat kritik seviyede (%{int(v['ammo_pct'])})"
                        level = "warn"
                    self._events.appendleft({"ts": now, "text": text, "level": level, "source": "db"})
            if snapshot.get("depots"):
                d = snapshot["depots"][-1]
                self._events.append({
                    "ts": now,
                    "text": f"{d['short_name']} stok senkronize edildi",
                    "level": "info",
                    "source": "db",
                })
            self._last_event_time = time.time()

    def push_event(self, text: str, level: str = "info", source: str = "komuta"):
        now = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            self._events.appendleft({
                "ts": now,
                "text": text,
                "level": level,
                "source": source,
            })
            self._last_event_time = time.time()

    def ingest_telemetry(self, veri: dict):
        """Gelen telemetri JSON'unu anında canlı panele işler ve DB yazım kuyruğuna ekler."""
        arac = normalize_vehicle_name(veri.get("arac", "Araç"))
        yakit = veri.get("yakit_l")
        ammo = veri.get("muhimmat_pct")
        lat = veri.get("lat")
        lon = veri.get("lon")
        ts = veri.get("ts") or datetime.now().strftime("%H:%M:%S")
        now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if veri.get("ikmal"):
            text = f"{arac} ikmal tamamlandı ({yakit} L)"
            level = "ok"
        elif yakit is not None and float(yakit) < 30:
            text = f"{arac} yakıt kritik seviyeye girdi ({yakit} L)"
            level = "danger"
        else:
            ammo_txt = f", %{ammo}" if ammo is not None else ""
            text = f"{arac} telemetri güncellendi ({yakit} L{ammo_txt})"
            level = "info"

        update = {"updated_at": now_iso}
        if yakit is not None:
            update["fuel_l"] = round(float(yakit), 1)
        if ammo is not None:
            update["ammo_pct"] = round(float(ammo), 1)
        if lat is not None and lon is not None:
            update["lat"] = round(float(lat), 4)
            update["lon"] = round(float(lon), 4)

        now_f = time.time()
        with self._lock:
            prev_live = self._live_vehicles.get(arac, {})
            merged_live = {**prev_live, **update}
            self._live_vehicles[arac] = merged_live

            prev_dirty = self._dirty_vehicles.get(arac, {})
            self._dirty_vehicles[arac] = {**prev_dirty, **update}

            self._msg_timestamps.append(now_f)
            self._events.appendleft({
                "ts": ts,
                "text": text,
                "level": level,
                "source": "kafka",
            })
            self._last_event_time = now_f

    def flush_to_db(self) -> int:
        """Bekleyen tüm canlı araç güncellemelerini tek transaction'da vehicles.db'ye yazar."""
        with self._lock:
            if not self._dirty_vehicles:
                return 0
            batch = dict(self._dirty_vehicles)
            self._dirty_vehicles.clear()

        if not os.path.exists(VEHICLES_DB):
            return 0

        updated_rows = 0
        with self._db_lock:
            con = sqlite3.connect(VEHICLES_DB, timeout=5.0)
            try:
                con.execute("PRAGMA journal_mode=WAL;")
                con.execute("PRAGMA busy_timeout=5000;")
                for name, vals in batch.items():
                    cols = []
                    params = []
                    for col in ("fuel_l", "ammo_pct", "lat", "lon", "updated_at"):
                        if col in vals and vals[col] is not None:
                            cols.append(f"{col} = ?")
                            params.append(vals[col])
                    if not cols:
                        continue
                    params.append(name)
                    cur = con.execute(
                        f"UPDATE vehicles SET {', '.join(cols)} WHERE name = ?",
                        params,
                    )
                    updated_rows += cur.rowcount
                con.commit()
            except Exception as e:
                # Yazım başarısızsa veriyi kaybetmemek için kuyruğa geri koy
                with self._lock:
                    for k, v in batch.items():
                        self._dirty_vehicles.setdefault(k, v)
                print(f"[KafkaFeed] ⚠️ DB yazım hatası: {e}", flush=True)
                return 0
            finally:
                con.close()

        if updated_rows > 0:
            now_str = datetime.now().strftime("%H:%M:%S")
            with self._lock:
                self._last_db_sync = now_str
                self._db_flush_count += 1
        return updated_rows

    def get_live_overrides(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self._live_vehicles.items()}

    def sync_vehicle_after_resupply(self, name: str, fuel_l: float | None = None, ammo_pct: float | None = None):
        """Komutan ikmal onayladığında bellekteki canlı değeri de anında günceller."""
        now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            cur = self._live_vehicles.get(name, {})
            if fuel_l is not None:
                cur["fuel_l"] = round(float(fuel_l), 1)
            if ammo_pct is not None:
                cur["ammo_pct"] = round(float(ammo_pct), 1)
            cur["updated_at"] = now_iso
            self._live_vehicles[name] = cur
            # Eski düşük değerlerin tekrar DB'ye yazılmasını önle
            self._dirty_vehicles.pop(name, None)

    def _is_broker_open(self) -> bool:
        host, port_s = self.broker.split(":")
        try:
            with socket.create_connection((host, int(port_s)), timeout=0.5):
                return True
        except OSError:
            return False

    def _db_flush_loop(self):
        """Düzenli aralıklarla (varsayılan 10 sn) biriken Kafka verisini DB'ye yazar."""
        while True:
            time.sleep(self.db_flush_interval)
            self.flush_to_db()

    def _kafka_loop(self):
        try:
            from confluent_kafka import Consumer
        except ImportError:
            return

        consumer = None
        while True:
            if not self._is_broker_open():
                with self._lock:
                    self._kafka_connected = False
                if consumer is not None:
                    try:
                        consumer.close()
                    except Exception:
                        pass
                    consumer = None
                time.sleep(6)
                continue

            if consumer is None:
                try:
                    consumer = Consumer({
                        "bootstrap.servers": self.broker,
                        "group.id": "savdes-komuta-ekrani",
                        "auto.offset.reset": "latest",
                    })
                    consumer.subscribe([self.topic])
                    with self._lock:
                        self._kafka_connected = True
                except Exception:
                    with self._lock:
                        self._kafka_connected = False
                    time.sleep(6)
                    continue

            try:
                msg = consumer.poll(1.0)
                if msg is None or msg.error():
                    continue
                veri = json.loads(msg.value().decode("utf-8"))
                self.ingest_telemetry(veri)
            except Exception:
                time.sleep(1)

    def start(self):
        if self._started:
            return
        self._started = True
        threading.Thread(target=self._kafka_loop, daemon=True).start()
        threading.Thread(target=self._db_flush_loop, daemon=True).start()

    def get_feed(self) -> dict:
        now_f = time.time()
        with self._lock:
            while self._msg_timestamps and now_f - self._msg_timestamps[0] > 60:
                self._msg_timestamps.popleft()
            rate_min = len(self._msg_timestamps)
            seconds_ago = max(0, int(now_f - self._last_event_time))
            return {
                "kafka_connected": self._kafka_connected,
                "msg_per_min": rate_min,
                "seconds_ago": seconds_ago,
                "db_sync_at": self._last_db_sync,
                "db_flush_count": self._db_flush_count,
                "db_flush_interval": self.db_flush_interval,
                "events": list(self._events)[:10],
            }


live_feed = LiveEventFeed()
