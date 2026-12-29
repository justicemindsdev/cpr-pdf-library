#!/usr/bin/env python3
"""Reads the words of the Civil Procedure Rules pages: splits a page into rules and paragraphs, keeps them as text, compares two captures.
No model. Fetches nothing and prints nothing: capture and PDF printing are in build.py, which runs on GitHub only.
  rules_text.py baseline <page_folder> <manifest.csv>   text snapshot of an earlier capture (starts the changes register)"""
import csv, datetime as dt, hashlib, html, json, os, re, sys, urllib.parse as up
from collections import Counter
from pathlib import Path
from bs4 import BeautifulSoup, NavigableString, Tag

ROOT = Path(__file__).resolve().parent
BASE = "https://www.justice.gov.uk/courts/procedure-rules/civil"
LIVE = os.environ.get("LIVE", "https://justicemindsdev.github.io/cpr-pdf-library/")
TODAY = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
BLOCK = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "dt", "dd", "pre", "blockquote", "caption"}
IN = re.compile(r"^/courts/procedure-rules/civil/(rules|protocol|glossary|sched_rsc|sched_ccr)(/|$)")
squash = lambda s: " ".join(s.replace("\u00a0", " ").replace("\u200b", "").split())
bare = lambda s: re.sub(r"[^a-z0-9£]", "", s.lower())


def clean(u):
    p = up.urlsplit(up.urljoin(BASE + "/", u)); path = re.sub(r"/+", "/", p.path).rstrip("/")
    return f"https://www.justice.gov.uk{path}" if p.netloc.endswith("justice.gov.uk") and IN.match(path) else None


def slug(url):
    s = url.split("/civil/", 1)[1]
    s = re.sub(r"[^a-z0-9_.-]+", "-", s.removeprefix("rules/").replace("/", "--").lower())
    return s if len(s) <= 80 else f"{s[:70].rstrip('-')}-{hashlib.sha256(s.encode()).hexdigest()[:8]}"


def body_of(soup):
    a = soup.find(id="main-page-content") or soup.find("main") or soup
    return a.select(".rich-text") or a.select(".govspeak")


def blocks(node):
    """Every piece of text in order, none dropped: block elements, plus any loose text beside them."""
    for c in node.children:
        if isinstance(c, NavigableString):
            if type(c) is NavigableString and squash(str(c)): yield "text", squash(str(c)), node, False
        elif isinstance(c, Tag):
            if c.name in ("script", "style", "noscript"): continue
            if c.name in BLOCK and not (c.name in ("li", "blockquote") and c.find(["p", "ul", "ol", "table"])):
                t = squash(c.get_text(" " if c.name == "tr" else ""))
                first = next((x for x in c.descendants if isinstance(x, NavigableString) and squash(str(x))), None)
                if t: yield c.name, t, c, bool(first and first.find_parent(["strong", "b"]))
            elif c.find(list(BLOCK)): yield from blocks(c)
            elif squash(c.get_text("")): yield "text", squash(c.get_text("")), c, bool(c.name in ("strong", "b"))


MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"


def mark_notes(parts):
    """A raised footnote number is not part of the word before it: "Act 1990" with note 2 reads "Act 1990[2]", never "19902"."""
    for b in parts:
        for x in b.select('sup, a[href*="#"]'):
            t = x.get_text().strip(); before = x.find_previous(string=True)
            if re.fullmatch(r"\d{1,3}", t) and (x.find("a") or x.name == "a" or re.search(r"\b(1[89]|20)\d\d$", str(before or "").rstrip())):
                if re.search(r"[\w.,;:)’”'\"]\s*$", str(before or "")): x.replace_with(f"[{t}]")


def parse(url, page, short="", page_name=""):
    soup = BeautifulSoup(page, "lxml")
    title = squash((soup.find("h1") or soup.title).get_text(" ")); parts = body_of(soup)
    m = re.search(r"Updated:\s*(?:\w+,\s*)?(\d{1,2} \w+ \d{4})", soup.get_text(" ")); updated = m.group(1) if m else ""
    for b in parts:
        for a in b.select("a.to-the-top"): a.decompose()
        for x in b.select("br"): x.insert_after(" ")
        for x in b.select("script,style,noscript,svg,img,iframe,form"): x.decompose()
    clean_html = "".join(str(b) for b in parts); mark_notes(parts)   # the PDF keeps the raised number, as the official page shows it
    part = re.match(r"PART\s+(\d+[A-Z]?)", title, re.I); pd = re.match(r"PRACTICE DIRECTION\s+(?:–\s*)?(\d+[A-Z]*)", title, re.I)
    topic = re.match(r"PRACTICE DIRECTION\s+[–-]\s+(.+)", title, re.I)
    short = short or (f"PD {topic.group(1).title()}" if topic and not pd else "")
    short = f"CPR Part {part.group(1).upper()}" if part else f"PD {pd.group(1).upper()}" if pd else short or (title if title.startswith("CPR –") else re.split(r"\s+[–-]\s+", title)[0])
    secs, head, cur, hid = [], "", None, ""
    seen_words = Counter()

    def new(ref, label, anchor):
        s = dict(ref=ref, label=label, heading=head, anchor=anchor, words=[]); secs.append(s); return s
    for b in parts:
        for name, text, el, bold in blocks(b):
            ids = [x.get("id") or x.get("name") for x in ([el] + el.find_all(True)) if x.get("id") or (x.name == "a" and x.get("name"))] if name != "text" else []
            num = None
            if part:
                m = re.match(rf"({re.escape(part.group(1))}(?:\.\d+[A-Z]{{0,2}})?)(\.[\s—–-]|\.?$|(?=[\s(]))", text, re.I)
                dotted = m and "." in m.group(1)
                if m and name not in ("tr", "li") and (bold or name[0] == "h" or (dotted and m.group(2).startswith("."))) and (dotted or bold): num = m.group(1)
            else:
                m = re.match(rf"(\d{{1,3}}[A-Z]{{0,2}}(?:\.\d{{1,3}}[A-Z]{{0,2}})*)\.?(?=[\s(]|$)(?!\s+{MONTH})", text)
                if m and name in ("p", "text", "h2", "h3", "h4", "h5") and (bold or "." in m.group(0)): num = m.group(1)
            if name[0] == "h" and name[1:].isdigit() and not num:
                head, hid = text, (ids[0] if ids else ""); cur = new(f"{short}, {head}", "", hid)
            elif num:
                ref = f"CPR {num}" if part else f"{short} para {num}"
                same_head = cur is not None and not cur["label"] and cur["heading"] == head and len(cur["words"]) == 1 and cur["words"][0] == head
                if same_head: secs.pop()
                cur = new(ref, num, (ids[0] if ids else "") or (hid if same_head else ""))
                if same_head: cur["words"].append(head)
            elif cur is None: cur = new(f"{short}, opening text", "", "")
            cur["words"].append(text)
    for s in secs: s["words"] = "\n".join(s["words"])
    out = settle(secs)
    return dict(url=url, slug=page_name or slug(url), title=title, short=short, updated=updated, sections=out,
                sha=hashlib.sha256("\n".join(s["ref"] + s["words"] for s in out).encode()).hexdigest()), clean_html


PLACE = re.compile(r"(annex|appendix|schedule|section|part|table|form|chapter)\b", re.I)


def settle(secs):
    """One name for one place. A number used twice on a page is named by the annex or heading it sits under; a count is the last resort,
    because a count moves when a paragraph is added and the place does not."""
    place = ""; ref = []
    for s in secs:
        if PLACE.match(s["heading"]): place = s["heading"]
        name = s.get("name") or re.sub(r" \[\d+\]$", "", s["ref"]); s["name"] = name
        own = re.match(re.escape(s["label"]) + r"\.?\s?(\(\w{1,4}\))", s["words"]) if s["label"] else None
        ref.append((name, place, s["heading"], own.group(1) if own else ""))
    cut = lambda t: t if len(t) <= 70 else t[:70].rsplit(" ", 1)[0]
    n = Counter(r[0] for r in ref); out = [r[0] for r in ref]
    c = Counter(out); out = [o + r[3] if c[o] > 1 else o for r, o in zip(ref, out)]; own = out[:]
    for how in (lambda r: r[1], lambda r: r[2], lambda r: f"{r[1]}, {r[2]}" if r[1] and r[2] and r[1] != r[2] else ""):
        c = Counter(out)
        out = [f"{b} (under {cut(how(r))})" if n[r[0]] > 1 and c[o] > 1 and how(r) and how(r) not in b else o for r, o, b in zip(ref, out, own)]
    seen = Counter()
    for s, o in zip(secs, out):
        seen[o] += 1; s["ref"] = o + (f" [{seen[o]}]" if seen[o] > 1 else "")
    return secs


def in_order(cuts):
    """Subsections run in order (1, 1ZA, 1A, 1B, 2). A cross-reference that happens to start a line breaks the order: keep the longest run that is in order."""
    k = [(int(re.match(r"\d+", c.group(1)).group()), re.sub(r"^\d+", "", c.group(1)).replace("Z", "!")) for c in cuts]; best = []
    for i in range(len(k)): best.append(max((best[j] for j in range(i) if k[j] < k[i]), key=len, default=[]) + [i])
    return [cuts[i] for i in max(best, key=len, default=[])]


def parse_act(url, short, name, text):
    """A section of an Act, read from the official PDF's text and split at its own subsection numbers."""
    text = re.split(r"\n\s*(?:Textual Amendments|Commencement Information|Modifications etc|Marginal Citations|Subordinate Legislation|Extent Information|Changes to legislation:)", text)[0]; secs = []
    cuts = list(re.finditer(r"(?m)^\s*(?:\d+[A-Z]*\s+)?(?:\[?F\d+\s*)?\[?(?:F\d+)?\((\d+[A-Z]{0,2})\)", text)); cuts = in_order(cuts)
    if not cuts: secs = [dict(ref=short, label="", heading="", anchor="", words=text)]
    else:
        secs.append(dict(ref=f"{short}, heading", label="", heading="", anchor="", words=text[:cuts[0].start()])); num = url.rsplit("/", 1)[1]
        for m, e in zip(cuts, [c.start() for c in cuts[1:]] + [len(text)]):
            secs.append(dict(ref=f"{short}({m.group(1)})", label=f"({m.group(1)})", heading="", anchor=f"section-{num}-{m.group(1)}", words=text[m.start():e]))
    n = Counter(); out = []
    for s in secs:
        s["words"] = "\n".join(x for x in (squash(l) for l in s["words"].split("\n")) if x)
        if not s["words"]: continue
        n[s["ref"]] += 1; s["ref"] += f" [{n[s['ref']]}]" if n[s["ref"]] > 1 else ""; out.append(s)
    return dict(url=url, slug=name, title=short, short=short, updated="", sections=out, kind="act",
                sha=hashlib.sha256("\n".join(s["ref"] + s["words"] for s in out).encode()).hexdigest())


def link(d, s):
    if s["anchor"]: return f"{d['url']}#{up.quote(s['anchor'])}"
    w = s["words"].split("\n")[0].split()
    return f"{d['url']}#:~:text={up.quote(' '.join(w[:8]), safe='').replace('-', '%2D')}"


def nice(iso): return dt.date.fromisoformat(iso).strftime("%-d %B %Y")


def held():
    out = {p.stem: json.loads(p.read_text()) for p in sorted((ROOT / "text").glob("*.json"))}
    for d in out.values():
        if d.get("kind") != "act": settle(d["sections"])
    return out


def save(d): (ROOT / "text").mkdir(exist_ok=True); (ROOT / "text" / f"{d['slug']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1))


CH = ["DATE FOUND", "DOCUMENT", "REF", "CHANGE", "OLD WORDS", "NEW WORDS", "OFFICIAL LINK", "PDF LINK", "COMPARED WITH CAPTURE OF", "OFFICIAL PAGE UPDATED"]


def append(name, head, rows):
    f = ROOT / name; new = not f.exists()
    with open(f, "a", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        if new: w.writerow(head)
        w.writerows(rows)


def pdf_link(d, s): return f"{LIVE}pdf/{d['slug']}.pdf#page={s.get('page') or 1}"


def compare(old, new):
    key = lambda s: re.sub(r"[\[\]]", "", s["ref"])   # a bracketed footnote number is not a new name
    o = {key(s): s for s in old["sections"]}; n = {key(s): s for s in new["sections"]}; rows = []
    was = old["captured"]
    for r, s in n.items():
        if r not in o: rows.append([TODAY, new["title"], s["ref"], "ADDED", "", s["words"], link(new, s), pdf_link(new, s), was, new["updated"]])
        elif bare(o[r]["words"]) != bare(s["words"]): rows.append([TODAY, new["title"], s["ref"], "CHANGED", o[r]["words"], s["words"], link(new, s), pdf_link(new, s), was, new["updated"]])
    for r, s in o.items():
        if r not in n: rows.append([TODAY, new["title"], s["ref"], "REMOVED", s["words"], "", new["url"], f"{LIVE}pdf/{new['slug']}.pdf", was, new["updated"]])
    return rows


def baseline(raw, manifest):
    man = {r["slug"]: r for r in csv.DictReader(open(manifest, encoding="utf-8"))}; n = 0
    for f in sorted(Path(raw).glob("*.html")):
        r = man.get(f.stem); u = clean(r["final_url"]) if r else None
        t = f.read_text(errors="replace")
        if not u or "rich-text" not in t: continue
        d, _ = parse(u, t); d["captured"] = nice(r["fetched_at"][:10]); d.pop("page", None)
        if d["sections"]: save(d); n += 1
    print("baseline pages", n)


if __name__ == "__main__": baseline(*sys.argv[2:4])
