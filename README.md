# The Enchanted Library

Search for a book by title, choose a default classic, or upload your own PDF or TXT. Project Gutenberg supplies the public editions. Pinecone stores and searches the passages. Gemini writes answers that cite the retrieved passages.

## Start on Windows

Double-click **Start-Library.cmd**, or run it in PowerShell from the repo folder.

```powershell
.\Start-Library.cmd
```

The launcher uses [uv](https://docs.astral.sh/uv/getting-started/installation/) to install the Python 3.12 environment and dependencies. Open the local URL printed by Streamlit.

## Add books and ask questions

1. Paste your [Pinecone API key](https://app.pinecone.io/) and [Gemini API key](https://aistudio.google.com/apikey) into the corresponding sidebar fields. You can also set `PINECONE_API_KEY` and `GEMINI_API_KEY` as environment variables.
2. Use **Index default books** to load all seven titles into Pinecone, or choose one under **Main book** and ask a question to index it on demand.
3. For another title, open **Find a book by name**, select a result from the live Project Gutenberg catalog, and click **Open edition**. The first question fetches and indexes the text. If no suitable edition is available, upload a copy or use **Open by title only** for an answer based on Gemini's general knowledge.
4. For a PDF or TXT, upload it and select it as **Main book**. To combine an upload with another book, use **Also use these books or uploads**. PDFs can be up to 20 MB and need selectable text. Run OCR on scans before uploading.
5. Open **Read the source passages** to check Gemini's citations. Gita sources include chapter labels, Ramayana sources include canto labels, and PDF sources include page numbers.

## Storage

The app creates the Pinecone document index `enchanted-library-books` on first use in AWS `us-east-1`. Set `PINECONE_INDEX_NAME` to use a different compatible index. Pinecone generates multilingual embeddings and runs both semantic and keyword searches. The app publishes a book's namespace for retrieval once the passage batches have been accepted and the completion marker is searchable. Later sessions using the same Pinecone project and index can reuse the public books directly.

Uploaded books use separate namespaces for each browser session. Pinecone receives and retains extracted passages from each upload you ask about. To remove the Pinecone copies from the current session, use **Manage indexed uploads → Delete indexed uploads**. Gemini receives the question, recent chat, selected book titles, and the passages retrieved to answer it.

## Default books

- [Bhagavad Gita](https://www.gutenberg.org/ebooks/2388), Edwin Arnold's English rendering. All 18 chapters are indexed. Arnold's edition does not give individual verse numbers.
- [Valmiki Ramayana](https://www.gutenberg.org/ebooks/24869), Ralph T. H. Griffith's translation of Books I–VI with a separate Uttara Kanda summary.
- [Pride and Prejudice](https://www.gutenberg.org/ebooks/1342), [Frankenstein](https://www.gutenberg.org/ebooks/84), [Little Women](https://www.gutenberg.org/ebooks/514), [Sense and Sensibility](https://www.gutenberg.org/ebooks/161), and [Crime and Punishment](https://www.gutenberg.org/ebooks/2554).

The current ingestion code is in `catalog.py`, `library.py`, and `pinecone_library.py`. The original `ingestion.ipynb` describes an earlier setup.
