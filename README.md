# Weather & News Briefing | EPAM Tech Orda Module 5

This Streamlit chat answers weather and news questions using two separate **MCP stdio servers**. It uses Open-Meteo and Google News RSS with optional excerpts from matching publisher feeds. The app runs without API keys, an LLM or a hosted MCP service.

[Download the demonstration](<https://raw.githubusercontent.com/nashio0jj62/Module5_Weather_News/f059a10956b10161731351f783f0a02a52db5579/demo/Module5_Demo_Adekhan_Demenov.mp4>) (MP4, 1 min 51 sec, English narration and captions).

## Start on Windows (CMD)

Install Python 3.10 or later with `python` on PATH. Open Command Prompt in the extracted folder containing `app.py`. The first two setup commands after the version check are needed only once.

```bat
python --version
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

Open [the chat](http://127.0.0.1:8501) in a browser. Keep the terminal open. The app starts its MCP servers automatically. It needs internet access to the Open-Meteo geocoding and forecast APIs and Google News. Stop Streamlit with Ctrl+C.

## Try these prompts in one conversation

| Prompt | Expected result |
| --- | --- |
| What's the weather in Astana and the latest news about space? | Current conditions and up to five headlines. Expand **MCP tool calls** to see the tools, arguments and statuses. |
| Will it rain tomorrow? | Forecast for Astana's next local calendar day. Rain and showers are shown in mm, snowfall in cm. The peak probability covers all precipitation. |
| News about clean energy | Only the news server runs. |
| What about space? | Returns to the first topic. A recent result is marked as cached. |
| Weather in London now and tomorrow and latest AI news | Current conditions and tomorrow's forecast in one weather call, plus news on AI. |
| In Almaty? | Changes cities while keeping the requested weather periods. |
| Top news | Removes the topic filter and shows Google's top stories. |
| Weather in Zzznotacity and top news | A city warning and the top stories. Reply with **Astana** to correct just the city. |

Select **Reset conversation** to clear the transcript, context and cached news. Ask “What's the weather?” to see the city prompt, then reply “Astana”.

### Other ways to ask

- “Do I need an umbrella in Astana tomorrow and what's new in space?” requests the local forecast and a topic search.
- “Switch to AI” changes the topic. “Any news there?” searches for the last weather city.
- “Tomorrow in London, Canada and news about space” asks for a forecast in Ontario. “Will I need an umbrella?” keeps that city and day. “Show me both again” uses the latest city, day and topic.
- “Weather in Paris, Texas” specifies a state. Use a comma before a full state or country name, or a two-letter country code.
- “Погода в Астане и новости про космос” → “А завтра дождь?” → “А в Алматы?” works in one conversation. The interface stays in English.
- After a combined request, “And London?” can mean either a city or a topic. The app asks for clarification and keeps the previous context. Use “Weather: London” or “News: London” to specify which.

The router uses patterns for English and common Russian phrases. Unusual wording may need rephrasing. A few declined Russian place names are recognized, including “в Астане”. If a city is missing, try its dictionary form. Forecasts use whole local days even if a question mentions a morning or evening.

## Architecture

1. `app.py` holds the transcript and context in Streamlit session state. `agents/router.py` uses rules for English and common Russian phrases to select weather, news or both. It remembers the city, day and topic. For ambiguous follow-ups, use “in Almaty” for a city and “news about energy” for a topic.
2. `agents/client.py` maps each intent to a Python module and tool. It starts separate subprocesses with the current interpreter, initializes MCP sessions over stdio and calls the selected tools concurrently. Each has a 22-second deadline. A failed source gets its own warning while the other result remains visible. **Retry** repeats only the failed requests from the latest reply.
3. `mcp_config/weather_server.py` exposes `get_weather(city, day)`. It takes the first Open-Meteo geocoding match that fits any supplied region and country. If none of the first ten results match, the chat asks for a correction. The app displays the resolved location and requests two days in the city's local time zone. Supported periods are `current`, `today`, `tomorrow`, `current_and_tomorrow` and `today_and_tomorrow`. See the [Open-Meteo forecast fields](https://open-meteo.com/en/docs) for units and definitions.
4. `mcp_config/news_server.py` exposes `get_news(topic)`. Google News RSS supplies the original headline, publisher, date and link. An empty topic preserves the US English top feed's ranking. Searches cover the past seven days, newest first. Queries containing Cyrillic use the Russian-language Kazakhstan edition.
5. `mcp_config/services.py` handles read-only HTTP requests. Google News RSS gets one retry on network failures or HTTP 502, 503 and 504. Duplicate headlines keep the first ranked story in the top feed or the newest story in a search. Repeated headlines and lists of related links are excluded from descriptions.
6. `mcp_config/publisher_feeds.py` checks missing descriptions against a fixed list of public RSS feeds. For example, [Space.com](https://www.space.com/feeds/all) and [iXBT](https://www.ixbt.com/doc/export.html) publish their own RSS. Only the feeds of publishers in the five selected results are requested, in parallel, once per feed with a three-second socket timeout. Publishers receive no chat text.

An excerpt requires the publisher domain and the same headline after normalizing typography, spacing and case. Where both dates exist they must be within 24 hours. Conflicting matches are skipped. The app displays up to 280 characters from the publisher's description or the first paragraph supplied in RSS, with a link to that feed. Missing or unavailable feeds leave the Google News selection, order and article links intact. **Headline only** means that no reliable excerpt is available.

Successful RSS responses are cached by topic for five minutes in the current Streamlit session. The chat marks cache hits and always fetches weather live. If Google News returns HTTP 429, the app shows a rate-limit warning and stops automatic retries. Wait before pressing **Retry news**.

## Verify in CMD

```bat
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe smoke_live.py
.venv\Scripts\python.exe smoke_live.py --chat
```

The offline tests cover routing, local-day forecasts, RSS parsing, error handling and Streamlit with fixtures. The MCP transport test starts both real servers, lists their tools and makes a local validation call. The **live** check uses the same MCP client as the chat and prints server names from the handshake, the Astana forecast and the RSS headlines. It checks tomorrow's forecast date against the city's local calendar and exits with code 1 if the date is wrong or either tool fails.

The optional `--chat` check runs a five-turn conversation in Streamlit AppTest using both real MCP servers. It checks the combined result, city memory, topic change, unknown city with top news and city correction. Both live checks need network access and can fail during a provider outage or rate limit. Streamlit may print a bare-mode `ScriptRunContext` warning when AppTest starts.

### Windows verification on 20–21 December 2026

All 51 offline tests passed on Python 3.10.4 with Streamlit 1.65.0 and on Python 3.12.2 with Streamlit 1.68.0. Both used MCP 1.30.0. Browser checks covered combined requests, city correction, topic changes, cached news with fresh weather and an RSS outage. Live Streamlit AppTest runs exercised both languages, region selection and separate provider outages using process-local proxy settings. The reachable source kept working in both cases. Two live MCP calls around midnight in Astana confirmed the next local forecast date changed from 21 to 22 December.

## Build a local submission ZIP

Run `.venv\Scripts\python.exe build_zip.py` to create `AI Copilots and Agents Theory_PT1_Adekhan_Demenov.zip` in `dist`. The script checks the URL format and ZIP integrity. It includes the source, MCP modules, tests, requirements, README and `video_link.txt` with the public MP4 download link. It excludes the video file, virtual environment and caches. It performs no upload.
