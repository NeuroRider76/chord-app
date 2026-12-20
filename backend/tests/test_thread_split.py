import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from thread_split import (  # noqa: E402
    ThreadPartialError,
    post_thread,
    split_thread,
    weighted_length,
)


class _Resp:
    def __init__(self, tid):
        self.data = {"id": tid}


class FakeClient:
    def __init__(self, fail_at=None):
        self.calls = []
        self.fail_at = fail_at

    def create_tweet(self, text, in_reply_to_tweet_id=None):
        if self.fail_at is not None and len(self.calls) == self.fail_at:
            raise RuntimeError("403 Forbidden")
        self.calls.append((text, in_reply_to_tweet_id))
        return _Resp(str(100 + len(self.calls)))


def test_weighted_length_counts_urls_as_23_and_cjk_as_2():
    assert weighted_length("abc") == 3
    assert weighted_length("see https://example.com/" + "x" * 200) == 4 + 23
    assert weighted_length("日本") == 4


def test_short_post_stays_one_tweet():
    assert split_thread("  Short thought.  ") == ["Short thought."]
    assert split_thread("   ") == []


def test_long_rant_splits_on_paragraphs_within_limit():
    paras = [("Thought %d. " % i) + "word " * 40 for i in range(4)]
    text = "\n\n".join(p.strip() for p in paras)
    tweets = split_thread(text)
    assert len(tweets) > 1
    assert all(weighted_length(t) <= 280 for t in tweets)
    # Nothing lost or reordered.
    assert " ".join(" ".join(tweets).split()) == " ".join(text.split())


def test_long_paragraph_splits_on_sentences_with_spaces():
    text = " ".join("Sentence number %d is here and it says something." % i for i in range(20))
    tweets = split_thread(text)
    assert all(weighted_length(t) <= 280 for t in tweets)
    assert all(t.endswith(".") for t in tweets)
    assert all("\n" not in t for t in tweets)


def test_word_over_limit_is_cut():
    tweets = split_thread("a" * 600, limit=280)
    assert [len(t) for t in tweets] == [280, 280, 40]


def test_post_thread_chains_replies():
    client = FakeClient()
    ids = post_thread(client, ["one", "two", "three"])
    assert ids == ["101", "102", "103"]
    assert client.calls == [("one", None), ("two", "101"), ("three", "102")]


def test_post_thread_first_failure_raises_original_error():
    with pytest.raises(RuntimeError):
        post_thread(FakeClient(fail_at=0), ["one", "two"])


def test_post_thread_partial_failure_reports_live_ids():
    with pytest.raises(ThreadPartialError) as exc:
        post_thread(FakeClient(fail_at=2), ["one", "two", "three"])
    assert exc.value.posted_ids == ["101", "102"]
    assert exc.value.failed_index == 2
