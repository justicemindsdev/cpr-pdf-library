"""Statute and guidance, in the same branding as the court rules. Used by build.py on GitHub only.
SOURCES.csv: TYPE act = one section of an Act; the official legislation.gov.uk PDF pages are kept unchanged inside the frame.
             TYPE guidance = one GOV.UK guidance page. A new source is one new row."""
import concurrent.futures as cf, csv, hashlib, re, time
import fitz, requests
from rules_text import ROOT, parse, parse_act

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"}


def get_pdf(url):
    """legislation.gov.uk makes some PDFs on request and shows a status page meanwhile: ask again until it is the real one."""
    why = ""
    for t in range(5):
        try:
            r = requests.get(url, headers=UA, timeout=(10, 60))
            if r.content[:4] == b"%PDF" and "PDF Status" not in fitz.open(stream=r.content, filetype="pdf")[0].get_text()[:300]: return r.content
            why = f"http {r.status_code} {len(r.content)} bytes {r.content[:40]!r}"
        except Exception as e: why = type(e).__name__
        time.sleep(3 + 2 * t)
    print("no PDF:", url, why, flush=True)
    return b""


def first_edition():
    """Keep the 19 October 2026 edition beside the current library, byte for byte."""
    f = ROOT / "editions" / "CPR_Public_Reference_Collection_2026-10-19.pdf"
    if f.exists(): return
    b = get_pdf("https://jm-cpr-pdf-library.ix9.chatgpt.site/" + f.name)
    if b: f.parent.mkdir(exist_ok=True); f.write_bytes(b)
    print("first edition", hashlib.sha256(b).hexdigest()[:12] if b else "NOT READ")


def body_text(raw):
    """The words of the section, page by page. The running header ends with "(See end of Document for details)"; its height differs from page to page."""
    out = []
    for p in fitz.open(stream=raw, filetype="pdf"):
        b = [x for x in p.get_text("blocks") if x[6] == 0 and x[1] < p.rect.height - 60]
        top = max((x[3] for x in b if x[1] < 125 and re.search(r"See\s+end\s+of\s+Document", x[4])), default=66)
        out += [x[4] for x in b if x[1] >= top - 2]
    return "\n".join(out)


def one(r):
    n = re.sub(r"[^a-z0-9]+", "-", r["SHORT NAME"].lower()).strip("-")
    if r["TYPE"] == "act":
        f = ROOT / "acts" / f"{n}.pdf"   # the official pages, read by acts_refresh.py: legislation.gov.uk does not answer GitHub
        if not f.exists(): return n, r["URL"], None, None
        raw = f.read_bytes(); h = next(x for x in csv.DictReader(open(ROOT / "ACTS.csv", encoding="utf-8")) if x["FILE"] == f"acts/{n}.pdf")
        assert hashlib.sha256(raw).hexdigest() == h["PDF SHA-256"], f"{n}: the held pages are not the pages that were read"
        d = parse_act(r["URL"], r["SHORT NAME"], n, body_text(raw)); d["read_on"], d["source_sha"] = h["READ ON"], h["WORDS SHA-256"]; return n, r["URL"], d, raw
    for t in range(4):
        try:
            p = requests.get(r["URL"], headers=UA, timeout=(10, 45))
            if p.status_code == 200 and "govspeak" in p.text:
                d, c = parse(r["URL"], p.text, r["SHORT NAME"], n); d["kind"] = "guidance"; return n, r["URL"], d, c
        except requests.RequestException: pass
        time.sleep(3 * (t + 1))
    return n, r["URL"], None, None


def extra():
    with cf.ThreadPoolExecutor(5) as x: return list(x.map(one, csv.DictReader(open(ROOT / "SOURCES.csv", encoding="utf-8"))))


def framed(d, raw):
    """The official pages, unchanged, inside the Justice Minds frame, with one opening page. Nothing is retyped."""
    src = fitz.open(stream=raw, filetype="pdf"); out = fitz.open(); W, H = 595.28, 841.89; total = len(src) + 1
    ink, grey, blue = (.094, .125, .165), (.33, .38, .435), (.07, .369, .663)
    wide = lambda t, s=7.6: fitz.get_text_length(t, "helv", s)

    def frame(n):
        p = out.new_page(width=W, height=H)
        p.insert_text((52, 23), d["short"].upper()[:70], fontname="hebo", fontsize=8, color=ink)
        t = f"CAPTURED {d['captured'].upper()}"; p.insert_text((543 - wide(t), 23), t, fontname="helv", fontsize=7.6, color=grey)
        p.draw_line((52, 31), (543, 31), color=blue, width=.8); p.draw_line((52, 806), (543, 806), color=(.843, .875, .906), width=.8)
        p.insert_text((52, 818), "Justice Minds PDF edition | Official pages: legislation.gov.uk, unchanged", fontname="helv", fontsize=7.6, color=grey)
        t = f"Page {n} of {total}"; p.insert_text((543 - wide(t), 818), t, fontname="helv", fontsize=7.6, color=grey); return p
    p = frame(1); p.insert_text((58, 67), "JUSTICE MINDS / STATUTE", fontname="helv", fontsize=8.3, color=grey)
    p.insert_textbox((58, 74, 540, 140), d["title"], fontname="hebo", fontsize=22, color=ink)
    lines = [("The official pages follow, exactly as legislation.gov.uk publishes them.", ""),
             (f"Captured: {d['captured']}. Source: The National Archives, legislation.gov.uk", ""), ("Open the official section", d["url"]),
             ("Open the official PDF", d["url"] + "/data.pdf"), (f"Official PDF SHA-256: {hashlib.sha256(raw).hexdigest()}", ""),
             ("Contains public sector information licensed under the Open Government Licence v3.0", "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"),
             ("Frame and navigation added by Justice Minds.", "")]
    for i, (t, u) in enumerate(lines):
        y = 156 + i * 16; p.insert_text((58, y), t, fontname="hebo" if i == 0 else "helv", fontsize=8.3, color=blue if u else grey)
        if u: p.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(58, y - 9, 58 + wide(t, 8.3), y + 3), "uri": u})
    for i in range(len(src)):
        frame(i + 2).show_pdf_page(fitz.Rect(40, 36, 555, 802), src, i)
    return out.tobytes()
