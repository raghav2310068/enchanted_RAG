"""Discover and download public-domain books through Project Gutenberg."""

from dataclasses import dataclass
import re
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import requests

from library import BOOKS, MAX_TEXT_CHARS, WORD_PATTERN, gutenberg_passages, normalize


ORIGIN = "https://www.gutenberg.org"
ATOM = "{http://www.w3.org/2005/Atom}"
LANGUAGE = "{http://purl.org/dc/terms/}language"
ALIASES = {
    "gita": 2388, "geeta": 2388, "bhagavad gita": 2388, "bhagavad geeta": 2388, "bhagavadgita": 2388,
    "भगवद गीता": 2388, "भगवद्गीता": 2388, "गीता": 2388,
    "ramayan": 24869, "ramayana": 24869, "valmiki ramayan": 24869, "valmiki ramayana": 24869,
    "रामायण": 24869, "वाल्मीकि रामायण": 24869,
}


@dataclass(frozen=True)
class Edition:
    ebook: int
    title: str
    author: str = ""
    language: str = ""
    text_url: str = ""

    @property
    def label(self):
        return " · ".join(value for value in (self.title, self.author, self.language, f"#{self.ebook}") if value)

    @property
    def url(self):
        return f"{ORIGIN}/ebooks/{self.ebook}"


def catalog_words(value):
    return " ".join(WORD_PATTERN.findall(normalize(value)))


def safe_text_url(value):
    url = urljoin(ORIGIN, value)
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.netloc == "www.gutenberg.org":
        return url
    return ""


def opds_editions(path, params=None):
    try:
        response = requests.get(f"{ORIGIN}{path}", params=params, timeout=(5, 20))
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
    except (requests.RequestException, ElementTree.ParseError):
        raise ValueError("Project Gutenberg's catalog did not respond. Try again or upload an edition.") from None
    editions = {}
    for entry in root.findall(f"{ATOM}entry"):
        entry_id = entry.findtext(f"{ATOM}id", "")
        match = re.fullmatch(r"urn:gutenberg:(\d+)(?::\d+)?", entry_id) or re.fullmatch(
            r"https://www\.gutenberg\.org/ebooks/(\d+)\.opds", entry_id
        )
        if not match:
            continue
        ebook = int(match[1])
        text_url = next((
            safe_text_url(link.get("href", "")) for link in entry.findall(f"{ATOM}link")
            if link.get("href") and link.get("type", "").startswith("text/plain")
            and safe_text_url(link.get("href", ""))
        ), "")
        if ebook in editions and (editions[ebook].text_url or not text_url):
            continue
        title = entry.findtext(f"{ATOM}title", "").strip()
        author = entry.findtext(f"{ATOM}author/{ATOM}name") or entry.findtext(f"{ATOM}contributor/{ATOM}name", "")
        if title:
            editions[ebook] = Edition(ebook, title, author, entry.findtext(LANGUAGE, ""), text_url)
    return list(editions.values())


def search_titles(query, limit=8):
    normalized = catalog_words(query)
    if not normalized:
        return []
    ebook = ALIASES.get(normalized)
    if ebook is None:
        ebook = next((item for item, (title, _) in BOOKS.items() if catalog_words(title) == normalized), None)
    if ebook is not None:
        return [edition for edition in opds_editions(f"/ebooks/{ebook}.opds") if edition.ebook == ebook]
    return opds_editions("/ebooks/search.opds/", params={"query": query})[:limit]


def fetch_passages(edition):
    if not edition.text_url:
        entries = opds_editions(f"/ebooks/{edition.ebook}.opds")
        entry = next((item for item in entries if item.ebook == edition.ebook), None)
        if entry is None:
            raise ValueError("Project Gutenberg did not return this edition.")
        text_url = entry.text_url
    else:
        text_url = edition.text_url

    ebook = edition.ebook
    urls = dict.fromkeys([
        text_url,
        f"{ORIGIN}/cache/epub/{ebook}/pg{ebook}.txt",
        f"{ORIGIN}/files/{ebook}/{ebook}-0.txt",
    ])
    try:
        for url in filter(None, urls):
            if not safe_text_url(url):
                continue
            with requests.get(url, timeout=(5, 30), stream=True, allow_redirects=False) as response:
                if response.status_code == 404 or response.is_redirect:
                    continue
                response.raise_for_status()
                if "text/plain" not in response.headers.get("Content-Type", "").lower():
                    continue
                data = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    data.extend(chunk)
                    if len(data) > MAX_TEXT_CHARS * 4:
                        raise ValueError("This edition is too large. Upload a shorter extract.")
                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = data.decode("cp1252", errors="replace")
                if len(text) > MAX_TEXT_CHARS:
                    raise ValueError("This edition is too large. Upload a shorter extract.")
                return gutenberg_passages(edition.title, text, ebook)
    except requests.RequestException:
        raise ValueError("Project Gutenberg's text download failed. Try again or upload a copy.") from None
    raise ValueError("This edition has no plain-text download. Try another edition or upload a copy.")
