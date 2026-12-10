"""TikTok-источник Мем-радара (только UA).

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


def fetch_apify(profiles, hashtags, hours, per_profile=6, per_tag=10):
    since = (datetime.now(timezone.utc) - timedelta(hours=max(hours, 24))).strftime("%Y-%m-%d")
    out, report = [], {}
    jobs = []
    if profiles:
        jobs.append({"profiles": profiles, "resultsPerPage": per_profile, "profileSorting": "latest",
                     "excludePinnedPosts": True})
    if hashtags:
        jobs.append({"hashtags": hashtags, "resultsPerPage": per_tag})
    for job in jobs:
        job.update({"oldestPostDateUnified": since, "shouldDownloadVideos": False, "shouldDownloadCovers": False,
                    "shouldDownloadAvatars": False, "shouldDownloadMusicCovers": False,
                    "maxItems": per_profile * len(profiles) + per_tag * len(hashtags)})
        try:
            items = _apify(job)
        except Exception as e:
            log("Apify ошибка:", e)
            continue
        for it in items:
            p = _from_apify(it)
            key = None
            if "hashtags" in job:
                if p and not UA_LETTERS.search(p["text"]):
                    continue                    # хештеги приносят и русский контент: оставляем украинский
                key = "#хештеги"
            elif p:
                key = p["source"]
            if p:
                out.append(p)
                report[key] = report.get(key, 0) + 1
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


def fetch_tikwm(profiles, hours):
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
            out.append(_post(name, v.get("video_id"), v.get("title"), v.get("play_count"), v.get("digg_count"),
                             v.get("share_count"), v.get("create_time"), v.get("cover"), v.get("play")))
            n += 1
        report["🎵@" + name] = n
    return out, report


def video_url(p):
    """Прямая ссылка на mp4 без водяного знака (ссылки TikTok живут недолго, поэтому берём перед отправкой)."""
    try:
        d = _tikwm("", url=p["link"], hd=0)
        if d.get("play"):
            return d["play"]
    except Exception as e:
        log("tikwm видео:", e)
    if APIFY_TOKEN:
        return download_apify(p["link"])
    return None


def fetch(profiles, hashtags, hours):
    if APIFY_TOKEN:
        return fetch_apify(profiles, hashtags, hours)
    return fetch_tikwm(profiles, hours)
