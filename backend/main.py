from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import json
from pathlib import Path

from database import db_session, init_db

VALID_FUEL_TYPES = ["АИ-92", "АИ-95", "АИ-98", "ДТ", "Газ"]

app = FastAPI(title="Где бензин — Воронеж")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


class PriceIn(BaseModel):
    fuel_type: str = Field(..., description="Вид топлива")
    price: float = Field(..., gt=0, lt=200)


class PriceOut(BaseModel):
    fuel_type: str
    price: float
    reported_at: str


class StationOut(BaseModel):
    id: int
    brand: str
    name: str
    address: Optional[str]
    lat: float
    lon: float
    fuel_types: list[str]
    prices: dict[str, PriceOut]


def _row_to_station(conn, row) -> StationOut:
    prices_cur = conn.execute(
        """
        SELECT fuel_type, price, reported_at
        FROM prices
        WHERE station_id = ?
        AND id IN (
            SELECT MAX(id) FROM prices WHERE station_id = ? GROUP BY fuel_type
        )
        """,
        (row["id"], row["id"]),
    )
    prices = {
        r["fuel_type"]: PriceOut(fuel_type=r["fuel_type"], price=r["price"], reported_at=r["reported_at"])
        for r in prices_cur.fetchall()
    }
    return StationOut(
        id=row["id"],
        brand=row["brand"],
        name=row["name"],
        address=row["address"],
        lat=row["lat"],
        lon=row["lon"],
        fuel_types=json.loads(row["fuel_types"]),
        prices=prices,
    )


@app.get("/api/stations", response_model=list[StationOut])
def list_stations():
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM stations ORDER BY id").fetchall()
        return [_row_to_station(conn, r) for r in rows]


@app.get("/api/stations/{station_id}", response_model=StationOut)
def get_station(station_id: int):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM stations WHERE id = ?", (station_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Заправка не найдена")
        return _row_to_station(conn, row)


@app.post("/api/stations/{station_id}/prices", response_model=StationOut)
def report_price(station_id: int, price_in: PriceIn):
    if price_in.fuel_type not in VALID_FUEL_TYPES:
        raise HTTPException(400, f"Неизвестный вид топлива. Допустимо: {VALID_FUEL_TYPES}")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM stations WHERE id = ?", (station_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Заправка не найдена")

        fuel_types = json.loads(row["fuel_types"])
        if price_in.fuel_type not in fuel_types:
            fuel_types.append(price_in.fuel_type)
            conn.execute(
                "UPDATE stations SET fuel_types = ? WHERE id = ?",
                (json.dumps(fuel_types, ensure_ascii=False), station_id),
            )

        conn.execute(
            "INSERT INTO prices (station_id, fuel_type, price, reported_at) VALUES (?, ?, ?, ?)",
            (station_id, price_in.fuel_type, price_in.price, datetime.now(timezone.utc).isoformat()),
        )
        row = conn.execute("SELECT * FROM stations WHERE id = ?", (station_id,)).fetchone()
        return _row_to_station(conn, row)


@app.get("/api/fuel-types")
def fuel_types():
    return VALID_FUEL_TYPES


frontend_dir = Path(__file__).parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")
