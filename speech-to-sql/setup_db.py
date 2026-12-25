"""
Araç takip veritabanını oluşturur ve örnek verileri yükler.
Çalıştır: python setup_db.py
"""
import sqlite3, os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "vehicles.db")

def build():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL;")
    cur = con.cursor()

    cur.executescript("""
DROP VIEW  IF EXISTS vehicle_status;
DROP TABLE IF EXISTS depot_inventory;
DROP TABLE IF EXISTS decisions_log;
DROP TABLE IF EXISTS depots;
DROP TABLE IF EXISTS vehicles;


CREATE TABLE vehicles (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  type TEXT,
  fuel_l REAL,
  consumption_lph REAL,
  ammo_pct REAL,
  lat REAL,
  lon REAL,
  updated_at TEXT
);

CREATE TABLE depots (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  lat REAL,
  lon REAL
);

CREATE TABLE depot_inventory (
  id INTEGER PRIMARY KEY,
  depot_id INTEGER REFERENCES depots(id),
  resource TEXT,
  quantity REAL,
  unit TEXT
);

CREATE TABLE decisions_log(
  id INTEGER PRIMARY KEY,
  vehicle_id INTEGER REFERENCES vehicles(id),
  depot_id INTEGER REFERENCES depots(id),
  resource TEXT,
  amount REAL,
  actions TEXT NOT NULL,
  reason TEXT,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO vehicles (name,type,fuel_l,consumption_lph,ammo_pct,lat,lon,updated_at) VALUES
('Araç-001','Zırhlı', 120,30,25,39.9208,32.8541,'2026-11-23 10:00:00'),
('Araç-002','Tank',   350,50,70,39.9334,32.8597,'2026-11-23 10:00:00'),
('Araç-003','Zırhlı',  30,20,15,39.9100,32.8300,'2026-11-23 10:00:00'),
('Araç-004','Lojistik',500,25,100,39.9450,32.8800,'2026-11-23 10:00:00'),
('Araç-005','Tank',    70,45,40,39.9000,32.8700,'2026-11-23 10:00:00'),
('Araç-006','Keşif',   60,12,85,39.9550,32.8400,'2026-11-23 10:00:00'),
('Araç-007','Zırhlı', 200,28,18,39.9250,32.9000,'2026-11-23 10:00:00'),
('Araç-008','Tank',   280,55,55,39.9150,32.8900,'2026-11-23 10:00:00'),
('Araç-009','Lojistik',150,30,100,39.9380,32.8200,'2026-11-23 10:00:00'),
('Araç-010','Keşif',   15,10,60,39.9600,32.8650,'2026-11-23 10:00:00');

INSERT INTO depots (name,lat,lon) VALUES
('Depo-A (Merkez)',39.9300,32.8500),
('Depo-B (Kuzey)', 39.9700,32.8600),
('Depo-C (Doğu)',  39.9200,32.9200);

INSERT INTO depot_inventory (depot_id,resource,quantity,unit) VALUES
(1,'yakıt',   5000,'litre'),
(1,'mühimmat', 800,'adet'),
(2,'yakıt',   1200,'litre'),
(2,'mühimmat',2000,'adet'),
(3,'yakıt',   8000,'litre'),
(3,'mühimmat', 150,'adet');

CREATE VIEW vehicle_status AS
SELECT
  id, name, type, fuel_l, consumption_lph, ammo_pct, lat, lon, updated_at,
  ROUND(fuel_l / consumption_lph, 2) AS hours_left,
  CASE WHEN fuel_l / consumption_lph < 2 OR ammo_pct < 20
       THEN 1 ELSE 0 END AS is_critical
FROM vehicles;
""")
    con.commit()
    con.close()
    print(f"✅ Veritabanı hazır → {DB_PATH}")

if __name__ == "__main__":
    build()
