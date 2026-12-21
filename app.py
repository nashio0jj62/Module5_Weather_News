import asyncio
from dataclasses import replace
from time import monotonic

import streamlit as st

from agents.client import TOOLS, execute
from agents.router import Context, route

NEWS_TTL_SECONDS = 300

st.set_page_config(page_title="Weather & News Briefing", page_icon="☁️")
st.title("Weather & News Briefing")
st.caption("Live weather · Latest headlines · Two read-only MCP tools")
st.sidebar.subheader("Try it")
st.sidebar.write("What's the weather in Astana and the latest news about space?")
st.sidebar.write("Will it rain tomorrow?")
st.sidebar.write("News about clean energy")
st.sidebar.write("Top news")
if st.sidebar.button("Reset conversation"):
    st.session_state.pop("history", None)
    st.session_state.pop("context", None)
    st.session_state.pop("news_cache", None)
    st.rerun()
st.session_state.setdefault("history", [])
st.session_state.setdefault("context", Context())
st.session_state.setdefault("news_cache", {})


def show_weather_period(day, data, city, timezone):
    label = {"current": "Current weather", "today": "Today", "tomorrow": "Tomorrow"}[day]
    st.subheader(f"{label} · {city}")
    if day != "current":
        st.caption("Full-day forecast · local date")
    st.text(f'{data["time"].replace("T", " ")} ({timezone}) · {data["conditions"]}')
    if day == "current":
        st.metric("Temperature", f'{data["temperature_c"]} °C')
        details = [("Wind", data.get("wind_kmh"), " km/h"), ("Humidity", data.get("humidity_pct"), "%")]
    else:
        left, right = st.columns(2)
        left.metric("Low", f'{data["min_c"]} °C')
        right.metric("High", f'{data["max_c"]} °C')
        rain, showers = data["rain_mm"], data["showers_mm"]
        if rain is None or showers is None:
            st.text("Rain and shower totals are incomplete.")
        elif rain + showers > 0:
            st.text(f"Rain or showers expected · {rain + showers:.2f} mm in total")
        else:
            st.text("No rain or showers forecast · 0 mm")
        details = [
            ("Snowfall", data["snow_cm"], " cm"),
            ("Peak chance of any precipitation", data["precipitation_probability_pct"], "%"),
            ("Max wind", data["wind_max_kmh"], " km/h"),
            ("Mean humidity", data["humidity_mean_pct"], "%"),
        ]
    measurements = [f"{name} {value}{unit}" for name, value, unit in details if value is not None]
    if measurements:
        st.caption(" · ".join(measurements))


def show(turn):
    with st.chat_message("assistant"):
        if turn.get("hint"):
            st.write(turn["hint"])
        if turn["tools"]:
            with st.expander("MCP tool calls"):
                for kind, result in turn["tools"].items():
                    server = "open-meteo" if kind == "weather" else "google-news-rss"
                    tool = TOOLS[kind][1]
                    arguments = ", ".join(f"{k}={v!r}" for k, v in turn["requests"][kind].items())
                    status = "cached · no new call" if result.get("cached") else result["status"]
                    st.text(f"{server} / {tool}({arguments}) → {status}")
        weather = turn["tools"].get("weather")
        if weather:
            if weather["status"] == "ok":
                first, _, second = turn["requests"]["weather"]["day"].partition("_and_")
                show_weather_period(first, weather, weather["city"], weather["timezone"])
                if second:
                    show_weather_period(second, weather[second], weather["city"], weather["timezone"])
                st.link_button("Open-Meteo", weather["source"])
            elif weather["status"] in {"invalid","not_found"}:
                st.warning(weather["message"])
            else:
                st.warning("Weather service unavailable. Please try again.")
        news = turn["tools"].get("news")
        if news:
            if news["status"] == "ok":
                st.subheader("Latest headlines · " + news["topic"] if news["topic"] else "Top headlines")
                if news.get("cached"):
                    st.caption("Reused from this chat · fetched less than 5 minutes before this reply.")
                st.caption("Google News RSS · Descriptions come from the feed or the publisher’s own RSS.")
                for item in news["items"]:
                    st.text(item["headline"])
                    metadata = [item["outlet"], item["published"]]
                    if not item["summary"]:
                        metadata.append("Headline only")
                    st.caption(" · ".join(filter(None, metadata)))
                    if item["summary"]:
                        st.text(item["summary"])
                        if feed := item.get("summary_feed"):
                            st.caption(f"Excerpt from [publisher RSS]({feed})")
                        else:
                            st.caption("Description from Google News RSS")
                    st.link_button("Read article", item["url"])
            elif news["status"] == "empty":
                st.info("No recent matching articles. Try a broader topic.")
            elif news["status"] == "rate_limited":
                st.warning("Google News has temporarily limited requests (HTTP 429). Please wait before retrying.")
            else:
                st.warning("News service unavailable. Please try again.")


def lookup(requests):
    pending = requests.copy()
    tools = {}
    if "news" in pending:
        topic = pending["news"]["topic"].casefold()
        cached = st.session_state.news_cache.get(topic)
        if cached and monotonic() - cached[0] < NEWS_TTL_SECONDS:
            tools["news"] = cached[1] | {"cached": True}
            del pending["news"]
    if pending:
        with st.spinner("Looking up requested sources…"):
            tools.update(asyncio.run(execute(pending)))
        if "news" in pending and tools["news"]["status"] == "ok":
            st.session_state.news_cache[topic] = (monotonic(), tools["news"])
    if tools.get("weather", {}).get("status") == "not_found":
        st.session_state.context = replace(st.session_state.context, city="", waiting_for_city=True)
    return tools


for turn in st.session_state.history:
    with st.chat_message("user"):
        st.text(turn["question"])
    show(turn)

if question := st.chat_input("Ask about weather, news, or both", max_chars=500):
    with st.chat_message("user"):
        st.text(question)
    intent, context = route(question, st.session_state.context)
    requests = {}
    hint = ""
    if not intent:
        hint = "I can help with the weather and recent news. Try 'weather in Astana' or 'news about space'."
    if "clarify" in intent:
        hint = "Did you mean a city or a news topic? Use 'weather in …' for a city or 'news about …' for a topic."
    if "unsupported_date" in intent:
        hint = "I can check current conditions, today or tomorrow. Which would you like?"
    if "weather" in intent:
        if context.city:
            requests["weather"] = {"city":context.city,"day":context.day}
        else:
            hint = "Which city should I use for the weather?"
    if "news" in intent:
        requests["news"] = {"topic":context.topic}
    st.session_state.context = context
    tools = lookup(requests) if requests else {}
    turn = {"question": question, "hint": hint, "requests": requests, "tools": tools}
    st.session_state.history.append(turn)
    show(turn)

if st.session_state.history:
    latest = st.session_state.history[-1]
    failed = {kind: latest["requests"][kind] for kind, result in latest["tools"].items()
              if result["status"] in {"unavailable", "rate_limited"}}
    if failed and st.button("Retry " + " and ".join(failed)):
        latest["tools"].update(lookup(failed))
        st.rerun()
