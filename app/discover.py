"""Step 1 — find which YouTube videos to follow, and how long each one is so far.

Nothing is downloaded here. We read the channel's list of live streams and the
channel's official RSS feed (or, if YOUTUBE_API_KEY is set, the official YouTube Data API).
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


def rss_times(channel_id):
    """Official public RSS feed of the channel: video id -> 'published' time.
    For a live stream this is about when it started; for a finished one, about when it ended."""
    try:
        xml = requests.get("https://www.youtube.com/feeds/videos.xml?channel_id=" + channel_id,
                           headers=UA, timeout=30).text
    except Exception as e:
        log("rss error", e)
        return {}
    out = {}
    for vid, pub in re.findall(r"<yt:videoId>([^<]+)</yt:videoId>.*?<published>([^<]+)</published>", xml, re.S):
        try:
            out[vid] = int(dt.datetime.fromisoformat(pub.replace("Z", "+00:00")).timestamp())
        except Exception:
            pass
    return out


def data_api_times(ids):
    """Exact start/end times from the official YouTube Data API (only if YOUTUBE_API_KEY is set)."""
    key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not key or not ids:
        return {}
    try:
        r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=30,
                         params={"part": "liveStreamingDetails", "id": ",".join(ids[:50]), "key": key})
        r.raise_for_status()
    except Exception as e:
        log("youtube data api error", e)
        return {}
    out = {}
    for item in r.json().get("items", []):
        d = item.get("liveStreamingDetails") or {}
        t = {}
        for src, dst in (("actualStartTime", "start"), ("actualEndTime", "end")):
            if d.get(src):
                t[dst] = int(dt.datetime.fromisoformat(d[src].replace("Z", "+00:00")).timestamp())
        out[item["id"]] = t
    return out


def discover(prof):
    """Return the videos to process, newest last, each with start_ts and seconds available."""
    keywords = prof.get("live_title_keywords") or []
    since = os.environ.get("TRACK_SINCE") or dt.datetime.now(TZ).strftime("%Y-%m-%d")
    only = [v.strip() for v in os.environ.get("VIDEO_IDS", "").split(",") if v.strip()] or list(prof.get("video_ids") or [])
    known = read_json(VIDEOS, {}) or {}
    picked = []
    streams = []
    for s in list_streams(prof["channel_id"]):
        if only and s["id"] not in only:
            continue
        if not only and keywords and not any(k in s["title"] for k in keywords):
            continue
        if s["live_status"] in ("is_live", "was_live", "post_live"):
            streams.append(s)
    rss = rss_times(prof["channel_id"]) if streams else {}
    exact = data_api_times([s["id"] for s in streams])
    for s in streams:
        v = known.get(s["id"], {})
        live = s["live_status"] == "is_live"
        v.update({"title": s["title"], "is_live": live})
        if s.get("duration"):
            v["duration"] = s["duration"]
        e = exact.get(s["id"], {})
        if e.get("start"):
            v["start_ts"], v["time_exact"] = e["start"], True
            if e.get("end"):
                v["duration"] = e["end"] - e["start"]
        elif s.get("start_ts"):
            v["start_ts"], v["time_exact"] = s["start_ts"], True
        elif not v.get("time_exact") and s["id"] in rss:
            pub = rss[s["id"]]
            if live:
                v["start_ts"] = pub
            elif v.get("duration"):
                # finished streams: keep the start we saw while live, otherwise published minus length
                v["start_ts"] = v.get("start_ts") if v.get("seen_live") else pub - v["duration"]
            v["time_exact"] = False
        if live:
            v["seen_live"] = True
        if not v.get("start_ts"):
            log("skip (no start time yet):", s["id"])
            continue
        v["day"] = ts_to_local(v["start_ts"]).strftime("%Y-%m-%d")
        known[s["id"]] = v
        if not only and not live and v["day"] < since:  # a live stream is always followed, even past midnight
            continue
        if live:
            margin = 120 if v.get("time_exact") else 600  # stay behind the live edge, more so when time is estimated
            v["available"] = max(0, now_ts() - v["start_ts"] - margin)
        else:
            v["available"] = v.get("duration") or 0
        if v["available"] <= 0:
            continue
        picked.append(dict(v, id=s["id"]))
    write_json(VIDEOS, known)
    picked.sort(key=lambda x: x["start_ts"])
    return picked
