import requests
from bs4 import BeautifulSoup
import re

def parse_lukoil_station(station_id):
    # Подставляем ID заправки прямо в URL
    url = f'https://auto.lukoil.ru/ru/ProductsAndServices/PetrolStation?type=gasStation&id={station_id}'
    
    # Заголовки и куки в точности как в твоем браузере, чтобы сервер не выдал ошибку
    headers = {
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
        'Accept-Language': 'ru,en;q=0.9',
        'Cache-Control': 'no-cache',
        'Connection': 'keep-alive',
        'Pragma': 'no-cache',
        'Referer': 'https://auto.lukoil.ru/ru/ProductsAndServices/PetrolStations?',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 YaBrowser/26.6.0.0 Safari/537.36',
        'sec-ch-ua': '"Chromium";v="148", "YaBrowser";v="26.6", "Not/A)Brand";v="99"',
        'sec-ch-ua-mobile': '?0',
        'sec-ch-ua-platform': '"Windows"',
    }

    cookies = {
        'LukCookiePolicy': 'true',
        'LukCookiePolicy_functional': 'true',
        'LukCookiePolicy_analystic': 'true',
    }

    try:
        response = requests.get(url, headers=headers, cookies=cookies, timeout=10)
        if response.status_code != 200:
            print(f"Ошибка запроса: статус {response.status_code}")
            return None
            
        # Загружаем HTML-ответ в парсер
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # 1. Ищем заголовок АЗС
        title_tag = soup.find('h3') or soup.find('strong')
        # Если структура сложнее, берем весь текст и чистим его
        page_text = soup.get_text(separator="\n")
        
        # 2. Вытаскиваем координаты с помощью регулярного выражения (ищем формат N51..., E39...)
        coordinates = re.search(r'N\d{2},\d+,?\s*E\d{2},\d+', page_text)
        coords_str = coordinates.group(0) if coordinates else "Не найдены"

        # 3. Собираем строки, связанные с топливом
        fuel_types = []
        fuel_keywords = ['АИ 92', 'АИ 95', 'АИ 100', 'ДИЗЕЛЬ', 'АИ 98', 'ЭКТО']
        
        for line in page_text.split('\n'):
            line = line.strip()
            # Если строка содержит название топлива, добавляем в список
            if any(keyword in line for keyword in fuel_keywords) and len(line) < 30:
                if line not in fuel_types: # Исключаем дубликаты
                    fuel_types.append(line)

        # Формируем аккуратный словарь с результатом
        result = {
            "station_id": station_id,
            "coordinates": coords_str,
            "available_fuel": fuel_types
        }
        
        return result

    except Exception as e:
        print(f"Произошла ошибка при парсинге: {e}")
        return None

# ---- Тестовый запуск для Воронежской АЗС с твоего скриншота ----
station_info = parse_lukoil_station('162631')
if station_info:
    print("Данные успешно собраны:")
    print(f"ID АЗС: {station_info['station_id']}")
    print(f"Координаты: {station_info['coordinates']}")
    print("Топливо в наличии:")
    for fuel in station_info['available_fuel']:
        print(f" - {fuel}")