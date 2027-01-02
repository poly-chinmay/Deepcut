"""Parser and download tests. No network. Run: python3 -m unittest tests/test_parse.py"""
import email.message, io, json, ssl, sys, unittest, urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import parse

SAMPLES = Path(__file__).resolve().parent / "fixtures"              # real pages, cut down to a few videos
KEYS = {"id", "title", "channel", "channel_id", "views", "secs", "age_days", "age_unit", "snippet"}

def page(data): return f"<script>var ytInitialData = {json.dumps(data)};</script>"

def channel_page(videos, title="Videos"):
    return page({"metadata": {"channelMetadataRenderer": {"title": "C", "externalId": "UCx", "vanityChannelUrl": "http://www.youtube.com/@caf%C3%A9"}},
                 "contents": [{"tabRenderer": {"title": title, "selected": True, "content": videos}}]})


class Parts(unittest.TestCase):
    def test_age(self):
        for s, want in {"3 months ago": (91.2, "mo"), "3mo ago": (91.2, "mo"), "Streamed 1 year ago": (365, "y"), "2w ago": (14, "w"),
                        "1 day ago": (1, "d"), "12 hours ago": (.5, "h"), "36 minutes ago": (.025, "m"), "": (None, None), None: (None, None), "Premieres soon": (None, None)}.items():
            days, unit = parse.age(s)
            self.assertEqual(unit, want[1], s)
            if want[0]: self.assertAlmostEqual(days, want[0], msg=s)

    def test_short_number(self):
        for s, want in {"9.2K": 9200, "9.2K views": 9200, "1.15M views": 1150000, "2B": 2 * 10**9, "812 views": 812, "1 view": 1, "1,234 views": 1234,
                        "No views": None, "CppCon and 2 more": None, "12 watching": None, "4K HDR": None}.items():
            self.assertEqual(parse.short_number(s), want, s)

    def test_seconds(self):
        for s, want in {"1:02:03": 3723, "0:59": 59, "LIVE": None, "": None, None: None}.items(): self.assertEqual(parse.seconds(s), want)

    def test_addresses(self):
        self.assertEqual(parse.channel_url("UCx"), "https://www.youtube.com/channel/UCx/videos?hl=en&gl=US")
        self.assertEqual(parse.channel_url("@café"), "https://www.youtube.com/@caf%C3%A9/videos?hl=en&gl=US")
        self.assertEqual(parse.search_url("a b&c"), "https://www.youtube.com/results?hl=en&gl=US&sp=EgIQAQ%3D%3D&search_query=a+b%26c")

    def test_dated(self):
        rows = parse.dated([{"id": "a", "age_days": 2, "age_unit": "d"}, {"id": "b", "age_days": None, "age_unit": None}], 1_000_000)
        self.assertEqual(rows, [{"id": "a", "age_unit": "d", "published_at": 827_200}, {"id": "b", "age_unit": None, "published_at": None}])


class Channel(unittest.TestCase):
    def test_watchable(self):
        self.assertEqual(parse.watchable([{"views": None}, {"views": 5}]), [{"views": 5}])

    def test_real_page(self):
        html = (SAMPLES / "channel.html").read_text("utf8")
        videos = parse.parse_channel(html)["videos"]
        self.assertEqual(parse.channel_info(html), {"id": "UCMlGfpWw-RUdWX_JbLCukXg", "name": "CppCon", "handle": "@CppCon"})
        self.assertEqual([v["id"] for v in videos], ["g2yeTlQEVY4", "FDjXUP6Am1M", "GpaUOofc1YM", "zMYZ5MFQAho"])
        self.assertEqual(videos[1], {"id": "FDjXUP6Am1M", "title": "Low Latency C++: The Hidden Costs of CPU Caching", "channel": "CppCon",
            "channel_id": "UCMlGfpWw-RUdWX_JbLCukXg", "views": 8100, "secs": 3250, "age_days": 3, "age_unit": "d", "snippet": None})
        self.assertEqual((videos[3]["views"], videos[3]["age_unit"]), (33000, "mo"))         # its first text is "CppCon and 2 more"

    def test_only_the_videos_tab_counts(self):
        video = {"lockupViewModel": {"contentId": "a", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "metadata": {"lockupMetadataViewModel": {"title": {"content": "A"}}}}}
        playlist = {"lockupViewModel": {"contentId": "b", "contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST"}}
        self.assertEqual([v["id"] for v in parse.parse_channel(channel_page([video, playlist]))["videos"]], ["a"])
        self.assertEqual(parse.parse_channel(channel_page([video], "Home")), {"videos": []})

    def test_older_layout(self):
        html = channel_page([{"videoRenderer": {"videoId": "a", "title": {"runs": [{"text": "A"}]}, "viewCountText": {"simpleText": "1,234 views"}}}])
        v, = parse.parse_channel(html)["videos"]
        self.assertEqual((v["channel"], v["channel_id"], v["views"]), ("C", "UCx", 1234))
        self.assertEqual(parse.channel_info(html)["handle"], "@café")

    def test_changed_layout(self):
        for html in ("", "ytInitialData = [", page({}), page([1]), channel_page([{"lockupViewModel": {"contentType": "LOCKUP_CONTENT_TYPE_VIDEO"}}]), "ytInitialData = " + "[" * 200_000):
            with self.assertRaises(parse.BadPage): parse.parse_channel(html)


class Search(unittest.TestCase):
    def test_real_page(self):
        videos = parse.parse_search((SAMPLES / "search.html").read_text("utf8"))["videos"]
        self.assertEqual([(v["id"], v["channel_id"], v["views"], v["secs"], v["age_unit"]) for v in videos], [
            ("jz_7_Z0iYt8", "UCLv7Gzc3VTO6ggFlXY0sOyw", 293465, 6065, "y"), ("4gBAjbeUrjU", "UCK2UfRZnjvokGlo3X-EU3tg", 10006, 341, "y"),
            ("XIf83okkgiU", "UCYeF244yNGuFefuFKqxIAXw", 19842, 1533, "mo")])
        self.assertEqual(videos[2]["channel"], "The Royal Institution and Sorted Food")       # two channels: the first one's id
        self.assertTrue(videos[0]["snippet"].startswith("Jack Bishop, Editorial Director"))

    def test_pages_without_videos(self):
        kind = lambda k: page([{"lockupViewModel": {"contentType": "LOCKUP_CONTENT_TYPE_" + k}}])
        self.assertTrue(parse.nothing_found(page({"estimatedResults": "0"})))
        self.assertTrue(parse.nothing_found(kind("PLAYLIST")))           # some searches find only courses
        for html in (page({}), kind("VIDEO"), kind("PLAYLIST") + kind("VIDEO")): self.assertFalse(parse.nothing_found(html))

    def test_small_page(self):
        owner = lambda i: {"runs": [{"text": "C", "navigationEndpoint": {"browseEndpoint": {"browseId": i}}}]}
        videos = parse.parse_search(page([{"videoRenderer": {"videoId": "a", "title": {"runs": [{"text": "A "}, {"text": "b\ud83d"}]}, "ownerText": owner("UCa"),
            "viewCountText": {"simpleText": "1,234 views"}, "lengthText": {"simpleText": "1:02:03"}, "publishedTimeText": {"simpleText": "2 years ago"},
            "detailedMetadataSnippets": [{"snippetText": {"runs": [{"text": "Some "}, {"text": "text"}]}}]}}, {"videoRenderer": {"videoId": "b"}}, {"videoRenderer": {}}]))["videos"]
        self.assertEqual(videos[0], {"id": "a", "title": "A b\ufffd", "channel": "C", "channel_id": "UCa", "views": 1234, "secs": 3723,
            "age_days": 730, "age_unit": "y", "snippet": "Some text"})
        self.assertEqual(videos[1], {**dict.fromkeys(KEYS), "id": "b", "title": "", "channel": ""})
        self.assertEqual(len(videos), 2)


class Download(unittest.TestCase):
    def get(self, answer, address="https://www.youtube.com/x"):
        def open_url(req):
            self.assertEqual(req.get_header("User-agent"), "Mozilla/5.0")
            if isinstance(answer, Exception): raise answer
            body = io.BytesIO(answer.encode())
            body.geturl = lambda: address
            return body
        with mock.patch.object(parse, "open_url", open_url): return parse.download("https://www.youtube.com/x")

    def test_good(self): self.assertEqual(self.get(page({})), page({}))

    def test_blocks(self):
        error = lambda code: urllib.error.HTTPError("u", code, "", email.message.Message(), io.BytesIO())
        for answer in (error(429), error(403), "Our systems have detected unusual traffic", '<form action="https://consent.youtube.com/save">'):
            with self.assertRaises(parse.Blocked): self.get(answer)
        for address in ("https://www.google.com/sorry/index", "https://consent.youtube.com/m"):
            with self.assertRaises(parse.Blocked): self.get(page({}), address)
            with self.assertRaises(parse.Blocked): parse.Redirects().redirect_request(None, None, 302, "", {}, address)

    def test_other_trouble(self):
        for answer in ("<html>", urllib.error.HTTPError("u", 404, "", email.message.Message(), io.BytesIO())):
            with self.assertRaises(parse.BadPage): self.get(answer)
        for answer, text in ((TimeoutError(), parse.SLOW), (OSError(), parse.OFFLINE), (urllib.error.URLError(ssl.SSLCertVerificationError()), parse.CERTIFICATE)):
            with self.assertRaises(parse.Offline) as e: self.get(answer)
            self.assertEqual(str(e.exception), text)

    def test_endless_page(self):
        with mock.patch.object(parse, "MAX_PAGE", 1000), self.assertRaises(parse.BadPage): self.get("x" * 5000)


def watch_page(panels=(), status=None, description="About it"):
    player = f"<script>var ytInitialPlayerResponse = {json.dumps({'playabilityStatus': status or {'status': 'OK'}})};</script>"
    return player + page({"description": {"attributedDescription": {"content": description}}, "engagementPanels": [
        {"engagementPanelSectionListRenderer": {"panelIdentifier": "engagement-panel-macro-markers-" + kind, "content": [
            {"macroMarkersListItemRenderer": {"title": {"simpleText": t}, "timeDescription": {"simpleText": at}}} for at, t in rows]}} for kind, rows in panels]})


class Watch(unittest.TestCase):
    def test_chapters_in_order_and_once(self):
        got = parse.parse_watch(watch_page([("auto-chapters", [("12:40", "Evals"), ("0:00", "Intro"), ("12:40", "Evals")])]))
        self.assertEqual(got, {"description": "About it", "chapters": [{"at": 0, "title": "Intro"}, {"at": 760, "title": "Evals"}], "chapters_by": "youtube"})

    def test_the_creators_own_chapters_win(self):
        got = parse.parse_watch(watch_page([("auto-chapters", [("0:00", "A")]), ("description-chapters", [("0:00", "B")])]))
        self.assertEqual((got["chapters"][0]["title"], got["chapters_by"]), ("B", "creator"))

    def test_a_list_in_the_description_is_the_creators(self):
        got = parse.parse_watch(watch_page([("auto-chapters", [("19:42", "Salt &amp; iron"), ("1:02:03", "B")])], description="19:42 Salt & iron\n1:02:03 B"))
        self.assertEqual((got["chapters_by"], got["chapters"][0]["title"]), ("creator", "Salt & iron"))

    def test_no_chapters(self):
        self.assertEqual(parse.parse_watch(watch_page())["chapters"], [])

    def test_a_bot_check_is_a_block_and_an_age_check_is_not(self):
        with self.assertRaises(parse.Blocked):
            parse.parse_watch(watch_page(status={"status": "LOGIN_REQUIRED", "messages": ["x"], "reason": "Sign in to confirm you\u2019re not a bot"}))
        parse.parse_watch(watch_page(status={"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm your age"}))


if __name__ == "__main__": unittest.main()
