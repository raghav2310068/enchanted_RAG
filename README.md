# The Enchanted Library

Ask a question about a book and see the passages behind the answer. Start with the Bhagavad Gita or the Valmiki Ramayana, look up a classic by title, or upload your own PDF or text file. You can also ask across several books in the same chat.

> What does Krishna say about work and its rewards in Chapter 2?
>
> What did Kaikeyi ask Dasharatha to promise?

## Get started on Windows

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Double-click **Start-Library.cmd**, or run the command below from the project folder. The launcher sets up Python 3.12 and prints the local app URL.

   ```powershell
   .\Start-Library.cmd
   ```

3. Open the app and paste your [Pinecone API key](https://app.pinecone.io/) and [Gemini API key](https://aistudio.google.com/apikey) into the sidebar. Use **Test Gemini connection** to check the Gemini key.
4. Choose a **Main book** and ask a question. The first question for a new book can take longer while Pinecone indexes it. Use **Index default books** to do that work before you start chatting.

You can also provide the keys through the `PINECONE_API_KEY` and `GEMINI_API_KEY` environment variables.

## Choose what to read

| If you want to… | Use this in the app |
| --- | --- |
| Ask about a default book | Choose it under **Main book**. |
| Find a book by title | Open **Find a book by name**, pick a Project Gutenberg result, and click **Open edition**. |
| Read your own copy | Upload a PDF or TXT and choose it as your **Main book**. PDFs can be up to 20 MB and need selectable text. Run OCR on scanned pages first. |
| Compare books or editions | Choose a **Main book**, then add the others under **Also use these books or uploads**. |
| Ask about a title whose text you can't find | Use **Open by title only**. The app labels these answers as based on Gemini's general knowledge. |

Open **Read the source passages** under a response to read the excerpts yourself. Gita citations include chapter numbers, Ramayana citations include canto labels where available, and PDF citations include page numbers.

## Default library

- [Bhagavad Gita](https://www.gutenberg.org/ebooks/2388), Edwin Arnold's English rendering of all 18 chapters. This edition gives chapter headings but omits individual verse numbers.
- [Valmiki Ramayana](https://www.gutenberg.org/ebooks/24869), Ralph T. H. Griffith's translation of Books I–VI, with a separate Uttara Kanda summary.
- [Pride and Prejudice](https://www.gutenberg.org/ebooks/1342), [Frankenstein](https://www.gutenberg.org/ebooks/84), [Little Women](https://www.gutenberg.org/ebooks/514), [Sense and Sensibility](https://www.gutenberg.org/ebooks/161), and [Crime and Punishment](https://www.gutenberg.org/ebooks/2554).

## How it works

On first use, the app downloads the selected public edition from Project Gutenberg, splits it into passages, and stores those passages in Pinecone. For each question, Pinecone searches by meaning and keywords. Gemini uses the matching passages to write an answer with numbered citations. Public books can be reused across sessions with the same Pinecone project and index.

The app creates the `enchanted-library-books` index in AWS `us-east-1` on first use. Set `PINECONE_INDEX_NAME` if you want to use another compatible index.

**Uploaded books.** Pinecone stores the extracted passages in a separate namespace for each browser session. To remove copies indexed in your current session, open **Manage indexed uploads** and click **Delete indexed uploads**. Gemini receives your question, recent chat, selected book titles, and the excerpts retrieved for the answer.
