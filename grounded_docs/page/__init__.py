"""The public page, rendered once per language when the service starts."""

import html
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
DEFAULT_LANGUAGE = "en"
LANGUAGES = (DEFAULT_LANGUAGE, "es")

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" \
xmlns:xhtml="http://www.w3.org/1999/xhtml">
{entries}
</urlset>
"""


def address(origin: str, language: str) -> str:
    return f"{origin}/" if language == DEFAULT_LANGUAGE else f"{origin}/?lang={language}"


def choose_language(asked: str | None, remembered: str | None) -> str:
    """The address wins over the cookie. The browser's own language is not used:
    a first visit is always in English."""
    for language in (asked, remembered):
        if language in LANGUAGES:
            return language
    return DEFAULT_LANGUAGE


def render_pages(origin: str) -> dict[str, str]:
    """Fill the template. The texts come from this repository and may hold markup."""
    template = (HERE / "index.html").read_text(encoding="utf-8")
    origin = html.escape(origin)
    pages = {}
    for language in LANGUAGES:
        texts = json.loads((HERE / f"{language}.json").read_text(encoding="utf-8"))
        # A data block for the script. "<" is escaped so that no text can end it early.
        messages = json.dumps(texts.pop("messages"), ensure_ascii=False).replace("<", "\\u003c")
        values = texts | {
            "language": language,
            "origin": origin,
            "address": address(origin, language),
            "messages": messages,
            **{f"current_{code}": _current(code == language) for code in LANGUAGES},
        }
        pages[language] = _fill(template, values)
    return pages


def render_sitemap(origin: str) -> str:
    origin = html.escape(origin)
    alternates = "".join(
        f'<xhtml:link rel="alternate" hreflang="{code}" href="{address(origin, code)}"/>'
        for code in LANGUAGES
    )
    entries = "\n".join(
        f"<url><loc>{address(origin, code)}</loc>{alternates}</url>" for code in LANGUAGES
    )
    return SITEMAP.format(entries=entries)


def _fill(template: str, values: dict[str, str]) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match[1]], template)


def _current(is_current: bool) -> str:
    return 'aria-current="true"' if is_current else ""
