"""
telemetry.py — vehicles.db Salt-Okunur Filo & Depo Okuyucu
==========================================================
Geliştirici panelinin özet KPI'larını ve filo/depo tablolarını besler.
"""

import os
import sqlite3
from config import VEHICLES_DB


def get_fleet_telemetry() -> dict:
    """vehicles.db'den salt-okunur filo, kritik durum ve depo verilerini çeker."""
    if not os.path.exists(VEHICLES_DB):
        return {
            "available": False,
            "error": "vehicles.db bulunamadı",
            "kpis": {
                "total_vehicles": 0,
                "critical_count": 0,
                "total_fuel_l": 0,
                "avg_ammo_pct": 0,
                "depot_count": 0,
            },
            "vehicles": [],
            "depots": [],
        }

    uri = f"file:{VEHICLES_DB}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    try:
        vehicles = [
            dict(r)
            for r in con.execute(
                """
                SELECT id, name, type, fuel_l, consumption_lph, ammo_pct,
                       lat, lon, hours_left, is_critical, updated_at
                  FROM vehicle_status
                 ORDER BY is_critical DESC, hours_left ASC
                """
            ).fetchall()
        ]

        depot_rows = con.execute(
            """
            SELECT d.id, d.name, d.lat, d.lon, di.resource, di.quantity, di.unit
              FROM depots d
              LEFT JOIN depot_inventory di ON di.depot_id = d.id
             ORDER BY d.id, di.resource
            """
        ).fetchall()

        depots_map: dict[int, dict] = {}
        for r in depot_rows:
            did = r["id"]
            if did not in depots_map:
                depots_map[did] = {
                    "id": did,
                    "name": r["name"],
                    "lat": r["lat"],
                    "lon": r["lon"],
                    "inventory": [],
                }
            if r["resource"]:
                depots_map[did]["inventory"].append({
                    "resource": r["resource"],
                    "quantity": r["quantity"],
                    "unit": r["unit"],
                })

        total_v = len(vehicles)
        critical_cnt = sum(1 for v in vehicles if v["is_critical"] == 1)
        total_fuel = round(sum(v["fuel_l"] for v in vehicles), 1)
        avg_ammo = round(sum(v["ammo_pct"] for v in vehicles) / total_v, 1) if total_v else 0.0

        return {
            "available": True,
            "error": None,
            "kpis": {
                "total_vehicles": total_v,
                "critical_count": critical_cnt,
                "total_fuel_l": total_fuel,
                "avg_ammo_pct": avg_ammo,
                "depot_count": len(depots_map),
            },
            "vehicles": vehicles,
            "depots": list(depots_map.values()),
        }
    except Exception as e:
        return {
            "available": False,
            "error": str(e),
            "kpis": {
                "total_vehicles": 0,
                "critical_count": 0,
                "total_fuel_l": 0,
                "avg_ammo_pct": 0,
                "depot_count": 0,
            },
            "vehicles": [],
            "depots": [],
        }
    finally:
        con.close()
