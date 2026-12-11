"""TikTok-источник Мем-радара: разделы UA, RU, EN.

Список видео:
  • есть секрет APIFY_TOKEN → Apify (актор harshmaur/tiktok-scraper, ~$0.35 за 1000 видео), профили и хештеги;
  • нет секрета → бесплатно через tikwm.com, только профили (неофициально, может сбоить).
Скачивание видео без водяного знака: tikwm.com → запасной вариант Apify (+$0.01 за видео) → просто ссылка.
"""
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests

APIFY_TOKEN = os.getenv("APIFY_TOKEN", "").strip()
ACTOR = os.getenv("APIFY_TIKTOK_ACTOR", "harshmaur~tiktok-scraper").strip().replace("/", "~")
UA_LETTERS = re.compile(r"[іїєґІЇЄҐ]")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def log(*a):
    print("[tiktok]", *a, flush=True)


def mode():
    return "apify" if APIFY_TOKEN else "tikwm"


def _post(author, vid, text, plays, likes, shares, ts, cover, play=None):
    return {"src": "tiktok", "source": "🎵@" + author, "lang": "ua", "id": f"tt:{vid}",
            "kind": "video", "media": play, "views": int(plays or 0), "reactions": int(likes or 0),
            "forwards": int(shares or 0), "ts": float(ts or time.time()), "text": (text or "")[:300],
            "link": f"https://www.tiktok.com/@{author}/video/{vid}", "thumb": cover, "laugh": 0}


# ---------------------------------------------------------------- Apify
def _apify(payload, timeout=280):
    url = f"https://api.apify.com/v2/acts/{ACTOR}/run-sync-get-dataset-items"
    r = requests.post(url, params={"token": APIFY_TOKEN, "timeout": timeout - 20}, json=payload, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _from_apify(it):
    if it.get("failed") or it.get("error") or it.get("isSlideshow") or it.get("imagePost"):
        return None
    a = it.get("authorMeta") or {}
    author, vid = a.get("name") or a.get("uniqueId"), str(it.get("id") or "")
    if not author or not vid:
        m = re.search(r"tiktok\.com/@([\w.]+)/video/(\d+)", it.get("webVideoUrl", ""))
        if not m:
            return None
        author, vid = m.group(1), m.group(2)
    vm = it.get("videoMeta") or {}
    ts = it.get("createTime")
    if not ts and it.get("createTimeISO"):
        ts = datetime.fromisoformat(it["createTimeISO"].replace("Z", "+00:00")).timestamp()
    media = (it.get("mediaUrls") or [None])[0]
    return _post(author, vid, it.get("text"), it.get("playCount"), it.get("diggCount"), it.get("shareCount"),
                 ts, vm.get("coverUrl") or vm.get("originalCoverUrl"), media)


CYR = re.compile(r"[А-Яа-яЁё]")
LAT = re.compile(r"[A-Za-z]")


RU_ONLY = re.compile(r"[ыэъёЫЭЪЁ]")


def lang_ok(text, lang):
    """Хештеги приносят видео на разных языках: отсеиваем явно чужой язык.
    Подпись из одних эмодзи или хештегов на нужном языке пропускаем."""
    t = text or ""
    body = re.sub(r"#\S+", " ", t)                           # подпись без хештегов
    foreign_en = bool(LAT.search(body)) and not CYR.search(body)  # подпись по-английски
    if lang == "ua":
        return not foreign_en and (bool(UA_LETTERS.search(t)) or not RU_ONLY.search(t))
    if lang == "ru":
        return not foreign_en and bool(CYR.search(t)) and not UA_LETTERS.search(t)
    return not CYR.search(t)


def _since(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=max(hours, 24))).strftime("%Y-%m-%d")


def _job(payload):
    payload.update({"shouldDownloadVideos": False, "shouldDownloadCovers": False,
                    "shouldDownloadAvatars": False, "shouldDownloadMusicCovers": False})
    try:
        return _apify(payload)
    except Exception as e:
        log("Apify ошибка:", e)
        return []


PER_TAG = {"ua": 15, "ru": 8, "en": 8}   # сколько роликов брать с каждого хештега (UA — главный раздел)


def fetch_apify(spec, hours, per_profile=5, per_tag=8):
    """spec = {lang: {"profiles": [...], "hashtags": [...]}}. Задания идут параллельно."""
    from concurrent.futures import ThreadPoolExecutor
    owner = {p.lower(): lg for lg, v in spec.items() for p in v.get("profiles", [])}
    jobs = []
    if owner:
        jobs.append(("profiles", None, {"profiles": list(owner), "resultsPerPage": per_profile, "profileSorting": "latest",
                                        "excludePinnedPosts": True, "oldestPostDateUnified": _since(hours),
                                        "maxItems": per_profile * len(owner)}))
    for lg, v in spec.items():
        if v.get("hashtags"):
            n = PER_TAG.get(lg, per_tag)
            jobs.append(("hashtags", lg, {"hashtags": v["hashtags"], "resultsPerPage": n,
                                          "oldestPostDateUnified": _since(hours), "maxItems": n * len(v["hashtags"])}))
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda j: _job(j[2]), jobs))
    out, report, seen = [], {}, set()
    for (kind, lg, _), items in zip(jobs, results):
        log(f"{kind} {lg or ''}: пришло {len(items)}")
        for it in items:
            p = _from_apify(it)
            if not p or p["id"] in seen:
                continue
            if kind == "profiles":
                p["lang"] = owner.get(p["source"][2:].lower(), "ua")
                key = f"{p['lang'].upper()} {p['source']}"
            else:
                if not lang_ok(p["text"], lg):
                    continue
                p["lang"] = lg
                key = f"{lg.upper()} #хештеги"
            seen.add(p["id"])
            out.append(p)
            report[key] = report.get(key, 0) + 1
        if kind == "profiles":
            for name, lg in owner.items():
                report.setdefault(f"{lg.upper()} 🎵@{name}", 0)
    return out, report


def download_apify(url):
    try:
        items = _apify({"postURLs": [url], "shouldDownloadVideos": True, "resultsPerPage": 1}, timeout=180)
        for it in items:
            for m in it.get("mediaUrls") or []:
                return m
    except Exception as e:
        log("Apify скачивание:", e)
    return None


# ---------------------------------------------------------------- tikwm (бесплатно)
def _tikwm(path, **params):
    r = requests.get("https://www.tikwm.com/api/" + path, params=params, headers={"User-Agent": UA}, timeout=30)
    try:
        j = r.json()
    except ValueError:
        raise RuntimeError(f"HTTP {r.status_code}, не JSON (похоже, tikwm блокирует серверы GitHub): {r.text[:80]!r}")
    if j.get("code") != 0:
        raise RuntimeError(j.get("msg"))
    time.sleep(1.2)                             # бесплатный лимит: 1 запрос в секунду
    return j.get("data") or {}


def fetch_tikwm(spec, hours):
    owner = {p: lg for lg, v in spec.items() for p in v.get("profiles", [])}
    profiles = list(owner)
    cutoff = time.time() - max(hours, 24) * 3600
    out, report = [], {}
    for name in profiles:
        try:
            vids = _tikwm("user/posts", unique_id=name, count=15, cursor=0).get("videos", [])
        except Exception as e:
            log(f"tikwm @{name}:", e)
            vids = []
        n = 0
        for v in vids:
            if v.get("images") or (v.get("create_time") or 0) < cutoff:
                continue
            p = _post(name, v.get("video_id"), v.get("title"), v.get("play_count"), v.get("digg_count"),
                      v.get("share_count"), v.get("create_time"), v.get("cover"), v.get("play"))
            p["lang"] = owner[name]
            out.append(p)
            n += 1
        report[f"{owner[name].upper()} 🎵@{name}"] = n
    return out, report


def direct_download(link):
    """Бесплатно: открываем страницу ролика на tiktok.com, берём адрес видео из встроенных данных
    и скачиваем его с теми же куками. Возвращает байты mp4 или None."""
    import json as _json
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.tiktok.com/"})
    try:
        r = sess.get(link, timeout=25)
        m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', r.text, re.S)
        if not m:
            log("tiktok.com: нет данных на странице, HTTP", r.status_code, len(r.text))
            return None
        d = _json.loads(m.group(1))
        item = d["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
        v = item.get("video", {})
        urls = [v.get("playAddr"), v.get("downloadAddr")] + \
               [u for b in v.get("bitrateInfo", []) for u in (b.get("PlayAddr", {}).get("UrlList") or [])]
        for u in [x for x in urls if x]:
            vr = sess.get(u, timeout=60, headers={"Range": "bytes=0-"})
            c = vr.content
            if vr.status_code in (200, 206) and c[4:8] == b"ftyp" and 50_000 < len(c) < 49_000_000:
                log(f"tiktok.com: скачал бесплатно {len(c) // 1024} КБ")
                return c
            log("tiktok.com: видео HTTP", vr.status_code, len(vr.content))
    except Exception as e:
        log("tiktok.com:", e)
    return None


def video_url(p, allow_paid=True):
    """Прямая ссылка на mp4 без водяного знака (ссылки TikTok живут недолго, поэтому берём перед отправкой)."""
    try:
        d = _tikwm("", url=p["link"], hd=0)
        if d.get("play"):
            return d["play"], False
    except Exception as e:
        log("tikwm видео:", e)
    if APIFY_TOKEN and allow_paid:
        return download_apify(p["link"]), True
    return None, False


def fetch(spec, hours):
    if APIFY_TOKEN:
        return fetch_apify(spec, hours)
    return fetch_tikwm(spec, hours)
