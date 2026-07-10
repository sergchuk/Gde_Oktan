import statistics
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import json
from pathlib import Path

from database import db_session, init_db

VALID_FUEL_TYPES = ["АИ-92", "АИ-95", "АИ-98", "ДТ", "Газ"]

# Медиана сглаживает единичный вброс (шутки/вандализм) — один "1 ₽" не может
# перевесить консенсус нескольких реальных отчётов, в отличие от последнего
# значения или среднего.
PRICE_SAMPLE_SIZE = 5
PRICE_SAMPLE_WINDOW_DAYS = 7
REPORT_COOLDOWN_MINUTES = 60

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
    price: float = Field(..., ge=30, le=150)
    client_id: str = Field(..., min_length=8, max_length=64)


class PriceOut(BaseModel):
    fuel_type: str
    price: float
    reported_at: str
    sample_size: int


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
    fuel_rows = conn.execute(
        "SELECT DISTINCT fuel_type FROM prices WHERE station_id = ?", (row["id"],)
    ).fetchall()

    cutoff = (datetime.now(timezone.utc) - timedelta(days=PRICE_SAMPLE_WINDOW_DAYS)).isoformat()
    prices = {}
    for fr in fuel_rows:
        fuel_type = fr["fuel_type"]
        samples = conn.execute(
            """
            SELECT price, reported_at FROM prices
            WHERE station_id = ? AND fuel_type = ? AND reported_at >= ?
            ORDER BY reported_at DESC LIMIT ?
            """,
            (row["id"], fuel_type, cutoff, PRICE_SAMPLE_SIZE),
        ).fetchall()
        if not samples:
            continue
        median_price = statistics.median(s["price"] for s in samples)
        prices[fuel_type] = PriceOut(
            fuel_type=fuel_type,
            price=round(median_price, 2),
            reported_at=samples[0]["reported_at"],
            sample_size=len(samples),
        )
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

        cooldown_cutoff = (
            datetime.now(timezone.utc) - timedelta(minutes=REPORT_COOLDOWN_MINUTES)
        ).isoformat()
        recent = conn.execute(
            """
            SELECT id FROM prices
            WHERE station_id = ? AND client_id = ? AND reported_at >= ?
            """,
            (station_id, price_in.client_id, cooldown_cutoff),
        ).fetchone()
        if recent:
            raise HTTPException(
                429, f"Можно сообщать цену для этой заправки не чаще раза в {REPORT_COOLDOWN_MINUTES} минут"
            )

        fuel_types = json.loads(row["fuel_types"])
        if price_in.fuel_type not in fuel_types:
            fuel_types.append(price_in.fuel_type)
            conn.execute(
                "UPDATE stations SET fuel_types = ? WHERE id = ?",
                (json.dumps(fuel_types, ensure_ascii=False), station_id),
            )

        conn.execute(
            "INSERT INTO prices (station_id, fuel_type, price, reported_at, client_id) VALUES (?, ?, ?, ?, ?)",
            (
                station_id,
                price_in.fuel_type,
                price_in.price,
                datetime.now(timezone.utc).isoformat(),
                price_in.client_id,
            ),
        )
        row = conn.execute("SELECT * FROM stations WHERE id = ?", (station_id,)).fetchone()
        return _row_to_station(conn, row)


@app.get("/api/fuel-types")
def fuel_types():
    return VALID_FUEL_TYPES


frontend_dir = Path(__file__).parent.parent / "frontend"
if frontend_dir.exists():

    @app.middleware("http")
    async def no_cache_html(request, call_next):
        response = await call_next(request)
        if request.url.path in ("/", "/index.html"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")
