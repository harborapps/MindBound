#!/usr/bin/env python3
"""
Grow Mindbound's library to tens of thousands of books.

  1. catalog  – pull popular books (title, author, first-published year, ISBN-10)
                from the free Open Library Search API, by subject.
  2. submit   – send every book to the Claude Message Batches API (50% cheaper,
                no rate-limit babysitting). The model writes ONE great idea in
                at most 4 sentences, in its own words, or skips books it doesn't
                know well (so nothing is made up).
  3. collect  – download results, validate them, and write app/ideas.json,
                which the app loads automatically.

Usage:
  pip install anthropic requests
  export ANTHROPIC_API_KEY=sk-ant-...
  python pipeline/generate_ideas.py catalog --target 30000
  python pipeline/generate_ideas.py submit            # prints batch id(s)
  python pipeline/generate_ideas.py collect           # run again until all batches end

From a copy you own (for books the model doesn't know well enough and skips):
  pip install anthropic docling
  python pipeline/generate_ideas.py from-file book.pdf --title "..." --author "..." --year 1999 [--isbn 0123456789]
  Docling reads the PDF, EPUB, DOCX or HTML on your computer (scanned PDFs too, with OCR);
  only the extracted text goes to Claude, which writes one original idea, no quotations.
"""
import argparse, json, pathlib, re, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORK = ROOT / "pipeline" / "work"
CATALOG = WORK / "catalog.jsonl"
BATCHES = WORK / "batches.json"
OUT = ROOT / "app" / "ideas.json"

CATEGORIES = ["Habits", "Productivity", "Career", "Psychology", "Decisions", "Philosophy",
              "Strategy", "Relationships", "Leadership", "Business", "Money", "Learning",
              "Creativity", "Communication", "Mindset", "Health", "Science & History",
              "Memoir", "Classics"]

# Open Library subjects to sweep; broaden or narrow freely.
SUBJECTS = [
    "self-help", "personal_development", "success", "habits", "time_management", "productivity",
    "psychology", "social_psychology", "cognitive_psychology", "decision_making", "philosophy",
    "stoicism", "ethics", "happiness", "mindfulness", "buddhism", "spirituality",
    "business", "entrepreneurship", "management", "leadership", "marketing", "economics",
    "behavioral_economics", "personal_finance", "investing", "finance", "negotiation",
    "communication", "interpersonal_relations", "love", "marriage", "parenting", "friendship",
    "creativity", "writing", "design", "learning", "education", "memory", "study_skills",
    "health", "nutrition", "sleep", "exercise", "medicine", "neuroscience",
    "history", "world_history", "science", "physics", "biology", "evolution", "astronomy",
    "technology", "computers", "artificial_intelligence", "sociology", "anthropology",
    "political_science", "biography", "autobiography", "memoirs", "classics",
    "classic_literature", "fiction", "literary_fiction", "science_fiction", "dystopias",
    "poetry", "religion", "mythology", "sports", "art", "music", "travel", "nature", "environment",
]

SYSTEM = f"""You write entries for Mindbound, an app that gives readers one great idea from a book.
Return ONLY a JSON object, no prose:
{{"skip": false, "category": "<one of: {', '.join(CATEGORIES)}>", "idea": "<the idea>"}}

Rules for "idea":
- The single most valuable, memorable idea from the book, explained so a reader gets value without reading it.
- At most 4 sentences and about 80 words. Plain, warm, concrete language.
- Entirely in your own words. No quotations from the book, no famous lines.
- No spoilers beyond what's needed for a novel's central theme. Don't mention the app.

If you are not confident you know this specific book's actual content, return {{"skip": true}}.
Never invent content."""


def catalog(target: int, per_subject: int):
    import requests
    WORK.mkdir(parents=True, exist_ok=True)
    seen, rows = set(), []
    seed = json.loads((ROOT / "data" / "seed.json").read_text())
    seen |= {(b["t"] + "|" + b["a"]).lower() for b in seed}
    if CATALOG.exists():
        for line in CATALOG.read_text().splitlines():
            r = json.loads(line); rows.append(r); seen.add(r["key"])
    s = requests.Session()
    s.headers["User-Agent"] = "MindboundApp/1.0 (book idea catalog)"
    fields = "key,title,author_name,first_publish_year,isbn,edition_count,language"
    with CATALOG.open("a") as f:
        for subj in SUBJECTS:
            if len(rows) >= target: break
            page = 1
            got = 0
            while got < per_subject and len(rows) < target:
                url = "https://openlibrary.org/search.json"
                params = {"subject": subj, "sort": "editions", "fields": fields, "limit": 100, "page": page, "language": "eng"}
                try:
                    data = s.get(url, params=params, timeout=30).json()
                except Exception as e:
                    print("  retry", subj, page, e); time.sleep(5); continue
                docs = data.get("docs", [])
                if not docs: break
                for d in docs:
                    if not d.get("title") or not d.get("author_name") or not d.get("first_publish_year"): continue
                    if d.get("edition_count", 0) < 5: continue  # skip obscure titles
                    key = d["key"]
                    alt = (d["title"] + "|" + ", ".join(d["author_name"][:2])).lower()
                    if key in seen or alt in seen: continue
                    isbn10 = next((i for i in d.get("isbn", []) if len(i) == 10), None)
                    r = {"key": key, "t": d["title"], "a": " & ".join(d["author_name"][:2]),
                         "y": str(d["first_publish_year"]), "isbn": isbn10, "subject": subj}
                    f.write(json.dumps(r) + "\n"); rows.append(r); seen |= {key, alt}; got += 1
                page += 1
                time.sleep(0.4)  # be polite to Open Library
            print(f"{subj:28s} +{got:5d}  total {len(rows)}")
    print(f"Catalog: {len(rows)} books -> {CATALOG}")


def submit(model: str, chunk: int):
    import anthropic
    client = anthropic.Anthropic()
    books = [json.loads(l) for l in CATALOG.read_text().splitlines()]
    keys_file = OUT.with_suffix(".keys")
    done = set(keys_file.read_text().splitlines()) if keys_file.exists() else set()
    todo = [b for b in books if b["key"] not in done]
    state = json.loads(BATCHES.read_text()) if BATCHES.exists() else []
    submitted = {k for st in state for k in st.get("keys", [])}
    todo = [b for b in todo if b["key"] not in submitted]
    for i in range(0, len(todo), chunk):
        part = todo[i:i + chunk]
        reqs = [{
            "custom_id": re.sub(r"[^A-Za-z0-9_-]", "_", b["key"])[-64:],
            "params": {
                "model": model, "max_tokens": 300, "system": SYSTEM,
                "messages": [{"role": "user", "content": f'Book: "{b["t"]}" by {b["a"]} (first published {b["y"]}).'}],
            },
        } for b in part]
        batch = client.messages.batches.create(requests=reqs)
        state.append({"id": batch.id, "keys": [b["key"] for b in part], "status": "submitted"})
        BATCHES.write_text(json.dumps(state))
        print(f"Submitted batch {batch.id} with {len(part)} books")
    if not todo: print("Nothing new to submit.")


SENT = re.compile(r"(?<=[.!?])\s+")

def validate(idea: str):
    idea = re.sub(r"\s+", " ", (idea or "")).strip()
    if not idea or len(idea.split()) > 95: return None
    if len([s for s in SENT.split(idea) if s]) > 4: return None   # "less than 5 sentences"
    if re.search(r"[\"“”]", idea) and len(re.findall(r"[\"“”][^\"“”]{40,}[\"“”]", idea)): return None  # long quotes
    return idea


def parse_result(text: str):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m: return None
    try: obj = json.loads(m.group(0))
    except json.JSONDecodeError: return None
    if obj.get("skip"): return None
    idea = validate(obj.get("idea"))
    cat = obj.get("category") if obj.get("category") in CATEGORIES else None
    return (idea, cat) if idea and cat else None


def collect():
    import anthropic
    client = anthropic.Anthropic()
    books = {json.loads(l)["key"]: json.loads(l) for l in CATALOG.read_text().splitlines()}
    by_cid = {re.sub(r"[^A-Za-z0-9_-]", "_", k)[-64:]: k for k in books}
    out = json.loads(OUT.read_text()) if OUT.exists() else []
    keys_file = OUT.with_suffix(".keys")
    have = set(keys_file.read_text().splitlines()) if keys_file.exists() else set()
    state = json.loads(BATCHES.read_text())
    kept = skipped = 0
    for st in state:
        if st["status"] == "collected": continue
        b = client.messages.batches.retrieve(st["id"])
        if b.processing_status != "ended":
            print(f"{st['id']}: still {b.processing_status}"); continue
        for res in client.messages.batches.results(st["id"]):
            key = by_cid.get(res.custom_id)
            if not key or key in have: continue
            if res.result.type != "succeeded": skipped += 1; continue
            text = "".join(c.text for c in res.result.message.content if c.type == "text")
            parsed = parse_result(text)
            if not parsed: skipped += 1; continue
            idea, cat = parsed
            bk = books[key]
            row = {"t": bk["t"], "a": bk["a"], "y": bk["y"], "c": cat, "i": idea}
            if bk.get("isbn"): row["isbn"] = bk["isbn"]
            out.append(row); have.add(key); kept += 1
        st["status"] = "collected"
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    keys_file.write_text("\n".join(sorted(have)))
    BATCHES.write_text(json.dumps(state))
    print(f"Kept {kept}, skipped {skipped}. Library now {len(out)} books -> {OUT}")


# ---------- from a copy you own (Docling) ----------
FILE_SYSTEM = SYSTEM.replace(
    "If you are not confident you know this specific book's actual content, return {\"skip\": true}.\nNever invent content.",
    "You are given the book's text. Base the idea only on that text. If the text is too short or garbled to tell\n"
    "what the book is about, return {\"skip\": true}. Never invent content.")
MAX_CHARS = 500_000  # about 125k tokens; longer books are sampled evenly from start to end


def _epub_html_files(path: pathlib.Path, tmp: pathlib.Path) -> list[pathlib.Path]:
    """EPUB is a zip of XHTML chapters; return them in reading (spine) order."""
    import zipfile, xml.etree.ElementTree as ET
    z = zipfile.ZipFile(path)
    opf_path = ET.fromstring(z.read("META-INF/container.xml")).find(".//{*}rootfile").get("full-path")
    opf = ET.fromstring(z.read(opf_path))
    base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
    items = {i.get("id"): i.get("href") for i in opf.iter() if i.tag.endswith("item")}
    out = []
    for n, ref in enumerate(r for r in opf.iter() if r.tag.endswith("itemref")):
        href = items.get(ref.get("idref"))
        if not href or not href.lower().endswith((".xhtml", ".html", ".htm")):
            continue
        f = tmp / f"{n:04d}.html"
        f.write_bytes(z.read(base + href))
        out.append(f)
    return out


def book_text(path: pathlib.Path) -> str:
    """Plain text of a book file, read locally with Docling."""
    import tempfile
    from docling.document_converter import DocumentConverter
    conv = DocumentConverter()
    if path.suffix.lower() == ".epub":
        with tempfile.TemporaryDirectory() as d:
            parts = _epub_html_files(path, pathlib.Path(d))
            return "\n\n".join(conv.convert(str(f)).document.export_to_markdown() for f in parts)
    return conv.convert(str(path)).document.export_to_markdown()


def _sample(text: str, limit: int = MAX_CHARS) -> str:
    if len(text) <= limit:
        return text
    n = 20
    step, size = len(text) // n, limit // n
    return "\n[...]\n".join(text[i * step:i * step + size] for i in range(n))


def from_file(path: str, title: str, author: str, year: str, isbn: str | None, model: str, dry_run: bool):
    import anthropic, hashlib
    p = pathlib.Path(path)
    text = book_text(p)
    if len(text) < 2000:
        sys.exit(f"Only {len(text)} characters came out of {p.name}; is it the right file?")
    msg = anthropic.Anthropic().messages.create(
        model=model, max_tokens=400, system=FILE_SYSTEM,
        messages=[{"role": "user", "content": f'Book: "{title}" by {author} (first published {year}).\n\n<book_text>\n{_sample(text)}\n</book_text>'}])
    parsed = parse_result("".join(c.text for c in msg.content if c.type == "text"))
    if not parsed:
        sys.exit("Skipped: the model couldn't write a valid idea from this file (too short, unclear, or over 4 sentences).")
    idea, cat = parsed
    row = {"t": title, "a": author, "y": str(year), "c": cat, "i": idea}
    if isbn: row["isbn"] = isbn
    print(json.dumps(row, ensure_ascii=False, indent=1))
    if dry_run:
        return
    key = "file:" + hashlib.sha1(f"{title}|{author}".lower().encode()).hexdigest()[:16]
    keys_file = OUT.with_suffix(".keys")
    have = set(keys_file.read_text().splitlines()) if keys_file.exists() else set()
    if key in have:
        sys.exit("This book is already in app/ideas.json.")
    out = json.loads(OUT.read_text()) if OUT.exists() else []
    out.append(row); have.add(key)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    keys_file.write_text("\n".join(sorted(have)))
    print(f"Added. Library now {len(out)} books. Run python3 build.py to publish.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sp = p.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("catalog"); c.add_argument("--target", type=int, default=30000); c.add_argument("--per-subject", type=int, default=1500)
    s = sp.add_parser("submit"); s.add_argument("--model", default="claude-haiku-5-5"); s.add_argument("--chunk", type=int, default=10000)
    sp.add_parser("collect")
    f = sp.add_parser("from-file", help="write an idea from a book file you own (read locally with Docling)")
    f.add_argument("path"); f.add_argument("--title", required=True); f.add_argument("--author", required=True)
    f.add_argument("--year", required=True); f.add_argument("--isbn"); f.add_argument("--model", default="claude-sonnet-5-5")
    f.add_argument("--dry-run", action="store_true", help="print the idea without saving it")
    a = p.parse_args()
    {"catalog": lambda: catalog(a.target, a.per_subject),
     "submit": lambda: submit(a.model, a.chunk),
     "collect": collect,
     "from-file": lambda: from_file(a.path, a.title, a.author, a.year, a.isbn, a.model, a.dry_run)}[a.cmd]()
