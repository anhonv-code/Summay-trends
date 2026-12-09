"""Small helpers shared by every module: paths, time, JSON files, logging."""
import json, os, time, datetime as dt
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.environ.get("TZ", "Asia/Bangkok"))
DATA = os.environ.get("DATA_DIR", "/data")
REC_DIR = os.path.join(DATA, "rec")          # raw 20-minute audio files + frames
SEG_DIR = os.path.join(DATA, "segments")     # one JSON per processed segment
SITE_DIR = os.path.join(DATA, "site")        # what the web server shows
SITE_DATA = os.path.join(SITE_DIR, "data")
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.environ.get("CONFIG_DIR", os.path.join(os.path.dirname(APP_DIR), "config"))

for d in (REC_DIR, SEG_DIR, SITE_DATA):
    os.makedirs(d, exist_ok=True)


def log(*a):
    print(dt.datetime.now(TZ).strftime("%H:%M:%S"), *a, flush=True)


def now_ts():
    return int(time.time())


def ts_to_local(ts):
    return dt.datetime.fromtimestamp(ts, TZ)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    """Write atomically so the website never reads a half-written file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def profile():
    return read_json(os.path.join(CONFIG_DIR, "profile.json"), {})


def set_status(**kw):
    p = os.path.join(SITE_DATA, "status.json")
    st = read_json(p, {}) or {}
    st.update(kw)
    st["updated_at"] = now_ts()
    write_json(p, st)
