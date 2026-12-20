"""Split a Chord post into an X thread and post it as a reply chain.

The /format prompt already tells the model to "split into a thread naturally"
when a memo runs past 280 characters, but /post used to send the whole text
as one create_tweet call, which X rejects for non-Premium accounts. This
module does the split deterministically, so a long rant posts as a thread.

Length follows X's weighted count (twitter-text v3 config): Latin and common
punctuation weigh 1, everything else (CJK, most emoji) weighs 2, and every
URL counts as 23 whatever its length. It is an approximation; X stays the
judge, and a rejected part stops the chain with the ids posted so far.
"""
import re

TWEET_LIMIT = 280
URL_LENGTH = 23
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
# Code point ranges weighted 1 in twitter-text v3; everything else weighs 2.
_LIGHT_RANGES = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _char_weight(ch):
    cp = ord(ch)
    return 1 if any(lo <= cp <= hi for lo, hi in _LIGHT_RANGES) else 2


def weighted_length(text):
    """X's weighted character count for one tweet (URLs count 23)."""
    total = 0
    pos = 0
    for m in _URL_RE.finditer(text):
        total += sum(_char_weight(c) for c in text[pos:m.start()])
        total += URL_LENGTH
        pos = m.end()
    total += sum(_char_weight(c) for c in text[pos:])
    return total


def _hard_wrap(text, limit):
    """Split a single over-long sentence on word boundaries."""
    parts, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if weighted_length(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
        # A single word longer than the limit is cut by characters.
        while weighted_length(word) > limit:
            cut = limit
            while weighted_length(word[:cut]) > limit:
                cut -= 1
            parts.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        parts.append(current)
    return parts


def split_thread(text, limit=TWEET_LIMIT):
    """Return the post as a list of tweets, each within ``limit``.

    Keeps the whole text as one tweet when it fits. Otherwise packs blank-line
    paragraphs first (the format prompt puts a line break between thoughts),
    then sentences, then words, never splitting mid-word unless a word alone
    is over the limit. Line breaks inside a tweet are kept.
    """
    text = text.strip()
    if not text:
        return []
    if weighted_length(text) <= limit:
        return [text]

    units = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if weighted_length(para) <= limit:
            units.append(("\n\n", para))
            continue
        pieces = []
        for sentence in _SENTENCE_RE.split(para):
            sentence = sentence.strip()
            if not sentence:
                continue
            if weighted_length(sentence) <= limit:
                pieces.append(sentence)
            else:
                pieces.extend(_hard_wrap(sentence, limit))
        # The first piece starts a paragraph; the rest continue it.
        units.extend(("\n\n" if i == 0 else " ", p) for i, p in enumerate(pieces))

    tweets, current = [], ""
    for joiner, unit in units:
        sep = joiner if current else ""
        candidate = f"{current}{sep}{unit}"
        if weighted_length(candidate) <= limit:
            current = candidate
        else:
            tweets.append(current)
            current = unit
    if current:
        tweets.append(current)
    return tweets


def post_thread(client, tweets):
    """Post ``tweets`` as a reply chain with a tweepy-style client.

    Returns the list of tweet ids that were posted. Raises the client's error
    if the first part fails; if a later part fails, raises ThreadPartialError
    carrying the ids already posted, so the caller can record what is live.
    """
    ids = []
    reply_to = None
    for i, text in enumerate(tweets):
        try:
            if reply_to is None:
                resp = client.create_tweet(text=text)
            else:
                resp = client.create_tweet(text=text, in_reply_to_tweet_id=reply_to)
        except Exception as exc:
            if not ids:
                raise
            raise ThreadPartialError(ids, i, exc) from exc
        reply_to = resp.data["id"]
        ids.append(reply_to)
    return ids


class ThreadPartialError(Exception):
    def __init__(self, posted_ids, failed_index, cause):
        super().__init__(
            f"thread stopped at part {failed_index + 1}: {cause}"
        )
        self.posted_ids = posted_ids
        self.failed_index = failed_index
        self.cause = cause
