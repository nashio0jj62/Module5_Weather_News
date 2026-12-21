import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from agents.router import Context, route
from mcp_config.services import weather, headlines

ROOT = Path(__file__).resolve().parents[1]


def forecast_data(url, params):
    if "geocoding" in url:
        return json.dumps({"results": [{"name": params["name"], "latitude": 51.1, "longitude": 71.4}]}).encode()
    return json.dumps({
        "timezone": "Asia/Almaty",
        "current": {"time": "2026-12-20T12:00", "temperature_2m": -5, "weather_code": 0,
                    "wind_speed_10m": 12, "relative_humidity_2m": 70},
        "daily": {"time": ["2026-12-20", "2026-12-21"], "weather_code": [80, 71],
                  "temperature_2m_min": [-10, -12], "temperature_2m_max": [-4, -6],
                  "rain_sum": [0, 0], "showers_sum": [1.2, 0], "snowfall_sum": [0, 2],
                  "precipitation_probability_max": [None, 65]}
    }).encode()


class RouterTests(unittest.TestCase):
    def test_comma_separates_questions_and_regions(self):
        for prompt, city, day in (
            ("Weather in Astana, will it rain tomorrow?", "Astana", "tomorrow"),
            ("Погода в Астане сейчас, а завтра?", "Астана", "current_and_tomorrow"),
            ("Astana, Kazakhstan tomorrow", "Astana, Kazakhstan", "tomorrow"),
            ("Weather in Paris, Texas, USA", "Paris, Texas, USA", "current"),
        ):
            with self.subTest(prompt=prompt):
                intent, c = route(prompt, Context())
                self.assertEqual((intent, c.city, c.day), (("weather",), city, day))

    def test_repeating_both_uses_recent_slots(self):
        _, c = route("Weather in Almaty and news about space", Context())
        _, c = route("What about tomorrow?", c)
        _, c = route("News about energy", c)
        intent, c = route("Show me both again", c)
        self.assertEqual((intent, c.city, c.day, c.topic), (("weather", "news"), "Almaty", "tomorrow", "energy"))

    def test_combined_date_and_news_followup(self):
        intent, c = route("Tomorrow in London, Canada and news about clean energy", Context())
        self.assertEqual((intent, c.city, c.day, c.topic),
                         (("weather", "news"), "London, Canada", "tomorrow", "clean energy"))
        intent, c = route("How about tomorrow and top news?", c)
        self.assertEqual((intent, c.city, c.day, c.topic), (("weather", "news"), "London, Canada", "tomorrow", ""))
        self.assertEqual(route("Weather in Astana in 3 days and news about AI", c)[0], ("unsupported_date", "news"))
        self.assertEqual(route("News about AI today", c)[0], ("news",))
        intent, c = route("News about space and tomorrow in Astana", c)
        self.assertEqual((intent, c.city, c.day, c.topic), (("weather", "news"), "Astana", "tomorrow", "space"))
        self.assertEqual(route("News for today", c)[1].topic, "")

    def test_weather_questions_keep_forecast_until_day_changes(self):
        _, c = route("Will it rain in Paris, Texas tomorrow?", Context())
        for prompt in ("Will I need an umbrella?", "And snow?", "Will it be cold?", "Forecast for the same place tomorrow"):
            with self.subTest(prompt=prompt):
                intent, c = route(prompt, c)
                self.assertEqual((intent, c.city, c.day), (("weather",), "Paris, Texas", "tomorrow"))
        self.assertEqual(route("And today?", c)[1].day, "today")
        self.assertEqual(route("Can I have the weather too?", c)[1].city, "Paris, Texas")

    def test_city_clarification_after_intervening_news(self):
        _, c = route("Will it rain tomorrow?", Context())
        _, c = route("News about space", c)
        intent, c = route("Astana, Kazakhstan", c)
        self.assertEqual((intent, c.city, c.day, c.topic),
                         (("weather",), "Astana, Kazakhstan", "tomorrow", "space"))
        self.assertFalse(c.waiting_for_city)

    def test_news_references_and_acronyms(self):
        _, c = route("Weather in Astana and news about space", Context())
        for prompt, expected in (("Show me news on the same topic", "space"), ("Any more news on it?", "space"),
                                 ("What's new there?", "Astana"), ("News in that city", "Astana"),
                                 ("And about AI?", "AI"), ("News about IT", "IT")):
            with self.subTest(prompt=prompt):
                intent, result = route(prompt, c)
                self.assertEqual((intent, result.topic), (("news",), expected))

    def test_russian_news_and_location_phrases(self):
        _, c = route("Погода в Астане и новости на тему технологий", Context())
        self.assertEqual((c.city, c.topic), ("Астана", "технологий"))
        self.assertEqual(route("Расскажи про новости Казахстана", c)[1].topic, "Казахстана")
        for prompt in ("Что там завтра?", "Какая завтра погода в том же городе?"):
            intent, result = route(prompt, c)
            self.assertEqual((intent, result.city, result.day), (("weather",), "Астана", "tomorrow"))

    def test_both_followup(self):
        intent, c = route("What's the weather in Astana and latest news about space?", Context())
        self.assertEqual(intent, ("weather","news"))
        self.assertEqual((c.city,c.topic), ("Astana","space"))
        intent, c = route("Will it rain tomorrow?", c)
        self.assertEqual((intent, c.city, c.day), (("weather",),"Astana","tomorrow"))

    def test_city_prompt(self):
        _, c = route("What's the weather?", Context())
        self.assertTrue(c.waiting_for_city)
        intent, c = route("Astana", c)
        self.assertEqual((intent,c.city), (("weather",),"Astana"))
        self.assertFalse(c.waiting_for_city)

    def test_same_city_new_topic(self):
        _, c = route("Latest news about space", Context())
        self.assertEqual(route("What about energy?", c)[1].topic, "energy")
        self.assertEqual(route("And top news?", c)[1].topic, "")

    def test_unknown_intent(self):
        self.assertEqual(route("Write a poem", Context())[0], ())

    def test_followup_city(self):
        _, c = route("Will it rain tomorrow in Paris?", Context())
        self.assertEqual(route("And in Almaty?", c)[1].city, "Almaty")

    def test_top_news_and_weather(self):
        for prompt in ("Weather in Astana and top news", "Weather and news in Astana"):
            with self.subTest(prompt=prompt):
                intent, c = route(prompt, Context(topic="space"))
                self.assertEqual((intent, c.city, c.topic), (("weather", "news"), "Astana", ""))

    def test_combined_followup_changes_one_subject(self):
        _, c = route("News about space and weather in Astana", Context())
        intent, energy = route("What about clean energy?", c)
        self.assertEqual((intent, energy.city, energy.topic), (("news",), "Astana", "clean energy"))
        intent, almaty = route("And in Almaty?", c)
        self.assertEqual((intent, almaty.city, almaty.topic), (("weather",), "Almaty", "space"))

    def test_news_topic_does_not_request_weather_or_change_day(self):
        _, c = route("Forecast in Astana tomorrow", Context())
        intent, c = route("News about winter weather today", c)
        self.assertEqual((intent, c.city, c.day, c.topic), (("news",), "Astana", "tomorrow", "winter weather"))

    def test_city_clarification_does_not_repeat_news(self):
        _, c = route("Weather and news about space", Context())
        intent, c = route("Astana", c)
        self.assertEqual((intent, c.city, c.topic), (("weather",), "Astana", "space"))

    def test_time_words_do_not_replace_the_city(self):
        _, c = route("Weather in Astana", Context())
        for question in ("Tomorrow's forecast?", "How’s the weather tomorrow?", "Will it be windy tomorrow?"):
            with self.subTest(question=question):
                intent, result = route(question, c)
                self.assertEqual((intent, result.city, result.day), (("weather",), "Astana", "tomorrow"))
        self.assertTrue(route("How's the weather?", Context())[1].waiting_for_city)

    def test_location_and_day_can_change_together(self):
        _, c = route("Will it rain tomorrow?", Context())
        for question, city in (("Astana, please", "Astana"), ("What about Almaty tomorrow?", "Almaty"),
                               ("Forecast for tomorrow in New York", "New York"),
                               ("Weather in St. Louis tomorrow", "St. Louis")):
            with self.subTest(question=question):
                intent, result = route(question, c)
                self.assertEqual((intent, result.city, result.day), (("weather",), city, "tomorrow"))

    def test_two_periods_and_a_news_topic(self):
        for question, day in (
            ("Weather in Astana now and tomorrow and latest AI news", "current_and_tomorrow"),
            ("Weather in Astana today and tomorrow and news about AI", "today_and_tomorrow"),
        ):
            with self.subTest(question=question):
                intent, c = route(question, Context())
                self.assertEqual((intent, c.city, c.day, c.topic), (("weather", "news"), "Astana", day, "AI"))

    def test_topic_phrasing_and_combined_order(self):
        for question, topic in (("Show me the latest AI news", "AI"), ("News in Kazakhstan", "Kazakhstan"),
                                 ("Today's top headlines", ""), ("News about weather in Alaska", "weather in Alaska")):
            with self.subTest(question=question):
                intent, c = route(question, Context())
                self.assertEqual((intent, c.topic), (("news",), topic))
        for question, topic in (("News about science and technology and weather in Paris", "science and technology"),
                                 ("Weather in Paris and what's the latest news on AI?", "AI"),
                                 ("News about U.S. politics and weather in Paris", "U.S. politics")):
            with self.subTest(question=question):
                intent, c = route(question, Context())
                self.assertEqual((intent, c.topic, c.city), (("weather", "news"), topic, "Paris"))

    def test_context_survives_alternating_tools(self):
        _, c = route("Weather in Astana", Context())
        _, c = route("News about climate", c)
        intent, c = route("What about tomorrow?", c)
        self.assertEqual((intent, c.city, c.day), (("weather",), "Astana", "tomorrow"))
        intent, c = route("In London?", c)
        self.assertEqual((intent, c.city, c.day), (("weather",), "London", "tomorrow"))
        intent, c = route("Same topic", c)
        self.assertEqual((intent, c.topic), (("news",), "climate"))
        self.assertEqual(route("Write a poem in French", c), ((), c))

    def test_conversational_requests(self):
        for prompt, day in (("Do I need an umbrella in Astana?", "today"),
                            ("Will it be freezing in Astana tomorrow morning?", "tomorrow"),
                            ("How warm is it near Astana?", "current"),
                            ("Weather: Astana", "current"), ("Astana tomorrow", "tomorrow")):
            with self.subTest(prompt=prompt):
                intent, c = route(prompt, Context())
                self.assertEqual((intent, c.city, c.day), (("weather",), "Astana", day))
        _, c = route("Weather in Astana", Context())
        self.assertEqual(route("I need a forecast for tomorrow", c)[1].city, "Astana")
        self.assertEqual(route("Write a poem tomorrow", c), ((), c))
        self.assertEqual(route("What about next Monday?", c)[0], ("unsupported_date",))

    def test_indirect_news_and_compound_prompts(self):
        for prompt in ("What's new in AI?", "Catch me up on AI", "Brief me on AI",
                       "Could you give me 5 latest news articles about AI?", "News:AI"):
            with self.subTest(prompt=prompt):
                intent, c = route(prompt, Context())
                self.assertEqual((intent, c.topic), (("news",), "AI"))
        for prompt in ("How warm is it in London? Also, what's new in AI?",
                       "What's happening in AI and will I need a jacket in London?"):
            with self.subTest(prompt=prompt):
                intent, c = route(prompt, Context())
                self.assertEqual((intent, c.city, c.topic), (("weather", "news"), "London", "AI"))
        intent, c = route("Switch to clean energy", c)
        self.assertEqual((intent, c.topic), (("news",), "clean energy"))
        self.assertEqual(route("Any news there?", c)[1].topic, "London")
        self.assertEqual(route("News about rain and snow", c)[0], ("news",))

    def test_ambiguous_followup_preserves_both_slots(self):
        _, c = route("Weather in Paris and latest tech news", Context())
        self.assertEqual(route("And London?", c), (("clarify",), c))
        self.assertEqual(route("In London?", c)[1].city, "London")
        self.assertEqual(route("News about London", c)[1].topic, "London")

    def test_russian_weather_and_topic_followup(self):
        intent, c = route("Погода в Астане и новости про космос", Context())
        self.assertEqual((intent, c.city, c.topic), (("weather", "news"), "Астана", "космос"))
        intent, c = route("А завтра дождь?", c)
        self.assertEqual((intent, c.city, c.day), (("weather",), "Астана", "tomorrow"))
        intent, c = route("А в Алматы?", c)
        self.assertEqual((intent, c.city, c.day), (("weather",), "Алматы", "tomorrow"))
        self.assertEqual(route("Теперь про технологии", c)[1].topic, "технологии")


class ProviderTests(unittest.TestCase):
    def test_region_disambiguates_city_or_reports_no_match(self):
        def read(url, params):
            if "geocoding" in url:
                self.assertEqual(params["name"], "Paris")
                return json.dumps({"results": [
                    {"name": "Paris", "country": "France", "latitude": 48.8, "longitude": 2.3},
                    {"name": "Paris", "admin1": "Texas", "country": "United States", "country_code": "US",
                     "latitude": 33.7, "longitude": -95.6}
                ]}).encode()
            self.assertEqual(params["longitude"], -95.6)
            return forecast_data(url, params)
        for city in ("Paris, Texas", "Paris, Texas, USA", "Paris, us"):
            with self.subTest(city=city):
                self.assertEqual(weather(city, read=read)["city"], "Paris, Texas, United States")
        self.assertEqual(weather("Paris, Ontario", read=read)["status"], "not_found")

    def test_cyrillic_queries_use_localized_providers(self):
        read = Mock(side_effect=forecast_data)
        weather("Астана", read=read)
        self.assertEqual(read.call_args_list[0].args[1]["language"], "ru")
        read = Mock(return_value=b"<rss><channel/></rss>")
        headlines("космос", read=read)
        self.assertEqual(read.call_args.args[1]["ceid"], "KZ:ru")
        headlines("space", read=read)
        self.assertEqual(read.call_args.args[1]["ceid"], "US:en")

    def test_two_periods_share_one_forecast_request(self):
        read = Mock(side_effect=forecast_data)
        result = weather("Astana", "current_and_tomorrow", read)
        self.assertEqual(read.call_count, 2)  # geocoding and one forecast
        self.assertEqual((result["temperature_c"], result["wind_kmh"], result["humidity_pct"]), (-5, 12, 70))
        self.assertEqual(result["tomorrow"]["time"], "2026-12-21")
        self.assertEqual(result["tomorrow"]["snow_cm"], 2)

    def test_missing_temperature_is_not_a_success(self):
        def incomplete(url, params):
            data = json.loads(forecast_data(url, params))
            if "current" in data:
                data["current"]["temperature_2m"] = None
                data["daily"]["temperature_2m_max"][1] = None
            return json.dumps(data).encode()
        for day in ("current", "tomorrow"):
            with self.subTest(day=day), self.assertRaisesRegex(ValueError, "temperature"):
                weather("Astana", day, incomplete)

    def test_tomorrow_location_calendar(self):
        def read(url, params):
            if "geocoding" in url:
                return json.dumps({"results":[{"name":"Astana","latitude":51.1,"longitude":71.4}]}).encode()
            self.assertEqual(params["timezone"],"auto")
            return json.dumps({"timezone":"Asia/Almaty","daily":{"time":["2026-12-20","2026-12-21"],
                "weather_code":[0,71],"temperature_2m_min":[-10,-12],"temperature_2m_max":[-4,-6],
                "rain_sum":[0,0],"precipitation_probability_max":[0,65]}}).encode()
        result = weather("Astana","tomorrow",read)
        self.assertEqual(result["time"],"2026-12-21")
        self.assertEqual(result["conditions"],"Light snow")
        self.assertEqual(result["timezone"],"Asia/Almaty")

    def test_unknown_city(self):
        self.assertEqual(weather("Not a city",read=lambda *_:b"{}")["status"],"not_found")

    def test_rss_dedup_and_reject_unsafe_link(self):
        feed = b"""<rss><channel><item><title>A - Outlet</title><link>https://news.google.com/a</link><source>Outlet</source></item>
        <item><title>A - Outlet</title><link>https://news.google.com/b</link><source>Outlet</source></item>
        <item><title>Broken</title><link>https://[bad</link></item>
        <item><title>B</title><link>javascript:alert(1)</link></item></channel></rss>"""
        result = headlines("space",read=lambda *_:feed)
        self.assertEqual([r["headline"] for r in result["items"]],["A"])
        self.assertEqual(result["items"][0]["summary"], "")

    def test_rss_descriptions_and_top_feed_order(self):
        feed = b"""<rss><channel>
        <item><title>First - Wire</title><source>Wire</source><link>https://news.google.com/a</link>
          <pubDate>Sun, 20 Dec 2026 10:00:00 GMT</pubDate>
          <description><![CDATA[<a href="https://news.google.com/a">First</a>&nbsp;&nbsp;<font>Wire</font>]]></description></item>
        <item><title>Second</title><link>https://news.google.com/b</link>
          <pubDate>Sun, 20 Dec 2026 11:00:00 GMT</pubDate>
          <description><![CDATA[<p>A short &amp; useful description.</p>]]></description></item>
        <item><title>Third</title><link>https://news.google.com/c</link>
          <description><![CDATA[<ol><li>Third</li><li>Another headline</li></ol>]]></description></item>
        </channel></rss>"""
        top = headlines(read=lambda *_: feed)["items"]
        self.assertEqual([row["summary"] for row in top], ["", "A short & useful description.", ""])
        recent = headlines("space", read=lambda *_: feed)["items"]
        self.assertEqual(recent[0]["headline"], "Second")

    def test_invalid_feed_is_different_from_empty_results(self):
        with self.assertRaises(ValueError):
            headlines(read=lambda *_: b"<html/>")
        self.assertEqual(headlines(read=lambda *_: b"<rss><channel/></rss>")["status"], "empty")

    def test_rss_retries_once_on_timeout(self):
        read = Mock(side_effect=[TimeoutError(), b"<rss><channel/></rss>"])
        with self.assertLogs(level="WARNING"):
            self.assertEqual(headlines(read=read)["status"], "empty")
        self.assertEqual(read.call_count, 2)

    def test_rss_respects_rate_limit(self):
        read = Mock(side_effect=HTTPError("https://news.google.com/rss", 429, "Too many requests", {}, None))
        self.assertEqual(headlines(read=read)["status"], "rate_limited")
        read.assert_called_once()


class IntegrationTests(unittest.TestCase):
    def test_stays_available_after_other_tool_fails(self):
        from agents.client import execute
        async def fake(kind, args):
            if kind == "news":
                raise TimeoutError("simulated")
            return {"status":"ok","city":args["city"]}
        with self.assertLogs("agents.client", level="WARNING"):
            result = asyncio.run(execute({"weather":{"city":"Astana"},"news":{}}, fake))
        self.assertEqual(result["weather"]["city"],"Astana")
        self.assertEqual(result["news"]["status"],"unavailable")

    def test_mcp_tools_handshake_and_call(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from agents.client import call_tool
        async def main():
            for mod, name, expected in (("weather_server","open-meteo","get_weather"),
                                        ("news_server","google-news-rss","get_news")):
                config = StdioServerParameters(command=sys.executable, args=["-m","mcp_config."+mod], cwd=str(ROOT))
                async with stdio_client(config) as (read,write):
                    async with ClientSession(read,write) as session:
                        server = await session.initialize()
                        self.assertEqual(server.serverInfo.name, name)
                        self.assertEqual([t.name for t in (await session.list_tools()).tools], [expected])
            self.assertEqual((await call_tool("weather", {"city":""}))["status"],"invalid")
        asyncio.run(main())

    def test_streamlit_combined_and_followup(self):
        from streamlit.testing.v1 import AppTest
        async def fake(requests):
            result = {}
            if "weather" in requests:
                result["weather"] = weather(**requests["weather"], read=forecast_data)
            if "news" in requests:
                result["news"] = {"status":"ok","items":[],"topic":requests["news"]["topic"]}
            return result
        with patch("agents.client.execute", side_effect=fake):
            a = AppTest.from_file(str(ROOT / "app.py")).run()
            a.chat_input[0].set_value("Weather in Astana and latest news about space").run()
            self.assertFalse(a.exception)
            self.assertEqual(len(a.session_state.history[0]["tools"]),2)
            a.chat_input[0].set_value("Will it rain tomorrow?").run()
            self.assertFalse(a.exception)
            self.assertEqual(set(a.session_state.history[1]["tools"]),{"weather"})
            self.assertEqual(a.session_state.context.day,"tomorrow")
            self.assertEqual([m.value for m in a.metric], ["-5 °C", "-12 °C", "-6 °C"])
            self.assertIn("No rain or showers", a.text[-1].value)
            self.assertIn("Snowfall 2 cm", a.caption[-1].value)

    def test_streamlit_two_days_and_reset(self):
        from streamlit.testing.v1 import AppTest
        with patch("agents.client.execute") as dispatch:
            a = AppTest.from_file(str(ROOT / "app.py")).run()
            dispatch.return_value = {"weather": weather("Astana", "today_and_tomorrow", forecast_data)}
            a.chat_input[0].set_value("Weather in Astana today and tomorrow").run()
            self.assertFalse(a.exception)
            dispatch.assert_awaited_once_with({"weather": {"city": "Astana", "day": "today_and_tomorrow"}})
            self.assertEqual([m.value for m in a.metric], ["-10 °C", "-4 °C", "-12 °C", "-6 °C"])
            self.assertTrue(any("1.20 mm" in line.value for line in a.text))
            self.assertFalse(any("None" in line.value for line in a.caption))
            a.button[0].click().run()
            self.assertEqual(a.session_state.history, [])
            a.chat_input[0].set_value("Will it rain tomorrow?").run()
            self.assertTrue(a.session_state.context.waiting_for_city)
            dispatch.assert_awaited_once()

    def test_unsupported_forecast_still_shows_news(self):
        from streamlit.testing.v1 import AppTest
        with patch("agents.client.execute") as dispatch:
            a = AppTest.from_file(str(ROOT / "app.py")).run()
            dispatch.return_value = {"news": {"status": "empty"}}
            a.chat_input[0].set_value("Weather in Astana next week and news about space").run()
            self.assertFalse(a.exception)
            dispatch.assert_awaited_once_with({"news": {"topic": "space"}})
            self.assertTrue(any("today or tomorrow" in line.value for line in a.markdown))
            self.assertIn("No recent matching articles", a.info[0].value)

    def test_streamlit_missing_city_recovery_and_unavailable_news(self):
        from streamlit.testing.v1 import AppTest
        with patch("agents.client.execute") as dispatch:
            a = AppTest.from_file(str(ROOT / "app.py")).run()
            dispatch.return_value = {"weather": {"status": "not_found", "message": "City not found."}}
            a.chat_input[0].set_value("Weather in Zzznotacity").run()
            self.assertTrue(a.session_state.context.waiting_for_city)
            current = {"status": "ok", "city": "Astana", "time": "2026-12-20T12:00",
                       "timezone": "Asia/Almaty", "temperature_c": -5, "conditions": "Clear",
                       "source": "https://open-meteo.com/"}
            dispatch.return_value = {"weather": current}
            a.chat_input[0].set_value("Astana").run()
            dispatch.assert_awaited_with({"weather": {"city": "Astana", "day": "current"}})
            dispatch.return_value = {"weather": current, "news": {"status": "unavailable"}}
            a.chat_input[0].set_value("Weather and top news").run()
            self.assertFalse(a.exception)
            self.assertEqual(a.metric[-1].value, "-5 °C")
            self.assertIn("News service unavailable", a.warning[-1].value)

    def test_retry_only_repeats_the_failed_request(self):
        from streamlit.testing.v1 import AppTest
        with patch("agents.client.execute") as dispatch:
            a = AppTest.from_file(str(ROOT / "app.py")).run()
            dispatch.return_value = {"weather": weather("Astana", read=forecast_data),
                                     "news": {"status": "unavailable"}}
            a.chat_input[0].set_value("Weather in Astana and latest AI news").run()
            retry = next(button for button in a.button if button.label == "Retry news")
            dispatch.return_value = {"news": {"status": "ok", "topic": "AI", "items": [{
                "headline": "A headline", "summary": "An RSS description.", "outlet": "Wire",
                "url": "https://news.google.com/a", "published": ""
            }]}}
            retry.click().run()
            self.assertFalse(a.exception)
            dispatch.assert_awaited_with({"news": {"topic": "AI"}})
            self.assertEqual(dispatch.await_count, 2)
            self.assertEqual(len(a.session_state.history), 1)
            self.assertEqual(a.metric[0].value, "-5 °C")
            self.assertTrue(any(line.value == "An RSS description." for line in a.text))
            self.assertFalse(a.warning)
            self.assertFalse(any(button.label.startswith("Retry") for button in a.button))

    def test_cached_news_keeps_weather_live_and_expires(self):
        from streamlit.testing.v1 import AppTest
        with patch("agents.client.execute") as dispatch:
            a = AppTest.from_file(str(ROOT / "app.py")).run()
            dispatch.return_value = {"news": {"status": "ok", "topic": "AI", "items": []}}
            a.chat_input[0].set_value("Latest AI news").run()
            dispatch.return_value = {"weather": weather("Astana", read=forecast_data)}
            a.chat_input[0].set_value("Weather in Astana and news about AI").run()
            dispatch.assert_awaited_with({"weather": {"city": "Astana", "day": "current"}})
            self.assertTrue(a.session_state.history[-1]["tools"]["news"]["cached"])
            self.assertNotIn("cached", a.session_state.history[0]["tools"]["news"])
            a.chat_input[0].set_value("News about AI").run()
            self.assertEqual(dispatch.await_count, 2)
            timestamp, news = a.session_state.news_cache["ai"]
            a.session_state.news_cache["ai"] = (timestamp - 301, news)
            dispatch.return_value = {"news": {"status": "rate_limited"}}
            a.chat_input[0].set_value("News about AI").run()
            self.assertEqual(dispatch.await_count, 3)
            self.assertIn("429", a.warning[0].value)
            next(b for b in a.button if b.label == "Reset conversation").click().run()
            self.assertEqual(a.session_state.news_cache, {})
            self.assertFalse(a.exception)


if __name__ == "__main__":
    unittest.main()
