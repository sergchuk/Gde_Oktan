"""Загружает актуальные цены на топливо с fuelprice.ru для АЗС Воронежа.

fuelprice.ru не даёт координат — только бренд, юрлицо/номер АЗС и адрес.
Поэтому цены применяются только там, где сопоставление со станцией в нашей
базе надёжно:
  1. Заголовок карточки — чистый номер АЗС (характерно для Роснефти) —
     сопоставляем по (brand, station_ref).
  2. У бренда в нашей базе ровно одна станция — сопоставляем по бренду
     напрямую (неоднозначности возникнуть не может).
Остальные карточки пропускаются, чтобы не приписать цену не той станции.
"""
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))
from database import db_session, init_db  # noqa: E402

URL = "https://fuelprice.ru/voronezh"
HEADERS = {"User-Agent": "Mozilla/5.0 (gdebenzin-app/1.0; hobby project)"}

FUEL_MAP = {
    "аи-92": "АИ-92",
    "аи-95": "АИ-95",
    "аи-98": "АИ-98",
    "аи-100": "АИ-98",
    "премиум 95": "АИ-95",
    "дт": "ДТ",
    "премиум дт": "ДТ",
    "газ спбт": "Газ",
    "газ пропан": "Газ",
}

BRAND_ALIASES = {
    "шелл": "Shell",
    "лукойл": "Лукойл",
    "tatneft": "Татнефть",
    "татнефть": "Татнефть",
}


def normalize_brand(raw: str) -> str:
    key = raw.strip().lower()
    return BRAND_ALIASES.get(key, raw.strip())


def normalize_fuel(raw: str):
    return FUEL_MAP.get(raw.strip().lower())


def parse_cards():
    resp = requests.get(URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    cards = soup.select("div.bg-white.dark\\:bg-gray-800.rounded-lg.shadow-md")
    results = []
    for c in cards:
        header = c.select_one("[data-id]")
        if not header:
            continue
        station_num = header.get_text(strip=True)
        brand_p = c.select_one("div > p.text-base.font-semibold")
        brand = normalize_brand(brand_p.get_text(strip=True)) if brand_p else None
        if not brand:
            continue

        station_ref = extract_station_ref(station_num)

        prices = {}
        for li in c.select("li"):
            name_span = li.select_one(".product_name")
            if not name_span:
                continue
            fuel_type = normalize_fuel(name_span.get_text(strip=True))
            if not fuel_type:
                continue
            spans = li.find_all("span")
            if len(spans) < 2:
                continue
            price_text = spans[1].get_text(strip=True)
            try:
                price = float(price_text)
            except ValueError:
                continue
            # Несколько исходных категорий (напр. Премиум 95 и Аи-95) могут
            # маппиться на один наш тип — берём первую встреченную (базовую).
            if fuel_type not in prices:
                prices[fuel_type] = price

        results.append({
            "station_num": station_num,
            "station_ref": station_ref,
            "brand": brand,
            "prices": prices,
        })
    return results


def extract_station_ref(raw: str):
    """Извлекает номер АЗС из заголовка карточки.

    Форматы на fuelprice.ru: чистое число ("57"), "АЗС № 621", "ВТК №34",
    "КалинаОйл №42", "Shell №015", "Роснефть №66132" (внутренний ID сети,
    отличается от нашего ref — отсеивается по неудачному матчу в БД).
    Юрлица ("СЕЛЕКТ-ПРОЦЕССИНГ ООО ИНН ...") номера не содержат.
    """
    stripped = raw.strip()
    if re.fullmatch(r"\d+", stripped):
        return stripped
    m = re.search(r"№\s*0*(\d+)", stripped)
    if m:
        return m.group(1)
    return None


def main():
    print("Загружаю цены с fuelprice.ru...")
    cards = parse_cards()
    print(f"Найдено карточек АЗС: {len(cards)}")

    init_db()
    matched = 0
    skipped = 0
    with db_session() as conn:
        brand_station_counts = {}
        for row in conn.execute("SELECT brand, COUNT(*) c FROM stations GROUP BY brand"):
            brand_station_counts[row["brand"]] = row["c"]

        for card in cards:
            if not card["prices"]:
                skipped += 1
                continue

            station_row = None
            if card["station_ref"]:
                station_row = conn.execute(
                    "SELECT id FROM stations WHERE brand = ? AND station_ref = ?",
                    (card["brand"], card["station_ref"]),
                ).fetchone()
            if not station_row and brand_station_counts.get(card["brand"]) == 1:
                station_row = conn.execute(
                    "SELECT id FROM stations WHERE brand = ?", (card["brand"],)
                ).fetchone()

            if not station_row:
                skipped += 1
                continue

            station_id = station_row["id"]
            for fuel_type, price in card["prices"].items():
                conn.execute(
                    "INSERT INTO prices (station_id, fuel_type, price, reported_at) "
                    "VALUES (?, ?, ?, datetime('now'))",
                    (station_id, fuel_type, price),
                )
            matched += 1

    print(f"Цены применены к станциям: {matched}")
    print(f"Пропущено (нет надёжного сопоставления): {skipped}")


if __name__ == "__main__":
    main()
