from app.pipeline.chunker import SentenceChunker, clean_for_tts


def feed(text: str, **kw):
    c = SentenceChunker(**kw)
    out = []
    for i in range(0, len(text), 3):  # simulate token stream
        out += c.push(text[i:i + 3])
    rest = c.flush()
    if rest:
        out.append(rest)
    return out


def test_splits_sentences():
    out = feed("Great question to start with. How would you design a cache? Take your time!")
    assert out == ["Great question to start with.", "How would you design a cache?", "Take your time!"]


def test_first_chunk_splits_on_clause_for_latency():
    out = feed("Thanks for sharing all of that, it really helps me understand. Next question.")
    assert out[0] == "Thanks for sharing all of that,"
    assert out[1] == "it really helps me understand."


def test_abbreviations_and_decimals_not_split():
    out = feed("I spoke with Dr. Smith about version 3.5 of the API yesterday. It went well overall.")
    assert out[0] == "I spoke with Dr. Smith about version 3.5 of the API yesterday."


def test_long_run_on_is_force_split():
    text = "word " * 100
    out = feed(text, max_chars=80)
    assert all(len(c) <= 80 for c in out)
    assert " ".join(out).split() == text.split()


def test_clean_for_tts_strips_markdown():
    assert clean_for_tts("**Bold** and `code` - [link](http://x)") == "Bold and code - link"
