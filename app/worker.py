"""The loop that runs forever on the VPS:
find videos -> pick the next 20-minute piece -> Gemini summary -> rebuild website data."""
import glob, os, shutil, time, traceback, datetime as dt
from util import (APP_DIR, SEG_DIR, SITE_DIR, TZ, log, now_ts, profile, read_json, set_status, write_json)
from discover import discover
from summarize import summarize_window, api_key, pick_model, QuotaError, fmt_mmss
from aggregate import build

RETRY_AFTER = 600      # seconds before retrying a failed piece
MAX_ATTEMPTS = 3


def install_site():
    """Copy the web page files next to the data so the web server can show them."""
    src = os.path.join(os.path.dirname(APP_DIR), "site")
    for name in os.listdir(src):
        p = os.path.join(src, name)
        if os.path.isfile(p):
            shutil.copy(p, os.path.join(SITE_DIR, name))
    cfg = profile()
    write_json(os.path.join(SITE_DIR, "data", "profile.json"),
               {k: cfg.get(k) for k in ("title", "subtitle", "channel_name", "sides", "segment_minutes",
                                  "notice", "footer_note", "lanes", "labels")})


def seg_path(vid, idx):
    return os.path.join(SEG_DIR, "%s_%03d.json" % (vid, idx))


def done_today():
    today = dt.datetime.now(TZ).strftime("%Y-%m-%d")
    n = 0
    for p in glob.glob(os.path.join(SEG_DIR, "*.json")):
        s = read_json(p) or {}
        if s.get("status") == "ok" and dt.datetime.fromtimestamp(s.get("processed_at", 0), TZ).strftime("%Y-%m-%d") == today:
            n += 1
    return n


def pending(v, idx):
    s = read_json(seg_path(v["id"], idx))
    if not s:
        return True
    if s.get("status") == "ok":
        return False
    return s.get("attempts", 0) < MAX_ATTEMPTS and now_ts() - s.get("processed_at", 0) > RETRY_AFTER


def windows(v, seg):
    avail = v.get("available") or 0
    n = avail // seg if v.get("is_live") else -(-avail // seg)
    out = []
    for i in range(int(n)):
        a, b = i * seg, min((i + 1) * seg, avail)
        if b - a >= 60:
            out.append((i, a, b))
    return out


def next_job(videos, seg):
    for v in videos:  # newest finished piece of a live stream goes first, so the site stays close to live
        if v.get("is_live"):
            w = windows(v, seg)
            if w and pending(v, w[-1][0]):
                return v, w[-1]
    for v in videos:  # then catch up on older pieces in time order
        for w in windows(v, seg):
            if pending(v, w[0]):
                return v, w
    return None


def previous_context(vid, idx):
    s = read_json(seg_path(vid, idx - 1)) if idx > 0 else None
    segs = ((s or {}).get("result") or {}).get("segments") or []
    if not segs:
        return ""
    last = segs[-1]
    return "ผู้พูดล่าสุด %s (%s) เรื่อง %s" % (last.get("speaker") or "ไม่ทราบชื่อ", last.get("party") or "-",
                                              last.get("topic") or "-")


def process(v, w, prof):
    idx, a, b = w
    path = seg_path(v["id"], idx)
    old = read_json(path, {}) or {}
    rec = {"video_id": v["id"], "idx": idx, "start": a, "end": b, "processed_at": now_ts(),
           "attempts": old.get("attempts", 0) + 1}
    set_status(state="working", message="กำลังสรุปช่วง %s–%s ของ %s" % (fmt_mmss(a), fmt_mmss(b), v["title"][:60]))
    try:
        rec["result"] = summarize_window(v["id"], a, b, prof, previous_context(v["id"], idx))
        rec["status"] = "ok"
        set_status(last_ok_at=now_ts(), last_error=None, model=rec["result"].get("_model"))
    except QuotaError:
        raise
    except Exception as e:
        rec["status"] = "error"
        rec["error"] = str(e)[:800]
        log("window failed", v["id"], idx, rec["error"][:300])
        set_status(last_error=rec["error"][:300], last_error_at=now_ts())
    write_json(path, rec)


def main():
    install_site()
    prof = profile()
    seg = int(prof.get("segment_minutes", 20)) * 60
    limit = int(os.environ.get("DAILY_WINDOW_LIMIT", "24"))
    build()
    log("worker started; daily limit", limit, "pieces")
    while True:
        try:
            videos = discover(prof)  # runs even without a key, so the live player shows up
            set_status(live_video=next((v["id"] for v in videos if v.get("is_live")), None),
                       videos=[v["id"] for v in videos],
                       time_approx=any(not v.get("time_exact") for v in videos))
            if not api_key():
                set_status(state="need_key", message="ระบบพร้อมแล้ว รอใส่ GEMINI_API_KEY ใน hPanel")
                time.sleep(180)
                continue
            if done_today() >= limit:
                set_status(state="limit", message="วันนี้สรุปครบ %d ช่วงตามที่ตั้งไว้แล้ว (DAILY_WINDOW_LIMIT)" % limit)
                time.sleep(600)
                continue
            if not videos:
                set_status(state="idle", message="ยังไม่พบไลฟ์ที่ตรงเงื่อนไข จะตรวจใหม่ทุก 5 นาที")
                time.sleep(300)
                continue
            job = next_job(videos, seg)
            if not job:
                set_status(state="waiting", message="สรุปทันแล้ว รอวิดีโอช่วงถัดไปครบ %d นาที" % (seg // 60))
                time.sleep(120)
                continue
            process(job[0], job[1], prof)
            build()
            time.sleep(5)
        except QuotaError as e:
            log("quota:", str(e)[:200])
            msg = ("เครดิต Gemini ของโปรเจกต์หมด ต้องเติมเครดิตใน AI Studio แล้วระบบจะทำต่อเอง" if str(e).startswith("402")
                   else "โควตา Gemini เต็มชั่วคราว จะลองใหม่ใน 15 นาที")
            set_status(state="quota", message=msg, last_error=str(e)[:300], last_error_at=now_ts())
            time.sleep(900)
        except Exception:
            log(traceback.format_exc()[-1500:])
            set_status(state="error", message="เกิดข้อผิดพลาด จะลองใหม่ใน 1 นาที")
            time.sleep(60)


if __name__ == "__main__":
    main()
