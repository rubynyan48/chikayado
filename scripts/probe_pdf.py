import requests, io, base64, pathlib
from pypdf import PdfReader
out = pathlib.Path("data/probe"); out.mkdir(parents=True, exist_ok=True)
for n in (1, 2):
    r = requests.get(f"https://h-jigyoudan.or.jp/center/center-month{n}/", headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
    print(n, r.status_code, r.url, len(r.content))
    (out / f"month{n}.pdf.b64").write_text(base64.b64encode(r.content).decode())
    t = "\n".join(p.extract_text(extraction_mode="layout") or "" for p in PdfReader(io.BytesIO(r.content)).pages)
    (out / f"month{n}.txt").write_text(t)
    print(t[:3000])
