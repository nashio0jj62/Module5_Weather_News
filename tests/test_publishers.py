import unittest
from unittest.mock import Mock

from mcp_config.publisher_feeds import FEEDS, add_descriptions
from mcp_config.services import description, headlines


def google_results():
    feed = b"""<rss><channel>
    <item><title>Flight 16 - Space</title><link>https://news.google.com/one</link>
      <source url="https://www.space.com">Space</source>
      <pubDate>Sun, 20 Dec 2026 01:00:00 GMT</pubDate></item>
    <item><title>Flight 17 - Space</title><link>https://news.google.com/two</link>
      <source url="https://www.space.com">Space</source></item>
    </channel></rss>"""
    return headlines(read=lambda *_: feed)["items"]


class PublisherTests(unittest.TestCase):
    def test_headline_variants_and_boilerplate_are_not_descriptions(self):
        for text in ("<a>“New” launch</a>&nbsp;<font>Wire</font>", '"New" launch — Wire',
                     '"New" launch | Wire', "Read more", "X" * 300):
            with self.subTest(text=text):
                self.assertEqual(description(text, '"New" launch', "Wire"), "")
        self.assertEqual(description("Test completed. Read more", "Launch", "Wire"), "Test completed.")
        self.assertEqual(description("Report from Wire", "Report from Wire", "Wire"), "")

    def test_duplicates_preserve_top_ranking_and_newest_search_result(self):
        raw = """<rss><channel>
        <item><title>“New” launch</title><link>https://news.google.com/older</link>
          <pubDate>Sun, 20 Dec 2026 10:00:00 GMT</pubDate></item>
        <item><title>"New" launch</title><link>https://news.google.com/newer</link>
          <pubDate>Sun, 20 Dec 2026 11:00:00 GMT</pubDate></item>
        </channel></rss>""".encode()
        for topic, chosen in (("", "older"), ("space", "newer")):
            stories = headlines(topic, read=lambda *_: raw)["items"]
            self.assertEqual([s["url"] for s in stories], ["https://news.google.com/" + chosen])

    def test_one_feed_lookup_preserves_selection_and_order(self):
        stories = google_results()
        original = [story.copy() for story in stories]
        publisher = b"""<rss><channel>
        <item><title>Flight 17 postponed</title><description>Different event.</description></item>
        <item><title>FLIGHT 16</title><pubDate>Sat, 19 Dec 2026 23:00:00 GMT</pubDate>
          <description><![CDATA[<p>First &amp; second stage results.</p>]]></description></item>
        </channel></rss>"""
        read = Mock(return_value=publisher)
        add_descriptions(stories, read)
        read.assert_called_once_with(FEEDS["space.com"], timeout=3)
        original[0].update(summary="First & second stage results.", summary_feed=FEEDS["space.com"])
        self.assertEqual(stories, original)

    def test_reject_old_matches_conflicting_excerpts_and_duplicate_titles(self):
        read = Mock(return_value=b"""<rss><channel>
        <item><title>Flight 16</title><pubDate>Tue, 01 Dec 2026 23:00:00 GMT</pubDate>
          <description>Old coverage.</description></item>
        <item><title>Flight 16</title><description>Flight 16</description></item>
        <item><title>Flight 17</title><description>One story.</description></item>
        <item><title>Flight 17</title><description>Different story.</description></item>
        </channel></rss>""")
        stories = google_results()
        add_descriptions(stories, read)
        self.assertEqual([s["summary"] for s in stories], ["", ""])

    def test_duplicate_entries_and_encoded_lead(self):
        stories = google_results()
        read = Mock(return_value=b"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
        <item><title>Flight 16</title><description>Same report.</description></item>
        <item><title>Flight 16</title><description>Same report.</description></item>
        <item><title>Flight 17</title><content:encoded><![CDATA[<p>The first paragraph.</p>
          <p>More text.</p>]]></content:encoded></item>
        </channel></rss>""")
        add_descriptions(stories, read)
        self.assertEqual([s["summary"] for s in stories], ["Same report.", "The first paragraph."])

    def test_preserve_google_description_and_skip_unlisted_publisher(self):
        stories = google_results()
        stories[0]["summary"] = "Already provided by Google News."
        stories[1]["domain"] = "space.com.example.org"
        read = Mock()
        add_descriptions(stories, read)
        read.assert_not_called()
        self.assertEqual(stories[0]["summary"], "Already provided by Google News.")
        self.assertEqual(stories[1]["summary"], "")

    def test_publisher_failure_preserves_google_links(self):
        for response in (TimeoutError(), b"<html/>", b"<rss>"):
            with self.subTest(response=response), self.assertLogs(level="WARNING"):
                stories = google_results()
                add_descriptions(stories, Mock(side_effect=[response]))
                self.assertEqual(stories, google_results())
