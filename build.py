#!/usr/bin/env python3
"""Civil Procedure Rules PDF library. No model, no typing of rules: every word is read from justice.gov.uk.

  build.py run                                    capture every page, compare, print changed pages to PDF, write the CSVs
  build.py site                                   write site/ (the live page) from the CSVs and PDFs

Runs on GitHub only (see .github/workflows/update.yml). Reading and comparing the words is in rules_text.py.

Out: pdf/<page>.pdf · text/<page>.json · INDEX.csv (one row per rule or paragraph, with anchor links)
     CHANGES.csv (what changed, old words, new words) · CHECKS.csv (one row per run) · DOCUMENTS.csv
Fail closed: if any page that was held before can't be read, nothing is written and the run is reported as failed.
"""
import concurrent.futures as cf, csv, datetime as dt, hashlib, html, json, os, re, shutil, sys, time, urllib.parse as up
from collections import Counter, OrderedDict
from pathlib import Path
import requests
from bs4 import BeautifulSoup, NavigableString, Tag

from rules_text import *
from rules_text import squash, bare, nice
from more_sources import extra, first_edition, framed

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"}


def get(url):
    err = ""
    for t in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=(10, 45))
            if r.status_code == 200 and "rich-text" in r.text: return url, clean(r.url) or url, r.text, ""
            err = f"http {r.status_code}"
            if r.status_code == 404: break
        except Exception as e: err = type(e).__name__
        time.sleep(3 * (t + 1))
    return url, url, "", err


def crawl():
    pages, queue, seen, bad, home = OrderedDict(), [f"{BASE}/rules", f"{BASE}/protocol", f"{BASE}/glossary", f"{BASE}/sched_rsc", f"{BASE}/sched_ccr"], set(), [], {}
    while queue:
        batch = [u for u in dict.fromkeys(queue) if u not in seen]; queue = []; seen.update(batch)
        with cf.ThreadPoolExecutor(5) as x:
            for u, final, t, err in x.map(get, batch):
                if err: bad.append((u, err)); continue
                if final in pages: continue
                seen.add(final); pages[final] = t
                for h in re.findall(r'href="([^"#?]+)', t):
                    c = clean(html.unescape(h))
                    if c and c not in seen and not re.search(r"\.(pdf|docx?|xlsx?|zip|rtf)$", c, re.I): queue.append(c)
    return pages, bad


CSS = """@page{size:A4;margin:56pt 44pt 46pt 58pt}*{box-sizing:border-box}html{font:10.6pt/1.45 'Liberation Sans',Helvetica,Arial,sans-serif;color:#18202a}
body{margin:0}.k{font-size:8.3pt;color:#55616f}.t{font-size:22pt;line-height:1.28;font-weight:700;margin:3pt 0 10pt}.m{font-size:8.3pt;color:#55616f;line-height:1.45;margin:0 0 9pt}
a{color:#125ea9;text-decoration:none}h2,h3,h4,h5,h6{font-size:11.8pt;line-height:1.35;margin:15pt 0 7pt;break-after:avoid}h2{font-size:13.5pt}p{margin:0 0 8pt;orphans:2;widows:2}
table{border-collapse:collapse;width:100%;margin:8pt 0 12pt;font-size:9.1pt}td,th{border-bottom:.6pt solid #dfe5ec;padding:5.5pt 8pt;text-align:left;vertical-align:top;overflow-wrap:anywhere}
tr:first-child>td,tr:first-child>th{background:#eaf0f6}tr{break-inside:avoid}ul,ol{margin:0 0 8pt;padding-left:18pt}li{margin:0 0 4pt}.w{border-top:1pt solid #d7dfe7;margin:0 0 14pt}"""


def page_html(d, content):
    soup = BeautifulSoup(content, "lxml")
    for a in soup.find_all("a"):
        h = a.get("href")
        if h and not h.startswith("#"): a["href"] = up.urljoin(d["url"], h)
    for x in soup.find_all(True): x.attrs = {k: v for k, v in x.attrs.items() if k in ("href", "id", "name", "colspan", "rowspan", "start", "type")}
    inner = soup.body.decode_contents() if soup.body else ""
    e = html.escape
    return f"""<!doctype html><html lang="en-GB"><meta charset="utf-8"><title>{e(d['title'])}</title><style>{CSS}</style><body>
<div class="k">JUSTICE MINDS / {"STATUTORY GUIDANCE" if d.get("kind") else "CIVIL PROCEDURE RULES"}</div><div class="t">{e(d['title'])}</div>
<div class="m"><b>Independent PDF edition of the official text</b><br>Captured: {d['captured']}. Official page updated: {e(d['updated'] or 'no date given')}. Source: {"GOV.UK" if d.get("kind") else "Ministry of Justice, justice.gov.uk"}</div>
<div class="m"><a href="{e(d['url'])}">Open the official source page</a></div>
<div class="m">Contains public sector information licensed under the <a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/">Open Government Licence v3.0</a>. Presentation and navigation adapted by Justice Minds.</div>
<div class="w"></div>{inner}</body></html>"""


def locate(pdf_bytes, d):
    """Find the page of every section by its own words, in order. Also proves the PDF holds every word of the source."""
    import fitz
    doc = fitz.open(stream=pdf_bytes, filetype="pdf"); text, starts = "", []
    for p in doc:
        starts.append(len(text)); text += bare(p.get_text("text", clip=fitz.Rect(0, 44, 596, 803), sort=False))
    pos = 0; lost = []
    page = lambda i: max(k for k, s in enumerate(starts) if s <= i) + 1
    for s in d["sections"]:
        first = [bare(x) for x in s["words"].split("\n")]; want = next((x for x in first if x), "")
        joined = "".join(first)[:70]; i = text.find(joined, pos)
        if i < 0: i = text.find(want[:50], pos)
        if i < 0: i = text.find(want[:50]); 
        if i < 0: lost.append(s["ref"]); s["page"] = 0; continue
        s["page"] = page(i); pos = max(pos, i)
    def there(line):
        """Every word of the line, in order. A table row may be laid out cell by cell, so it may break where its cells do."""
        if bare(line) in text: return True
        w = [x for x in map(bare, line.split()) if x]; runs = ["".join(w[i:i + 4]) for i in range(max(1, len(w) - 3))]
        return sum(r in text for r in runs) >= .8 * len(runs) and all(x in text for x in w)
    miss = [w for s in d["sections"] for w in s["words"].split("\n") if not there(w)]
    toc = [[1, d["title"][:120], 1]] + [[2, (s["label"] + " " + s["heading"]).strip()[:120] or s["ref"], s["page"]] for s in d["sections"] if s["page"] and (s["label"] or s["heading"])]
    doc.set_toc(toc); doc.set_metadata({"title": d["title"], "author": "Justice Minds Forensic Intelligence Ltd", "subject": f"Official text captured {d['captured']} from {d['url']}"})
    return doc.tobytes(garbage=4, deflate=True, use_objstms=1), len(doc), lost, miss


def print_all(todo, keep=lambda slug, data: (ROOT / "pdf" / f"{slug}.pdf").write_bytes(data)):
    from playwright.sync_api import sync_playwright
    out = {}; bad = []
    (ROOT / "pdf").mkdir(exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome"); pg = b.new_page()
        for d, content in todo:
            act = d.get("kind") == "act"
            if not act: pg.set_content(page_html(d, content), wait_until="load")
            css = "font-family:'Noto Sans','Liberation Sans',Helvetica,Arial,sans-serif;color:#55616f;font-size:7.6pt;width:100%;margin:0 52px 0 52px;display:flex;justify-content:space-between"
            top = f"<div style=\"{css};border-bottom:1px solid #125ea9;padding-bottom:5px\"><b style='color:#18202a;font-size:8pt'>{html.escape(d['short'].upper()[:70])}</b><span>CAPTURED {html.escape(d['captured'].upper())}</span></div>"
            foot = f"<div style=\"{css};border-top:1px solid #d7dfe7;padding-top:4px\"><span>Justice Minds PDF edition | Official text: {'www.gov.uk' if d.get('kind') else 'justice.gov.uk'}</span><span>Page <span class='pageNumber'></span> of <span class='totalPages'></span></span></div>"
            raw = framed(d, content) if act else pg.pdf(format="A4", print_background=True, display_header_footer=True, header_template=top, footer_template=foot,
                         margin=dict(top="0.78in", bottom="0.7in", left="0.8in", right="0.61in"))
            data, n, lost, miss = locate(raw, d); d["pages"] = n
            if lost or miss: bad.append((d["slug"], lost[:4], [m[:80] for m in miss[:4]]))
            keep(d["slug"], data); d["pdf_sha"] = hashlib.sha256(data).hexdigest()
        b.close()
    return bad


def tables(docs):
    with open(ROOT / "INDEX.csv", "w", newline="", encoding="utf-8") as h:
        w = csv.writer(h); w.writerow(["REF", "HEADING", "WORDS", "DOCUMENT", "OFFICIAL LINK", "PDF LINK", "PDF PAGE", "OFFICIAL PAGE UPDATED", "CAPTURED", "WORDS SHA-256"])
        for d in docs:
            for s in d["sections"]: w.writerow([s["ref"], s["heading"], s["words"], d["title"], link(d, s), pdf_link(d, s), s.get("page", ""), d["updated"], d["captured"], hashlib.sha256(s["words"].encode()).hexdigest()])
    with open(ROOT / "DOCUMENTS.csv", "w", newline="", encoding="utf-8") as h:
        w = csv.writer(h); w.writerow(["DOCUMENT", "SHORT NAME", "RULES OR PARAGRAPHS", "PDF PAGES", "OFFICIAL LINK", "PDF LINK", "OFFICIAL PAGE UPDATED", "WORDS CAPTURED", "PDF SHA-256"])
        for d in docs: w.writerow([d["title"], d["short"], len(d["sections"]), d.get("pages", ""), d["url"], f"{LIVE}pdf/{d['slug']}.pdf", d["updated"], d["captured"], d.get("pdf_sha", "")])


def order(d):
    if d.get("kind"): return (2 if d["kind"] == "act" else 3, 0, 0, "", re.sub(r"\d+", lambda x: x.group().zfill(5), d["title"]))
    m = re.match(r"(?:CPR Part|PD) (\d+)([A-Z]*)", d["short"])
    return (0, int(m.group(1)), 0 if d["short"].startswith("CPR") else 1, m.group(2), d["title"]) if m else (1, 0, 0, "", d["title"])


def count(d): return f"{len(d['sections'])} " + ("rule or paragraph" if len(d["sections"]) == 1 else "rules or paragraphs")


def run():
    first_edition(); old = held(); t0 = time.time(); pages, bad = crawl(); new = {}
    for u, t in pages.items():
        d, c = parse(u, t)
        if d["sections"]: new[d["slug"]] = (d, c)
    twins, first_seen = [], {}   # the same page published at two addresses is held once, at the shorter address
    for s, (d, c) in sorted(new.items(), key=lambda x: (len(x[1][0]["url"]), x[0])):
        k = (d["title"], d["sha"])
        if k in first_seen: twins.append(s); del new[s]; print("same page at two addresses, held once:", d["url"], "=", first_seen[k])
        else: first_seen[k] = d["url"]
    cpr_pages = len(new); waiting = set()
    for n, u, d, c in extra():
        if d and d["sections"]: new[n] = (d, c)
        else: bad.append((u, "not ready, last copy kept" if n in old else "not ready")); waiting.add(n)
    for n in waiting & set(old): new[n] = (old[n], None)
    gone = [s for s in old if s not in new and s not in twins]; blocked = [(u, e) for u, e in bad if "/civil/" in u and slug(u) in old and e != "http 404"]
    print(f"captured {len(new)} pages in {time.time() - t0:.0f}s · unread {len(bad)} {bad[:5]} {bad[-4:]} · held before but not found now {gone}")
    if blocked or cpr_pages < 200 or len(gone) > 15:
        print("STOPPED: capture not complete, nothing written"); return 1
    todo, first = [], not list((ROOT / "pdf").glob("*.pdf"))
    for s, (d, c) in new.items():
        o = old.get(s)
        if c is not None: d["captured"] = nice(d.get("read_on") or TODAY)
        same = o and (c is None or o["sha"] == d["sha"])
        if same and (ROOT / "pdf" / f"{s}.pdf").exists(): new[s] = (o, None)
        else: todo.append((d, c))
    trouble = print_all(todo) if todo else []
    print("printed", len(todo), "PDFs · words not found in their PDF:", trouble or "none")
    if any(t[1] or t[2] for t in trouble): print("STOPPED: a PDF is missing words"); return 1
    rows = []
    for d, _ in todo:
        if d["slug"] in old:
            if not d.get("source_sha") or d["source_sha"] != old[d["slug"]].get("source_sha"): rows += compare(old[d["slug"]], d)   # better reading of the same official pages is not a change in the law
        elif old and not (first and d.get("kind")): rows.append([TODAY, d["title"], d["short"], "ADDED TO THIS LIBRARY" if d.get("kind") else "NEW PAGE", "", count(d), d["url"], f"{LIVE}pdf/{d['slug']}.pdf", "", d["updated"]])
    for s in gone:
        o = old[s]; rows.append([TODAY, o["title"], o["short"], "PAGE NO LONGER FOUND", count(o), "", o["url"], "", o["captured"], o["updated"]])
        (ROOT / "text" / f"{s}.json").unlink(); (ROOT / "pdf" / f"{s}.pdf").unlink(missing_ok=True)
    for s in twins: (ROOT / "text" / f"{s}.json").unlink(missing_ok=True); (ROOT / "pdf" / f"{s}.pdf").unlink(missing_ok=True)
    for d, _ in todo: save(d)
    append("CHANGES.csv", CH, rows)
    docs = sorted([d for d, _ in new.values()], key=order); tables(docs)
    append("CHECKS.csv", ["CHECKED AT (UTC)", "PAGES READ", "RULES AND PARAGRAPHS", "PDFS PRINTED", "CHANGES FOUND", "PAGES THAT COULD NOT BE READ"],
           [[dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), len(docs), sum(len(d["sections"]) for d in docs), len(todo), len(rows), "; ".join(f"{u} ({e})" for u, e in bad)]])
    print("changes", len(rows), Counter(r[3] for r in rows)); return 0


def full_volume(docs, out):
    import fitz
    vol = fitz.open(); toc = []; W, H = 595.28, 841.89
    lines = [(f"{d['title']}", d["slug"]) for d in docs]; per = 48; front = 1 + -(-len(lines) // per)
    starts, at = [], front
    for d in docs: starts.append(at); at += d["pages"]
    ink, grey, blue = (.094, .125, .165), (.33, .38, .435), (.07, .369, .663)
    p = vol.new_page(width=W, height=H)
    p.insert_text((58, 90), "JUSTICE MINDS", fontname="hebo", fontsize=11, color=ink); p.insert_text((58, 104), "FORENSIC INTELLIGENCE", fontname="helv", fontsize=8.3, color=grey)
    p.insert_text((58, 250), "Civil Procedure", fontname="hebo", fontsize=38, color=ink); p.insert_text((58, 296), "Rules", fontname="hebo", fontsize=38, color=ink)
    p.insert_text((58, 330), "Full public reference collection, with statute", fontname="helv", fontsize=15, color=blue)
    for i, l in enumerate([f"{len(docs)} official source texts. {at} pages. Searchable, with bookmarks.", f"Checked against justice.gov.uk on {nice(TODAY)}.", "",
                           "Independent publication. A dated reproduction of official Ministry of Justice web pages.", "Contains public sector information licensed under the Open Government Licence v3.0.",
                           "Presentation and navigation adapted by Justice Minds. Follow the source link on each text for later changes."]):
        p.insert_text((58, 372 + i * 15), l, fontname="helv", fontsize=9.6, color=grey)
    for k in range(front - 1):
        p = vol.new_page(width=W, height=H); p.insert_text((58, 62), "Contents", fontname="hebo", fontsize=16, color=ink)
        for j, (t, _) in enumerate(lines[k * per:(k + 1) * per]):
            y = 88 + j * 15; no = starts[k * per + j]
            p.insert_text((58, y), t if len(t) < 92 else t[:89] + "...", fontname="helv", fontsize=8.6, color=blue); p.insert_text((520, y), str(no + 1), fontname="helv", fontsize=8.6, color=ink)
    for d, s in zip(docs, starts):
        x = fitz.open(ROOT / "pdf" / f"{d['slug']}.pdf"); assert len(vol) == s, (d["slug"], len(vol), s)
        vol.insert_pdf(x); toc += [[l, t, pg + s] for l, t, pg in x.get_toc()]
    for k in range(front - 1):
        for j in range(len(lines[k * per:(k + 1) * per])):
            y = 88 + j * 15; vol[k + 1].insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(56, y - 9, 545, y + 3), "page": starts[k * per + j], "to": fitz.Point(0, 0)})
    vol.set_toc([[1, "Contents", 2]] + toc); vol.set_metadata({"title": "Civil Procedure Rules - Full Public Reference Collection", "author": "Justice Minds Forensic Intelligence Ltd"})
    vol.save(out, garbage=4, deflate=True, use_objstms=1); return len(vol)


def site():
    docs = sorted(held().values(), key=order); S = ROOT / "site"; shutil.rmtree(S, ignore_errors=True); S.mkdir()
    n = full_volume(docs, S / "CPR_Full_Collection.pdf")
    shutil.copytree(ROOT / "pdf", S / "pdf")
    if (ROOT / "editions").exists(): shutil.copytree(ROOT / "editions", S / "editions")
    for f in ("INDEX.csv", "CHANGES.csv", "CHECKS.csv", "DOCUMENTS.csv"): shutil.copy(ROOT / f, S / f)
    rows = [[s["ref"], s["heading"] if s["heading"] not in s["ref"] else "", k, s.get("page") or 1, link(d, s).removeprefix(d["url"]), s["words"]] for k, d in enumerate(docs) for s in d["sections"]]
    (S / "index.json").write_text(json.dumps(dict(docs=[[d["title"], d["slug"], d["url"], d["updated"], d["captured"], d["pages"], d["short"]] for d in docs], rows=rows), ensure_ascii=False))
    ch = list(csv.DictReader(open(ROOT / "CHANGES.csv", encoding="utf-8"))); ck = list(csv.DictReader(open(ROOT / "CHECKS.csv", encoding="utf-8")))
    (S / "changes.json").write_text(json.dumps(sorted(ch[::-1], key=lambda x: (x["DATE FOUND"], x["CHANGE"] in ("CHANGED", "REMOVED", "ADDED")), reverse=True)[:1500], ensure_ascii=False))
    t = (ROOT / "page.html").read_text()
    for k, v in {"DOCS": len(docs), "PAGES": f"{n:,}", "SECTIONS": f"{len(rows):,}", "CHECKED": nice(ck[-1]["CHECKED AT (UTC)"][:10]), "CHANGES": f"{len(ch):,}"}.items(): t = t.replace("{{" + k + "}}", str(v))
    (S / "index.html").write_text(t); (S / ".nojekyll").write_text("")
    print("site", len(docs), "documents,", n, "pages,", len(rows), "rows,", round((S / "CPR_Full_Collection.pdf").stat().st_size / 1e6, 1), "MB volume")


if __name__ == "__main__":
    c = sys.argv[1] if len(sys.argv) > 1 else "run"
    if not os.environ.get("GITHUB_ACTIONS"): sys.exit("Runs on GitHub only: gh workflow run update.yml")
    sys.exit(site() if c == "site" else run())
