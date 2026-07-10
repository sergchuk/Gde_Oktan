"""Загружает АЗС Лукойла в Воронеже в базу данных через открытый API auto.lukoil.ru."""
import json
import re
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))
from database import db_session, init_db  # noqa: E402

LUKOIL_API = "https://auto.lukoil.ru/api/cartography/GetSearchObjects"
HEADERS = {"User-Agent": "Mozilla/5.0"}
CITY_FILTER = "Воронеж"

# Точный список видов топлива на каждой АЗС сайт Лукойла отдаёт только через
# непубличный справочник фильтров, поэтому берём типовой набор сети как
# отправную точку — дальше он уточняется краудсорсингом (при вводе цены вид
# топлива автоматически добавляется на станцию).
DEFAULT_FUEL_TYPES = ["АИ-92", "АИ-95", "ДТ"]


def fetch_stations():
    resp = requests.get(LUKOIL_API, params={"form": "gasStation", "SalePointTypeId": 0}, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    return resp.json()["GasStations"]


def main():
    print("Загружаю список АЗС Лукойла...")
    stations = fetch_stations()

    voronezh = [s for s in stations if s.get("City") and CITY_FILTER in s["City"]]
    print(f"Найдено АЗС в Воронеже: {len(voronezh)}")

    init_db()
    with db_session() as conn:
        for s in voronezh:
            gas_id = s["GasStationId"]
            fuel_types = list(DEFAULT_FUEL_TYPES)
            address = ", ".join(filter(None, [s.get("City"), s.get("Street")]))
            name = s.get("DisplayName") or f"АЗС Лукойл №{gas_id}"
            ref_match = re.search(r"№\s*0*(\d+)", name)
            station_ref = ref_match.group(1) if ref_match else None
            conn.execute(
                """
                INSERT INTO stations (external_id, brand, name, address, lat, lon, fuel_types, station_ref)
                VALUES (?, 'Лукойл', ?, ?, ?, ?, ?, ?)
                ON CONFLICT(external_id) DO UPDATE SET
                    name=excluded.name, address=excluded.address,
                    lat=excluded.lat, lon=excluded.lon, fuel_types=excluded.fuel_types,
                    station_ref=excluded.station_ref
                """,
                (
                    f"lukoil-{gas_id}",
                    name,
                    address,
                    s["Latitude"],
                    s["Longitude"],
                    json.dumps(fuel_types, ensure_ascii=False),
                    station_ref,
                ),
            )
    print("Готово.")


if __name__ == "__main__":
    main()
