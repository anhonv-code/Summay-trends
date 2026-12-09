"""Step 1 — find which YouTube videos to follow, and how long each one is so far.

Nothing is downloaded here. We only read the channel's list of live streams
(the same list a visitor sees) and, when needed, the video page for its start time.
"""
import json, os, re, subprocess, datetime as dt
import requests
from util import SITE_DATA, TZ, log, now_ts, ts_to_local, read_json, write_json

VIDEOS = os.path.join(SITE_DATA, "videos.json")
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "th,en;q=0.8"}


def _num(x):
    try:
        return int(float(x))
    except Exception:
        return None


def list_streams(channel_id, limit=12):
    url = "https://www.youtube.com/channel/%s/streams" % channel_id
    fmt = "%(id)s\t%(live_status)s\t%(duration)s\t%(release_timestamp)s\t%(timestamp)s\t%(title)s"
    r = subprocess.run(["yt-dlp", "--flat-playlist", "--playlist-end", str(limit), "--no-warnings",
                        "--print", fmt, url], capture_output=True, text=True, timeout=240)
    out = []
    for line in r.stdout.splitlines():
        p = line.split("\t", 5)
        if len(p) == 6:
            out.append({"id": p[0], "live_status": p[1], "duration": _num(p[2]),
                        "start_ts": _num(p[3]) or _num(p[4]), "title": p[5]})
    if r.returncode != 0:
        log("list_streams error:", r.stderr.strip()[-300:])
    return out


def page_times(vid):
    """Read start/end time from the public watch page (no media is fetched)."""
    try:
        html = requests.get("https://www.youtube.com/watch?v=" + vid, headers=UA, timeout=30).text
    except Exception as e:
        log("page_times error", vid, e)
        return {}
    res = {}
    for key in ("startTimestamp", "endTimestamp"):
        m = re.search(r'"%s":"([^"]+)"' % key, html)
        if m:
            try:
                res[key] = int(dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp())
            except Exception:
                pass
    m = re.search(r'"lengthSeconds":"(\d+)"', html)
    if m:
        res["lengthSeconds"] = int(m.group(1))
    return res


def discover(prof):
    """Return the videos to process, newest last, each with start_ts and seconds available."""
    keywords = prof.get("live_title_keywords") or []
    since = os.environ.get("TRACK_SINCE") or dt.datetime.now(TZ).strftime("%Y-%m-%d")
    only = [v.strip() for v in os.environ.get("VIDEO_IDS", "").split(",") if v.strip()]
    known = read_json(VIDEOS, {}) or {}
    picked = []
    for s in list_streams(prof["channel_id"]):
        if only and s["id"] not in only:
            continue
        if not only and keywords and not any(k in s["title"] for k in keywords):
            continue
        if s["live_status"] not in ("is_live", "was_live", "post_live"):
            continue
        v = known.get(s["id"], {})
        v.update({"title": s["title"], "is_live": s["live_status"] == "is_live"})
        if s.get("start_ts"):
            v["start_ts"] = s["start_ts"]
        if s.get("duration"):
            v["duration"] = s["duration"]
        need_page = not v.get("start_ts") or (not v["is_live"] and not v.get("duration"))
        if need_page:
            t = page_times(s["id"])
            v["start_ts"] = v.get("start_ts") or t.get("startTimestamp")
            if not v["is_live"]:
                if t.get("endTimestamp") and v.get("start_ts"):
                    v["duration"] = t["endTimestamp"] - v["start_ts"]
                elif t.get("lengthSeconds"):
                    v["duration"] = t["lengthSeconds"]
        if not v.get("start_ts"):
            log("skip (no start time yet):", s["id"])
            continue
        v["day"] = ts_to_local(v["start_ts"]).strftime("%Y-%m-%d")
        known[s["id"]] = v
        if not only and not v["is_live"] and v["day"] < since:  # a live stream is always followed, even past midnight
            continue
        if v["is_live"]:
            v["available"] = max(0, now_ts() - v["start_ts"] - 120)  # leave 2 min for YouTube to catch up
        else:
            v["available"] = v.get("duration") or 0
        picked.append(dict(v, id=s["id"]))
    write_json(VIDEOS, known)
    picked.sort(key=lambda x: x["start_ts"])
    return picked
