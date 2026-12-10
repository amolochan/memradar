"""Поиск мема по описанию: «мем где девушка беззвучно кричит в ванной».

1. Переводим запрос на английский (бесплатный переводчик Google).
2. Ищем в интернете по Know Your Meme (DuckDuckGo, запасной вариант Bing).
3. Ищем по своей базе: 236 мемов с русскими описаниями и 7 399 названий Know Your Meme.
Ключей и денег не нужно.
"""
import html as _html
import json
import re
from pathlib import Path
from urllib.parse import quote, unquote, urlparse, parse_qs

import requests
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
DB = json.loads((Path(__file__).resolve().parent / "memes_db.json").read_text(encoding="utf-8"))
STOP = set("""мем мема меме мемы мемов мемчик мем где который которая которые как про с со в во на и а но это тот та
то найди найти знайди покажи дай пожалуйста плиз видео відео де який яка які що про з із та й мені мне
meme memes the a an of in on with where who is that video find""".split())


DEBUG = False


def log(*a):
    print("[search]", *a, flush=True)


def stems(text, n=5):
    words = re.findall(r"[a-zа-яёіїєґ0-9]+", (text or "").lower())
    return {w[:n] for w in words if len(w) > 2 and w not in STOP}


def translate(text, to="en"):
    try:
        r = requests.get("https://translate.googleapis.com/translate_a/single",
                         params={"client": "gtx", "sl": "auto", "tl": to, "dt": "t", "q": text},
                         headers={"User-Agent": UA}, timeout=15)
        return "".join(x[0] for x in r.json()[0] if x and x[0])
    except Exception as e:
        log("перевод:", e)
        return ""


def _kym_norm(url, title):
    m = re.match(r"https?://(?:www\.)?knowyourmeme\.com/memes/([\w-]+)", url)
    if not m or m.group(1) in ("all", "popular", "trending", "submissions", "researching", "confirmed"):
        return None
    name = re.split(r"\s*[|\-–]\s*Know Your Meme", title)[0].strip()
    if not name or "knowyourmeme" in name.lower() or "›" in name or len(name) > 80:
        name = m.group(1).replace("-", " ").title()          # заголовок кривой: берём имя из адреса
    return {"name": _html.unescape(name), "url": f"https://knowyourmeme.com/memes/{m.group(1)}"}


def _get(url, **kw):
    r = requests.request(kw.pop("method", "GET"), url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
                         timeout=20, **kw)
    log(urlparse(url).netloc, r.status_code, len(r.text))
    return r


def _ddg(q):
    soup = BeautifulSoup(_get("https://html.duckduckgo.com/html/", method="POST", data={"q": q}).text, "html.parser")
    for a in soup.select("a.result__a"):
        href = a.get("href", "")
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [""])[0])
        yield href, a.get_text(" ", strip=True)


def _bing(q):
    soup = BeautifulSoup(_get("https://www.bing.com/search", params={"q": q, "setlang": "en", "cc": "US"}).text, "html.parser")
    found = 0
    for a in soup.select("li.b_algo h2 a, h2 a[href]"):
        href = a.get("href", "")
        if "bing.com/ck/a" in href:                   # ссылка-редирект: настоящий адрес в параметре u в base64
            u = parse_qs(urlparse(href).query).get("u", [""])[0]
            if u.startswith("a1"):
                import base64
                b = u[2:]
                href = base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8", "ignore")
        found += 1
        yield href, a.get_text(" ", strip=True)
    if not found:
        log("bing: результатов в разметке нет; заголовок страницы:", soup.title.get_text() if soup.title else "")


def _mojeek(q):
    soup = BeautifulSoup(_get("https://www.mojeek.com/search", params={"q": q}).text, "html.parser")
    for a in soup.select("ul.results-standard li a.title, a.title"):
        yield a.get("href", ""), a.get_text(" ", strip=True)


def _yahoo(q):
    soup = BeautifulSoup(_get("https://search.yahoo.com/search", params={"p": q, "ei": "UTF-8"}).text, "html.parser")
    for a in soup.select("div.algo h3 a, h3.title a, a[href*='RU=']"):
        href = a.get("href", "")
        m = re.search(r"/RU=([^/]+)/", href)
        if m:
            href = unquote(m.group(1))
        yield href, a.get_text(" ", strip=True)


def _ddg_lite(q):
    soup = BeautifulSoup(_get("https://lite.duckduckgo.com/lite/", method="POST", data={"q": q}).text, "html.parser")
    for a in soup.select("a.result-link, a[href*='uddg=']"):
        href = a.get("href", "")
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [""])[0])
        yield href, a.get_text(" ", strip=True)


def _brave(q):
    soup = BeautifulSoup(_get("https://search.brave.com/search", params={"q": q, "source": "web"}).text, "html.parser")
    for a in soup.select("a[href^='https://knowyourmeme.com'], a[href^='https://www.knowyourmeme.com']"):
        yield a.get("href", ""), a.get_text(" ", strip=True)


APIFY_TOKEN = __import__("os").getenv("APIFY_TOKEN", "").strip()


def google(q):
    """Google через Apify (apify/google-search-scraper, ≈$0.0035 за страницу выдачи): надёжно работает с серверов GitHub.
    Возвращает (страницы Know Your Meme, прочие результаты)."""
    if not APIFY_TOKEN:
        return [], []
    try:
        r = requests.post("https://api.apify.com/v2/acts/apify~google-search-scraper/run-sync-get-dataset-items",
                          params={"token": APIFY_TOKEN, "timeout": 90},
                          json={"queries": f"{q} site:knowyourmeme.com\n{q}", "maxPagesPerQuery": 1, "resultsPerPage": 10,
                                "countryCode": "us", "languageCode": "en", "mobileResults": False}, timeout=120)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
        pages = r.json()
    except Exception as e:
        log("Google (Apify):", e)
        return [], []
    kym, other, seen = [], [], set()
    for page in pages:
        for o in page.get("organicResults") or []:
            url, title = o.get("url", ""), o.get("title", "")
            h = _kym_norm(url, title)
            if h and h["url"] not in seen:
                seen.add(h["url"])
                kym.append(h)
            elif not h and re.search(r"youtube\.com/watch|tiktok\.com/@|tenor\.com|giphy\.com|imgflip\.com|reddit\.com/r/", url) \
                    and url not in seen:
                seen.add(url)
                other.append({"name": _html.unescape(re.sub(r"\s*[|\-–]\s*(YouTube|TikTok|Tenor|GIPHY|Imgflip|Reddit).*$", "", title)),
                              "url": url, "desc": ""})
    log("Google: KYM", len(kym), "прочее", len(other))
    return kym, other


def web_search(q):
    """[{name, url}] страниц Know Your Meme. Сначала Google через Apify, потом бесплатные поисковики."""
    kym, other = google(q)
    if not (kym or other) and APIFY_TOKEN:
        kym, other = google(q)                       # Apify иногда отвечает ошибкой: вторая попытка
    if kym or other:
        return kym + other
    out, seen = [], set()
    for engine in (_yahoo, _brave, _ddg_lite, _ddg, _bing):
        try:
            for i, (href, title) in enumerate(engine(q + " site:knowyourmeme.com")):
                if i < 6:
                    log("  ", href[:100], "|", title[:60])
                h = _kym_norm(href, title)
                if h and h["url"] not in seen:
                    seen.add(h["url"])
                    out.append(h)
        except Exception as e:
            log(engine.__name__, "ошибка:", e)
        log(engine.__name__, "нашёл", len(out))
        if out and not DEBUG:
            break
    return out


def local_search(q_ru, q_en):
    qs, qe = stems(q_ru), stems(q_en)
    res = []
    for m in DB["local"]:
        st = stems(m["n"] + " " + m["e"] + " " + m["t"]) | stems(m["q"])
        score = len(qs & st) / max(len(qs), 1) + 0.5 * len(qe & st) / max(len(qe), 1)
        if score >= 0.5:
            res.append((score, {"name": m["n"], "desc": m["e"], "q": m["q"],
                                "url": None}))
    for title, slug in DB["kym"]:
        st = stems(title)
        if qe and st:
            score = len(qe & st) / max(len(st), 2)
            if score >= 0.6 and len(qe & st) >= 2:
                res.append((score * 0.9, {"name": title, "desc": "", "q": title,
                                          "url": f"https://knowyourmeme.com/memes/{slug}"}))
    res.sort(key=lambda x: -x[0])
    return [r for _, r in res]


def og_image(url):
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=15)
        m = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', r.text)
        return m.group(1) if m else None
    except Exception:
        return None


def search(query, limit=5):
    q = re.sub(r"^\s*(найди|найти|знайди|покажи|find)\s+(мне\s+|мені\s+)?(мем|meme)?\s*", "", query, flags=re.I).strip() or query
    en = translate(q, "en")
    log("запрос:", q, "→", en)
    web = web_search((en or q) + " meme")
    log("веб:", [h["name"] for h in web][:6])
    local = local_search(q, en)
    out, names = [], set()
    for h in web + local:
        key = re.sub(r"\W+|\b(a|an|the)\b", "", re.sub(r"\(.*?\)", "", h["name"].lower()))
        if key in names:
            continue
        names.add(key)
        out.append(h)
        if len(out) >= limit:
            break
    for h in out:
        h.setdefault("desc", "")
        h["q"] = h.get("q") or h["name"]
        h["yt"] = "https://www.youtube.com/results?search_query=" + quote(h["q"] + " meme")
        h["tt"] = "https://www.tiktok.com/search?q=" + quote(h["q"] + " meme")
    if out and out[0].get("url"):
        out[0]["img"] = og_image(out[0]["url"])
    return out, en


if __name__ == "__main__":
    import sys
    res, en = search(" ".join(sys.argv[1:]) or "темнокожая девушка беззвучно кричит в ванной")
    print(en)
    for r in res:
        print(r)
