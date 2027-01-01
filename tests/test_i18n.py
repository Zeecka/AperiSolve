"""Tests for internationalized routing, locale selection and wiki fallback."""

import json
import re
from pathlib import Path

from babel.messages.pofile import read_po
from flask import Flask
from flask.testing import FlaskClient

from aperisolve.i18n import PREFIX_LANGS, SUPPORTED_LANGS, js_catalog

TRANSLATIONS = Path(__file__).resolve().parent.parent / "aperisolve" / "translations"


def test_language_prefixes_render_translated(client: FlaskClient) -> None:
    """Every prefixed language serves a translated index page."""
    # "What is this?" is a stable index-page heading that stays translated
    # regardless of copy churn on the upload controls (which now say "file").
    samples = {
        "/fr/": "Qu'est-ce que c'est ?",
        "/es/": "¿Qué es esto?",
        "/de/": "Was ist das?",
        "/ru/": "Что это?",
        "/zh/": "这是什么",
        "/pt/": "O que é isto?",
    }
    for path, needle in samples.items():
        html = client.get(path).get_data(as_text=True)
        assert needle in html, f"{path} not translated"
        assert f'lang="{path.strip("/")}"' in html


def test_home_has_one_translated_h1_and_in_language_links(client: FlaskClient) -> None:
    """The home page has a single H1 and links to the guides in its own language."""
    english = "Online steganography decoder and image analyzer"
    guides = ["/cheatsheet", "/wiki/methodology", "/wiki/what-is-steganography"]
    guides += [f"/wiki/tools/{tool}" for tool in ("zsteg", "steghide", "binwalk", "exiftool")]
    for prefix in ("", *(f"/{lang}" for lang in PREFIX_LANGS)):
        html = client.get(f"{prefix}/").get_data(as_text=True)
        assert html.count("<h1") == 1, prefix
        assert (english in html) is (prefix == ""), prefix
        for guide in guides:
            assert f'<a href="{prefix}{guide}">' in html, (prefix, guide)


def test_unsupported_language_prefix_is_404(client: FlaskClient) -> None:
    """Unknown prefixes are not swallowed by the language converter."""
    assert client.get("/xx/").status_code == 404


def test_hreflang_alternates_on_index(client: FlaskClient) -> None:
    """The index links every language version plus x-default."""
    html = client.get("/").get_data(as_text=True)
    for lang in SUPPORTED_LANGS:
        assert f'hreflang="{lang}"' in html
    assert 'hreflang="x-default"' in html


def test_wiki_fallback_canonicalizes_to_english(client: FlaskClient) -> None:
    """Untranslated wiki pages show English, noindex, and EN canonical."""
    response = client.get("/de/wiki/tools/zsteg")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'rel="canonical" href="http://localhost/wiki/tools/zsteg"' in html
    assert '<meta name="robots" content="noindex">' in html


def test_wiki_index_falls_back_for_prefixed_lang(client: FlaskClient) -> None:
    """The wiki index is not translated; a language prefix falls back to English."""
    response = client.get("/fr/wiki/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'rel="canonical" href="http://localhost/wiki/"' in html
    assert '<meta name="robots" content="noindex">' in html


def test_translated_wiki_page_is_indexable(client: FlaskClient) -> None:
    """A wiki page with a French source is its own canonical, without noindex."""
    html = client.get("/fr/wiki/what-is-steganography").get_data(as_text=True)
    url = "http://localhost/fr/wiki/what-is-steganography"
    assert "Qu'est-ce que la stéganographie ?" in html
    assert f'rel="canonical" href="{url}"' in html
    assert f'hreflang="fr" href="{url}"' in html
    assert 'name="robots"' not in html


def _json_ld(client: FlaskClient, path: str) -> list[dict]:
    """Parse every JSON-LD block of a page."""
    html = client.get(path).get_data(as_text=True)
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL)
    return [json.loads(block) for block in blocks]


def test_wiki_json_ld_follows_the_translation(client: FlaskClient) -> None:
    """Structured data gives the canonical URL and the language of the content."""
    slug = "/wiki/what-is-steganography"
    cases = {slug: (slug, "en"), f"/fr{slug}": (f"/fr{slug}", "fr"), f"/de{slug}": (slug, "en")}
    for path, (canonical, lang) in cases.items():
        article, breadcrumb = _json_ld(client, path)
        assert article["url"] == f"http://localhost{canonical}", path
        assert article["inLanguage"] == lang, path
        assert breadcrumb["itemListElement"][-1]["item"] == article["url"], path


def test_home_json_ld_description_is_translated(client: FlaskClient) -> None:
    """The home page structured data is written in the language of the page."""
    descriptions = {
        _json_ld(client, path)[0]["description"]
        for path in ("/", *(f"/{lang}/" for lang in PREFIX_LANGS))
    }
    assert len(descriptions) == len(SUPPORTED_LANGS)


def test_sitemap_lists_only_real_translations(client: FlaskClient) -> None:
    """Language URLs appear in the sitemap only when content exists."""
    xml = client.get("/sitemap.xml").get_data(as_text=True)
    assert "/fr/</loc>" in xml  # app home is translated (gettext UI strings)
    assert "/fr/wiki/what-is-steganography</loc>" in xml
    assert "/de/wiki/what-is-steganography</loc>" not in xml
    # Fallback-only language URLs stay out.
    assert "/fr/wiki/</loc>" not in xml
    assert "/fr/wiki/cheatsheet</loc>" not in xml
    assert "/fr/wiki/tools/zsteg" not in xml
    assert "/de/wiki/tools/zsteg" not in xml


def test_locale_cookie_beats_accept_language(client: FlaskClient) -> None:
    """Cookie preference wins over the Accept-Language header."""
    client.set_cookie("lang", "ru")
    html = client.get("/", headers={"Accept-Language": "de"}).get_data(as_text=True)
    assert "Что это?" in html


def test_logo_keeps_the_language(client: FlaskClient) -> None:
    """The header logo links to the home page of the current language."""
    for path, home in (("/", "/"), ("/wiki/", "/"), ("/fr/", "/fr/"), ("/de/wiki/", "/de/")):
        html = client.get(path).get_data(as_text=True)
        assert f'text-decoration-none" href="{home}"' in html, path


def test_trailing_slash_redirect_keeps_https(client: FlaskClient) -> None:
    """Behind a TLS proxy, /fr and /wiki redirect once, straight to HTTPS."""
    for path in ("/fr", "/wiki", "/fr/wiki"):
        response = client.get(path, headers={"X-Forwarded-Proto": "https"})
        assert response.status_code == 308
        assert response.headers["Location"] == f"https://localhost{path}/"


def test_js_catalog_injected(client: FlaskClient) -> None:
    """window.I18N carries the translated client-side strings."""
    html = client.get("/fr/").get_data(as_text=True)
    assert "window.I18N" in html
    assert "Premier envoi" in html


def test_every_client_string_is_translated_in_every_catalog(app: Flask) -> None:
    """Rewording a js_catalog() string without refreshing the .po files ships English.

    That is how the AI panel consent note ended up untranslated in every
    language: the msgid changed, the catalogs kept the old one.
    """
    with app.test_request_context("/"):
        keys = list(js_catalog())
    for lang in PREFIX_LANGS:
        with (TRANSLATIONS / lang / "LC_MESSAGES" / "messages.po").open("rb") as handle:
            catalog = read_po(handle)
        missing = [
            key
            for key in keys
            if catalog[key] is None or not catalog[key].string or catalog[key].fuzzy
        ]
        assert missing == [], (lang, missing)
