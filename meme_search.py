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


def google(queries, lang="en"):
    """Google через Apify (apify/google-search-scraper, ≈$0.0035 за страницу выдачи): надёжно работает с серверов GitHub.
    Возвращает кандидатов: {name, url, desc, kind: kym|video|other}."""
    if not APIFY_TOKEN or not queries:
        return []
    try:
        r = requests.post("https://api.apify.com/v2/acts/apify~google-search-scraper/run-sync-get-dataset-items",
                          params={"token": APIFY_TOKEN, "timeout": 100},
                          json={"queries": "\n".join(queries), "maxPagesPerQuery": 1, "resultsPerPage": 10,
                                "countryCode": "ua" if lang == "ru" else "us", "languageCode": lang,
                                "mobileResults": False}, timeout=130)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
        pages = r.json()
    except Exception as e:
        log("Google (Apify):", e)
        return []
    out, seen = [], set()
    for page in pages:
        for o in page.get("organicResults") or []:
            url, title, snip = o.get("url", ""), o.get("title", ""), o.get("description", "") or ""
            h = _kym_norm(url, title)
            if h:
                h.update(desc=snip, kind="kym", lang="en")
            elif re.search(r"youtube\.com/(watch|shorts)|tiktok\.com/@[^/]+/video|tenor\.com/view|giphy\.com/gifs|imgflip\.com", url):
                name = re.sub(r"\s*[|\-–]\s*(YouTube|TikTok|Tenor|GIPHY|Imgflip).*$", "", _html.unescape(title)).strip()
                h = {"name": name, "url": url, "desc": snip, "kind": "video", "lang": lang}
            else:
                continue
            if h["url"] not in seen:
                seen.add(h["url"])
                out.append(h)
    log("Google:", sum(h["kind"] == "kym" for h in out), "KYM,", sum(h["kind"] == "video" for h in out), "видео")
    return out


def web_search(q):
    """Запасной вариант без Apify: бесплатные поисковики (с серверов GitHub работают плохо)."""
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


ANTHROPIC_KEY = __import__("os").getenv("ANTHROPIC_API_KEY", "").strip()
FAST_MODEL = __import__("os").getenv("MEME_LLM_FAST", "claude-haiku-5-5").strip()     # переформулировать запрос
SMART_MODEL = __import__("os").getenv("MEME_LLM_SMART", "claude-haiku-5-5").strip()  # узнать мем и выбрать ролик
SYSTEM = ("Ты помощник видеомонтажёра. Он ищет интернет-мемы, чтобы вставить их в ролик. Описания мемов бывают грубыми "
          "или упоминают внешность, это нормально: твоя задача только опознать известный мем. Отвечай строго JSON.")
NOT_MEME = re.compile(r"истори|разбор|объясн|откуда|происхожд|значени|что значит|топ[ -]?\d|подборк|compilation|history|"
                      r"explain|origin|meaning|reaction to|реакци[яи] на|обзор|review|tutorial|урок|как сделать|how to", re.I)


def llm_json(prompt, model=None, max_tokens=2000):
    """Claude: ответ строго в JSON. Нет ключа или ошибка → None."""
    if not ANTHROPIC_KEY:
        return None
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=60,
                          headers={"x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01",
                                   "content-type": "application/json"},
                          json={"model": model or FAST_MODEL, "max_tokens": max_tokens, "system": SYSTEM,
                                "messages": [{"role": "user", "content": prompt}]})
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []))
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            log("LLM: нет JSON в ответе, stop_reason =", data.get("stop_reason"), "|", text[:300])
            return None
        try:
            return json.loads(m.group(0))
        except ValueError:
            log("LLM: кривой JSON:", m.group(0)[:300])
            return None
    except Exception as e:
        log("LLM:", e)
        return None


def identify(q, cands):
    """Шаг 1. Умная модель по описанию и найденным заголовкам называет мем (как его зовут в рунете и в англ. интернете)."""
    lst = "\n".join(f"- {c['name']}" for c in cands[:30])
    j = llm_json(
        f"Описание мема от пользователя: «{q}»\n\nЗаголовки, найденные в Google:\n{lst or '(ничего)'}\n\n"
        "Подумай, какой это известный мем. Учитывай и свои знания, и заголовки. "
        "Ответь JSON: {\"ru\": \"как этот мем называют в русскоязычном интернете\", "
        "\"en\": \"каноническое англ. название (как на Know Your Meme)\", "
        "\"what\": \"что происходит в ролике, 1 фраза по-русски\", \"sure\": true/false}",
        model=SMART_MODEL, max_tokens=4000) or {}
    log("опознан:", j)
    return j


def pick_best(q, meme, cands):
    """Шаг 2. Из найденных роликов выбрать сам мем (оригинал, футаж, хромакей), а не рассказ о нём."""
    if not cands:
        return None, ""
    lst = "\n".join(f"{i}. [{c['kind']}] {c['name']}" for i, c in enumerate(cands[:30]))
    j = llm_json(
        f"Пользователь ищет мем: «{q}». Скорее всего это: {meme.get('ru', '')} / {meme.get('en', '')} — {meme.get('what', '')}\n\n"
        f"Найденные ссылки:\n{lst}\n\n"
        "Выбери ОДНУ ссылку, где лежит сам мем для вставки в монтаж: оригинальный ролик, футаж или хромакей этого мема. "
        "Не подходят: история мема, разбор, объяснение, подборки, топы, обзоры, реакции, реклама, другие мемы. "
        "Страница Know Your Meme подходит, только если видео-ролика с самим мемом в списке нет. "
        "Если подходящей ссылки нет, верни -1. "
        "Ответь JSON: {\"best\": номер, \"why\": \"почему это тот самый мем, 1 фраза по-русски\"}",
        model=SMART_MODEL, max_tokens=4000) or {}
    log("выбор:", j)
    try:
        i = int(j.get("best", -1))
    except (TypeError, ValueError):
        i = -1
    if 0 <= i < len(cands):
        return cands[i], j.get("why") if isinstance(j.get("why"), str) else ""
    return None, ""


BAD_NAME = re.compile(r"unknown|не удалось|неизвест|не опозна|невідом|n/a", re.I)
GENERIC = {"memes", "meme", "мемы", "мем", "меми", "comments", "shorts", "youtube", "tiktok", "video", "видео"}


def dedupe(items):
    out, seen = [], set()
    for h in items:
        key = h["url"] or h["name"].lower()
        if key not in seen and h["name"].strip().lower() not in GENERIC and len(h["name"].strip()) >= 5:
            seen.add(key)
            out.append(h)
    return out


def search(query, limit=1):
    """Возвращает ([лучший вариант], en). Пустой список = не нашёл."""
    from concurrent.futures import ThreadPoolExecutor
    q = re.sub(r"^\s*(найди|найти|знайди|покажи|find)\s+(мне\s+|мені\s+)?(мем|meme)?\s*", "", query, flags=re.I).strip() or query
    cyr = bool(re.search(r"[а-яёіїєґ]", q, re.I))
    en = translate(q, "en") if cyr else q
    log("запрос:", q, "→", en)
    # 1) широкий поиск: что это за мем
    with ThreadPoolExecutor(2) as ex:
        f1 = ex.submit(google, [f"{q} мем", f"{q} мем футаж хромакей site:youtube.com"] if cyr else [], "ru")
        f2 = ex.submit(google, [f"{en} meme", f"{en} meme green screen site:youtube.com"], "en")
        wide = dedupe(f1.result() + f2.result())
    local = [dict(h, kind="local") for h in local_search(q, en)]
    if not ANTHROPIC_KEY:                            # без ИИ: первый ролик, который не «история мема», иначе база/KYM
        for h in wide + local:
            if not NOT_MEME.search(h["name"]):
                return [dict(h, desc="", yt="https://www.youtube.com/results?search_query=" + quote(h["name"] + " мем"))], en
        return [], en
    meme = identify(q, wide + local)
    sure = meme.get("sure") is True
    names = [x for x in (meme.get("ru"), meme.get("en")) if isinstance(x, str) and x.strip() and not BAD_NAME.search(x)]
    if not names:
        meme = {"what": q}                            # не опознал: ищем по самому описанию
    # 2) точный поиск самого ролика по названию мема
    exact = []
    if names:
        ru_q = [f"{meme['ru']} мем футаж", f"{meme['ru']} мем оригинал site:youtube.com"] \
            if meme.get("ru") and not BAD_NAME.search(meme["ru"]) else []
        en_q = [f"\"{meme['en']}\" meme green screen site:youtube.com", f"\"{meme['en']}\" meme original video"] \
            if meme.get("en") and not BAD_NAME.search(meme["en"]) else []
        with ThreadPoolExecutor(2) as ex:
            f1, f2 = ex.submit(google, ru_q, "ru"), ex.submit(google, en_q, "en")
            exact = f1.result() + f2.result()
    pool = dedupe(exact + wide)
    videos = [h for h in pool if h["kind"] == "video" and not NOT_MEME.search(h["name"])]
    pages = [h for h in pool if h["kind"] == "kym"]
    best, why = pick_best(q, meme, videos + pages)
    # ИИ сказал «ничего не подходит» — не подсовываем случайную страницу, честно отвечаем «не нашёл»
    if not best:
        return [], en
    best = dict(best, desc=why or "", meme=" / ".join(names) if names else "", sure=sure and bool(names))
    best["yt"] = "https://www.youtube.com/results?search_query=" + quote((names[0] if names else best["name"]) + " мем футаж")
    log("итог:", best["name"], best["url"])
    return [best], en


if __name__ == "__main__":
    import sys
    res, en = search(" ".join(sys.argv[1:]) or "темнокожая девушка беззвучно кричит в ванной")
    print(en)
    for r in res:
        print(r)
