from pydantic import BaseModel

from moviemaker.llm import Client, extract_json


class Out(BaseModel):
    title: str
    n: int


def test_extract_json_variants():
    assert extract_json('<think>hmm {"a":1}</think>\n```json\n{"title":"x","n":2}\n```') == {"title": "x", "n": 2}
    assert extract_json('Sure! {"title": "a {b}", "n": 1} hope that helps') == {"title": "a {b}", "n": 1}


def test_json_repairs(monkeypatch):
    replies = iter(['{"title": "x"}', '{"title": "x", "n": 3}'])
    c = Client({"provider": "openai", "base_url": "http://x/v1", "model": "m", "api_key": "k"}, "t")
    seen = []

    def fake(system, user, images=None, max_tokens=None, wait_s=None, on_wait=None):
        seen.append(user)
        return next(replies)
    monkeypatch.setattr(c, "text", fake)
    out = c.json(Out, "sys", "make one")
    assert out.n == 3 and len(seen) == 2 and "n" in seen[1]
