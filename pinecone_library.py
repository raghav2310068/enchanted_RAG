"""Persist book passages and retrieve evidence from Pinecone document namespaces."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice, zip_longest
from time import monotonic, sleep
import json
import os
import re

from pinecone import ConflictError, NotFoundError, Pinecone, SchemaBuilder

from library import FOLLOW_UP, ROMAN_CHAPTERS, Passage, terms


DEFAULT_INDEX = "enchanted-library-books"
MODEL = "multilingual-e5-large"
PUBLIC_PREFIX = "gutenberg-v1"
MARKER_ID = "book-manifest"
MARKER_TEXT = "library ingestion complete"
PASSAGE_FIELDS = ["body", "location", "section", "chapter"]


def pinecone_error(error):
    status = getattr(error, "status", None) or getattr(error, "status_code", None)
    if status in (401, 403):
        return "Pinecone denied access. Check the API key and its project permissions."
    if status in (402, 429):
        return "Pinecone reached a plan or rate limit. Check Pinecone usage or try again in a moment."
    return "Pinecone could not complete the operation. Check the index and try again."


def chapter_numbers(question):
    numbers = {int(value) for value in re.findall(r"\b(\d{1,2})(?=\s*:)", question)}
    for value in re.findall(r"\bchapter\s+(\d{1,2}|[ivx]+)\b", question, re.I):
        value = value.upper()
        if value.isdigit():
            numbers.add(int(value))
        elif value in ROMAN_CHAPTERS:
            numbers.add(ROMAN_CHAPTERS.index(value) + 1)
    return sorted(numbers)


class PineconeLibrary:
    def __init__(self, api_key, name=None):
        self.name = name or os.getenv("PINECONE_INDEX_NAME", "").strip() or DEFAULT_INDEX
        self.client = Pinecone(api_key=api_key)
        self._index = None
        self._books = {}

    def connect(self):
        if self._index is not None:
            return self._index
        try:
            description = self.client.indexes.describe(self.name)
        except NotFoundError:
            schema = SchemaBuilder().add_string_field(
                "body", full_text_search={}, embed={"model": MODEL},
            ).build()
            try:
                description = self.client.indexes.create(
                    name=self.name, schema=schema,
                    deployment={"deployment_type": "managed", "cloud": "aws", "region": "us-east-1"},
                    timeout=90,
                )
            except ConflictError:
                description = self.client.indexes.describe(self.name)
        if not description.status.ready or not description.host:
            raise ValueError("The Pinecone index is still starting. Retry in a moment.")
        schema = description.schema
        body = schema.fields.get("body") if schema else None
        if body is None or getattr(body, "embed", None) is None or body.full_text_search is None:
            raise ValueError("The configured Pinecone index needs a body field with embedding and full-text search. Choose a new index name.")
        self._index = self.client.index(host=description.host)
        return self._index

    def book(self, namespace, title, load_passages, *, has_chapters=False):
        cached = self._books.get(namespace)
        if cached is not None:
            return cached
        documents = self.connect().documents
        current = self._fetch(
            documents, namespace, [MARKER_ID], ["revision", "passage_count", "source_lsn"],
        ).get(MARKER_ID)
        if current is None:
            passages = load_passages()
            if not passages:
                raise ValueError("This book has no readable passages.")
            revision = sha256(json.dumps(
                [(p.text, p.location, p.section, p.chapter) for p in passages],
                ensure_ascii=False, separators=(",", ":"),
            ).encode()).hexdigest()[:24]
            count = len(passages)
            latest_lsn = 0
            resuming = bool(self._fetch(documents, namespace, [f"{revision}-0"], ["record_type"]))
            for offset in range(0, count, 64):
                batch = [
                    {
                        "_id": f"{revision}-{ordinal}",
                        "body": passage.text,
                        "location": passage.location,
                        "section": passage.section,
                        "chapter": passage.chapter or 0,
                        "record_type": "passage",
                        "revision": revision,
                    }
                    for ordinal, passage in enumerate(passages[offset:offset + 64], offset)
                ]
                if resuming:
                    existing = self._fetch(documents, namespace, [item["_id"] for item in batch], ["record_type"])
                    batch = [item for item in batch if item["_id"] not in existing]
                if not batch:
                    continue
                result = documents.upsert(namespace=namespace, documents=batch, timeout=45)
                if result.upserted_count != len(batch):
                    raise ValueError("Pinecone accepted only part of this book. Retry to finish indexing it.")
                if result.response_info and result.response_info.lsn_committed is not None:
                    latest_lsn = max(latest_lsn, result.response_info.lsn_committed)
            marker = documents.upsert(namespace=namespace, documents=[{
                "_id": MARKER_ID, "body": MARKER_TEXT, "record_type": "manifest",
                "revision": revision, "passage_count": count, "source_lsn": str(latest_lsn),
            }], timeout=30)
            if marker.upserted_count != 1:
                raise ValueError("Pinecone did not finish indexing this book. Retry to complete it.")
        else:
            revision = current.get("revision")
            count = int(current.get("passage_count", 0))
            latest_lsn = int(current.get("source_lsn", "0"))
            if not revision or not count:
                raise ValueError("Pinecone returned incomplete information for this book.")
        self._wait_until_searchable(documents, namespace, revision, latest_lsn)
        book = PineconeBook(documents, namespace, title, revision, count, has_chapters)
        self._books[namespace] = book
        return book

    def forget_upload(self, namespace):
        documents = self.connect().documents
        try:
            documents.delete(namespace=namespace, delete_all=True, timeout=20)
        except NotFoundError:
            pass
        self._books.pop(namespace, None)

    @staticmethod
    def _fetch(documents, namespace, ids, fields):
        try:
            return documents.fetch(namespace=namespace, ids=ids, include_fields=fields, timeout=15).documents
        except NotFoundError:
            return {}

    @staticmethod
    def _wait_until_searchable(documents, namespace, revision, latest_lsn):
        deadline = monotonic() + 18
        while True:
            try:
                result = documents.search(
                    namespace=namespace, top_k=1,
                    score_by=[{"type": "text", "fields": ["body"], "query": MARKER_TEXT}],
                    filter={"record_type": {"$eq": "manifest"}, "revision": {"$eq": revision}},
                    include_fields=["record_type"], timeout=10,
                )
            except NotFoundError:
                result = None
            if result and result.matches:
                reconciled = result.response_info.lsn_reconciled if result.response_info else None
                if reconciled is None or reconciled >= latest_lsn:
                    return
            if monotonic() >= deadline:
                raise ValueError("Pinecone is still making the book searchable. Try again in a moment.")
            sleep(1)


@dataclass
class PineconeBook:
    documents: object
    namespace: str
    title: str
    revision: str
    count: int
    has_chapters: bool

    def search(self, question, previous_question="", limit=4):
        queries = [question]
        if previous_question and (FOLLOW_UP.search(question) or not terms(question)):
            queries.append(f"{previous_question} {question}")
        return self.retrieve(queries, limit=limit)

    def retrieve(self, queries, *, limit=10, overview=False):
        filters = {"record_type": {"$eq": "passage"}, "revision": {"$eq": self.revision}}
        chapters = chapter_numbers(queries[0]) if self.has_chapters else []
        if chapters:
            filters["chapter"] = {"$in": chapters}

        unique = list(dict.fromkeys(query.strip() for query in queries if query.strip()))
        lexical = " ".join(dict.fromkeys(word for query in unique[:4] for word in terms(query)))[:850]
        scores = defaultdict(float)
        matches = {}
        modes = [("embed", query[:1100]) for query in unique[:3]]
        if lexical:
            modes.append(("text", lexical))
        def run_search(mode_and_query):
            mode, query = mode_and_query
            return self.documents.search(
                namespace=self.namespace, top_k=min(35, limit * 2),
                score_by=[{"type": mode, "fields": ["body"], "query": query}],
                include_fields=PASSAGE_FIELDS, filter=filters, timeout=20,
            )

        # Keep merge order stable while overlapping the independent network requests.
        with ThreadPoolExecutor(max_workers=4) as executor:
            responses = list(executor.map(run_search, modes))
        for response in responses:
            for rank, record in enumerate(response.matches):
                scores[record.id] += 1 / (10 + rank)
                matches[record.id] = record

        ranked = [matches[identity] for identity in sorted(scores, key=scores.get, reverse=True)]
        if overview and not chapters:
            count = min(self.count, max(1, limit // 2))
            ids = [
                f"{self.revision}-{round(i * (self.count - 1) / max(1, count - 1))}"
                for i in range(count)
            ]
            sample = self.documents.fetch(
                namespace=self.namespace, ids=ids, include_fields=PASSAGE_FIELDS, timeout=15,
            ).documents
            ranked = [record for pair in zip_longest(ranked, (sample[i] for i in ids if i in sample))
                      for record in pair if record is not None]

        deduped = {record.id: record for record in ranked}
        return [
            Passage(record.get("body"), record.get("location"), record.get("section", ""), record.get("chapter") or None)
            for record in islice(deduped.values(), limit)
        ]


def public_namespace(ebook):
    return f"{PUBLIC_PREFIX}-{ebook}"
