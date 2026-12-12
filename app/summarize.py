"""Step 2 — ask Gemini to watch one 20-minute piece of the YouTube video and
return cards (who spoke, for which group, topic, key items, short neutral summary).
The instructions come from config/prompts/<profile prompt>.txt.

Gemini fetches the public YouTube video itself (official "YouTube URL" input),
so this server never downloads the stream.
"""
import json, os, re, time
import requests
from util import log, CONFIG_DIR

API = "https://generativelanguage.googleapis.com/v1beta"
_model_cache = {}


class QuotaError(Exception):
    pass


def api_key():
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def pick_model():
    """Use GEMINI_MODEL if set, otherwise the newest 'flash' model this key can use."""
    if os.environ.get("GEMINI_MODEL"):
        return os.environ["GEMINI_MODEL"]
    if "m" in _model_cache:
        return _model_cache["m"]
    r = requests.get(API + "/models", headers={"x-goog-api-key": api_key()}, params={"pageSize": 200}, timeout=30)
    r.raise_for_status()
    names = []
    for m in r.json().get("models", []):
        n = m["name"].split("/", 1)[-1]
        if "generateContent" not in m.get("supportedGenerationMethods", []):
            continue
        if "flash" not in n or any(b in n for b in ("lite", "image", "tts", "live", "audio", "thinking", "exp", "embed")):
            continue
        names.append(n)

    def rank(n):
        v = re.findall(r"(\d+(?:\.\d+)?)", n)
        ver = float(v[0]) if v else 0
        return (ver, "preview" not in n, -len(n))
    names.sort(key=rank, reverse=True)
    _model_cache["m"] = names[0] if names else "gemini-flash-latest"
    log("using model", _model_cache["m"], "from", names[:5])
    return _model_cache["m"]





def normalize(data):
    """Different prompts name their lists differently; store them under the names the site uses."""
    if "questions" in data and "protests" not in data:
        data["protests"] = data.pop("questions")
    for seg in data.get("segments") or []:
        if "key_numbers" in seg and "ministers" not in seg:
            seg["ministers"] = seg.pop("key_numbers")


def fmt_mmss(sec):
    sec = int(sec)
    return "%d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)


def summarize_window(video_id, start, end, prof, previous=""):
    people = ""
    if prof.get("people_hint"):
        people = "รายชื่อที่อาจปรากฏ (ใช้ช่วยสะกดชื่อเท่านั้น): " + ", ".join(prof["people_hint"][:300])
    template = open(os.path.join(CONFIG_DIR, "prompts", prof.get("prompt", "debate") + ".txt"), encoding="utf-8").read()
    prompt = template.format(context=prof.get("context", ""), clip_from=fmt_mmss(start), clip_to=fmt_mmss(end),
                           previous=previous or "ไม่มีข้อมูล", people=people)
    body = {
        "contents": [{"role": "user", "parts": [
            {"file_data": {"file_uri": "https://www.youtube.com/watch?v=" + video_id},
             "video_metadata": {"start_offset": "%ds" % start, "end_offset": "%ds" % end,
                                "fps": float(os.environ.get("VIDEO_FPS", "0.2"))}},
            {"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json",
                             "mediaResolution": "MEDIA_RESOLUTION_LOW"},
    }
    model = pick_model()
    url = "%s/models/%s:generateContent" % (API, model)
    t0 = time.time()
    r = requests.post(url, headers={"x-goog-api-key": api_key(), "Content-Type": "application/json"},
                      data=json.dumps(body), timeout=900)
    if r.status_code in (402, 429):  # 402 = prepaid credits used up, 429 = rate or daily limit
        raise QuotaError("%s %s" % (r.status_code, r.text[:400]))
    if r.status_code != 200:
        raise RuntimeError("Gemini %s: %s" % (r.status_code, r.text[:600]))
    j = r.json()
    try:
        text = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])
    except Exception:
        raise RuntimeError("Gemini empty answer: " + json.dumps(j)[:600])
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(json)?|```$", "", text, flags=re.M).strip()
    data = json.loads(text)
    usage = j.get("usageMetadata", {})
    log("gemini ok %s %s-%s in %.0fs tokens=%s" % (video_id, fmt_mmss(start), fmt_mmss(end),
                                                    time.time() - t0, usage.get("totalTokenCount")))
    normalize(data)
    data["_model"] = model
    data["_usage"] = usage
    return data
