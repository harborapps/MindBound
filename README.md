# Mindbound — great ideas from great books (Deepstash-style)

Every day Mindbound shows 1–2 great ideas, each from a different book, in at most 4 sentences, with the book's
title, author, year first published, and an Amazon affiliate link to buy it.

## Layout
- `app/template.html` – the whole app (one page: Today, Explore/search, Saved, Settings). Works offline after load; installable from the browser.
- `data/seed.json` – 128 hand-written seed books, built into the page.
- `build.py` – runs checks (fewer than 5 sentences, required fields) and writes `docs/index.html`.
- `pipeline/generate_ideas.py` – grows the library to tens of thousands of books (see below). Output `app/ideas.json` is loaded by the app automatically.

## 1. Set your affiliate tag
In `app/template.html`, set `CONFIG.AMAZON_TAG` to your Amazon Associates tracking ID (currently `728jbb27041-20`), then `python3 build.py`.
Books with an ISBN-10 link straight to the product page (`/dp/ISBN?tag=…`); others link to an Amazon book search with your tag.
Keep the disclosure line at the bottom of the page — the Associates program requires it.

## 2. Scale to tens of thousands of books
```bash
pip install anthropic requests
export ANTHROPIC_API_KEY=sk-ant-...
python pipeline/generate_ideas.py catalog --target 30000   # free Open Library metadata
python pipeline/generate_ideas.py submit                   # Claude Message Batches (half price)
python pipeline/generate_ideas.py collect                  # re-run until every batch has ended (usually < 24h)
python3 build.py                                           # copies ideas.json into docs/
```
The model skips any book it doesn't actually know, and the collector throws out anything over 4 sentences
or containing long quotations, so the library stays accurate and original. Spot-check a sample before launch.

### Books the model doesn't know
The batch step skips any book the model isn't sure about. For those, use a copy you own:
```bash
pip install anthropic docling
python pipeline/generate_ideas.py from-file book.pdf --title "..." --author "..." --year 1999 --dry-run
```
[Docling](https://github.com/docling-project/docling) reads the PDF, EPUB, DOCX or HTML on your own computer (scanned PDFs too, with OCR). Only the extracted text goes to Claude, which writes one idea in its own words with the same rules (4 sentences max, no quotations). Drop `--dry-run` to add it to `app/ideas.json`. The book file itself never goes in this repo.

## 3. Deploy
GitHub Pages serves the `docs/` folder on `main`: https://harborapps.github.io/MindBound/. Run `python3 build.py`, commit and push; `index.html` and `ideas.json` must sit side by side in `docs/`.
