"""Загружает все АЗС Воронежа из OpenStreetMap (Overpass API).

Дополняет базу станциями всех сетей (Роснефть, Газпромнефть, Татнефть,
независимые АЗС и т.д.). Записи с брендом «Лукойл» пропускаются — они уже
загружаются отдельно через seed_lukoil.py (более точный источник для этой сети).
"""
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))
from database import db_session, init_db  # noqa: E402

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
HEADERS = {"User-Agent": "gdebenzin-app/1.0"}

# Bbox вокруг Воронежа (шире границ города, чтобы захватить трассы и пригород)
BBOX = "51.55,39.00,51.80,39.35"

QUERY = f"""[out:json][timeout:60];
(
  node["amenity"="fuel"]({BBOX});
  way["amenity"="fuel"]({BBOX});
);
out center tags;
"""

DEFAULT_FUEL_TYPES = ["АИ-92", "АИ-95", "ДТ"]

BRAND_ALIASES = {
    "cлавнефть": "Славнефть",
    "калина-ойл": "Калина Ойл",
    "калина ойл": "Калина Ойл",
    "газпромнефть": "Газпромнефть",
    "газпром нефть": "Газпромнефть",
    "газпром": "Газпром",
    "итрансгаз": "Интрансгаз",
    'зао "воронежская топливная компания"': "ВТК",
    'ооо "воронежская топливная компания"': "ВТК",
    "воронежская топливная компания": "ВТК",
}

SKIP_BRANDS = {"лукойл", "lukoil"}


def normalize_brand(raw: str) -> str:
    key = raw.strip().lower()
    return BRAND_ALIASES.get(key, raw.strip())


def fetch_elements():
    resp = requests.post(OVERPASS_URL, data={"data": QUERY}, headers=HEADERS, timeout=90)
    resp.raise_for_status()
    return resp.json()["elements"]


def guess_fuel_types(tags: dict) -> list[str]:
    mapping = {
        "fuel:octane_92": "АИ-92",
        "fuel:octane_95": "АИ-95",
        "fuel:octane_98": "АИ-98",
        "fuel:octane_100": "АИ-98",
        "fuel:diesel": "ДТ",
        "fuel:lpg": "Газ",
    }
    found = [label for tag, label in mapping.items() if tags.get(tag) == "yes"]
    seen = []
    for f in found:
        if f not in seen:
            seen.append(f)
    return seen or list(DEFAULT_FUEL_TYPES)


def main():
    print("Загружаю АЗС Воронежа из OpenStreetMap...")
    elements = fetch_elements()
    print(f"Получено объектов: {len(elements)}")

    inserted = 0
    skipped_no_brand_dup = 0
    with db_session() as conn:
        init_db()
        for e in elements:
            tags = e.get("tags", {})
            lat = e.get("lat") or e.get("center", {}).get("lat")
            lon = e.get("lon") or e.get("center", {}).get("lon")
            if lat is None or lon is None:
                continue

            raw_brand = tags.get("brand") or tags.get("operator") or tags.get("name")
            if not raw_brand:
                brand = "АЗС"
            else:
                brand = normalize_brand(raw_brand)

            if brand.strip().lower() in SKIP_BRANDS:
                skipped_no_brand_dup += 1
                continue

            name = tags.get("name") or brand
            street = tags.get("addr:street")
            housenumber = tags.get("addr:housenumber")
            address = None
            if street:
                address = f"{street}, {housenumber}" if housenumber else street

            external_id = f"osm-{e['type']}-{e['id']}"
            fuel_types = guess_fuel_types(tags)
            station_ref = tags.get("ref")

            conn.execute(
                """
                INSERT INTO stations (external_id, brand, name, address, lat, lon, fuel_types, station_ref)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(external_id) DO UPDATE SET
                    brand=excluded.brand, name=excluded.name, address=excluded.address,
                    lat=excluded.lat, lon=excluded.lon, fuel_types=excluded.fuel_types,
                    station_ref=excluded.station_ref
                """,
                (
                    external_id,
                    brand,
                    name,
                    address,
                    lat,
                    lon,
                    json.dumps(fuel_types, ensure_ascii=False),
                    station_ref,
                ),
            )
            inserted += 1

    print(f"Загружено/обновлено станций: {inserted}")
    print(f"Пропущено (бренд Лукойл, дублируют seed_lukoil.py): {skipped_no_brand_dup}")


if __name__ == "__main__":
    main()
