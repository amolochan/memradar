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
LLM_MODEL = __import__("os").getenv("MEME_LLM_MODEL", "claude-haiku-5-5").strip()


def llm_json(prompt, max_tokens=600):
    """Claude Haiku: короткий ответ строго в JSON. Нет ключа или ошибка → None."""
    if not ANTHROPIC_KEY:
        return None
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=40,
                          headers={"x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01",
                                   "content-type": "application/json"},
                          json={"model": LLM_MODEL, "max_tokens": max_tokens,
                                "messages": [{"role": "user", "content": prompt}]})
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            log("LLM: нет JSON в ответе:", text[:300])
            return None
        try:
            return json.loads(m.group(0))
        except ValueError:
            log("LLM: кривой JSON:", m.group(0)[:300])
            return None
    except Exception as e:
        log("LLM:", e)
        return None


def expand(q, en):
    """Haiku угадывает название мема и составляет поисковые запросы."""
    j = llm_json(
        "Пользователь ищет интернет-мем по описанию (часто это видео-шаблон для монтажа).\n"
        f"Описание: «{q}»\n\n"
        "Ответь только JSON без пояснений:\n"
        '{"en": "описание на английском, 5-10 слов", '
        '"guesses": ["до 3 вероятных англ. названий этого мема, как на Know Your Meme или YouTube"], '
        '"keywords": "3-6 англ. ключевых слов для поиска видео-шаблона"}') or {}
    guesses = [g for g in j.get("guesses", []) if isinstance(g, str)][:3]
    return (j.get("en") or en or q), guesses, j.get("keywords") or ""


def rerank(q, cands, limit):
    """Haiku читает заголовки и описания найденного и оставляет то, что совпадает с описанием."""
    if not cands or not ANTHROPIC_KEY:
        return cands[:limit]
    lst = "\n".join(f"{i}. [{c['kind']}, {c.get('lang', '?')}] {c['name']} — {c.get('desc', '')[:160]}" for i, c in enumerate(cands[:25]))
    j = llm_json(
        f"Пользователь ищет мем: «{q}».\nНайденные варианты:\n{lst}\n\n"
        "Выбери до 3 вариантов, которые действительно являются этим мемом (само видео мема, его шаблон или страница о нём), "
        "от лучшего к худшему. Не выбирай рекламу, уроки, обзоры программ, комментарии, подборки на другую тему "
        "и всё, что явно о другом. Если ничего не подходит, верни пустой список. Если описание на русском или украинском и есть русскоязычный мем "
        "с такой фразой или сюжетом, ставь его первым. Ответь только JSON: "
        '{"pick": [номера через запятую], "why": "почему лучший вариант подходит, 1 короткая фраза по-русски"}') or {}
    log("LLM выбор:", j)
    if "pick" not in j:                              # Haiku не ответил: берём по порядку
        return cands[:limit]
    pick = []
    for i in j.get("pick", []):
        try:
            i = int(i)
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(cands):
            pick.append(i)
    if not pick:
        return []                                    # Haiku считает, что ничего не подходит
    out = []
    for i in pick[:limit]:
        c = dict(cands[i])
        why = j.get("why")
        c["desc"] = why if isinstance(why, str) and not out else ""   # только пояснение Haiku, без сниппетов с рекламой
        out.append(c)
    return out


def search(query, limit=1):
    q = re.sub(r"^\s*(найди|найти|знайди|покажи|find)\s+(мне\s+|мені\s+)?(мем|meme)?\s*", "", query, flags=re.I).strip() or query
    en = translate(q, "en")
    en, guesses, kw = expand(q, en)
    log("запрос:", q, "→", en, "| догадки:", guesses)
    cyr = bool(re.search(r"[а-яёіїєґ]", q, re.I))
    queries = [f"{en} meme site:knowyourmeme.com",
               f"{kw or en} meme template green screen site:youtube.com"]
    queries += [f'"{g}" meme' for g in guesses[:1]]
    ru_queries = [f"{q} мем", f"{q} мем футаж хромакей site:youtube.com"] if cyr else []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:                # русская и английская выдача параллельно
        f_ru = ex.submit(google, ru_queries, "ru")
        f_en = ex.submit(google, queries, "en")
        ru, en_c = f_ru.result(), f_en.result()
    if not (ru or en_c) and APIFY_TOKEN:
        ru, en_c = google(ru_queries, "ru"), google(queries, "en")   # Apify иногда отвечает ошибкой: повтор
    cands = ru + en_c
    if not cands:
        cands = [dict(h, kind="kym") for h in web_search(en + " meme")]
    local = [dict(h, kind="local") for h in local_search(q, en + " " + " ".join(guesses))]
    # сначала KYM, потом видео-шаблоны, потом своя база; дубли по названию убираем
    pool, names = [], set()
    if cyr:   # спросили по-русски: сначала русская выдача и своя база с русскими описаниями
        ordered = [h for h in cands if h.get("lang") == "ru"] + local + [h for h in cands if h.get("lang") != "ru"]
    else:
        ordered = sorted(cands, key=lambda c: {"kym": 0, "video": 1}.get(c["kind"], 2)) + local
    for h in ordered:
        key = re.sub(r"\W+|\b(a|an|the)\b", "", re.sub(r"\(.*?\)", "", h["name"].lower()))
        if key and key not in names:
            names.add(key)
            pool.append(h)
    if not ANTHROPIC_KEY and not cyr:                # без Haiku: 3 из KYM/базы + 2 видео-шаблона
        pool = [h for h in pool if h["kind"] != "video"][:limit - 2] + [h for h in pool if h["kind"] == "video"][:2]
    if not ANTHROPIC_KEY:
        for h in pool:
            if h["kind"] != "local":
                h["desc"] = ""                       # сниппеты из выдачи часто с рекламой: не показываем
    out = rerank(q, pool, limit)
    for h in out:
        h.setdefault("desc", "")
        h["q"] = h.get("q") or h["name"]
        h["yt"] = "https://www.youtube.com/results?search_query=" + quote(h["q"] + " meme template")
        h["tt"] = "https://www.tiktok.com/search?q=" + quote(h["q"] + " meme")
    log("итог:", [h["name"] for h in out])
    return out, en


if __name__ == "__main__":
    import sys
    res, en = search(" ".join(sys.argv[1:]) or "темнокожая девушка беззвучно кричит в ванной")
    print(en)
    for r in res:
        print(r)
