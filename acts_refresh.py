#!/usr/bin/env python3
"""Read the official statute pages named in SOURCES.csv and hold them, unchanged, in acts/ of this repository.

  python3 acts_refresh.py             read every section again (needs gh auth that can write to this repository)
  python3 acts_refresh.py missing     read only the sections not held yet

legislation.gov.uk does not answer GitHub's machines, so this step runs elsewhere, at the pace its robots.txt asks for
(one page every 5 seconds). Nothing is written to the local disk. build.py then uses the held pages."""
import base64, concurrent.futures as cf, csv, datetime as dt, hashlib, io, json, re, subprocess, sys, threading, time
from pathlib import Path
import fitz, requests

REPO = "justicemindsdev/cpr-pdf-library"; UA = {"User-Agent": "statute-library-reader/1.0"}


def gh(path, body=None, method="POST"):
    r = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"] + (["-X", method, "--input", "-"] if body is not None else []),
                       input=json.dumps(body) if body is not None else None, capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr[:300])
    return json.loads(r.stdout)


gate = threading.Lock()


def read(url):
    """The site makes a PDF when it is first asked for, which can take a minute. One request starts every 5 seconds, 3 at most are waiting."""
    for _ in range(4):
        with gate: time.sleep(5)
        try: r = requests.get(url + "/data.pdf", headers=UA, timeout=(10, 90))
        except requests.RequestException: continue
        if r.content[:4] == b"%PDF" and "PDF Status" not in fitz.open(stream=r.content, filetype="pdf")[0].get_text()[:300]: return r.content
    return b""


def words(raw): return re.sub(r"\W+", "", "".join(p.get_text() for p in fitz.open(stream=raw, filetype="pdf")))


def main():
    here = Path(__file__).parent; today = dt.date.today().isoformat(); rows, tree, lost = [], [], []
    try: held = {r["FILE"]: r for r in csv.DictReader(io.StringIO(base64.b64decode(gh("contents/ACTS.csv")["content"]).decode()))}
    except RuntimeError: held = {}
    acts = [s for s in csv.DictReader(open(here / "SOURCES.csv", encoding="utf-8")) if s["TYPE"] == "act"]
    name = lambda s: "acts/" + re.sub(r"[^a-z0-9]+", "-", s["SHORT NAME"].lower()).strip("-") + ".pdf"
    if sys.argv[1:] == ["missing"]: rows = [held[name(s)] for s in acts if name(s) in held]; acts = [s for s in acts if name(s) not in held]
    for s, raw in zip(acts, cf.ThreadPoolExecutor(3).map(lambda s: read(s["URL"]), acts)):
        f = name(s)
        if not raw:
            lost.append(s["SHORT NAME"])
            if f in held: rows.append(held[f])
            continue
        w = hashlib.sha256(words(raw).encode()).hexdigest(); o = held.get(f)
        if o and o["WORDS SHA-256"] == w: rows.append({**o, "LAST CHECKED": today}); continue
        tree.append(dict(path=f, mode="100644", type="blob", sha=gh("git/blobs", dict(content=base64.b64encode(raw).decode(), encoding="base64"))["sha"]))
        rows.append({"SHORT NAME": s["SHORT NAME"], "FILE": f, "OFFICIAL PDF": s["URL"] + "/data.pdf", "READ ON": today, "LAST CHECKED": today, "PDF SHA-256": hashlib.sha256(raw).hexdigest(), "WORDS SHA-256": w})
        print("read", s["SHORT NAME"], len(raw), flush=True)
    o = io.StringIO(); k = csv.DictWriter(o, list(rows[0])); k.writeheader(); k.writerows(rows)
    tree.append(dict(path="ACTS.csv", mode="100644", type="blob", content=o.getvalue()))
    head = gh("git/ref/heads/main")["object"]["sha"]; base = gh(f"git/commits/{head}")["tree"]["sha"]
    c = gh("git/commits", dict(message=f"Hold {len(rows)} official statute sections, read {today}", tree=gh("git/trees", dict(base_tree=base, tree=tree))["sha"], parents=[head],
                               author=dict(name="Justice Minds", email="justicemindsdev@users.noreply.github.com")))
    gh("git/refs/heads/main", dict(sha=c["sha"]), "PATCH")
    print("held", len(rows), "· new or changed", len(tree) - 1, "· not read", lost or "none"); return 1 if lost else 0


if __name__ == "__main__": sys.exit(main())
