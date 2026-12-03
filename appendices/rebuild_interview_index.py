import zipfile, re, json, sys, datetime
from lxml import etree
R = "/workspace/platform-sre-book"
sys.path.insert(0, f"{R}/code/repo/04-code/opslab/src")
from opslab.q24 import classify, COMPETENCY
TAG = sys.argv[3] if len(sys.argv) > 3 else "C046R004"
EPUB = sys.argv[2] if len(sys.argv) > 2 else f"{R}/release/{TAG}/AI_Platform_SRE_{TAG}_PRIVATE_NONFINAL.epub"
z = zipfile.ZipFile(EPUB)
X = "{http://www.w3.org/1999/xhtml}"
rows = []
for n in sorted(x for x in z.namelist() if re.search(r"/interview-ch\d+\.xhtml$", x)):
    ch = int(re.search(r"ch(\d+)", n).group(1))
    t = etree.fromstring(z.read(n))
    for i, qd in enumerate(t.iter(X + "div"), 0):
        pass
    k = 0
    for qd in t.iter(X + "div"):
        if qd.get("class") != "q": continue
        p = qd.find(X + "p"); k += 1
        num = p.find(X + "span")
        text = "".join(p.itertext())
        if num is not None and num.text: text = text[len("".join(num.itertext())):]
        text = " ".join(text.split())
        rows.append({"chapter": ch, "q": k, "text": text, "competencies": classify(text)})
per_ch = {}
for r in rows: per_ch[str(r["chapter"])] = per_ch.get(str(r["chapter"]), 0) + 1
un = sum(1 for r in rows if not r["competencies"])
per_c = {c: sum(c in r["competencies"] for r in rows) for c in COMPETENCY}
out = {"per_chapter": per_ch, "total": len(rows), "unmapped": un, "mapped_share": round(1 - un / len(rows), 4),
       "per_competency": per_c, "rows": rows,
       "built": datetime.datetime.now().strftime("%Y-%m-%d %H:%M IST"),
       "note": f"Rebuilt in {TAG} from the interview sets in AI_Platform_SRE_{TAG}_PRIVATE_NONFINAL.epub (EPUB/text/interview-chNN.xhtml), "
               "with the Step E4 keyword classifier (opslab.q24.classify) unchanged. Supersedes the 17 Nov 2026 index, which was built from an earlier, "
               "larger set of Chapter 1 to 24 questions (829 rows); that file is kept as interview-index-pre-C046R003.json. Usage: rebuild_interview_index.py OUT.json [EPUB] [TAG]; the C046R003 run used the C046R003 EPUB."}
json.dump(out, open(sys.argv[1], "w"), indent=1, ensure_ascii=False)
print(len(rows), "rows; unmapped", un, "; per chapter", per_ch, "; per competency", per_c)
