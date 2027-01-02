"""Collector tests, with the real library, a made up clock and no network. Run: python3 -m unittest tests/test_collect.py"""
import datetime, os, json, sys, threading, time, unittest, urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import collect, parse
from collect import DAY, HOUR
from library import Library

def topic(i, queries=4): return {"id": i, "name": i.title(), "group": "Tests", "queries": [f"{i} q{n}" for n in range(queries)], "terms": [i]}
def uc(name): return "UC" + name.ljust(22, "x")
TOPICS = [topic("alpha"), topic("beta"), topic("gamma")]
CHANNELS = {t["id"]: [{"id": uc(f"{t['id']}{n}"), "handle": f"@{t['id']}{n}", "name": f"{t['id']} {n}"} for n in range(2)] for t in TOPICS}

def html(data): return f"<script>var ytInitialData = {json.dumps(data)};</script>"

def list_page(i, age="2 years ago", count=3, title="Alpha beta gamma kites talk", views="9.2K views", secs="25:00"):
    """A list of a channel's videos, as YouTube gives it."""
    owner = {"browseEndpoint": {"browseId": i, "canonicalBaseUrl": "/@x"}}
    texts = [{"text": {"content": f"Channel {i[2:8]}", "commandRuns": [{"onTap": owner}]}}, {"text": {"content": views}}, {"text": {"content": age}}]
    return html({"contents": [{"lockupViewModel": {"contentId": f"{i[2:].rstrip('x')}_{n}", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
        "contentImage": {"thumbnailBadgeViewModel": {"text": secs}},
        "metadata": {"lockupMetadataViewModel": {"image": owner, "title": {"content": f"{title} {n}"}, "metadata": {"rows": texts}}}}} for n in range(count)]})

def channel_page(i, age="2 years ago", count=3):
    videos = [{"lockupViewModel": {"contentId": f"{i[2:10]}_{n}", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
        "contentImage": {"thumbnailBadgeViewModel": {"text": "25:00"}}, "metadata": {"lockupMetadataViewModel": {"title": {"content": f"Alpha beta gamma kites talk {n}"}, "metadata": {"rows": [{"text": {"content": "9.2K views"}}, {"text": {"content": age}}]}}}}} for n in range(count)]
    return html({"metadata": {"channelMetadataRenderer": {"title": f"Channel {i[2:8]}", "externalId": i, "vanityChannelUrl": "http://www.youtube.com/@x"}},
                 "contents": [{"tabRenderer": {"title": "Videos", "selected": True, "content": videos}}]})

def search_page(query, count=4):
    """Two channels: one with all its videos on topic, and one with a single one."""
    videos = [{"videoRenderer": {"videoId": f"{query.replace(' ', '')[-9:]}_{n}", "title": {"simpleText": f"{query} talk"},
        "ownerText": {"runs": [{"text": "Found" if n else "Once", "navigationEndpoint": {"browseEndpoint": {"browseId": uc("found" if n else "once")}}}]},
        "publishedTimeText": {"simpleText": "1 year ago"}}} for n in range(count)]
    return html({"contents": videos})


class CollectorCase(unittest.TestCase):
    def setUp(self):
        self.clock, self.asked, self.answer = 1_800_000_000, [], None
        self.library = self.new_library()
        self.addCleanup(self.library.close)
        self.collector = self.new_collector()

    def new_library(self, channels=CHANNELS): return Library(":memory:", TOPICS, channels)
    grow = False                                                     # most tests are about the pages that are always read
    def new_collector(self): return collect.Collector(self.library, self.download, lambda: self.clock, grow=self.grow)
    def pick(self, *ids): self.library.save_settings({"picks": list(ids)})

    def download(self, url):
        """self.answer may be an exception to raise, or a page; None gives a good page."""
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parts.query)
        what = query["search_query"][0] if parts.path == "/results" else "UC" + query["list"][0][4:] if parts.path == "/playlist" else parts.path.split("/")[1 if "@" in url else 2]
        self.asked.append((self.clock, what))
        if isinstance(self.answer, Exception): raise self.answer
        return self.answer or (search_page(what) if parts.path == "/results" else list_page(what) if parts.path == "/playlist" else channel_page(what))

    def run_for(self, seconds, most=100_000):
        """Step like the thread does, with a clock that jumps. Fails if it spins."""
        end = self.clock + seconds
        for _ in range(most):
            wait = self.collector.step()
            self.assertGreater(wait, 0)
            self.assertLessEqual(wait, 60)
            if self.clock + wait > end: break
            self.clock += wait
        else: self.fail("It went on without waiting.")
        self.clock = end

    def names(self): return [what for _, what in self.asked]
    def status(self, key): return self.collector.status()[key]


class Growth(CollectorCase):
    grow, lists, good = True, True, 40
    def download(self, url):
        """Every search finds ten new channels with a list of 100 videos, 40 of them good. One channel in five is about something else."""
        parts = urllib.parse.urlsplit(url)
        self.asked.append((self.clock, url))
        if isinstance(self.answer, Exception): raise self.answer
        if parts.path == "/results":
            n = len(self.asked)
            return html({"contents": [{"videoRenderer": {"videoId": f"s{n}_{i}", "title": {"simpleText": "Alpha beta talk"}, "ownerText": {"runs": [{"text": f"C{n}-{i}",
                "navigationEndpoint": {"browseEndpoint": {"browseId": uc(f"{'bad' if i % 5 == 0 else 'new'}{n}n{i}")}}}]}}} for i in range(10)]})
        if parts.path != "/playlist": return channel_page(parts.path.split("/")[2], count=30)
        if not self.lists: return html({"alerts": ["This playlist does not exist."]})
        name = urllib.parse.parse_qs(parts.query)["list"][0]
        page = list_page("UC" + name[4:], count=100)
        if name.startswith("UULP"): page = page.replace('"contentId": "', '"contentId": "P')
        if name[4:].startswith("bad"): return page.replace("Alpha beta gamma kites", "Cake")
        for n in range(self.good, 100): page = page.replace(f"Alpha beta gamma kites talk {n}\"", f"Alpha beta gamma kites trailer {n}\"")
        return page

    def days(self): return [d["count"] for d in self.collector.status()["days"]]

    def test_every_day_brings_the_goal(self):
        self.pick("alpha", "beta")
        self.run_for(9 * DAY)
        self.assertEqual(self.days()[:6], [collect.GOAL] * 6)
        self.assertGreater(self.status("waiting"), 1000)
        for at, _ in self.asked:
            self.assertLessEqual(sum(at - DAY < t <= at for t, u in self.asked if "/results" not in u), 60)
        pages = [u for _, u in self.asked if "/results" not in u]
        self.assertLess(len(pages), 9 * 60)                         # a full reserve leaves channels for later
        self.assertEqual(self.library.find("trailer"), [])

    def test_topics_take_turns(self):
        for source in ("curated", "found"):                          # channels not read yet, and, in the next hours, their catalogues
            self.library = self.new_library({})
            self.collector = self.new_collector()
            for t in TOPICS:
                for n in range(30): self.library.link_channel(t["id"], uc(f"{t['id']}{n}"), "C", None, source)
            self.pick("alpha", "beta", "gamma")
            self.run_for(2 * DAY)
            reads = self.collector.kept["reads"].values()
            self.assertLessEqual(max(reads) - min(reads), 6, reads)

    def online(self, need=1): self.library.set_kv("needed", {"at": self.clock, "topics": {t["id"]: need for t in TOPICS}})

    def test_topics_of_people_online_get_half(self):
        self.good = 15                                               # nothing waits, so no topic has enough
        self.library = self.new_library({})
        self.collector = self.new_collector()
        for t in TOPICS:
            for n in range(200): self.library.link_channel(t["id"], uc(f"{t['id']}{n}"), "C", None, "curated")
        self.pick("alpha", "beta")
        self.run_for(HOUR)                                           # a day's pages. The rest of it is only waiting
        before = dict(self.collector.kept["reads"])
        self.assertEqual(set(before), {"alpha", "beta"})             # nothing is sent, so nobody else counts
        self.assertEqual(self.collector.status()["goal"], collect.GOAL)
        self.clock += DAY; self.online(); self.run_for(HOUR)
        reads = self.collector.kept["reads"]
        new = {t: reads[t] - before.get(t, before["alpha"] // 2) for t in reads}      # gamma starts level, and doesn't get everything at first
        self.assertAlmostEqual(new["gamma"], new["alpha"] / 2, delta=6, msg=new)
        self.assertAlmostEqual(new["beta"], new["alpha"], delta=6, msg=new)
        for at, _ in self.asked: self.assertLessEqual(sum(at - DAY < t <= at for t, _ in self.asked), 72)      # the limits are for all together
        self.online(0)                                               # others bring enough of them
        self.assertEqual(set(self.collector.active()), {"alpha", "beta"})
        self.online(); self.clock += 4 * DAY                         # sending was turned off
        self.assertEqual(set(self.collector.active()), {"alpha", "beta"})

    def test_the_reserve_is_shared_the_same_way(self):
        for t in ("alpha", "beta"):
            for c in range(4):
                channel = uc(f"{t}w{c}")
                self.library.link_channel(t, channel, "C", None, "curated")
                self.library.save_channel(channel, "C", None, [], self.clock, waiting=[(1, t, {"id": f"{t}{c}_{n}", "title": "A talk"}) for n in range(10)])
        self.library.add_waiting(30, {"alpha": 1, "beta": .5}, 10)
        self.assertEqual([self.library.waiting()[t] for t in ("alpha", "beta")], [20, 30])

    def test_days_without_youtube_are_filled_from_the_reserve(self):
        self.pick("alpha", "beta")
        self.run_for(6 * DAY)
        self.answer = parse.Blocked(parse.BLOCKED)
        self.run_for(2 * DAY)
        self.assertEqual(self.days()[4:6], [collect.GOAL] * 2)

    def test_a_computer_that_was_off_catches_up(self):
        self.pick("alpha", "beta")
        self.run_for(6 * DAY)
        self.clock += 2 * DAY
        self.run_for(DAY)
        self.assertEqual(self.days()[4], 0)
        self.assertEqual(max(self.days()[5:]), 2 * collect.GOAL)
        self.run_for(3 * DAY)
        self.assertEqual(self.days()[-3:-1], [collect.GOAL] * 2)     # it makes up for a gap once

    def test_channels_about_something_else_are_dropped_and_not_read_again(self):
        self.pick("alpha")
        self.run_for(3 * DAY)
        self.assertTrue(self.collector.kept["misfits"]["alpha"])
        self.assertFalse([c for c in self.library.channels_for("alpha") if c["id"].startswith("UCbad") and c["fetched_at"]])
        self.assertEqual(self.library.find("cake"), [])
        bad = [u for _, u in self.asked if "UCbad" in u or "list=UULFbad" in u]
        self.assertEqual(len(bad), len(set(bad)))

    def test_a_channel_with_too_few_good_videos_is_dropped(self):
        self.good = 2
        self.pick("alpha")
        self.run_for(DAY)
        self.assertEqual({c["source"] for c in self.library.channels_for("alpha") if c["fetched_at"]}, {"curated"})

    def test_without_lists_channel_pages_do(self):
        self.lists = False
        self.pick("alpha")
        self.run_for(23 * HOUR)
        self.assertEqual(sum("/playlist" in u for _, u in self.asked), 3)
        self.assertEqual(self.status("state"), "idle")               # no rest: YouTube didn't refuse anything
        self.assertGreater(self.library.counts()["videos"], 300)

    def test_one_channel_without_a_list(self):
        self.lists = False
        self.pick("alpha")
        self.collector.step()
        self.lists, self.clock = True, self.clock + 20
        self.run_for(HOUR)
        self.assertEqual(len(self.collector.kept["no_list"]), 1)
        self.assertEqual(sum("/videos" in u for _, u in self.asked), 1)

    def test_a_sign_in_page_is_a_block(self):
        self.pick("alpha")
        self.collector.download = lambda url: html({"alerts": ["Sign in to confirm you’re not a bot"]}).replace("\\u2019", "’")
        self.collector.step()
        self.assertEqual(self.status("state"), "resting")

    def test_the_most_watched_videos_come_later_and_once(self):
        self.pick("alpha")
        self.run_for(4 * DAY)
        popular = [u for _, u in self.asked if "UULP" in u]
        self.assertTrue(popular)
        self.assertEqual(len(popular), len(set(popular)))

    def test_queries(self):
        t = {"name": "Ancient history", "terms": ["bronze age", "rome", "vector|vectors + search"]}
        self.assertEqual(collect.explore_queries(t)[:3], ["bronze age lecture", "Ancient history rome lecture", "vector search lecture"])
        self.assertEqual(collect.explore_queries({**t, "explore": ["x"]}), ["x"])

    def test_sections_are_collected_once_set_up(self):
        self.library.built_in[2:] = [{**TOPICS[2], "section": True}]
        self.addCleanup(self.library.built_in.__setitem__, 2, TOPICS[2])
        self.assertEqual(self.collector.jobs(), [])
        self.library.save_settings({"onboarded": True})
        self.assertEqual({j[2]["id"] for j in self.collector.jobs()}, {"gamma"})


class Work(CollectorCase):
    def test_nothing_picked_is_idle(self):
        self.run_for(HOUR)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.collector.status(), {"state": "idle", "message": "Everything is up to date.", "resting_until": None,
            "searches_left": 12, "pages_left": 60, "added_today": 0, "goal": 1000, "waiting": 0, "queued": 0, "done": 0, "last_at": None,
            "days": [{"day": (datetime.date.fromtimestamp(self.clock) - datetime.timedelta(n)).isoformat(), "count": 0} for n in range(6, -1, -1)]})

    def test_reads_channels_then_searches_one_at_a_time(self):
        self.pick("alpha")
        self.assertEqual(self.status("queued"), 6)
        self.run_for(HOUR)
        names = self.names()
        self.assertEqual(set(names[:2]), {c["id"] for c in CHANNELS["alpha"]})
        self.assertEqual(names[2:], ["alpha q0", uc("found"), "alpha q1", "alpha q2", "alpha q3"])
        gaps = [b - a for (a, _), (b, _) in zip(self.asked, self.asked[1:])]
        self.assertTrue(all(g >= 6 for g in gaps), gaps)
        self.assertEqual(self.library.counts()["videos"], 2 * 3 + 4 * 4 + 3)      # + the channel found by the searches

    def test_found_channels(self):
        self.pick("alpha")
        self.run_for(HOUR)
        found = {c["id"]: c["source"] for c in self.library.channels_for("alpha")}
        self.assertEqual(found, {**{c["id"]: "curated" for c in CHANNELS["alpha"]}, uc("found"): "found"})
        self.assertEqual(self.names().count(uc("found")), 1)

    def test_found_channels_need_two_videos_on_topic(self):
        row = lambda c, title: {"channel_id": c, "channel": c, "title": title}
        rows = [row("a", "Alpha one"), row("a", "More alphas"), row("b", "alpha"), row("b", "Alphabet"), row(None, "alpha"), row(None, "alpha")]
        self.assertEqual(collect.found_channels(rows, ["alpha"]), {"a": "a"})

    def test_empty_topics_come_first(self):
        self.pick("alpha")
        self.run_for(HOUR)
        self.clock += 20 * DAY
        self.asked.clear()
        self.pick("alpha", "beta")
        self.collector.step()
        self.assertIn(self.names()[0], {c["id"] for c in CHANNELS["beta"]})

    def test_new_custom_topic_gets_its_searches_then_found_channels(self):
        self.pick("alpha")
        new = self.library.add_topic("Kites")
        self.pick("alpha", new["id"])
        self.run_for(HOUR)
        names = self.names()
        self.assertLess(max(names.index(q) for q in new["queries"]), 5)
        self.assertIn(uc("found"), names)
        self.assertIn(uc("found"), {c["id"] for c in self.library.channels_for(new["id"])})

    def test_asking_refreshes_old_channels_and_one_search(self):
        self.pick("alpha")
        self.run_for(HOUR)
        self.asked.clear()
        self.collector.ask(["alpha"])
        self.run_for(HOUR)
        self.assertEqual(self.asked, [])                             # all read an hour ago
        self.clock += 1.5 * DAY
        self.collector.ask(["alpha", "no such topic"])
        self.assertEqual(self.status("queued"), 4)
        self.run_for(HOUR)
        self.assertEqual(len(self.asked), 4)
        self.assertIn(self.names()[-1], TOPICS[0]["queries"])
        self.assertEqual(self.collector.kept["asked"].keys(), {"alpha"})

    def test_channel_listed_only_by_its_handle(self):
        self.library = self.new_library({"alpha": [{"handle": "@alpha0"}]})
        self.collector = self.new_collector()
        self.pick("alpha")
        self.answer = channel_page(uc("real")).replace("@x", "@alpha0")
        self.collector.step()
        self.assertEqual([c["id"] for c in self.library.channels_for("alpha")], [uc("real")])

    def test_topic_deleted_while_its_page_is_read(self):
        new = self.library.add_topic("Kites")
        good = self.collector.download
        def download(url):
            self.library.delete_topic(new["id"])
            return good(url)
        self.collector.download = download
        self.collector.step()
        self.assertEqual(self.library.counts()["videos"], 0)
        self.run_for(HOUR)
        self.assertEqual(len(self.asked), 1)


class Budget(CollectorCase):
    def test_limits_in_any_24_hours(self):
        many = [{"id": uc(f"many{n}"), "handle": f"@many{n}", "name": f"m{n}"} for n in range(250)]
        self.library = Library(":memory:", [topic("alpha", 30)], {"alpha": many})
        self.collector = self.new_collector()
        self.pick("alpha")
        self.run_for(5 * DAY)
        for kind, most in (("q", 12), ("UC", 60)):
            times = [at for at, what in self.asked if (kind == "UC") == what.startswith("UC")]
            self.assertGreater(len(times), 2 * most)
            for t in times: self.assertLessEqual(sum(t - DAY < x <= t for x in times), most)

    def test_restart_keeps_the_budget(self):
        self.pick("alpha", "beta", "gamma")
        self.run_for(HOUR)
        self.assertEqual(self.status("searches_left"), 0)
        self.collector = self.new_collector()
        self.assertEqual(self.status("searches_left"), 0)
        self.assertLess(self.status("pages_left"), 60)

    def test_says_when_it_continues(self):
        self.collector.kept["log"] = {"search": [self.clock - DAY + 3 * HOUR] * 12, "channel": [self.clock - DAY + 5 * HOUR] * 60}
        self.pick("alpha")
        self.assertEqual(self.status("state"), "idle")
        self.assertEqual(self.status("message"), "Deepcut has read enough for today and continues in about 3 hours.")

    def test_a_clock_that_was_wrong_does_not_block_for_good(self):
        self.pick("alpha")
        k = self.collector.kept
        k["log"] = {"search": [self.clock + 900 * DAY] * 12, "channel": [self.clock + 900 * DAY] * 60}
        k["rest_until"], k["skip"] = self.clock + 900 * DAY, {"channel " + CHANNELS["alpha"][0]["id"]: self.clock + 900 * DAY}
        self.collector.offline_until = self.clock + 900 * DAY
        self.run_for(HOUR)
        self.assertEqual(self.asked, [])                             # the pages were read, so they count for one more day
        self.run_for(DAY)
        self.assertEqual(len(self.asked), 7)

    def test_a_clock_set_back_keeps_the_budget(self):
        self.pick("alpha", "beta", "gamma")
        self.run_for(HOUR)
        left = self.status("searches_left"), self.status("pages_left")
        self.clock -= 2 * HOUR
        self.assertEqual((self.status("searches_left"), self.status("pages_left")), left)

    def test_pages_read_with_a_clock_far_ahead_are_read_again(self):
        self.pick("alpha")
        self.clock += 400 * DAY
        self.run_for(HOUR)
        self.clock -= 400 * DAY
        self.asked.clear()
        self.run_for(2 * DAY)
        self.assertEqual(len(set(self.names())), 7)


class Trouble(CollectorCase):
    def setUp(self):
        super().setUp()
        self.pick("alpha", "beta", "gamma")

    def rests(self):
        self.collector.step()
        return (self.collector.kept["rest_until"] - self.clock) / HOUR

    def test_a_block_rests_longer_each_time(self):
        self.answer = parse.Blocked(parse.BLOCKED)
        for hours in (6, 12, 24, 48, 48):
            self.assertEqual(self.rests(), hours)
            asked = len(self.asked)
            self.assertEqual(self.collector.ask(["alpha"])["state"], "resting")
            self.assertIn("resting for about", self.status("message"))
            self.run_for(hours * HOUR - 60)
            self.assertEqual(len(self.asked), asked)                 # not even a click gets through
            self.clock += 120
        self.answer = None
        self.collector.step()
        self.assertEqual(self.status("state"), "working")
        self.clock += 20
        self.answer = parse.Blocked(parse.BLOCKED)
        self.assertEqual(self.rests(), 6)

    def test_a_restart_keeps_the_rest(self):
        self.answer = parse.Blocked(parse.BLOCKED)
        self.collector.step()
        self.collector = self.new_collector()
        self.run_for(5 * HOUR)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.status("resting_until"), self.asked[0][0] + 6 * HOUR)

    def test_one_odd_page_is_skipped_and_three_in_a_row_stop(self):
        self.answer = parse.BadPage(parse.UNREADABLE)
        self.collector.step()
        self.assertEqual(self.status("state"), "working")
        self.run_for(HOUR)
        self.assertEqual(len(set(self.names())), 3)
        self.assertEqual(self.status("state"), "resting")

    def test_an_empty_page_is_odd_and_does_not_erase(self):
        self.collector.kept["lists_off"] = self.clock + DAY
        self.answer = channel_page(CHANNELS["alpha"][0]["id"], count=0)
        self.collector.step()
        self.assertEqual(self.collector.failed, 1)
        self.assertIsNone(self.library.channels_for("alpha")[0]["fetched_at"])

    def test_offline_waits_longer_and_costs_nothing(self):
        self.answer = parse.Offline(parse.OFFLINE)
        self.run_for(DAY)
        self.assertLess(len(self.asked), 30)
        self.assertGreater(len(self.asked), 20)
        self.assertEqual((self.status("state"), self.status("message"), self.status("pages_left")), ("offline", parse.OFFLINE, 60))
        self.answer = None
        self.assertEqual(self.collector.ask(["alpha"])["state"], "working")
        self.run_for(60)
        self.assertEqual(self.status("state"), "working")
        self.assertGreater(self.library.counts()["videos"], 0)

    def test_slow_answers_cost_budget(self):
        self.answer = parse.Offline(parse.SLOW)
        self.collector.step()
        self.assertEqual(self.status("pages_left"), 59)

    def test_trouble_in_the_library_does_not_spin(self):
        def broken(*a, **k): raise OSError("disk full")
        self.library.save_channel = self.library.save_search = broken
        with self.assertRaises(OSError): self.collector.step()
        self.assertEqual(self.status("message"), "Waiting a few seconds before the next page.")
        self.clock += 20
        with self.assertRaises(OSError): self.collector.step()
        self.assertEqual(len(set(self.names())), 2)
        self.library.set_kv = broken
        self.clock += 20
        with self.assertRaises(OSError): self.collector.step()
        self.assertEqual(len(self.asked), 2)                         # what can't be counted isn't asked

    def test_a_full_disk_uses_up_nothing_and_loses_no_rest(self):
        good, self.library.set_kv = self.library.set_kv, lambda *a: 1 / 0
        for _ in range(70):
            with self.assertRaises(ZeroDivisionError): self.collector.step()
            self.clock += 60
        self.assertEqual((self.asked, self.status("pages_left")), ([], 60))
        saves = []
        def second_fails(*a):
            saves.append(a)
            return good(*a) if len(saves) != 3 else 1 / 0
        self.library.set_kv, self.answer = second_fails, parse.Blocked(parse.BLOCKED)
        with self.assertRaises(ZeroDivisionError): self.collector.step()
        self.assertEqual(self.library.get_kv("collector")["rest_until"], 0)
        self.run_for(HOUR)
        self.assertEqual(self.library.get_kv("collector")["rest_until"], self.asked[0][0] + 6 * HOUR)


class Thread(CollectorCase):
    def test_thread_works_wakes_and_stops_quickly(self):
        c = self.collector
        c.start(); c.start()
        self.addCleanup(c.stop)
        time.sleep(.05)
        self.assertEqual(self.asked, [])
        self.pick("alpha")
        c.ask(["alpha"])                                             # wakes it from its nap
        end = time.time() + 5
        while not self.asked and time.time() < end: time.sleep(.01)
        self.assertEqual(len(self.asked), 1)
        began = time.time()
        c.stop()
        self.assertLess(time.time() - began, .5)
        self.assertFalse(c.thread.is_alive())

    def test_stop_during_a_download_throws_the_page_away(self):
        inside, go = threading.Event(), threading.Event()
        good = self.collector.download
        def download(url):
            inside.set()
            go.wait(5)
            return good(url)
        self.collector.download = download
        self.pick("alpha")
        self.collector.start()
        inside.wait(5)
        self.assertIn("Reading the channel alpha", self.status("message"))
        began = time.time()
        self.collector.stop()
        self.assertLess(time.time() - began, 1.5)
        go.set()
        self.collector.thread.join(5)
        self.assertEqual(self.library.counts()["videos"], 0)

    def test_a_block_counts_also_when_stopping(self):
        self.pick("alpha")
        def download(url):
            self.collector.ended.set()
            raise parse.Blocked(parse.BLOCKED)
        self.collector.download = download
        self.collector.start()
        self.collector.thread.join(5)
        self.assertEqual(self.library.get_kv("collector")["rest_until"], self.clock + 6 * HOUR)

    def test_errors_in_the_thread_wait(self):
        naps = []
        def sleep(seconds):
            naps.append(seconds)
            if len(naps) == 3: self.collector.ended.set()
        self.collector = collect.Collector(self.library, self.download, lambda: self.clock, sleep)
        self.library.settings = lambda: 1 / 0
        noise, sys.stderr = sys.stderr, open(os.devnull, "w")
        try:
            self.collector.start()
            self.collector.thread.join(5)
        finally: sys.stderr.close(); sys.stderr = noise
        self.assertEqual(naps, [60, 60, 60])


if __name__ == "__main__": unittest.main()
