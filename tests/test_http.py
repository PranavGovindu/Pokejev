import httpx
import pytest

from pokejev import agents


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    sleeps = []
    monkeypatch.setattr(agents.time, "sleep", sleeps.append)

    def install(responses):
        calls = iter(responses)
        monkeypatch.setattr(agents.httpx, "post", lambda *a, **k: next(calls))
        return sleeps

    return install


def _resp(status, body=None, headers=None):
    return httpx.Response(status, json=body or {}, headers=headers or {})


def test_429_backs_off_then_succeeds(fake):
    sleeps = fake([_resp(429, headers={"retry-after": "3"}), _resp(429), _resp(200, {"ok": 1})])
    assert agents._post("/x", {}) == {"ok": 1}
    assert sleeps[0] == 3.0
    assert 3.0 <= sleeps[1] <= 5.0


def test_client_error_is_not_retried(fake):
    sleeps = fake([_resp(422, {"error": "bad"}), _resp(200, {"ok": 1})])
    with pytest.raises(RuntimeError, match="HTTP 422"):
        agents._post("/x", {})
    assert sleeps == []


def test_gives_up_after_tries(fake):
    sleeps = fake([_resp(503)] * 3)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        agents._post("/x", {}, tries=3)
    assert len(sleeps) == 2
