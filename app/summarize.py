"""Step 2 — ask Gemini to watch one 20-minute piece of the YouTube video and
return cards (who spoke, party, topic, minister targeted, short neutral summary).

Gemini fetches the public YouTube video itself (official "YouTube URL" input),
so this server never downloads the stream.
"""
import json, os, re, time
import requests
from util import log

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


PROMPT = """คุณคือผู้ช่วยจดบันทึกการประชุมสภาที่เป็นกลางทางการเมืองอย่างเคร่งครัด
บริบท: {context}
คลิปนี้คือช่วงเวลา {clip_from} ถึง {clip_to} ของวิดีโอถ่ายทอดสด (เวลาในคำตอบให้นับจากต้นคลิปนี้ เริ่มที่ 00:00)
ช่วงก่อนหน้า: {previous}
{people}
งาน: แบ่งคลิปเป็นช่วงตามผู้พูด แล้วตอบเป็น JSON เท่านั้น ตามรูปแบบนี้
{{
  "segments": [
    {{"start": "MM:SS", "end": "MM:SS",
      "kind": "speech | protest | chair | break | other",
      "speaker": "ชื่อ นามสกุล ตามป้ายชื่อบนจอหรือที่ประธานเรียก หรือ null ถ้าไม่แน่ใจ",
      "party": "ชื่อพรรค หรือ null",
      "side": "opposition | government | cabinet | chair | other",
      "role": "ตำแหน่งสั้น ๆ เช่น สส.บัญชีรายชื่อ, รมว.คลัง, ประธานสภา หรือ null",
      "topic": "หัวข้อสั้นไม่เกิน 12 คำ",
      "ministers": ["ชื่อรัฐมนตรีที่ถูกพาดพิงหรือถูกอภิปรายในช่วงนี้"],
      "summary": "สรุป 1-3 ประโยค",
      "confidence": "high | medium | low"}}
  ],
  "protests": [
    {{"time": "MM:SS", "by": "ผู้ประท้วง หรือ null", "party": "พรรค หรือ null", "against": "ผู้ถูกประท้วง หรือ null", "reason": "เหตุผลสั้น ๆ"}}
  ],
  "phrases": [
    {{"phrase": "คำหรือวลีที่ถูกพูดซ้ำบ่อยในคลิปนี้", "side": "opposition | government | cabinet | chair", "count": 3}}
  ]
}}
กติกา:
1. ระบุตัวผู้พูดจากป้ายชื่อบนจอหรือการเรียกชื่อของประธานเท่านั้น ห้ามเดา ถ้าไม่แน่ใจให้ใส่ null และ confidence เป็น low
2. side: opposition = สส.ฝ่ายค้าน, government = สส.ฝ่ายรัฐบาล, cabinet = นายกฯ/รัฐมนตรีที่ชี้แจง, chair = ประธาน/รองประธาน
3. summary ต้องเป็นกลาง เขียนแบบรายงานคำพูด เช่น "อภิปรายว่า", "กล่าวหาว่า", "ชี้แจงว่า" ห้ามสรุปว่าข้อกล่าวหาเป็นจริง ห้ามใส่ความเห็นหรือคำตัดสินของคุณเอง
4. ช่วงพัก ช่วงโฆษณา หรือภาพนิ่ง ให้ kind เป็น break
5. ถ้าคลิปไม่มีการประชุมเลย ให้ segments เป็นรายการว่าง
6. phrases ใส่ไม่เกิน 15 รายการ เป็นคำสำคัญเชิงเนื้อหา ไม่ใช่คำทั่วไป
"""


def fmt_mmss(sec):
    sec = int(sec)
    return "%d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)


def summarize_window(video_id, start, end, prof, previous=""):
    people = ""
    if prof.get("people_hint"):
        people = "รายชื่อที่อาจปรากฏ (ใช้ช่วยสะกดชื่อเท่านั้น): " + ", ".join(prof["people_hint"][:300])
    prompt = PROMPT.format(context=prof.get("context", ""), clip_from=fmt_mmss(start), clip_to=fmt_mmss(end),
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
    if r.status_code == 429:
        raise QuotaError(r.text[:400])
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
    data["_model"] = model
    data["_usage"] = usage
    return data
