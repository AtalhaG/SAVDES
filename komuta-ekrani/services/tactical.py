"""
tactical.py — Saha Verisi & Taktik İkmal Öneri Motoru
=====================================================
vehicles.db'yi salt-okunur (mode=ro) okur, Haversine mesafesiyle kritik
araçlar için en uygun depo ikmal önerilerini üretir ve komutan onay/ret
durumlarını yönetir.
"""

import math
import os
import sqlite3
import threading
from datetime import datetime

KOMUTA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAVDES_ROOT = os.path.dirname(KOMUTA_DIR)
VEHICLES_DB = os.path.join(SAVDES_ROOT, "speech-to-sql", "vehicles.db")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(r * c, 2)


def _short_depot_name(full_name: str) -> str:
    return full_name.split("(")[0].strip() if "(" in full_name else full_name


def _fmt_tr_num(val: float) -> str:
    if float(val).is_integer():
        return f"{int(val):,}".replace(",", ".")
    return f"{val:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


class TacticalEngine:
    """Veritabanı verilerini ve komutan karar durumlarını yönetir."""

    def __init__(self):
        self._lock = threading.Lock()
        # decision_id -> {"status": "approved"|"rejected", "at": "HH:MM:SS"}
        self._decision_states: dict[str, dict] = {}

    def _read_db(self) -> tuple[list[dict], list[dict]]:
        if not os.path.exists(VEHICLES_DB):
            return [], []

        uri = f"file:{VEHICLES_DB}?mode=ro"
        con = sqlite3.connect(uri, uri=True)
        con.row_factory = sqlite3.Row
        try:
            vehicles = [
                dict(r)
                for r in con.execute(
                    """
                    SELECT id, name, type, fuel_l, consumption_lph, ammo_pct,
                           lat, lon, updated_at, hours_left, is_critical
                      FROM vehicle_status
                     ORDER BY id ASC
                    """
                ).fetchall()
            ]
            depots_raw = [
                dict(r)
                for r in con.execute(
                    "SELECT id, name, lat, lon FROM depots ORDER BY id ASC"
                ).fetchall()
            ]
            inv_rows = [
                dict(r)
                for r in con.execute(
                    "SELECT depot_id, resource, quantity, unit FROM depot_inventory"
                ).fetchall()
            ]
        finally:
            con.close()

        inv_by_depot: dict[int, dict[str, dict]] = {}
        for row in inv_rows:
            inv_by_depot.setdefault(row["depot_id"], {})[row["resource"]] = {
                "quantity": row["quantity"],
                "unit": row["unit"],
            }

        depots = []
        for d in depots_raw:
            inv = inv_by_depot.get(d["id"], {})
            depots.append({
                **d,
                "short_name": _short_depot_name(d["name"]),
                "fuel_l": inv.get("yakıt", {}).get("quantity", 0),
                "ammo_qty": inv.get("mühimmat", {}).get("quantity", 0),
                "inventory": inv,
            })

        # Her araç için en yakın depo bilgisini hesapla
        for v in vehicles:
            nearest = None
            for d in depots:
                dist = haversine_km(v["lat"], v["lon"], d["lat"], d["lon"])
                if nearest is None or dist < nearest["dist_km"]:
                    nearest = {
                        "depot_id": d["id"],
                        "depot_name": d["name"],
                        "short_name": d["short_name"],
                        "dist_km": dist,
                    }
            v["nearest_depot"] = nearest
            v["minutes_left"] = int(round(v["hours_left"] * 60))

        return vehicles, depots

    def _build_recommendations(self, vehicles: list[dict], depots: list[dict]) -> list[dict]:
        """Kritik araçlar için mesafe ve depo stoğuna dayalı ikmal önerileri üretir."""
        if not depots:
            return []

        recs = []
        for v in vehicles:
            if v["is_critical"] != 1:
                continue

            needs_fuel = v["hours_left"] < 2.0
            needs_ammo = v["ammo_pct"] < 20.0

            # Önce yakıt kritikse yakıt önerisi, değilse mühimmat önerisi
            if needs_fuel:
                resource = "yakıt"
                amount = int(round(max(60, v["consumption_lph"] * 4)))
                unit = "L yakıt"
                min_stock_threshold = max(amount * 2, 1500)

                ranked = sorted(
                    depots,
                    key=lambda d: haversine_km(v["lat"], v["lon"], d["lat"], d["lon"]),
                )
                chosen = next((d for d in ranked if d["fuel_l"] >= min_stock_threshold), ranked[0])
                dist = haversine_km(v["lat"], v["lon"], chosen["lat"], chosen["lon"])

                if chosen["id"] == ranked[0]["id"]:
                    reason = f"en yakın depo, stok yeterli ({_fmt_tr_num(chosen['fuel_l'])} L)"
                else:
                    skipped = ranked[0]
                    reason = (
                        f"{skipped['short_name']} stok düşük ({_fmt_tr_num(skipped['fuel_l'])} L), "
                        f"{chosen['short_name']} yeterli ({_fmt_tr_num(chosen['fuel_l'])} L)"
                    )

                mins = v["minutes_left"]
                urgency_score = mins  # düşük = daha acil
                urgency_label = f"{mins} dk"
                urgency_level = "critical" if mins <= 95 else "warn"
                dec_id = f"fuel-{v['id']}-{chosen['id']}"

            elif needs_ammo:
                resource = "mühimmat"
                amount = int(round(max(30, (100 - v["ammo_pct"]) * 0.5)))
                unit = "adet mühimmat"
                min_stock_threshold = 500

                ranked = sorted(
                    depots,
                    key=lambda d: haversine_km(v["lat"], v["lon"], d["lat"], d["lon"]),
                )
                chosen = next((d for d in ranked if d["ammo_qty"] >= min_stock_threshold), ranked[0])
                dist = haversine_km(v["lat"], v["lon"], chosen["lat"], chosen["lon"])

                if chosen["id"] == ranked[0]["id"]:
                    reason = f"en yakın depo, mühimmat stoğu yeterli ({_fmt_tr_num(chosen['ammo_qty'])} adet)"
                else:
                    skipped = ranked[0]
                    reason = (
                        f"{skipped['short_name']} mühimmatı düşük ({_fmt_tr_num(skipped['ammo_qty'])} adet), "
                        f"{chosen['short_name']} yeterli"
                    )

                urgency_score = 300 + int(v["ammo_pct"])
                urgency_label = f"Mühimmat %{int(v['ammo_pct'])}"
                urgency_level = "warn"
                dec_id = f"ammo-{v['id']}-{chosen['id']}"
            else:
                continue

            with self._lock:
                saved = self._decision_states.get(dec_id)

            recs.append({
                "id": dec_id,
                "vehicle_id": v["id"],
                "vehicle_name": v["name"],
                "vehicle_type": v["type"],
                "depot_id": chosen["id"],
                "depot_name": chosen["name"],
                "depot_short": chosen["short_name"],
                "resource": resource,
                "amount_text": f"{amount} {unit}",
                "dist_km": dist,
                "dist_text": f"{_fmt_tr_num(dist)} km",
                "reason": reason,
                "urgency_score": urgency_score,
                "urgency_label": urgency_label,
                "urgency_level": urgency_level,
                "status": saved["status"] if saved else "pending",
                "decided_at": saved["at"] if saved else None,
            })

        recs.sort(key=lambda r: r["urgency_score"])
        return recs

    def set_decision(self, decision_id: str, status: str) -> dict | None:
        vehicles, depots = self._read_db()
        recs = self._build_recommendations(vehicles, depots)
        target = next((r for r in recs if r["id"] == decision_id), None)
        if not target:
            return None

        now = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            if status == "pending":
                self._decision_states.pop(decision_id, None)
            else:
                self._decision_states[decision_id] = {"status": status, "at": now}

        target["status"] = status
        target["decided_at"] = now if status != "pending" else None
        return target

    def reset_decisions(self):
        with self._lock:
            self._decision_states.clear()

    def get_snapshot(self) -> dict:
        vehicles, depots = self._read_db()
        recs = self._build_recommendations(vehicles, depots)

        total_v = len(vehicles)
        critical_vehicles = [v for v in vehicles if v["is_critical"] == 1]
        pending_recs = [r for r in recs if r["status"] == "pending"]

        # En acil araç (kalan hareket süresi en kısa olan)
        most_urgent = min(vehicles, key=lambda v: v["hours_left"]) if vehicles else None
        if most_urgent:
            mins = most_urgent["minutes_left"]
            urgent_value = f"{mins} dk" if mins < 180 else f"{most_urgent['hours_left']} sa"
            urgent_sub = f"{most_urgent['name']}, yakıt tükenecek"
        else:
            urgent_value = "—"
            urgent_sub = "Veri yok"

        return {
            "kpis": {
                "critical_count": len(critical_vehicles),
                "total_vehicles": total_v,
                "most_urgent_value": urgent_value,
                "most_urgent_sub": urgent_sub,
                "most_urgent_vehicle": most_urgent["name"] if most_urgent else None,
                "pending_decisions": len(pending_recs),
            },
            "vehicles": vehicles,
            "depots": depots,
            "decisions": recs,
        }


tactical_engine = TacticalEngine()
