"""Extract passages and citation labels from book text and uploads."""

from dataclasses import dataclass
from io import BytesIO
from itertools import chain, zip_longest
from pathlib import Path
import re
import unicodedata

from pypdf import PdfReader


BOOKS = {
    2388: ("Bhagavad Gita", "English translation by Edwin Arnold"),
    24869: ("Valmiki Ramayana", "English translation by Ralph T. H. Griffith"),
    1342: ("Pride and Prejudice", "Jane Austen"),
    84: ("Frankenstein", "Mary Shelley"),
    514: ("Little Women", "Louisa May Alcott"),
    161: ("Sense and Sensibility", "Jane Austen"),
    2554: ("Crime and Punishment", "Fyodor Dostoevsky"),
}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 1000
MAX_TEXT_CHARS = 3_000_000
STOP_WORDS = set(
    "a about an and are as at be been book but by can could did do does for from had has have "
    "he her here him his how i in is it its me my of on or our please she should so tell "
    "than that the their them then there these they this to us was were what when where which "
    "who whom why will with would you your kya hai hain ka ki ke ko se me mein ne par aur tha "
    "thi the batao bataiye kyu kyun kis kise kaun kaise".split()
)
WORD_PATTERN = re.compile(r"(?:[^\W_]|[\u0900-\u0903\u093a-\u094f\u0951-\u0957\u0962-\u0963])+")
FOLLOW_UP = re.compile(r"\b(?:he|him|his|she|her|hers|it|its|they|them|their|there|that)\b", re.IGNORECASE)
ALIASES = {
    "arjun": "arjuna", "ram": "rama", "ravana": "ravan", "seeta": "sita", "siya": "sita",
    "hanumat": "hanuman", "lakshman": "lakshmana", "lakshmanan": "lakshmana",
    "krishn": "krishna", "krsna": "krishna", "hanumaan": "hanuman",
    "ramayan": "ramayana", "geeta": "gita",
}
GITA_CHAPTER = re.compile(r"(?m)^[ \t]*CHAPTER ([IVX]+)[ \t]*$")
RAMAYANA_SECTION = re.compile(
    r"(?m)^(BOOK [IVX]+\.(?:\(\d+\))?|Canto [IVXLCDM]+\. [^\n]+|APPENDIX\.|Uttarakánda\.)[ \t]*$"
)
ROMAN_CHAPTERS = (
    "I II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI XVII XVIII".split()
)


@dataclass(frozen=True)
class Passage:
    text: str
    location: str
    section: str = ""
    chapter: int | None = None


def normalize(text):
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return unicodedata.normalize("NFC", re.sub(r"(?<=[a-z])[\u0300-\u036f]+", "", decomposed))


def terms(text):
    words = WORD_PATTERN.findall(normalize(text))
    return [ALIASES.get(word, word) for word in words if word not in STOP_WORDS]


def split_passages(text, location, *, section="", chapter=None):
    words = list(re.finditer(r"\S+", text))
    number = 0
    for offset in range(0, len(words), 150):
        end = min(offset + 190, len(words))
        chunk = text[words[offset].start():words[end - 1].end()]
        for start in range(0, len(chunk), 4000):
            number += 1
            yield Passage(chunk[start:start + 4000], f"{location} · passage {number}", section, chapter)
        if end == len(words):
            break


def gutenberg_passages(title, text, book_id=None):
    start = re.search(r"(?im)^\*\*\*[ \t]*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*$", text)
    end = re.search(r"(?im)^\*\*\*[ \t]*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*$", text)
    body = text[start.end() if start else 0:end.start() if end else None].replace("\r\n", "\n")
    if book_id == 2388:
        body = re.split(r"(?m)^\[FN#1\]", body, maxsplit=1)[0]
        headings = list(GITA_CHAPTER.finditer(body))
        passages = []
        for heading, following in zip_longest(headings, headings[1:]):
            number = ROMAN_CHAPTERS.index(heading[1]) + 1
            section = f"Chapter {number}"
            passages.extend(split_passages(
                body[heading.end():following.start() if following else None],
                f"{title} · {section}", section=section, chapter=number,
            ))
    elif book_id == 24869:
        beginning = re.search(r"(?m)^BOOK I\.\(\d+\)$", body)
        if beginning:
            body = body[beginning.start():]
        body = re.split(r"(?m)^ADDITIONAL NOTES\.", body, maxsplit=1)[0]
        headings = list(RAMAYANA_SECTION.finditer(body))
        passages = []
        book = ""
        for heading, following in zip_longest(headings, headings[1:]):
            label = re.sub(r"\(\d+\)", "", heading[1]).strip().rstrip(".")
            if label.startswith("BOOK"):
                book = "Book " + label.split()[-1]
                continue
            if label == "APPENDIX":
                continue
            if label == "Uttarakánda":
                section = "Uttara Kanda · translator's summary"
            else:
                section = f"{book} · {label}"
            passages.extend(split_passages(
                body[heading.end():following.start() if following else None],
                f"{title} · {section}", section=section,
            ))
    else:
        passages = list(split_passages(body, title))
    if not passages:
        raise ValueError("This edition does not have readable text.")
    return passages


def uploaded_passages(filename, data):
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("This file exceeds the 20 MB upload limit.")
    if Path(filename).suffix.casefold() == ".pdf":
        pdf = PdfReader(BytesIO(data))
        if pdf.is_encrypted:
            raise ValueError("Upload an unlocked copy of this PDF.")
        if len(pdf.pages) > MAX_PDF_PAGES:
            raise ValueError("Split this PDF into files of 1,000 pages or fewer.")
        passages = []
        chars = 0
        for page_number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            chars += len(text)
            if chars > MAX_TEXT_CHARS:
                raise ValueError("Split this book into smaller files.")
            passages.extend(split_passages(text, f"{filename} · PDF page {page_number}"))
    else:
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            raise ValueError("Save this text file as UTF-8 and upload it again.") from None
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError("Split this book into smaller files.")
        passages = list(split_passages(text, filename))
    if not any(terms(passage.text) for passage in passages):
        raise ValueError("No readable text found. For a scanned PDF, upload an OCR or TXT copy.")
    return passages

