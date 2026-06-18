"""
Servicio meteorológico usando Open-Meteo (https://open-meteo.com/)
- Completamente gratuito, sin API key, sin registro.
- Cubre datos históricos desde 1940 y pronósticos hasta 16 días.
- Resolución horaria con cobertura global (ERA5/ERA5-Land + modelos de pronóstico).
- Santiago del Estero: lat=-27.7824, lon=-64.2643
"""

from datetime import date, timedelta
import requests

# Descripciones en español del estándar WMO Weather Interpretation Codes
WMO_DESCRIPTIONS = {
    0:  "Despejado",
    1:  "Mayormente despejado",
    2:  "Parcialmente nublado",
    3:  "Nublado",
    45: "Niebla",
    48: "Niebla con escarcha",
    51: "Llovizna ligera",
    53: "Llovizna moderada",
    55: "Llovizna densa",
    56: "Llovizna engelante ligera",
    57: "Llovizna engelante densa",
    61: "Lluvia ligera",
    63: "Lluvia moderada",
    65: "Lluvia intensa",
    66: "Lluvia engelante ligera",
    67: "Lluvia engelante intensa",
    71: "Nevada ligera",
    73: "Nevada moderada",
    75: "Nevada intensa",
    77: "Nieve granulada",
    80: "Chubascos ligeros",
    81: "Chubascos moderados",
    82: "Chubascos violentos",
    85: "Nieve en chubascos (ligera)",
    86: "Nieve en chubascos (intensa)",
    95: "Tormenta eléctrica",
    96: "Tormenta con granizo leve",
    99: "Tormenta con granizo intenso",
}

_HOURLY_VARS = (
    "temperature_2m,precipitation,wind_speed_10m,"
    "wind_direction_10m,relative_humidity_2m,weather_code"
)


def get_weather_at(lat: float, lon: float, target_date: date, hour: int) -> dict | None:
    """
    Devuelve condiciones meteorológicas horarias para una ubicación y momento dados.

    Usa el endpoint de archivo (ERA5) para fechas históricas con más de 5 días
    de antigüedad, y el endpoint de pronóstico para fechas recientes y futuras.

    Returns dict con claves: temperatura, precipitacion, viento_kmh, viento_dir,
    humedad, codigo_wmo, descripcion, hora_local, fuente; o None si falla.
    """
    today = date.today()
    if target_date < today - timedelta(days=5):
        url = "https://archive-api.open-meteo.com/v1/archive"
    else:
        url = "https://api.open-meteo.com/v1/forecast"

    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "start_date": target_date.isoformat(),
        "end_date": target_date.isoformat(),
        "hourly": _HOURLY_VARS,
        "timezone": "America/Argentina/Cordoba",
        "wind_speed_unit": "kmh",
    }

    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return None

    hourly = data.get("hourly", {})
    times = hourly.get("time", [])
    target_str = f"{target_date.isoformat()}T{hour:02d}:00"

    if target_str not in times:
        return None

    idx = times.index(target_str)
    code = int(hourly["weather_code"][idx])

    return {
        "temperatura":   hourly["temperature_2m"][idx],
        "precipitacion": hourly["precipitation"][idx],
        "viento_kmh":    hourly["wind_speed_10m"][idx],
        "viento_dir":    hourly["wind_direction_10m"][idx],
        "humedad":       hourly["relative_humidity_2m"][idx],
        "codigo_wmo":    code,
        "descripcion":   WMO_DESCRIPTIONS.get(code, "Condición desconocida"),
        "hora_local":    target_str,
        "fuente":        "Open-Meteo · CC BY 4.0 · sin API key",
    }
