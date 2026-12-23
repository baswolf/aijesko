#!/usr/bin/env python3
"""aijesko daily data update (Python 3 standard library only).

Fetches public data, records honestly what succeeded, updates streaks,
and writes data.json next to index.html. Rankings themselves stay curated
(see index.html DATA.exportedOrder); this script refreshes live signals,
news, source statuses, timestamps, and the daily streak counters.
Each category entry also carries "topFive" (ranks #1-#5 from the curated
order) so the runners-up listed under #1 on the site stay intact.
"""
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(ROOT, "data.json")
INDEX_PATH = os.path.join(ROOT, "index.html")
UA = "Mozilla/5.0 (compatible; aijesko-daily-update/1.0; +https://aijesko.com)"
TIMEOUT = 10
MT = ZoneInfo("America/Denver")

CATEGORIES = [
    ("coding", "Coding"),
    ("research", "Research"),
    ("writing", "Writing"),
    ("photos", "Photos"),
    ("video", "Video"),
    ("data", "Data & Analysis"),
]

BENCHMARKS = [
    ("swebench", "SWE-bench", "https://www.swebench.com/"),
    ("livebench", "LiveBench", "https://livebench.ai/"),
    ("arena", "Arena", "https://arena.ai/"),
    ("artificialanalysis", "Artificial Analysis", "https://artificialanalysis.ai/"),
    ("aider", "Aider Polyglot", "https://aider.chat/docs/leaderboards/"),
    ("bigcodebench", "BigCodeBench", "https://bigcode-bench.github.io/"),
    ("scaleseal", "Scale SEAL", "https://scale.com/leaderboard"),
    ("helm", "Stanford HELM", "https://crfm.stanford.edu/helm/"),
    ("openllm", "HF Open LLM Leaderboard", "https://huggingface.co/spaces/open-llm-leaderboard/open_llm_leaderboard"),
    ("vbench", "VBench", "https://huggingface.co/spaces/Vchitect/VBench_Leaderboard"),
    ("valsai", "Vals AI", "https://www.vals.ai/"),
    ("spider2", "Spider 2.0", "https://spider2-sql.github.io/"),
]

AIDER_DATA_URL = "https://raw.githubusercontent.com/Aider-AI/aider/main/aider/website/_data/polyglot_leaderboard.yml"

WHY_CACHED = {
    "livebench": "page loads, but scores are rendered by JavaScript and no public data file was found",
    "arena": "page loads, but leaderboard data pages block automated requests and no public data file was found",
    "artificialanalysis": "page loads, but scores are embedded in page scripts without a stable public data file",
    "bigcodebench": "leaderboard page loads, but scores are rendered by JavaScript and no public data file was found",
    "scaleseal": "leaderboard page loads, but scores are rendered by JavaScript and no public data file was found",
    "helm": "leaderboard site loads, but results are rendered by JavaScript and no stable public data file was checked",
    "openllm": "Hugging Face Space loads, but results sit behind the Space app and no public data file was used",
    "vbench": "Hugging Face Space loads, but results sit behind the Space app and no public data file was used",
    "valsai": "site loads, but scores are rendered by JavaScript and no public data file was found",
    "spider2": "leaderboard page loads, but scores are rendered by JavaScript and no public data file was found",
}

RSS_FEEDS = [
    ("OpenAI News", "https://openai.com/news/rss.xml"),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml"),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
        return resp.status, resp.read()


def err_text(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return "HTTP %s" % exc.code
    if isinstance(exc, urllib.error.URLError):
        return "network error: %s" % exc.reason
    return "%s: %s" % (type(exc).__name__, exc)


def load_site_data():
    with open(INDEX_PATH, encoding="utf-8") as fh:
        html = fh.read()
    start = html.index("const DATA = ") + len("const DATA = ")
    data, _ = json.JSONDecoder().raw_decode(html[start:])
    return data


def load_previous():
    if not os.path.exists(DATA_PATH):
        return {}
    try:
        with open(DATA_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:  # corrupt file: start fresh but say so
        print("warning: could not read existing data.json (%s)" % exc)
        return {}


def fmt_mt(dt):
    local = dt.astimezone(MT)
    hour = local.strftime("%I").lstrip("0") or "12"
    return "%s %d, %d · %s:%s %s MT" % (local.strftime("%b"), local.day, local.year, hour, local.strftime("%M"), local.strftime("%p"))


def fmt_day(d):
    return "%s %d, %d" % (d.strftime("%b"), d.day, d.year)


def days_between(a, b):
    da = datetime.strptime(a, "%Y-%m-%d")
    db = datetime.strptime(b, "%Y-%m-%d")
    return (db - da).days


# ---------- OpenRouter ----------
def update_openrouter(now_iso, prev):
    url = "https://openrouter.ai/api/v1/models"
    try:
        status, body = fetch(url)
        models = json.loads(body).get("data", [])
        if status != 200 or not models:
            raise ValueError("empty model list (HTTP %s)" % status)
        newest = sorted(models, key=lambda m: m.get("created") or 0, reverse=True)[:10]
        providers = {}
        for m in models:
            p = (m.get("id") or "").split("/")[0]
            if p:
                providers[p] = providers.get(p, 0) + 1
        top_providers = sorted(providers.items(), key=lambda kv: -kv[1])[:10]
        info = {
            "modelCount": len(models),
            "providerCount": len(providers),
            "newestModels": [{"id": m.get("id"), "name": m.get("name"),
                              "created": datetime.fromtimestamp(m["created"], timezone.utc).strftime("%Y-%m-%d") if m.get("created") else None}
                             for m in newest],
            "topProviders": [{"provider": p, "models": n} for p, n in top_providers],
        }
        st = {"id": "openrouter", "name": "OpenRouter model catalog", "url": url, "status": "live",
              "checkedAt": now_iso, "httpStatus": status,
              "detail": "%d models from %d providers" % (len(models), len(providers))}
        return info, st
    except Exception as exc:
        cached = prev.get("openrouter")
        st = {"id": "openrouter", "name": "OpenRouter model catalog", "url": url, "status": "cached",
              "checkedAt": now_iso, "error": err_text(exc),
              "detail": "Live fetch failed; kept previous catalog snapshot" if cached else "Live fetch failed; no previous snapshot"}
        return cached, st


# ---------- Benchmarks ----------
def parse_swebench(body):
    html = body.decode("utf-8", "replace")
    m = re.search(r'<script type="application/json" id="leaderboard-data">\s*(.*?)\s*<\/script>', html, re.S)
    if not m:
        return None
    boards = json.loads(m.group(1))
    board = next((b for b in boards if b.get("name") == "Verified"), boards[0] if boards else None)
    if not board or not board.get("results"):
        return None
    rows = [r for r in board["results"] if isinstance(r.get("resolved"), (int, float))]
    rows.sort(key=lambda r: -r["resolved"])
    return {"board": board.get("name"), "entries": len(rows),
            "top": [{"name": r.get("name"), "model": r.get("model_display"), "resolved": r.get("resolved")} for r in rows[:5]]}


def parse_aider_yaml(text):
    """Minimal parser for Aider's polyglot_leaderboard.yml (list of flat mappings)."""
    rows, cur = [], None
    for line in text.splitlines():
        if line.startswith("- "):
            cur = {}
            rows.append(cur)
            line = "  " + line[2:]
        if cur is None:
            continue
        m = re.match(r"^\s+([A-Za-z0-9_\-]+):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip().strip('"').strip("'")
            cur[key] = val
    out = []
    for r in rows:
        try:
            score = float(r.get("pass_rate_2", ""))
        except ValueError:
            continue
        out.append({"model": r.get("model"), "pass_rate_2": score, "date": r.get("date"), "edit_format": r.get("edit_format")})
    out.sort(key=lambda r: -r["pass_rate_2"])
    return out


def fetch_aider(now_iso):
    code, body = fetch(AIDER_DATA_URL)
    if code != 200:
        return None, "HTTP %s" % code
    rows = parse_aider_yaml(body.decode("utf-8", "replace"))
    if not rows:
        return None, "no rows parsed"
    dates = sorted(r["date"] for r in rows if r.get("date"))
    return {"source": AIDER_DATA_URL, "entries": len(rows), "latestEntryDate": dates[-1] if dates else None,
            "top": rows[:5]}, None


def update_benchmarks(now_iso, prev):
    prev_status = {s.get("id"): s for s in prev.get("sourceStatuses", [])}
    prev_bench = prev.get("benchmarks", {})
    statuses, results = [], {}
    for sid, name, url in BENCHMARKS:
        entry = {"id": sid, "name": name, "url": url, "checkedAt": now_iso}
        try:
            code, body = fetch(url)
            entry["httpStatus"] = code
            parsed = parse_swebench(body) if sid == "swebench" and code == 200 else None
            if sid == "aider" and code == 200:
                try:
                    adata, aerr = fetch_aider(now_iso)
                except Exception as exc:
                    adata, aerr = None, err_text(exc)
                if adata:
                    parsed = adata
                else:
                    entry["dataError"] = aerr
            if parsed:
                entry["status"] = "live"
                if sid == "aider":
                    entry["detail"] = "Parsed public polyglot leaderboard data (%d entries, newest dated %s); top: %s (%s%%)" % (
                        parsed["entries"], parsed.get("latestEntryDate"), parsed["top"][0]["model"], parsed["top"][0]["pass_rate_2"])
                    entry["dataUrl"] = AIDER_DATA_URL
                else:
                    entry["detail"] = "Parsed %s leaderboard (%d entries); top: %s" % (
                        parsed["board"], parsed["entries"], parsed["top"][0]["name"] if parsed["top"] else "n/a")
                results[sid] = parsed
            else:
                entry["status"] = "cached"
                entry["reachable"] = code == 200
                why = WHY_CACHED.get(sid, "leaderboard data not found in the page")
                if sid == "aider":
                    why = "leaderboard page loads, but its public data file could not be read (%s)" % entry.get("dataError", "unknown")
                entry["detail"] = "Reachable (HTTP %s); %s. Rankings keep aijesko's curated snapshot." % (code, why) if code == 200 \
                    else "HTTP %s. Rankings keep aijesko's curated snapshot." % code
                if sid in prev_bench:
                    results[sid] = prev_bench[sid]
        except Exception as exc:
            entry["status"] = "cached"
            entry["reachable"] = False
            entry["error"] = err_text(exc)
            entry["detail"] = "Fetch failed (%s). Rankings keep aijesko's curated snapshot." % err_text(exc)
            if sid in prev_bench:
                results[sid] = prev_bench[sid]
        if entry["status"] == "cached" and sid in prev_status and prev_status[sid].get("status") == "live":
            entry["lastLiveAt"] = prev_status[sid].get("checkedAt")
        statuses.append(entry)
    return results, statuses


# ---------- RSS ----------
ATOM = "{http://www.w3.org/2005/Atom}"


def parse_date(value):
    if not value:
        return None
    value = value.strip()
    try:
        dt = parsedate_to_datetime(value)
    except Exception:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_feed(body):
    root = ET.fromstring(body)
    items = []
    for it in root.findall(".//item"):
        link = (it.findtext("link") or "").strip()
        items.append({"title": (it.findtext("title") or "").strip(), "url": link,
                      "date": parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))})
    for it in root.findall(".//" + ATOM + "entry"):
        link = ""
        for ln in it.findall(ATOM + "link"):
            if ln.get("rel") in (None, "alternate"):
                link = ln.get("href") or ""
                break
        items.append({"title": (it.findtext(ATOM + "title") or "").strip(), "url": link,
                      "date": parse_date(it.findtext(ATOM + "published") or it.findtext(ATOM + "updated"))})
    return [i for i in items if i["title"] and i["url"].startswith("http")]


def update_news(now_iso, prev):
    statuses, pool = [], []
    for name, url in RSS_FEEDS:
        entry = {"id": "rss:" + name, "name": name + " RSS", "url": url, "checkedAt": now_iso}
        try:
            code, body = fetch(url)
            items = parse_feed(body)
            entry["httpStatus"] = code
            if code == 200 and items:
                entry["status"] = "live"
                entry["detail"] = "%d items; newest: %s" % (len(items), items[0]["title"][:80])
                for i in items[:10]:
                    pool.append(dict(i, source=name))
            else:
                entry["status"] = "cached"
                entry["detail"] = "HTTP %s but no items parsed" % code
        except Exception as exc:
            entry["status"] = "cached"
            entry["error"] = err_text(exc)
            entry["detail"] = "Fetch failed (%s)" % err_text(exc)
        statuses.append(entry)
    live_feeds = [s for s in statuses if s["status"] == "live"]
    if not pool:
        return prev.get("news", []), statuses
    pool.sort(key=lambda i: i["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    # Mix sources: take newest per source in rounds, then fill by date.
    by_source = {}
    for i in pool:
        by_source.setdefault(i["source"], []).append(i)
    picked, seen = [], set()
    rnd = 0
    while len(picked) < 6 and any(len(v) > rnd for v in by_source.values()):
        for name, _ in RSS_FEEDS:
            lst = by_source.get(name, [])
            if rnd < len(lst) and len(picked) < 6 and lst[rnd]["url"] not in seen:
                picked.append(lst[rnd])
                seen.add(lst[rnd]["url"])
        rnd += 1
    picked.sort(key=lambda i: i["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    news = [{"title": i["title"], "source": i["source"], "url": i["url"],
             "date": i["date"].astimezone(MT).strftime("%Y-%m-%d") if i["date"] else None,
             "dateLabel": fmt_day(i["date"].astimezone(MT)) if i["date"] else None} for i in picked]
    return news, statuses


# ---------- Streaks ----------
def update_streaks(site, prev, today):
    prev_cats = {c.get("id"): c for c in prev.get("categories", [])}
    exported = {e.get("categoryId"): e for e in site.get("exportedLeaders", [])}
    out = []
    for cid, cname in CATEGORIES:
        cat = next(c for c in site["categories"] if c["id"] == cid)
        order = site.get("exportedOrder", {}).get(cid) or []
        if order:
            leader_id = order[0]
        else:
            leader_id = sorted(cat["platforms"], key=lambda p: p["rank"])[0]["id"]
        leader = next(p for p in cat["platforms"] if p["id"] == leader_id)
        old = prev_cats.get(cid)
        if old:
            if old.get("leaderId") == leader_id:
                started = old["startedOn"]
                previous = old.get("previousLeader")
                changed = False
            else:
                started, previous, changed = today, old.get("leaderName"), True
        else:
            ex = exported.get(cid)
            if ex and ex.get("platformId") == leader_id:
                started, previous = ex["startedOn"], ex.get("previousLeaderName")
            else:
                started, previous = cat.get("streakStartedOn", today), None
            changed = False
        streak = max(1, days_between(started, today) + 1)
        d = datetime.strptime(today, "%Y-%m-%d")
        # Top 5 (the #1 leader plus runners-up #2-#5) shown on each category card.
        # Taken from the curated order in index.html so daily refreshes keep it intact.
        by_id = {p["id"]: p for p in cat["platforms"]}
        ranked_ids = [pid for pid in order if pid in by_id] or [
            p["id"] for p in sorted(cat["platforms"], key=lambda p: p["rank"])]
        for p in sorted(cat["platforms"], key=lambda p: p["rank"]):
            if p["id"] not in ranked_ids:
                ranked_ids.append(p["id"])
        top_five = [{"rank": i + 1, "id": pid, "name": by_id[pid]["name"], "vendor": by_id[pid].get("vendor")}
                    for i, pid in enumerate(ranked_ids[:5])]
        out.append({
            "id": cid, "name": cname,
            "leaderId": leader_id, "leaderName": leader["name"], "leaderVendor": leader.get("vendor"),
            "topFive": top_five,
            "streakCount": streak, "startedOn": started, "previousLeader": previous,
            "leaderChangedToday": changed,
            "lastUpdated": today, "lastUpdatedLabel": fmt_day(d),
        })
    return out


def main():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    now_iso = now.isoformat().replace("+00:00", "Z")
    today_mt = now.astimezone(MT).strftime("%Y-%m-%d")
    site = load_site_data()
    prev = load_previous()

    openrouter, or_status = update_openrouter(now_iso, prev)
    benchmarks, bench_status = update_benchmarks(now_iso, prev)
    news, rss_status = update_news(now_iso, prev)
    categories = update_streaks(site, prev, today_mt)

    data = {
        "lastUpdatedIso": now_iso,
        "lastUpdatedMt": fmt_mt(now),
        "streakDate": today_mt,
        "categories": categories,
        "openrouter": openrouter,
        "benchmarks": benchmarks,
        "news": news,
        "sourceStatuses": [or_status] + bench_status + rss_status,
        "notes": "Rankings are curated by aijesko from public benchmarks and reviews. The daily job refreshes live signals (OpenRouter catalog, reachable sources, news headlines), timestamps, and streak counters.",
    }
    # Keep hand-maintained sections (Latest Releases strip and the prompt database)
    # so the daily refresh never wipes them.
    for key in ("latest_releases", "prompts"):
        if key in prev:
            data[key] = prev[key]
    with open(DATA_PATH, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    print("data.json written · %s" % data["lastUpdatedMt"])
    for s in data["sourceStatuses"]:
        print("  [%-6s] %-28s %s" % (s["status"], s["name"], s.get("detail", "")))
    for c in categories:
        print("  streak %-16s %-14s %d days (since %s)" % (c["name"], c["leaderName"], c["streakCount"], c["startedOn"]))
    print("  news items: %d" % len(news))
    return 0


if __name__ == "__main__":
    sys.exit(main())
