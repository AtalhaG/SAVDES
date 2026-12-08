"""
kafka_feed.py — Canlı Olay Akışı & İsteğe Bağlı Kafka Köprüsü
=============================================================
- Kafka broker (localhost:9092) ayaktaysa 'demo.yakit' topic'inden gelen canlı
  mesajları arka planda dinler ve üst olay şeridine aktarır.
- Kafka kapalıysa çökmeden yerel veritabanı/komutan olaylarıyla çalışmaya devam eder.
"""

import json
import socket
import threading
import time
from collections import deque
from datetime import datetime


class LiveEventFeed:
    def __init__(self, broker: str = "127.0.0.1:9092", topic: str = "demo.yakit"):
        self.broker = broker
        self.topic = topic
        self._lock = threading.Lock()
        self._events: deque[dict] = deque(maxlen=30)
        self._msg_timestamps: deque[float] = deque(maxlen=200)
        self._kafka_connected = False
        self._last_event_time = time.time()
        self._started = False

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

    def _is_broker_open(self) -> bool:
        host, port_s = self.broker.split(":")
        try:
            with socket.create_connection((host, int(port_s)), timeout=0.5):
                return True
        except OSError:
            return False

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
                time.sleep(8)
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
                    time.sleep(8)
                    continue

            try:
                msg = consumer.poll(1.0)
                if msg is None or msg.error():
                    continue
                veri = json.loads(msg.value().decode("utf-8"))
                arac = veri.get("arac", "Araç")
                yakit = veri.get("yakit_l", 0)
                ts = veri.get("ts") or datetime.now().strftime("%H:%M:%S")

                if veri.get("ikmal"):
                    text = f"{arac} ikmal tamamlandı ({yakit} L)"
                    level = "ok"
                elif yakit < 30:
                    text = f"{arac} yakıt kritik seviyeye girdi ({yakit} L)"
                    level = "danger"
                else:
                    text = f"{arac} telemetri güncellendi ({yakit} L)"
                    level = "info"

                now_f = time.time()
                with self._lock:
                    self._msg_timestamps.append(now_f)
                    self._events.appendleft({
                        "ts": ts,
                        "text": text,
                        "level": level,
                        "source": "kafka",
                    })
                    self._last_event_time = now_f
            except Exception:
                time.sleep(2)

    def start(self):
        if self._started:
            return
        self._started = True
        t = threading.Thread(target=self._kafka_loop, daemon=True)
        t.start()

    def get_feed(self) -> dict:
        now_f = time.time()
        with self._lock:
            # Son 60 saniyedeki Kafka mesaj hızı
            while self._msg_timestamps and now_f - self._msg_timestamps[0] > 60:
                self._msg_timestamps.popleft()
            rate_min = len(self._msg_timestamps)
            seconds_ago = max(0, int(now_f - self._last_event_time))
            return {
                "kafka_connected": self._kafka_connected,
                "msg_per_min": rate_min,
                "seconds_ago": seconds_ago,
                "events": list(self._events)[:10],
            }


live_feed = LiveEventFeed()
