import datetime as dt
import html
import json
import re
import sqlite3
from pathlib import Path


def write_atomic(path, content):
    temporary = path.with_suffix(".pending")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def read_legacy_report(target):
    if not target.is_file():
        return None
    match = re.search(r"const d=(\{.*?\});\s*function el", target.read_text(encoding="utf-8"), re.S)
    if match:
        report = json.loads(match[1])
        day = dt.datetime.strptime(report["stamp"][:10], "%Y.%m.%d").date()
        return day.isoformat(), report


def render(template, records):
    payload = json.dumps(dict(records), ensure_ascii=False).replace("<", r"\u003c")
    # File previews that disable JavaScript can still expand dates and read links.
    parts = []
    esc = html.escape
    for day, report in records:
        parts.append("<details><summary>" + esc(day) + "</summary>")
        for panel in report["panels"]:
            parts.append("<article><h2>" + esc(panel["title"]) + "</h2><p>" + esc(panel["note"]) + "</p>")
            for row in panel["rows"]:
                url = row.get("link") or ""
                title = esc(row["title"])
                if url.startswith("https://"):
                    title = '<a href="' + esc(url, quote=True) + '">' + title + "</a>"
                parts.append("<div>" + title + "</div><p>" + esc(row["detail"]) + "</p>")
            if not panel["rows"]:
                parts.append("<p>표시할 결과가 없어요.</p>")
            parts.append("</article>")
        parts.append("</details>")
    return template.replace("/*PAYLOAD*/null",payload).replace("<!--STATIC-->", "".join(parts))


def save_reports(data, root, target, day, report):
    template = (root/"template.html").read_text(encoding="utf-8")
    archive = root/"날짜별보관"
    archive.mkdir(exist_ok=True)
    with sqlite3.connect(data/"history.db", timeout=30) as db:
        db.execute("CREATE TABLE IF NOT EXISTS reports(day TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        if not db.execute("SELECT 1 FROM reports LIMIT 1").fetchone():
            old = read_legacy_report(target)
            if old:
                db.execute("INSERT INTO reports VALUES (?,?)",(old[0],json.dumps(old[1],ensure_ascii=False)))
        db.execute("INSERT OR REPLACE INTO reports VALUES (?,?)",(day,json.dumps(report,ensure_ascii=False)))
        db.commit()
        floor = (dt.date.fromisoformat(day)-dt.timedelta(days=9)).isoformat()
        recent = []
        for key,raw in db.execute("SELECT day,payload FROM reports ORDER BY day DESC"):
            dated = archive/(key+".html")
            if not dated.exists() or key == day or floor <= key <= day:
                record = (key,json.loads(raw))
                if not dated.exists() or key == day:
                    write_atomic(dated, render(template,[record]))
                if floor <= key <= day:
                    recent.append(record)
        content = render(template,recent)
        shared = []
        for key, value in recent:
            status = {source: dict(time=info["time"], error="수집 지연" if info["error"] else "")
                      for source, info in value["status"].items()}
            shared.append((key, dict(value, status=status)))
        write_atomic(root/"최근10일.html",render(template,shared))
        write_atomic(target,content)

