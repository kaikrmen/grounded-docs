import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from grounded_docs import page
from tests.conftest import make_client

PAGE = Path(page.__file__).parent
ORIGIN = "https://island.example.com"


@pytest.fixture
def client() -> TestClient:
    return make_client(public_url=ORIGIN)


def texts(language: str) -> dict[str, object]:
    content: dict[str, object] = json.loads((PAGE / f"{language}.json").read_text("utf-8"))
    return content


def test_both_languages_have_the_same_texts() -> None:
    english, spanish = texts("en"), texts("es")
    assert english.keys() == spanish.keys()
    english_messages, spanish_messages = english["messages"], spanish["messages"]
    assert isinstance(english_messages, dict)
    assert isinstance(spanish_messages, dict)
    assert english_messages.keys() == spanish_messages.keys()
    for key, text in english_messages.items():
        found = re.findall(r"\{\w+\}", spanish_messages[key])
        assert found == re.findall(r"\{\w+\}", text), key


@pytest.mark.parametrize(
    ("query", "cookie", "expected"),
    [
        ("", None, "en"),
        ("?lang=es", None, "es"),
        ("", "es", "es"),
        ("?lang=en", "es", "en"),
        ("?lang=xx", None, "en"),
        ("", "xx", "en"),
    ],
)
def test_the_language_of_the_page(
    client: TestClient, query: str, cookie: str | None, expected: str
) -> None:
    if cookie:
        client.cookies.set("lang", cookie)
    # The language of the browser is ignored on purpose.
    response = client.get(f"/{query}", headers={"Accept-Language": "es-MX,es;q=0.9"})
    assert f'<html lang="{expected}">' in response.text
    assert response.headers["Content-Language"] == expected
    assert f'hreflang="{expected}" lang="{expected}" aria-current="true"' in response.text


def test_a_chosen_language_is_remembered(client: TestClient) -> None:
    assert "set-cookie" not in client.get("/").headers
    assert "lang=es" in client.get("/?lang=es").headers["set-cookie"]
    assert '<html lang="es">' in client.get("/").text


@pytest.mark.parametrize("language", page.LANGUAGES)
def test_the_rendered_page_is_complete(client: TestClient, language: str) -> None:
    text = client.get(f"/?lang={language}").text
    assert "{{" not in text
    assert "@" not in re.sub(r'"@(context|type)"', "", text)
    address = f"{ORIGIN}/" if language == "en" else f"{ORIGIN}/?lang=es"
    assert f'<link rel="canonical" href="{address}">' in text
    for other in ("en", "es", "x-default"):
        assert f'rel="alternate" hreflang="{other}"' in text
    blocks = re.findall(r'<script type="application/(?:ld\+)?json"[^>]*>(.*?)</script>', text, re.S)
    messages, described = (json.loads(block) for block in blocks)
    assert messages["kitchen"]
    assert described["url"] == f"{ORIGIN}/"


@pytest.mark.parametrize("language", page.LANGUAGES)
def test_nothing_is_inline(client: TestClient, language: str) -> None:
    response = client.get(f"/?lang={language}")
    policy = response.headers["Content-Security-Policy"]
    assert policy.startswith("default-src 'none'; script-src 'self'; style-src 'self';")
    assert "unsafe" not in policy
    assert re.search(r"<script>|<style|\sstyle=|\son[a-z]+=", response.text) is None


def test_every_file_of_the_page_exists(client: TestClient) -> None:
    files = set(
        re.findall(r'"(?:https://island\.example\.com)?(/static/[^"]+)"', client.get("/").text)
    )
    assert len(files) >= 7
    for file in files:
        assert client.get(file).status_code == 200, file


def test_files_for_search_engines(client: TestClient) -> None:
    assert f"Sitemap: {ORIGIN}/sitemap.xml" in client.get("/robots.txt").text
    sitemap = client.get("/sitemap.xml")
    assert sitemap.headers["content-type"].startswith("application/xml")
    assert f"<loc>{ORIGIN}/?lang=es</loc>" in sitemap.text


def test_the_address_comes_from_the_platform() -> None:
    client = make_client(vercel_project_production_url="docs.example.com")
    assert 'href="https://docs.example.com/"' in client.get("/").text
