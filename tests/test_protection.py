import pytest
from pydantic import ValidationError
from starlette.requests import Request

from grounded_docs.config import Settings
from grounded_docs.protection import MAX_TRACKED_CLIENTS, RateLimiter, client_key

KEY = "k" * 32


@pytest.mark.parametrize(
    "values",
    [
        {"ingest_enabled": True},
        {"ingest_enabled": True, "ingest_api_key": "short"},
        {"ingest_enabled": True, "ingest_api_key": KEY, "vercel": True},
        {"requests_per_minute": 0},
    ],
)
def test_unsafe_settings_stop_the_start(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(values)


def test_configuration_errors_do_not_print_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INGEST_ENABLED", "true")
    monkeypatch.setenv("INGEST_API_KEY", "too-short-but-private")
    with pytest.raises(ValidationError) as caught:
        Settings()
    assert "too-short-but-private" not in str(caught.value)


def test_the_bucket_refills_with_time() -> None:
    now = 0.0
    limiter = RateLimiter(2, clock=lambda: now)
    assert [limiter.wait_time("a") for _ in range(3)] == [0, 0, 30]
    assert limiter.wait_time("b") == 0
    now = 30.0
    assert limiter.wait_time("a") == 0
    assert limiter.wait_time("a") > 0


def test_the_limiter_memory_is_bounded() -> None:
    limiter = RateLimiter(1)
    for n in range(MAX_TRACKED_CLIENTS + 50):
        limiter.wait_time(str(n))
    assert len(limiter._buckets) == MAX_TRACKED_CLIENTS


def request_from(address: str, forwarded: str) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())]
    return Request({"type": "http", "client": (address, 1), "headers": headers})


def test_the_forwarded_address_counts_only_on_the_platform() -> None:
    request = request_from("10.0.0.1", "203.0.113.9")
    assert client_key(request, behind_platform=False) == "10.0.0.1"
    assert client_key(request, behind_platform=True) == "203.0.113.9"


def test_one_ipv6_network_is_one_client() -> None:
    first = client_key(request_from("2001:db8:1:2::1", ""), behind_platform=False)
    second = client_key(request_from("2001:db8:1:2:ffff::9", ""), behind_platform=False)
    assert first == second
