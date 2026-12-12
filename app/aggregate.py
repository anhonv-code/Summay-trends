"""Step 3 — combine every processed piece into the files the website reads:
cards.json (timeline + list) and stats.json (speaking time, protests, ministers, phrases)."""
import glob, os, re
from collections import defaultdict
from util import SEG_DIR, SITE_DATA, read_json, write_json, now_ts, profile


def to_sec(s, cap):
    """'MM:SS' or 'H:MM:SS' -> seconds, kept inside 0..cap."""
    if s is None:
        return None
    nums = [int(x) for x in re.findall(r"\d+", str(s))]
    if not nums:
        return None
    sec = 0
    for n in nums[-3:]:
        sec = sec * 60 + n
    return max(0, min(cap, sec))


def clean(x):
    if x is None:
        return None
    x = str(x).strip()
    return None if x.lower() in ("", "null", "none", "-", "ไม่ทราบ", "ไม่ระบุ") else x


def build():
    videos = read_json(os.path.join(SITE_DATA, "videos.json"), {}) or {}
    cards, protests = [], []
    phrases = defaultdict(lambda: defaultdict(int))
    windows_ok = windows_err = 0
    covered = 0
    for path in sorted(glob.glob(os.path.join(SEG_DIR, "*.json"))):
        seg = read_json(path) or {}
        if seg.get("status") != "ok":
            windows_err += 1
            continue
        v = videos.get(seg["video_id"])
        if not v:
            continue
        windows_ok += 1
        start, end = seg["start"], seg["end"]
        covered += end - start
        res = seg.get("result") or {}
        for k, s in enumerate(res.get("segments") or []):
            a = to_sec(s.get("start"), end - start)
            b = to_sec(s.get("end"), end - start)
            if a is None:
                continue
            if b is None or b < a:
                b = a
            cards.append({
                "id": "%s-%03d-%02d" % (seg["video_id"], seg["idx"], k),
                "video_id": seg["video_id"], "day": v["day"],
                "off": start + a, "off_end": start + b,
                "t": v["start_ts"] + start + a, "t_end": v["start_ts"] + start + b,
                "kind": clean(s.get("kind")) or "other",
                "speaker": clean(s.get("speaker")), "party": clean(s.get("party")),
                "side": clean(s.get("side")) or "other", "role": clean(s.get("role")),
                "topic": clean(s.get("topic")), "summary": clean(s.get("summary")),
                "ministers": [m for m in (clean(x) for x in (s.get("ministers") or [])) if m],
                "confidence": clean(s.get("confidence")) or "low",
            })
        for p in res.get("protests") or []:
            a = to_sec(p.get("time"), end - start)
            if a is None:
                continue
            protests.append({"video_id": seg["video_id"], "day": v["day"], "off": start + a,
                             "t": v["start_ts"] + start + a, "by": clean(p.get("by")),
                             "party": clean(p.get("party")), "against": clean(p.get("against")),
                             "reason": clean(p.get("reason"))})
        for ph in res.get("phrases") or []:
            w, side = clean(ph.get("phrase")), clean(ph.get("side")) or "other"
            if w:
                try:
                    phrases[side][w] += max(1, int(ph.get("count") or 1))
                except Exception:
                    phrases[side][w] += 1
    cards.sort(key=lambda c: c["t"])
    protests.sort(key=lambda p: p["t"])
    # the same protest can be reported twice at a window edge: keep one per person per 30 s
    dedup, last = [], {}
    for p in protests:
        key = (p["by"] or "?", p["video_id"])
        if key in last and p["off"] - last[key] < 30:
            continue
        last[key] = p["off"]
        dedup.append(p)
    protests = dedup

    speech_kinds = set(profile().get("speech_kinds") or ["speech"])
    by_side, by_party = defaultdict(int), defaultdict(int)
    spk = {}
    mins = defaultdict(lambda: {"count": 0, "seconds": 0})
    for c in cards:
        dur = max(0, c["off_end"] - c["off"])
        if c["kind"] in speech_kinds:
            by_side[c["side"]] += dur
            by_party[c["party"] or "ไม่ระบุ"] += dur
            if c["speaker"]:
                s = spk.setdefault(c["speaker"], {"name": c["speaker"], "party": c["party"], "side": c["side"],
                                                  "seconds": 0, "cards": 0})
                s["seconds"] += dur
                s["cards"] += 1
                s["party"] = s["party"] or c["party"]
        for m in c["ministers"]:
            mins[m]["count"] += 1
            mins[m]["seconds"] += dur

    def count_by(field):
        d = defaultdict(int)
        for p in protests:
            d[p[field] or "ไม่ทราบชื่อ"] += 1
        return sorted(({"name": k, "count": n} for k, n in d.items()), key=lambda x: -x["count"])

    stats = {
        "generated_at": now_ts(),
        "coverage": {"windows": windows_ok, "windows_failed": windows_err, "seconds": covered,
                     "speakers": len(spk), "ministers": len(mins), "protests": len(protests),
                     "parties": len({c["party"] for c in cards if c["party"]})},
        "by_side": dict(by_side),
        "by_party": sorted(({"name": k, "seconds": v} for k, v in by_party.items()), key=lambda x: -x["seconds"]),
        "top_speakers": sorted(spk.values(), key=lambda x: -x["seconds"])[:25],
        "ministers": sorted(({"name": k, **v} for k, v in mins.items()), key=lambda x: -x["count"])[:25],
        "protest_by": count_by("by")[:20],
        "protest_against": count_by("against")[:20],
        "phrases": {side: sorted(({"phrase": w, "count": n} for w, n in d.items()), key=lambda x: -x["count"])[:30]
                    for side, d in phrases.items()},
    }
    write_json(os.path.join(SITE_DATA, "cards.json"), {"cards": cards, "protests": protests})
    write_json(os.path.join(SITE_DATA, "stats.json"), stats)
    return stats
