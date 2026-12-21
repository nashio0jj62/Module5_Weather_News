"""Optional descriptions for the stories already selected by Google News."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.client import HTTPException
import logging
import re
from xml.etree.ElementTree import ParseError

from mcp_config.services import description, fetch, published, rss_items, title_key

# Only contact known RSS endpoints. Never send search terms to publishers.
FEEDS = {
    "abcnews.com": "https://abcnews.com/abcnews/topstories",
    "aljazeera.com": "https://www.aljazeera.com/xml/rss/all.xml",
    "arstechnica.com": "https://arstechnica.com/feed/",
    "astanatimes.com": "https://astanatimes.com/feed/",
    "bbc.com": "https://feeds.bbci.co.uk/news/rss.xml",
    "bbc.co.uk": "https://feeds.bbci.co.uk/news/rss.xml",
    "cbsnews.com": "https://www.cbsnews.com/latest/rss/main",
    "cleantechnica.com": "https://cleantechnica.com/feed/",
    "cnbc.com": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "engadget.com": "https://www.engadget.com/rss.xml",
    "esa.int": "https://www.esa.int/rss/latest-news-homepage.rss",
    "espn.com": "https://www.espn.com/espn/rss/news",
    "euronews.com": "https://www.euronews.com/rss",
    "habr.com": "https://habr.com/ru/rss/news/?fl=ru",
    "ixbt.com": "https://www.ixbt.com/export/news/rss.xml",
    "lada.kz": "https://www.lada.kz/rss.xml",
    "latimes.com": "https://www.latimes.com/rss2.0.xml",
    "nasa.gov": "https://www.nasa.gov/feed/",
    "naukatv.ru": "https://naukatv.ru/rss",
    "nbcnews.com": "https://feeds.nbcnews.com/nbcnews/public/news",
    "news.sky.com": "https://feeds.skynews.com/feeds/rss/home.xml",
    "nur.kz": "https://www.nur.kz/rss/all.rss",
    "phys.org": "https://phys.org/rss-feed/",
    "sadaq.kz": "https://sadaq.kz/ru/rss/latest-posts",
    "sciencealert.com": "https://www.sciencealert.com/feed",
    "sciencedaily.com": "https://www.sciencedaily.com/rss/all.xml",
    "space.com": "https://www.space.com/feeds/all",
    "space.commerce.gov": "https://space.commerce.gov/feed/",
    "techcrunch.com": "https://techcrunch.com/feed/",
    "theguardian.com": "https://www.theguardian.com/us/rss",
    "time.kz": "https://time.kz/rss",
    "wired.com": "https://www.wired.com/feed/rss",
}


def _excerpt(item, story):
    raw = item.findtext("description")
    if not raw:
        # Some publishers syndicate the article in content:encoded instead.
        body = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded", "")
        lead = re.search(r"<p\b[^>]*>(.*?)</p>", body, re.I | re.S)
        if not lead:
            return ""
        raw = lead.group(1)
    text = description(raw, story["headline"], story["outlet"])
    return text.removeprefix("The Astana Times provides news and information from Kazakhstan and around the world.").strip()


def add_descriptions(stories, read=fetch):
    by_feed = {}
    for story in stories:
        feed = FEEDS.get(story["domain"])
        if feed and story["outlet"] and not story["summary"]:
            by_feed.setdefault(feed, []).append(story)
    if not by_feed:
        return

    def load(feed):
        try:
            return rss_items(read(feed, timeout=3))
        except (OSError, HTTPException, ParseError, ValueError, LookupError) as exc:
            logging.warning("Publisher RSS unavailable for %s: %s", feed, exc)
            return []

    # Each publisher is read once, even when it has several of the five stories.
    with ThreadPoolExecutor(max_workers=len(by_feed)) as pool:
        for feed, items in zip(by_feed, pool.map(load, by_feed)):
            for story in by_feed[feed]:
                title = title_key(story["headline"])
                excerpts = set()
                for item in items:
                    if title_key(item.findtext("title", "")) != title:
                        continue
                    # Google may index a story after midnight. Reject old reuse of a headline.
                    date = published(item)
                    if date and story["published"]:
                        times = [datetime.strptime(t, "%Y-%m-%d %H:%M UTC") for t in (date, story["published"])]
                        if abs(times[0] - times[1]) > timedelta(days=1):
                            continue
                    text = _excerpt(item, story)
                    if text and title_key(text) != title:
                        excerpts.add(text)
                # Identical duplicates occur in publisher feeds. Conflicting texts are ambiguous.
                if len(excerpts) == 1:
                    story.update(summary=excerpts.pop(), summary_feed=feed)
