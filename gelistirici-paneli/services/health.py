"""
health.py — Servis Sağlık Kontrolü ve Süreç Yönetimi
====================================================
- HTTP / TCP portları için hızlı canlı sağlık kontrolü
- Geliştirici paneli üzerinden başlatılan Python servislerinin yönetimi ve log tamponu
"""

import atexit
import socket
import subprocess
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime

from config import SERVICES, SERVICES_BY_ID


def _check_tcp(host: str, port: int, timeout: float = 0.4) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, round((time.perf_counter() - t0) * 1000, 1)
    except OSError:
        return False, 0.0


def _check_http(url: str, timeout: float = 0.6) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ok = 200 <= resp.status < 400
            return ok, round((time.perf_counter() - t0) * 1000, 1)
    except Exception:
        return False, 0.0


class ProcessManager:
    """Geliştirici panelinden başlatılan alt süreçleri güvenli şekilde yönetir."""

    def __init__(self):
        self._lock = threading.Lock()
        self._procs: dict[str, subprocess.Popen] = {}
        self._logs: dict[str, deque] = {}
        self._started_at: dict[str, str] = {}
        atexit.register(self.stop_all)

    def _append_log(self, service_id: str, line: str):
        ts = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            buf = self._logs.setdefault(service_id, deque(maxlen=200))
            buf.append(f"[{ts}] {line.rstrip()}")

    def _stream_output(self, service_id: str, proc: subprocess.Popen):
        try:
            if proc.stdout:
                for line in proc.stdout:
                    self._append_log(service_id, line)
        finally:
            code = proc.poll()
            self._append_log(service_id, f"--- Süreç sonlandı (çıkış kodu: {code}) ---")

    def is_running(self, service_id: str) -> bool:
        with self._lock:
            proc = self._procs.get(service_id)
            return proc is not None and proc.poll() is None

    def start(self, service_id: str) -> tuple[bool, str]:
        svc = SERVICES_BY_ID.get(service_id)
        if not svc or not svc.get("manageable") or not svc.get("command"):
            return False, "Bu servis geliştirici panelinden başlatılamaz."

        if self.is_running(service_id):
            return False, "Servis zaten çalışıyor."

        # Port zaten dışarıdan açıksa ikinci kez başlatma
        if svc.get("port") and svc.get("host"):
            port_open, _ = _check_tcp(svc["host"], svc["port"])
            if port_open:
                return False, f"Port {svc['port']} zaten kullanımda (servis harici olarak çalışıyor)."

        try:
            proc = subprocess.Popen(
                svc["command"],
                cwd=svc.get("cwd"),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as e:
            return False, f"Başlatma hatası: {e}"

        with self._lock:
            self._procs[service_id] = proc
            self._started_at[service_id] = datetime.now().strftime("%H:%M:%S")
            self._logs.setdefault(service_id, deque(maxlen=200))

        self._append_log(service_id, f"--- Başlatıldı (PID: {proc.pid}) ---")
        t = threading.Thread(target=self._stream_output, args=(service_id, proc), daemon=True)
        t.start()
        return True, f"Başlatıldı (PID: {proc.pid})"

    def stop(self, service_id: str) -> tuple[bool, str]:
        with self._lock:
            proc = self._procs.get(service_id)

        if proc is None or proc.poll() is not None:
            return False, "Panel tarafından yönetilen aktif süreç yok."

        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            self._append_log(service_id, "--- Kullanıcı tarafından durduruldu ---")
            return True, "Durduruldu."
        except Exception as e:
            return False, f"Durdurma hatası: {e}"

    def get_logs(self, service_id: str) -> list[str]:
        with self._lock:
            return list(self._logs.get(service_id, []))

    def get_pid(self, service_id: str) -> int | None:
        with self._lock:
            proc = self._procs.get(service_id)
            if proc is not None and proc.poll() is None:
                return proc.pid
            return None

    def stop_all(self):
        with self._lock:
            ids = list(self._procs.keys())
        for sid in ids:
            self.stop(sid)


process_manager = ProcessManager()


def get_all_services_status() -> list[dict]:
    """Kayıtlı tüm SAVDES servislerinin güncel sağlık durumunu döner."""
    results = []
    for svc in SERVICES:
        sid = svc["id"]
        check_type = svc["check_type"]
        managed_running = process_manager.is_running(sid)
        online = False
        latency_ms = 0.0

        if check_type == "http" and svc.get("health_url"):
            online, latency_ms = _check_http(svc["health_url"])
        elif check_type == "tcp" and svc.get("host") and svc.get("port"):
            online, latency_ms = _check_tcp(svc["host"], svc["port"])
        elif check_type == "process":
            online = managed_running

        status = "online" if online else "offline"

        results.append({
            "id": sid,
            "name": svc["name"],
            "category": svc["category"],
            "description": svc["description"],
            "port": svc["port"],
            "open_url": svc["open_url"],
            "manageable": svc["manageable"],
            "managed_running": managed_running,
            "pid": process_manager.get_pid(sid),
            "status": status,
            "latency_ms": latency_ms,
        })
    return results
