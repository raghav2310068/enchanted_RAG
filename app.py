"""Streamlit entry point for The Enchanted Library."""

from collections import Counter
from hashlib import sha256
import os
from uuid import uuid4

import streamlit as st

st.set_page_config(page_title="The Enchanted Library", page_icon="📚")

try:
    from pinecone import PineconeError
except ModuleNotFoundError as error:
    if error.name != "pinecone":
        raise
    st.error("This Python environment is missing Pinecone.")
    st.write("From the project folder, run the launcher to install dependencies and start the app.")
    st.code(r".\Start-Library.cmd", language="powershell")
    st.stop()

from pypdf.errors import PyPdfError

from catalog import Edition, catalog_words, fetch_passages, search_titles
from gemini import GeminiError, Reply, answer_question, check_connection
from library import BOOKS, uploaded_passages
from pinecone_library import PineconeLibrary, pinecone_error, public_namespace


def library_for(key):
    fingerprint = sha256(key.encode()).hexdigest()
    if st.session_state.get("pinecone_fingerprint") != fingerprint:
        st.session_state.pinecone_library = PineconeLibrary(key)
        st.session_state.pinecone_fingerprint = fingerprint
    return st.session_state.pinecone_library


def public_book(database, edition):
    return database.book(
        public_namespace(edition.ebook), edition.title, lambda: fetch_passages(edition),
        has_chapters=edition.ebook == 2388,
    )


def default_edition(ebook):
    title, author = BOOKS[ebook]
    return Edition(ebook, title, author, "en")


def upload_book(database, identity, data):
    _, filename, fingerprint = identity
    namespace = f"upload-{st.session_state.upload_session}-{fingerprint[:32]}"
    tracks = st.session_state.upload_namespaces.setdefault(st.session_state.pinecone_fingerprint, {})

    def extract():
        passages = uploaded_passages(filename, data)
        tracks[namespace] = filename
        return passages

    book = database.book(namespace, filename, extract)
    tracks[namespace] = filename
    return book


def find_book():
    with st.form("book_lookup"):
        query = st.text_input("Book name", max_chars=160, placeholder="Title, or title and author")
        lookup = st.form_submit_button("Find book")
    if lookup and query.strip():
        st.session_state.book_query = query.strip()
        st.session_state.matches = []
        try:
            with st.spinner("Searching the Project Gutenberg API…"):
                st.session_state.matches = search_titles(query)
        except ValueError as error:
            st.session_state.matches = None
            st.warning(str(error))
    if "book_query" not in st.session_state:
        return
    query = st.session_state.book_query
    matches = st.session_state.matches
    if matches:
        choices = {edition.ebook: edition for edition in matches}
        ebook = st.selectbox(
            "Project Gutenberg editions", list(choices), format_func=lambda item: choices[item].label,
            key=f"matches-{query}",
        )
        if st.button("Open edition"):
            edition = choices[ebook]
            if ebook in BOOKS:
                st.session_state.primary_book = ebook
            else:
                identity = ("edition", ebook)
                st.session_state.remote_editions[identity] = edition
                st.session_state.primary_book = identity
    elif matches is not None:
        st.caption("No downloadable edition matched. Try a shorter title or upload a copy.")
    if st.button("Open by title only", help="Use Gemini's general knowledge without an edition to cite."):
        identity = ("title", catalog_words(query) or query.casefold())
        st.session_state.named_books[identity] = query
        st.session_state.primary_book = identity


def render_message(message):
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.text(message["text"])
        else:
            st.markdown(message["text"])
        sources = message.get("sources", [])
        if sources:
            cited = message.get("cited", [])
            with st.expander("Read the source passages", expanded=message.get("show_sources", False)):
                ordered_ids = cited + [i for i in range(1, len(sources) + 1) if i not in cited]
                for number in ordered_ids:
                    passage = sources[number - 1]
                    st.caption(f"[{number}] {passage.location}")
                    st.text(passage.text)


def manage_uploads(db_key):
    if not db_key:
        return
    fingerprint = sha256(db_key.encode()).hexdigest()
    uploaded_spaces = st.session_state.upload_namespaces.get(fingerprint, {})
    with st.sidebar:
        if st.session_state.pop("uploads_deleted", False):
            st.success("Pinecone accepted the upload deletion.")
        if not uploaded_spaces:
            return
        with st.expander("Manage indexed uploads"):
            st.write("Delete the Pinecone copies of uploads indexed by this browser session.")
            if not st.button("Delete indexed uploads"):
                return
            try:
                database = library_for(db_key)
                for namespace in list(uploaded_spaces):
                    database.forget_upload(namespace)
                    del uploaded_spaces[namespace]
                for key in list(st.session_state.reading_chats):
                    if any(isinstance(item, tuple) and item[0] == "upload" for item in (key[0], *key[1])):
                        del st.session_state.reading_chats[key]
                st.session_state.uploads_deleted = True
                st.rerun()
            except PineconeError as error:
                st.warning(pinecone_error(error))
            except ValueError as error:
                st.warning(str(error))


for state in ("remote_editions", "named_books", "reading_chats", "upload_namespaces"):
    st.session_state.setdefault(state, {})
st.session_state.setdefault("upload_session", uuid4().hex)

st.title("The Enchanted Library")
st.write("Explore a book by title, upload your own edition, or ask across several books.")

with st.sidebar:
    st.header("Your library")
    with st.expander("Find a book by name"):
        find_book()

    files = st.file_uploader(
        "Upload books", type=["pdf", "txt"], accept_multiple_files=True,
        help="When you ask about an upload, its passages are stored in your Pinecone project.",
    )
    uploads = {}
    for file in files:
        data = file.getvalue()
        digest = sha256(file.name.encode("utf-8") + b"\0" + data).hexdigest()
        uploads[("upload", file.name, digest)] = data

    titles = {book_id: title for book_id, (title, _) in BOOKS.items()}
    labels = titles.copy()
    for identity, edition in st.session_state.remote_editions.items():
        titles[identity] = edition.title
        labels[identity] = edition.label
    for identity, title in st.session_state.named_books.items():
        titles[identity] = title
        labels[identity] = f"{title} · title only"
    for identity in uploads:
        titles[identity] = identity[1]
        labels[identity] = identity[1]
    label_counts = Counter(labels.values())
    for identity in uploads.keys() & labels.keys():
        if label_counts[labels[identity]] > 1:
            # Keep uploads with the same filename separately selectable.
            labels[identity] = f"{titles[identity]} · {identity[2][:6]}"

    if st.session_state.get("primary_book") not in labels:
        st.session_state.primary_book = 2388
    primary = st.selectbox("Main book", list(labels), format_func=labels.__getitem__, key="primary_book")
    additional = [identity for identity in labels if identity != primary]
    st.session_state.extra_books = [
        identity for identity in st.session_state.get("extra_books", []) if identity in additional
    ]
    extras = st.multiselect(
        "Also use these books or uploads", additional, format_func=labels.__getitem__,
        key="extra_books", max_selections=5,
    )
    if isinstance(primary, int):
        st.caption(BOOKS[primary][1])
        st.markdown(f"[Read this edition](https://www.gutenberg.org/ebooks/{primary})")
    elif primary in st.session_state.remote_editions:
        st.markdown(f"[Read this edition]({st.session_state.remote_editions[primary].url})")

    entered_pinecone = st.text_input("Pinecone API key", type="password", autocomplete="off")
    db_key = entered_pinecone.strip() or os.getenv("PINECONE_API_KEY", "").strip()
    if not db_key:
        st.markdown("[Get a Pinecone API key](https://app.pinecone.io/)")
    elif st.button("Index default books"):
        try:
            database = library_for(db_key)
            for ebook in BOOKS:
                with st.spinner(f"Indexing {BOOKS[ebook][0]} in Pinecone…"):
                    public_book(database, default_edition(ebook))
            st.success(f"All {len(BOOKS)} default books are searchable in Pinecone.")
        except PineconeError as error:
            st.warning(pinecone_error(error))
        except ValueError as error:
            st.warning(str(error))

    entered_key = st.text_input("Gemini API key", type="password", autocomplete="off")
    api_key = entered_key.strip() or os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
    if api_key:
        st.caption("Gemini receives your question, recent chat, and matching excerpts from the selected sources.")
        if st.button("Test Gemini connection"):
            try:
                with st.spinner("Checking Gemini…"):
                    check_connection(api_key)
                st.success("Gemini responded successfully.")
            except GeminiError as error:
                st.error(str(error))
    else:
        st.caption("Add a key from Google AI Studio for written answers. A Pinecone key enables passage search.")
        st.markdown("[Get a Gemini API key](https://aistudio.google.com/apikey)")
    clear_chat = st.button("Clear this chat")

selection = (primary, *extras)
chat_key = primary, frozenset(extras)
chats = st.session_state.reading_chats
for key in list(chats):
    if key[0] not in labels or not key[1].issubset(labels):
        del chats[key]
if clear_chat:
    chats.pop(chat_key, None)
history = chats.setdefault(chat_key, [])

st.subheader(titles[primary])
if extras:
    st.caption("Also using " + ", ".join(titles[identity] for identity in extras))
grounded = [identity for identity in selection if identity not in st.session_state.named_books]
if not grounded:
    st.info("Title-only chat uses Gemini's general knowledge. Add a book edition or upload for source citations.")
elif not db_key:
    st.info("Add your Pinecone API key to fetch and index the selected books.")
elif not api_key:
    st.info("Add your Gemini API key for written answers. Pinecone passage search is available.")

if not history and primary == 2388:
    st.caption("Try “Krishna Chapter 2 mein karma aur phal ke baare mein kya kehte hain?”")
elif not history and primary == 24869:
    st.caption("Try “What did Kaikeyi ask Dasharatha to promise?”")
for message in history:
    render_message(message)

question = st.chat_input("Ask about the selected books", max_chars=1200, disabled=bool(grounded and not db_key))
if question and question.strip():
    question = question.strip()
    user_message = {"role": "user", "text": question}
    render_message(user_message)
    try:
        active_indexes = []
        if grounded:
            with st.spinner("Checking the selected books in Pinecone and indexing any new ones…"):
                database = library_for(db_key)
                for identity in grounded:
                    if isinstance(identity, int):
                        active_indexes.append(public_book(database, default_edition(identity)))
                    elif identity in uploads:
                        active_indexes.append(upload_book(database, identity, uploads[identity]))
                    else:
                        active_indexes.append(public_book(database, st.session_state.remote_editions[identity]))
        with st.spinner("Searching passages and preparing your answer…" if grounded else "Preparing your answer…"):
            reply = answer_question(question, history, [titles[identity] for identity in selection], active_indexes, api_key)
    except PineconeError as error:
        reply = Reply(pinecone_error(error))
    except ValueError as error:
        reply = Reply(str(error))
    except (PyPdfError, OSError, RecursionError):
        reply = Reply("This PDF could not be read. Try another copy or a TXT file.")
    message = {
        "role": "assistant", "text": reply.text, "sources": reply.sources,
        "show_sources": reply.show_sources, "cited": reply.cited,
    }
    history.extend((user_message, message))
    render_message(message)

manage_uploads(db_key)
