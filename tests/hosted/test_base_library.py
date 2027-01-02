"""Runs the tests of the local library on Postgres, so both answer alike. What can't be the same is listed with its reason."""
import unittest
import pytest
import test_library
from hosted.db import Database
from hosted.library import Library

def names(case): return [n for n in unittest.TestLoader().getTestCaseNames(case)]
CASES = [(c, n) for c in vars(test_library).values() if isinstance(c, type) and issubclass(c, test_library.LibraryCase) for n in names(c)]
DIFFERENT = {
    "test_search_replaces_its_old_ranks": "videos stay, because the worker can't see who saved one",
    "test_add_and_delete": "ids of added topics have a hash, and the topic stays for others: test_base.py",
    "test_replaced_during_its_update": "C++ and C# never share an id here",
    "test_names": "at most 5 topics", "test_refusals": "at most 5 topics",
    "test_paths": "videos stay, because the worker can't see who saved one",
    "test_a_library_from_version_1_keeps_everything": "about the SQLite file", "test_damaged_file_is_set_aside": "about the SQLite file",
    "test_newer_file_is_left_alone": "about the SQLite file", "test_only_one_program_at_a_time": "about the SQLite file",
}

@pytest.mark.parametrize("case, name", CASES, ids=[f"{c.__name__}.{n}" for c, n in CASES])
def test_same_as_local(case, name, urls, owner, someone):
    if why := DIFFERENT.get(name): pytest.skip(why)
    me = someone("me@example.com")
    both = Database(urls["owner"])                                   # these tests collect and rate with one object, which no real role may
    both.open()
    class Here(case):
        def open(self, path=None, topics=test_library.TOPICS, channels=None, seed=None):
            lib = Library(both, me.id, topics)
            lib.prepare(channels, seed)
            return lib
    try:
        result = unittest.TestResult()
        Here(name).run(result)
    finally: both.close()
    for _, text in result.errors + result.failures: pytest.fail(text[-1500:], pytrace=False)
