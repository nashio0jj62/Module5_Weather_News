"""Read-only upstream providers; the MCP servers expose these functions."""
from datetime import timezone
from email.utils import parsedate_to_datetime
from html import unescape
import json
import logging
import re
from textwrap import shorten
from unicodedata import normalize
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

TIMEOUT = 5
MAX_BYTES = 1_500_000
GEO = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
RSS = "https://news.google.com/rss"
TYPOGRAPHY = str.maketrans("‘’“”–—", "''\"\"--")
CODES = {0:"Clear", 1:"Mostly clear", 2:"Partly cloudy", 3:"Overcast",
         45:"Fog", 48:"Freezing fog", 51:"Light drizzle", 53:"Drizzle",
         55:"Heavy drizzle", 56:"Freezing drizzle", 57:"Freezing drizzle",
         61:"Light rain", 63:"Rain", 65:"Heavy rain", 66:"Freezing rain",
         67:"Freezing rain", 71:"Light snow", 73:"Snow", 75:"Heavy snow",
         77:"Snow grains", 80:"Rain showers", 81:"Rain showers",
         82:"Heavy rain showers", 85:"Snow showers", 86:"Heavy snow showers",
         95:"Thunderstorm", 96:"Thunderstorm with hail", 99:"Thunderstorm with hail"}


def fetch(url, params=None, *, timeout=TIMEOUT):
    if params:
        url += "?" + urlencode(params)
    req = Request(url, headers={"User-Agent": "WeatherNewsCourseDemo/1.0"})
    with urlopen(req, timeout=timeout) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Provider response too large.")
    return raw


def weather(city, day="current", read=fetch):
    city = city.strip()[:80]
    if not city or day not in {"current", "today", "tomorrow", "current_and_tomorrow", "today_and_tomorrow"}:
        return {"status":"invalid", "message":"Give a city and choose current, today or tomorrow."}
    language = "ru" if re.search("[А-Яа-яЁё]", city) else "en"
    name, *regions = (part.strip() for part in city.split(","))
    places = json.loads(read(GEO, {"name":name, "count":10, "language":language})).get("results", [])
    if regions:
        # Avoid silently returning Paris, France for a request for Paris, Texas.
        aliases = {"usa": "us", "uk": "gb"}
        requested = {aliases.get(r.casefold(), r.casefold()) for r in regions if r}
        places = [p for p in places if requested <= {
            p[key].casefold() for key in ("admin1", "country", "country_code") if p.get(key)
        }]
        if not places:
            return {"status": "not_found", "message": "City not found in that region. Try the full state or country name."}
    if not places:
        return {"status":"not_found", "message":"City not found. Try the full name or a nearby city."}
    place = places[0]
    data = json.loads(read(FORECAST, {
        "latitude":place["latitude"], "longitude":place["longitude"], "timezone":"auto",
        "current":"temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
        "daily":("weather_code,temperature_2m_min,temperature_2m_max,precipitation_probability_max,"
                 "rain_sum,showers_sum,snowfall_sum,wind_speed_10m_max,relative_humidity_2m_mean"),
        "forecast_days":2
    }))
    location = ", ".join(str(place[k]) for k in ("name","admin1","country")
                         if k in place and (k != "admin1" or place[k] != place["name"]))
    result = {"status": "ok", "city": location, "timezone": data.get("timezone", "local"),
              "source": "https://open-meteo.com/", "day": day}

    def daily(index):
        # The provider can return null for individual measurements.
        values = {key: series[index] for key, series in data["daily"].items()}
        if values.get("temperature_2m_min") is None or values.get("temperature_2m_max") is None:
            raise ValueError("Open-Meteo did not return the daily temperature range.")
        return {
            "time": values["time"], "conditions": CODES.get(values.get("weather_code"), "Unspecified"),
            "min_c": values["temperature_2m_min"], "max_c": values["temperature_2m_max"],
            "rain_mm": values.get("rain_sum"), "showers_mm": values.get("showers_sum"),
            "snow_cm": values.get("snowfall_sum"), "wind_max_kmh": values.get("wind_speed_10m_max"),
            "humidity_mean_pct": values.get("relative_humidity_2m_mean"),
            "precipitation_probability_pct": values.get("precipitation_probability_max"),
        }

    first, _, second = day.partition("_and_")
    if first == "current":
        v = data["current"]
        if v.get("temperature_2m") is None:
            raise ValueError("Open-Meteo did not return a current temperature.")
        result.update(time=v["time"], temperature_c=v["temperature_2m"],
                      conditions=CODES.get(v.get("weather_code"), "Unspecified"),
                      wind_kmh=v.get("wind_speed_10m"), humidity_pct=v.get("relative_humidity_2m"))
    else:
        result.update(daily(int(first == "tomorrow")))
    if second:
        result["tomorrow"] = daily(1)
    return result


def _clean(value):
    return re.sub(r"\s+", " ", (value or "")).strip()


def title_key(value):
    """Compare feed headlines without changing their display text."""
    return _clean(normalize("NFKC", unescape(value)).translate(TYPOGRAPHY)).casefold()


def description(raw, title, outlet):
    # Google News often supplies a list of related links or just the
    # linked headline and publisher. Neither is an article description.
    if not raw or re.search(r"<(?:ol|ul|li)\b", raw, re.I):
        return ""
    text = _clean(unescape(re.sub(r"</?[a-zA-Z][^>]*>", " ", raw)))
    text = re.split(r"(?:^|\s+)(?:Continue reading|Read more|The post .+ appeared first on)\b",
                    text, maxsplit=1, flags=re.I)[0]
    key = title_key(text)
    headline, publisher = title_key(title), title_key(outlet)
    if not key or key == headline or key == publisher:
        return ""
    if publisher and key.endswith(" " + publisher) and key.removesuffix(" " + publisher).rstrip(" -|") == headline:
        return ""
    excerpt = shorten(text, width=280, placeholder="…")
    return "" if excerpt == "…" else excerpt


def rss_items(raw):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unsupported RSS declaration.")
    channel = ElementTree.fromstring(raw).find("channel")
    if channel is None:
        raise ValueError("Missing RSS channel.")
    return channel.findall("item")


def published(item):
    date = _clean(item.findtext("pubDate"))
    try:
        return parsedate_to_datetime(date).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, TypeError, OverflowError):
        return ""


def _host(url):
    try:
        parts = urlsplit(url)
        return (parts.hostname or "").removeprefix("www.") if parts.scheme == "https" else ""
    except ValueError:
        return ""


def headlines(topic="", read=fetch):
    params = {"hl":"en-US", "gl":"US", "ceid":"US:en"}
    url = RSS
    topic = topic.strip()[:120]
    if topic:
        url += "/search"
        if re.search("[А-Яа-яЁё]", topic):
            params = {"hl": "ru", "gl": "KZ", "ceid": "KZ:ru"}
        params["q"] = topic + " when:7d"
    for attempt in range(2):
        try:
            raw = read(url, params)
            break
        except (TimeoutError, URLError) as exc:
            if isinstance(exc, HTTPError) and exc.code == 429:
                return {"status": "rate_limited", "topic": topic, "source": "Google News RSS"}
            if attempt or (isinstance(exc, HTTPError) and exc.code not in {502, 503, 504}):
                raise
            logging.warning("RSS request failed (%s), retrying once", exc)
    entries = []
    for item in rss_items(raw):
        link = _clean(item.findtext("link"))
        title = _clean(item.findtext("title"))
        if not title or not _host(link):
            continue
        source = item.find("source")
        outlet = _clean(source.text) if source is not None else ""
        domain = _host(source.get("url", "")) if source is not None else ""
        if outlet and title.endswith(" - " + outlet):
            title = title[:-3-len(outlet)]
        entries.append({"headline": title, "outlet": outlet, "domain": domain, "url": link,
                        "published": published(item),
                        "summary": description(item.findtext("description"), title, outlet)})
    # Keep Google's ranking for the top feed, newest first for topic searches.
    if topic:
        entries.sort(key=lambda row: row["published"], reverse=True)
    selected = {}
    for row in entries:
        selected.setdefault(title_key(row["headline"]), row)
        if len(selected) == 5:
            break
    return {"status":"ok" if selected else "empty",
            "topic":topic,"source":"Google News RSS","items":list(selected.values())}
