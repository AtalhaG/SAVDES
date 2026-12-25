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
        # decision_id -> {"status": "approved"|"rejected", "at": "HH:MM:SS", ...}
        self._decision_states: dict[str, dict] = {}

    def _read_db(self) -> tuple[list[dict], list[dict]]:
        if not os.path.exists(VEHICLES_DB):
            return [], []

        uri = f"file:{VEHICLES_DB}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5.0)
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
        """
        Kritik araçlar için orantılı stok eşiği ve depo yük dengeleme ile
        ikmal önerileri üretir.
        """
        if not depots:
            return []

        # Kritik araçları aciliyet sırasına göre hazırla (en acil önce en iyi depoyu seçer)
        candidates = []
        for v in vehicles:
            if v["is_critical"] != 1:
                continue
            needs_fuel = v["hours_left"] < 2.0
            needs_ammo = v["ammo_pct"] < 20.0
            if needs_fuel:
                candidates.append((v["minutes_left"], "fuel", v))
            elif needs_ammo:
                candidates.append((300 + int(v["ammo_pct"]), "ammo", v))

        candidates.sort(key=lambda item: (item[0], item[2]["id"]))

        # Depo bazlı canlı yük ve kalan stok takibi
        depot_load: dict[int, int] = {d["id"]: 0 for d in depots}
        rem_fuel: dict[int, float] = {d["id"]: float(d["fuel_l"]) for d in depots}
        rem_ammo: dict[int, float] = {d["id"]: float(d["ammo_qty"]) for d in depots}

        # Yoğunluk cezası: bir depoda bekleyen her ek araç için +2.8 km eşdeğer maliyet
        CONGESTION_PENALTY_KM = 2.8

        recs = []
        for urgency_score, kind, v in candidates:
            if kind == "fuel":
                resource = "yakıt"
                amount = int(round(max(60, v["consumption_lph"] * 4)))
                unit = "L yakıt"
                stock_unit = "L"
                min_stock = amount * 2  # Orantılı güvenlik payı (ihtiyaç x 2)
                stock_map = rem_fuel
                mins = v["minutes_left"]
                urgency_label = f"{mins} dk"
                urgency_level = "critical" if mins <= 95 else "warn"
                dec_id = f"fuel-{v['id']}"
            else:
                resource = "mühimmat"
                amount = int(round(max(30, (100 - v["ammo_pct"]) * 0.5)))
                unit = "adet mühimmat"
                stock_unit = "adet"
                min_stock = amount * 2  # Orantılı güvenlik payı (ihtiyaç x 2)
                stock_map = rem_ammo
                urgency_label = f"Mühimmat %{int(v['ammo_pct'])}"
                urgency_level = "warn"
                dec_id = f"ammo-{v['id']}"

            with self._lock:
                saved = self._decision_states.get(dec_id)
            status = saved["status"] if saved else "pending"

            # Mesafeye göre sıralı depolar
            ranked = sorted(
                depots,
                key=lambda d: haversine_km(v["lat"], v["lon"], d["lat"], d["lon"]),
            )
            closest = ranked[0]

            # Orantılı stok eşiğini karşılayan depolar
            viable = [d for d in ranked if stock_map[d["id"]] >= min_stock]
            if not viable:
                # Hiçbiri 2x eşiği karşılamıyorsa en yüksek stoklu depoya düş
                viable = [max(ranked, key=lambda d: stock_map[d["id"]])]

            # Mesafe + yoğunluk cezasına göre en uygun depoyu seç
            chosen = min(
                viable,
                key=lambda d: haversine_km(v["lat"], v["lon"], d["lat"], d["lon"])
                + depot_load[d["id"]] * CONGESTION_PENALTY_KM,
            )
            dist = haversine_km(v["lat"], v["lon"], chosen["lat"], chosen["lon"])
            chosen_stock_txt = f"{_fmt_tr_num(stock_map[chosen['id']])} {stock_unit}"

            if chosen["id"] == closest["id"]:
                reason = f"en yakın depo, stok yeterli ({chosen_stock_txt})"
            elif stock_map[closest["id"]] < min_stock:
                reason = (
                    f"{closest['short_name']} stok düşük ({_fmt_tr_num(stock_map[closest['id']])} {stock_unit}), "
                    f"{chosen['short_name']} seçildi ({chosen_stock_txt})"
                )
            else:
                load_n = depot_load[closest["id"]]
                reason = (
                    f"{closest['short_name']} yoğun ({load_n} araç), "
                    f"yük dengeleme için {chosen['short_name']} seçildi ({chosen_stock_txt})"
                )

            # Reddedilmemişse bu deponun yoğunluğunu ve kalan stoğunu güncelle
            if status != "rejected":
                depot_load[chosen["id"]] += 1
                stock_map[chosen["id"]] = max(0.0, stock_map[chosen["id"]] - amount)

            recs.append({
                "id": dec_id,
                "vehicle_id": v["id"],
                "vehicle_name": v["name"],
                "vehicle_type": v["type"],
                "depot_id": chosen["id"],
                "depot_name": chosen["name"],
                "depot_short": chosen["short_name"],
                "resource": resource,
                "amount": amount,
                "amount_text": f"{amount} {unit}",
                "dist_km": dist,
                "dist_text": f"{_fmt_tr_num(dist)} km",
                "reason": reason,
                "urgency_score": urgency_score,
                "urgency_label": urgency_label,
                "urgency_level": urgency_level,
                "status": status,
                "decided_at": saved["at"] if saved else None,
            })

        # İkmal sonrası kritik durumdan çıkan onaylı kararları da sağ listede göster (Geri al için)
        existing_ids = {r["id"] for r in recs}
        with self._lock:
            saved_copy = dict(self._decision_states)
        for dec_id, info in saved_copy.items():
            if dec_id not in existing_ids and info.get("status") == "approved" and info.get("snapshot"):
                rec_copy = dict(info["snapshot"])
                rec_copy["status"] = "approved"
                rec_copy["decided_at"] = info.get("at")
                recs.append(rec_copy)

        return recs

    def _apply_db_resupply(
        self,
        vehicle_id: int,
        depot_id: int,
        resource: str,
        delta: float,
    ) -> tuple[float, float, float, float]:
        """
        Atomik SQLite WAL işlemiyle depodan stok düşer ve aracı ikmal eder.
        delta > 0: Onayla (depodan düş, araca ekle)
        delta < 0: Geri al (depoya iade et, araçtan düş)
        Döner: (gercek_transfer, yeni_arac_yakit, yeni_arac_muhimmat, yeni_depo_stok)
        """
        now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        con = sqlite3.connect(VEHICLES_DB, timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL;")
            con.execute("PRAGMA busy_timeout=5000;")

            v_row = con.execute(
                "SELECT fuel_l, ammo_pct FROM vehicles WHERE id = ?",
                (vehicle_id,),
            ).fetchone()
            d_row = con.execute(
                "SELECT quantity FROM depot_inventory WHERE depot_id = ? AND resource = ?",
                (depot_id, resource),
            ).fetchone()
            if not v_row or not d_row:
                raise ValueError("Araç veya depo envanter kaydı bulunamadı.")

            cur_fuel = float(v_row["fuel_l"])
            cur_ammo = float(v_row["ammo_pct"])
            cur_depot = float(d_row["quantity"])

            if delta > 0:
                if resource == "yakıt":
                    transfer = round(min(delta, cur_depot), 1)
                    new_fuel = round(cur_fuel + transfer, 1)
                    new_ammo = cur_ammo
                else:
                    max_add = max(0.0, 100.0 - cur_ammo)
                    transfer = round(min(delta, cur_depot, max_add), 1)
                    new_fuel = cur_fuel
                    new_ammo = round(min(100.0, cur_ammo + transfer), 1)
                new_depot = round(max(0.0, cur_depot - transfer), 1)
            else:
                revert = abs(delta)
                transfer = -round(revert, 1)
                if resource == "yakıt":
                    new_fuel = round(max(0.0, cur_fuel - revert), 1)
                    new_ammo = cur_ammo
                else:
                    new_fuel = cur_fuel
                    new_ammo = round(max(0.0, cur_ammo - revert), 1)
                new_depot = round(cur_depot + revert, 1)

            con.execute(
                "UPDATE depot_inventory SET quantity = ? WHERE depot_id = ? AND resource = ?",
                (new_depot, depot_id, resource),
            )
            con.execute(
                "UPDATE vehicles SET fuel_l = ?, ammo_pct = ?, updated_at = ? WHERE id = ?",
                (new_fuel, new_ammo, now_iso, vehicle_id),
            )
            con.commit()
            return transfer, new_fuel, new_ammo, new_depot
        finally:
            con.close()

    def _log_decision (self,vehicle_id:int,depot_id:int,resource:str,amount:float,actions:str,reason:str):
        con = sqlite3.connect(VEHICLES_DB, timeout=5.0)
        now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            con.execute("PRAGMA journal_mode=WAL;")
            con.execute("PRAGMA busy_timeout=5000;")
            con.execute("""
                CREATE TABLE IF NOT EXISTS decisions_log (
                    id INTEGER PRIMARY KEY,
                    vehicle_id INTEGER REFERENCES vehicles(id),
                    depot_id INTEGER REFERENCES depots(id),
                    resource TEXT,
                    amount REAL,
                    actions TEXT NOT NULL,
                    reason TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            con.execute(
                "INSERT INTO decisions_log (vehicle_id,depot_id,resource,amount,actions,reason,created_at) VALUES (?,?,?,?,?,?,?)",
                (vehicle_id,depot_id,resource,amount,actions,reason,now_iso)
            )
            con.commit()
        finally:
            con.close()

    def set_decision(self, decision_id: str, status: str, live_overrides: dict | None = None) -> dict | None:
        vehicles, depots = self._read_db()
        self._apply_live_overrides(vehicles, depots, live_overrides)
        recs = self._build_recommendations(vehicles, depots)
        target = next((r for r in recs if r["id"] == decision_id), None)

        with self._lock:
            prev_saved = self._decision_states.get(decision_id)

        if not target:
            return None

        now = datetime.now().strftime("%H:%M:%S")
        prev_status = prev_saved["status"] if prev_saved else "pending"

        # 1) Onayla: Gerçek DB ikmali uygula (depo düşer, araç dolar)
        if status == "approved" and prev_status != "approved":
            
            transfer, new_fuel, new_ammo, new_depot = self._apply_db_resupply(
                target["vehicle_id"],
                target["depot_id"],
                target["resource"],
                float(target["amount"]),
            )
            target["transferred"] = transfer
            target["new_fuel_l"] = new_fuel
            target["new_ammo_pct"] = new_ammo
            target["new_depot_stock"] = new_depot
            self._log_decision(
                            vehicle_id=target["vehicle_id"],
                            depot_id=target["depot_id"],
                            resource=target["resource"],
                            amount=transfer,
                            actions="approved",
                            reason=target["reason"]
                        )
            with self._lock:
                self._decision_states[decision_id] = {
                    "status": "approved",
                    "at": now,
                    "transfer": transfer,
                    "snapshot": dict(target),
                }

        # 2) Geri al: Eğer önceden onaylandıysa DB işlemini geri al
        elif status == "pending":
            if prev_status == "approved" and prev_saved and prev_saved.get("transfer"):
                _, new_fuel, new_ammo, new_depot = self._apply_db_resupply(
                    target["vehicle_id"],
                    target["depot_id"],
                    target["resource"],
                    -float(prev_saved["transfer"]),
                )
                target["new_fuel_l"] = new_fuel
                target["new_ammo_pct"] = new_ammo
                target["new_depot_stock"] = new_depot
                target["reverted"] = True
                self._log_decision(
                    vehicle_id=target["vehicle_id"],
                    depot_id=target["depot_id"],
                    resource=target["resource"],
                    amount=float(prev_saved["transfer"]),
                    actions="reverted",
                    reason="Geri alındı",
                )  
            with self._lock:
                self._decision_states.pop(decision_id, None)

        # 3) Reddet
        elif status == "rejected":
            with self._lock:
                self._decision_states[decision_id] = {"status": "rejected", "at": now}
            if prev_status != "rejected": 
                self._log_decision(
                    vehicle_id=target["vehicle_id"],
                    depot_id=target["depot_id"],
                    resource=target["resource"],
                    amount=float(target["amount"]),
                    actions="rejected",
                    reason="Komutan reddetti",
            )
        target["status"] = status
        target["decided_at"] = now if status != "pending" else None
        return target

    def reset_decisions(self):
        with self._lock:
            self._decision_states.clear()

    def _apply_live_overrides(self, vehicles: list[dict], depots: list[dict], live_overrides: dict | None):
        """Bellekteki canlı Kafka güncellemelerini araç listesine anında uygular."""
        if not live_overrides:
            return
        for v in vehicles:
            ov = live_overrides.get(v["name"])
            if not ov:
                continue
            for col in ("fuel_l", "ammo_pct", "lat", "lon", "updated_at"):
                if col in ov and ov[col] is not None:
                    v[col] = ov[col]

            # Türetilmiş metrikleri (hours_left, is_critical, en yakın depo) canlı yeniden hesapla
            cons = v.get("consumption_lph") or 1.0
            v["hours_left"] = round(v["fuel_l"] / cons, 2)
            v["minutes_left"] = int(round(v["hours_left"] * 60))
            v["is_critical"] = 1 if (v["hours_left"] < 2.0 or v["ammo_pct"] < 20.0) else 0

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

    def get_snapshot(self, live_overrides: dict | None = None) -> dict:
        vehicles, depots = self._read_db()
        self._apply_live_overrides(vehicles, depots, live_overrides)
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
