"""Small, inspectable orchestration policy for a weather/news chat."""
from dataclasses import dataclass, replace
import re

WEATHER = re.compile(
    r"\b(weather|rain(?:ing|y)?|snow(?:ing|y)?|temperatures?|forecast|sunny|cloudy|windy?|humidity|"
    r"cold|hot|warm|chilly|freezing|foggy|drizzle|precipitation|degrees|umbrella|jacket|coat|"
    r"погод[ауые]|прогноз|температур[ау]|дождь|снег|ветер|зонт|холодно|жарко|градусов)\b", re.I
)
NEWS = re.compile(r"\b(?:news(?: (?:headlines|articles|updates|stories))?|headlines|articles|updates|stories|новости|новостей|заголовки)\b", re.I)
NEWS_QUESTION = re.compile(
    r"\b(?:what(?:['’]s| is) (?:new|happening|going on|the latest)|"
    r"catch me up|keep me updated|brief me|что нового|что происходит)\s+(?:in|on|with|about|regarding|в|по|про)\s+", re.I
)
CHANGE_TOPIC = re.compile(r"^(?:switch (?:the topic )?to|change (?:the )?topic to|tell me more about|more on|and about|(?:а |теперь )?про)\s+", re.I)
JOIN = re.compile(r",?\s+(?:and|plus|with|&|и|а также)\s+|[,;?!]\s*|\.\s+", re.I)
LOCATION = re.compile(r"\b(?:in|for|near|around|в|во|для)\s+([^?!;]+)", re.I)
FOLLOW = re.compile(r"^(?:and\s+)?(?:what about|how about|same|only|just|and|а|как насч[её]т)\b\s*", re.I)
WHEN = re.compile(r"\b(?:(?:and|и)\s+)?(?:(?:for|на)\s+)?(today|tomorrow|right now|now|current|сегодня|завтра|сейчас)(?:['’]s)?\b", re.I)
RU_DAYS = {"сегодня": "today", "завтра": "tomorrow", "сейчас": "now"}
# The geocoder expects the nominative. Keep unrecognised names intact.
RU_CITIES = {
    "астане": "Астана", "астаны": "Астана", "шымкенте": "Шымкент", "караганде": "Караганда",
    "павлодаре": "Павлодар", "москве": "Москва", "лондоне": "Лондон", "париже": "Париж",
    "нью-йорке": "Нью-Йорк", "санкт-петербурге": "Санкт-Петербург", "ташкенте": "Ташкент",
}
DAY_PART = re.compile(r"\b(?:this )?(?:morning|afternoon|evening|tonight)\b", re.I)
UNSUPPORTED = re.compile(
    r"\b(?:yesterday|day after tomorrow|вчера|послезавтра|(?:next|last|this) (?:week|weekend|month)|"
    r"(?:in \d+ days?|через \d+ (?:день|дня|дней))|"
    r"(?:(?:on|next) )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", re.I
)
INTRO = re.compile(
    r"^(?:(?:please|show(?: me)?|give me|tell me|find|check|fetch|get me|(?:what|how)(?:['’]s| is| are| about)|"
    r"(?:happening |going on )?in the|are there|is there|"
    r"(?:can|could|would) you|(?:can|could) i (?:have|see|get)|do you have|i (?:need|want)|i['’]d like|a|the|any|some|latest|top|"
    r"breaking|recent|today(?:['’]s)?|only|just|also|and|покажи|расскажи(?: про)?|какие|главные|последние|свежие|\d+)\s+)*", re.I
)
SAME_CITY = {"there", "that city", "the same city", "the same place", "там", "том же городе"}
SAME_TOPIC = {"same topic", "the same topic", "that topic", "той же теме"}


@dataclass(frozen=True)
class Context:
    city: str = ""
    day: str = "current"
    topic: str = ""
    last: tuple[str, ...] = ()
    waiting_for_city: bool = False


def _clean(value: str) -> str:
    value = re.sub(r"\s+(?:please|instead|пожалуйста)$", "", value.strip(" ?.!,:;"), flags=re.I)
    return " ".join(value.strip(" ?.!,:;").split())


def _parts(text: str, previous: Context) -> tuple[str, str]:
    """Keep dates and places in a news topic away from the weather parser."""
    text = re.sub(r"\b(?:and )?also,?\s+", "and ", text, flags=re.I)
    text = re.sub(r"\bwhat(?:['’]s| is) (?:new|happening|going on) in the news\b", "news", text, flags=re.I)
    text = NEWS_QUESTION.sub("news about ", text)
    text = re.sub(r"^what(?:['’]s| is) new there$", "news there", text, flags=re.I)
    news = NEWS.search(text)
    if not news:
        return text, ""
    # Split at the last conjunction between intents to keep phrases
    # such as "science and technology" and "today and tomorrow" intact.
    weather_first = WEATHER.search(text, 0, news.start())
    for join in reversed(list(JOIN.finditer(text))):
        left, right = text[:join.start()], text[join.end():]
        if weather_first:
            if weather_first.end() <= join.start() < news.start():
                return left, right
            continue
        before_news = join.start() < news.start()
        candidate, other = (left, right) if before_news else (right, left)
        if not before_news and WEATHER.search(candidate):
            if not re.fullmatch(r"(?:rain|snow|wind|cold|heat|fog|humidity)", candidate, re.I):
                return candidate, other
        # A date can stand for a forecast in "Tomorrow in London and news…".
        when = FOLLOW.sub("", candidate)
        if LOCATION.search(candidate) and (WHEN.match(when) or UNSUPPORTED.match(when)):
            return candidate, other
        if before_news and previous.city and (WHEN.fullmatch(when) or UNSUPPORTED.fullmatch(when)):
            return candidate, other
    return "", text


def _topic(text: str, previous: str) -> str:
    match = NEWS.search(text)
    if not match:
        return previous if text.lower().startswith("same ") else _clean(FOLLOW.sub("", text))
    tail = text[match.end():]
    after = re.match(r"\s*(?:(?:about|on|for|in|from|regarding|related to|по теме|на тему|о|об|про|в|из)\s+|:\s*)(.+)", tail, re.I)
    if after:
        return _clean(re.sub(r"(?:^|\s+)(?:today|right now|сегодня)$", "", _clean(after.group(1)), flags=re.I))
    if match.group().casefold() in {"новости", "новостей"} and tail.strip().casefold() not in {"", "сегодня", "сейчас"}:
        return _clean(tail)
    before = INTRO.sub("", text[:match.start()]).strip()
    if before:
        return before
    return previous if FOLLOW.match(text) and not re.search(r"\b(?:top|главные)\b", text, re.I) else ""


def _city(text: str, previous: Context, explicit: bool) -> str:
    # Remove day words before parsing "for tomorrow in London" or "Astana tomorrow".
    text = _clean(WHEN.sub("", DAY_PART.sub("", UNSUPPORTED.sub("", text))))
    text = re.sub(r"\s+too$", "", text, flags=re.I)
    text = re.sub(r"\bweather (?:report|conditions)\b", "weather", text, flags=re.I)
    location = LOCATION.search(text)
    if location:
        candidate = re.split(r"\s+and\s+(?:the\s+)?(?:weather|forecast)\b", location.group(1), flags=re.I)[0]
    elif explicit:
        phrase = INTRO.sub("", text)
        prefix = re.match(r"(.+?)(?:['’]s)?\s+(?:weather|forecast)\b", phrase, re.I)
        suffix = re.fullmatch(r"(?:weather(?: forecast)?|forecast|погода|прогноз|температура)(?:\s+|:\s*)(.+)", phrase, re.I)
        if prefix and not WEATHER.search(prefix.group(1)):
            candidate = prefix.group(1)
        elif suffix and not WEATHER.search(suffix.group(1)):
            candidate = suffix.group(1)
        else:
            return previous.city
    else:
        candidate = FOLLOW.sub("", text)
    city = _clean(candidate)
    if city.casefold() in SAME_CITY | {"", "here", "city", "the", "for", "in", "like", "like there", "здесь", "что там"}:
        return previous.city
    name, *regions = (part.strip() for part in city.split(","))
    # A comma may introduce another question instead of a state or country.
    parts = [RU_CITIES.get(name.casefold(), name)]
    for region in regions:
        if WEATHER.search(region) or region.casefold() in {"а", "и", "and"}:
            break
        parts.append(region)
    return ", ".join(parts)[:80]


def route(text: str, previous: Context) -> tuple[tuple[str, ...], Context]:
    text = _clean(text[:500])
    if not text:
        return (), previous
    if previous.city and re.fullmatch(r"(?:(?:give|show) me )?both(?: again)?", text, re.I):
        return ("weather", "news"), replace(previous, last=("weather", "news"))
    if previous.topic or "news" in previous.last:
        text = CHANGE_TOPIC.sub("news about ", text)
    weather_part, news_part = _parts(text, previous)
    explicit = bool(WEATHER.search(weather_part))
    wants_weather = explicit or bool(weather_part and news_part)
    if explicit and news_part and not LOCATION.search(weather_part):
        # In "weather and news in Astana" the location applies to weather.
        shared = re.fullmatch(r"(?:the )?(?:top |latest )?(?:news|headlines|новости) ((?:in|for|в) .+)", news_part, re.I)
        if shared:
            weather_part += " " + shared.group(1)
            news_part = "news"

    follow = FOLLOW.match(weather_part)
    days = {RU_DAYS.get(day.casefold(), day.casefold()) for day in WHEN.findall(weather_part)}
    if not days and previous.day == "tomorrow" and "weather" in previous.last and not LOCATION.search(weather_part) and re.search(
        r"\b(?:will|umbrella|будет|зонт)\b", weather_part, re.I
    ):
        days.add("tomorrow")
    if not days and (DAY_PART.search(weather_part) or re.search(
        r"\b(?:will it rain|need (?:an? )?umbrella|будет ли дождь|нужен ли зонт)\b", weather_part, re.I
    )):
        days.add("today")
    unsupported = UNSUPPORTED.search(weather_part)
    if not explicit and not news_part:
        location_followup = LOCATION.match(text) or (follow and LOCATION.search(text))
        date_followup = WHEN.match(text) or DAY_PART.match(text) or ((follow or text.casefold().startswith("что там ")) and days)
        short_forecast = days and re.fullmatch(
            r"(?:[A-ZА-ЯЁ][\w.'’\-]*,? ){1,4}(?i:tomorrow|today|сегодня|завтра)", text
        )
        if previous.topic and text.casefold() in {"same topic", "the same topic"}:
            news_part = "news about the same topic"
        elif previous.waiting_for_city or short_forecast or (days and LOCATION.match(text)) or (
            date_followup and (previous.city or LOCATION.search(text))
        ) or (
            previous.city and (unsupported or location_followup)
        ):
            wants_weather = True
        elif follow and previous.last:
            if len(previous.last) == 2 and previous.topic and re.match(r"^(?:and|а)\s+", text, re.I):
                return ("clarify",), previous
            if "news" in previous.last and (previous.topic or "weather" not in previous.last):
                news_part = text
            else:
                wants_weather = True
    intent = tuple(k for k, on in (("weather", wants_weather), ("news", news_part)) if on)
    if not intent:
        return (), previous
    topic = _topic(news_part, previous.topic)[:120] if news_part else previous.topic
    if topic.casefold() in SAME_TOPIC or (topic == "it" and previous.topic):
        topic = previous.topic
    if previous.city and news_part and (topic.casefold() in SAME_CITY or re.search(r"\b(?:there|там)$", news_part, re.I)):
        topic = previous.city
    city, day = previous.city, previous.day
    if wants_weather:
        city = _city(weather_part, previous, explicit)
        if unsupported:
            intent = ("unsupported_date",) + intent[1:]
        elif "tomorrow" in days:
            if "today" in days:
                day = "today_and_tomorrow"
            elif len(days) > 1:
                day = "current_and_tomorrow"
            else:
                day = "tomorrow"
        elif days or (explicit and not follow):
            day = "today" if "today" in days else "current"
    return intent, replace(previous, city=city, topic=topic, last=intent, day=day,
                           waiting_for_city=(wants_weather or previous.waiting_for_city) and not city)
