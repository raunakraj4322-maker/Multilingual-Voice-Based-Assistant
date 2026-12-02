"""Weather via Open-Meteo (free, no API key)."""
import requests
from . import llm

_TIMEOUT = 15


def _geocode(location: str) -> tuple[float, float, str] | None:
    try:
        r = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": location, "count": 1, "language": "en", "format": "json"},
            timeout=_TIMEOUT,
        )
        results = r.json().get("results") or []
        if results:
            g = results[0]
            name = g.get("name", location)
            country = g.get("country", "")
            return g["latitude"], g["longitude"], f"{name}, {country}".rstrip(", ")
    except Exception:
        pass
    return None


def get_weather(location: str | None = None, lat: float | None = None, lon: float | None = None) -> dict:
    if lat is None or lon is None:
        if not location:
            raise ValueError("Location required")
        geo = _geocode(location)
        if not geo:
            raise ValueError(f"Could not find location: {location}")
        lat, lon, place = geo
    else:
        place = location or "Current location"

    r = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 3,
        },
        timeout=_TIMEOUT,
    )
    r.raise_for_status()
    data = r.json()

    wmo = {
        0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
        45: "fog", 48: "depositing rime fog",
        51: "light drizzle", 53: "moderate drizzle", 55: "dense drizzle",
        61: "slight rain", 63: "moderate rain", 65: "heavy rain",
        71: "slight snow", 73: "moderate snow", 75: "heavy snow",
        80: "slight rain showers", 81: "moderate rain showers", 82: "violent rain showers",
        95: "thunderstorm",
    }
    cur = data.get("current", {})
    code = cur.get("weather_code")
    daily = data.get("daily", {})
    tomorrow_rain = None
    if daily.get("time") and len(daily["time"]) > 1:
        probs = daily.get("precipitation_probability_max") or []
        tomorrow_rain = probs[1] if len(probs) > 1 else None

    return {
        "location": place,
        "temperature_c": cur.get("temperature_2m"),
        "apparent_c": cur.get("apparent_temperature"),
        "humidity": cur.get("relative_humidity_2m"),
        "wind_kmh": cur.get("wind_speed_10m"),
        "conditions": wmo.get(code, f"code {code}" if code is not None else "unknown"),
        "tomorrow_rain_probability": tomorrow_rain,
        "timezone": data.get("timezone"),
    }


def describe_weather(weather: dict, lang: str = "en") -> str:
    """Turn structured weather into a natural sentence in `lang` via LLM."""
    lang_names = {"en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu", "ur": "Urdu", "bn": "Bengali", "hinglish": "Hinglish"}
    try:
        out = llm.ask(
            f"In one or two short sentences, describe this weather in {lang_names.get(lang, 'English')}: "
            f"{weather}. Be conversational for a voice assistant.",
            system="You are a concise voice assistant. Output only the spoken reply.",
        )
        return out.strip()
    except Exception:
        t = weather.get("temperature_c")
        return f"It is currently {t}°C and {weather.get('conditions')} in {weather.get('location')}."
