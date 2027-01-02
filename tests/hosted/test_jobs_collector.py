"""Runs the tests of the local collector on Postgres, so the shared one keeps the same budget, pauses and rests."""
import unittest
import pytest
import test_collect
from hosted.db import Database
from hosted.library import Library
from hosted.worker import Shared

CASES = [(c, n) for c in vars(test_collect).values() if isinstance(c, type) and issubclass(c, test_collect.CollectorCase) for n in unittest.TestLoader().getTestCaseNames(c)]

DIFFERENT = {"test_offline_waits_longer_and_costs_nothing": "a click doesn't end the wait, because here someone always clicks: test_clicks_do_not_shorten_a_wait"}

@pytest.mark.parametrize("case, name", CASES, ids=[f"{c.__name__}.{n}" for c, n in CASES])
def test_same_as_local(case, name, urls, owner, someone, monkeypatch):
    if why := DIFFERENT.get(name): pytest.skip(why)
    me = someone("me@example.com")
    both = Database(urls["owner"])                                   # these tests pick topics and collect with one object, which no real role may
    both.open()
    tables = ", ".join(r[0] for r in owner.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('migrations', 'people')"))
    def library(path, topics, channels=None, seed=None):
        owner.execute(f"TRUNCATE {tables} RESTART IDENTITY")         # like ":memory:", each one starts empty
        lib = Library(both, me.id, topics)
        lib.prepare(channels, seed)
        return lib
    monkeypatch.setattr(test_collect, "Library", library)
    monkeypatch.setattr(test_collect.collect, "Collector", Shared)
    try:
        result = unittest.TestResult()
        case(name).run(result)
    finally: both.close()
    for _, text in result.errors + result.failures: pytest.fail(text[-1500:], pytrace=False)
