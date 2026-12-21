import argparse
import asyncio
from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
from zoneinfo import ZoneInfo

from agents.client import execute


def check_tomorrow(forecast):
    today = datetime.now(ZoneInfo(forecast["timezone"])).date()
    expected = (today + timedelta(days=1)).isoformat()
    if forecast["time"] != expected:
        raise SystemExit(f"Expected tomorrow in {forecast['timezone']} to be {expected}, got {forecast['time']}.")


async def check_tools():
    result = await execute({"weather":{"city":"Astana", "day":"tomorrow"},
                            "news":{"topic":"space exploration"}})
    for kind, response in result.items():
        print(kind, json.dumps({k: v for k, v in response.items() if k != "items"}))
        if kind == "news":
            articles = response.get("items", [])
            print("articles:", len(articles))
            for article in articles:
                source = article.get("summary_feed") or ("Google News RSS" if article["summary"] else "headline only")
                print(json.dumps([article["outlet"], article["published"], article["headline"], source]))
    if any(item.get("status") != "ok" for item in result.values()):
        raise SystemExit(1)
    check_tomorrow(result["weather"])


def check_chat():
    """Exercise the actual Streamlit script and its MCP subprocesses."""
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=40).run()

    def ask(prompt, **expected):
        app.chat_input[0].set_value(prompt).run()
        if app.exception:
            raise SystemExit(f"Streamlit error: {app.exception[0].value}")
        turn = app.session_state.history[-1]
        tools = turn["tools"]
        statuses = {kind: result["status"] for kind, result in tools.items()}
        print(prompt, turn["requests"], statuses, flush=True)
        if statuses != expected:
            raise SystemExit(f"Expected {expected}")
        if expected.get("news") == "ok":
            items = tools["news"]["items"]
            if not items or not all(i["headline"] and i["outlet"] and i["url"].startswith("https://") for i in items):
                raise SystemExit("Missing RSS headlines, sources or links.")
            print("Linked headlines:", len(items), "with publisher excerpts:", sum("summary_feed" in i for i in items))
        return tools

    both = ask("Weather in Astana and news about space", weather="ok", news="ok")
    if "Astana" not in both["weather"]["city"] or "temperature_c" not in both["weather"] or both["news"]["topic"] != "space":
        raise SystemExit("Unexpected combined result.")
    forecast = ask("Will it rain tomorrow?", weather="ok")["weather"]
    if forecast["city"] != both["weather"]["city"] or forecast["day"] != "tomorrow" or "rain_mm" not in forecast:
        raise SystemExit("Lost the city or forecast in the follow-up.")
    check_tomorrow(forecast)
    if ask("News about clean energy", news="ok")["news"]["topic"] != "clean energy":
        raise SystemExit("News topic did not change.")
    top = ask("Weather in Zzznotacity and top news", weather="not_found", news="ok")
    if top["news"]["topic"] or not app.warning:
        raise SystemExit("Expected a city warning and unfiltered news.")
    corrected = ask("Astana", weather="ok")
    if "Astana" not in corrected["weather"]["city"]:
        raise SystemExit("City correction failed.")
    print("Live Streamlit chat passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chat", action="store_true", help="Check a live multi-turn Streamlit conversation")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if parser.parse_args().chat:
        check_chat()
    else:
        asyncio.run(check_tools())
