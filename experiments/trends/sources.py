#!/usr/bin/env python3
"""Fuentes públicas del test de viabilidad (sin login, sin claves, solo 443).

Regiones: solo EE. UU., Reino Unido y Europa (prioridad EE. UU.).
Ruido de TikTok Shop / rebajas: se descarta en is_shop_noise().
YouTube trending se dejó de usar (no devolvió datos en la prueba anterior).
Reddit se limita a pocos subs y títulos cortos; si hay 429 se omite.

Señal en X (sin API ni login), en este orden:
  1) Tendencias oficiales de X vía trends24.in (páginas públicas US/GB/Europa).
  2) Búsqueda de menciones recientes en RSS de instancias públicas de Nitter
     (probado 22-nov-2026: nitter.meowing.monster / ruf.st responde; otras
     suelen dar 403/429/451). Ritmo bajo (~1 req/s, solo candidatos que suben).
  3) Si Nitter falla del todo, no se marca 'aparece en X' con Google/KYM:
     esas fuentes no demuestran presencia en X (Google News mezcla canciones
     y noticias). Se documenta el fallo y no hay ALERTA.
"""
from __future__ import annotations
import json, re, time, urllib.request, urllib.parse, urllib.error, ssl, html
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from http.cookiejar import CookieJar

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36"
CET = timezone(timedelta(hours=1))
CTX = ssl.create_default_context()
CC_HDR = {
    "agw-js-conv": "str",
    "Origin": "https://ads.tiktok.com",
    "Referer": "https://ads.tiktok.com/creative/creativeCenter/trends/hashtag",
    "Cookie": "creative_one_locale=en; lang_type=en",
}
# Solo EE. UU., Reino Unido y Europa. Prioridad: US primero.
CC_COUNTRIES = [
    "US", "GB",
    "ES", "FR", "DE", "IT", "NL", "PL", "PT", "IE", "BE", "AT", "SE", "CH",
]
CC_RANGES = [7, 30, 90]
# Reddit reducido: en la prueba anterior casi todas las peticiones daban 429.
REDDIT_SUBS = ["memeeconomy", "dankmemes"]
GTRENDS_GEOS = ["US", "GB", "ES", "FR", "DE", "IT", "NL", "PL", "PT", "IE"]
STOP = {
    "fyp", "foryou", "foryoupage", "viral", "trending", "trend", "tiktok", "live",
    "comedy", "news", "meme", "memes", "music", "dance", "love", "funny",
}

# Ruido de tienda / rebajas (exacto, tras normalizar)
SHOP_EXACT = {
    "blackfriday", "cybermonday", "buenfin", "ciberlunes", "viernesnegro",
    "sale", "sales", "deal", "deals", "haul", "hauls", "discount", "discounts",
    "promo", "promos", "promotion", "promotions", "shopping", "coupon", "coupons",
    "clearance", "flashsale", "primesale", "primeday", "amazondeals", "amazonfinds",
    "musthave", "musthaves", "onsale", "steals", "bargain", "bargains",
    "tiktokshop", "tiktokmademebuyit", "shopwithme", "tokopedia", "shopee", "lazada",
    "1111", "1212", "singlesday", "singlesday1111", "hotsale", "rebajas",
    "ofertas", "descuento", "descuentos", "oferta", "compras", "compra",
}
# Subcadenas claras de campañas de shop / calendar sales
SHOP_SUBSTR = (
    "tiktokshop", "tiktokmademebuyit", "blackfriday", "cybermonday",
    "buenfin", "ciberlunes", "viernesnegro", "flashsale", "singlesday",
    "amazonfinds", "amazondeals", "shopwithme", "primesale", "primeday",
    "hotsale", "tokopedia",
)
SHOP_RE = re.compile(
    r"(11\.?11|12\.?12|black\s*friday|cyber\s*monday|buen\s*fin|"
    r"single'?s?\s*day|prime\s*day|tiktok\s*shop)",
    re.I,
)

# Coin "con volumen real"
REAL_VOL24 = 10_000   # USD
REAL_LIQ = 1_000      # USD; liquidez de verdad, no un par vacío

# X / Nitter
NITTER_HOSTS = [
    "https://nitter.meowing.monster",
    "https://nitter.mizuki.st",
    "https://ruf.st",
    "https://nitter.jaydenha.uk",
]
TRENDS24_REGIONS = [
    ("US", "https://trends24.in/united-states/"),
    ("GB", "https://trends24.in/united-kingdom/"),
    ("ES", "https://trends24.in/spain/"),
    ("FR", "https://trends24.in/france/"),
    ("DE", "https://trends24.in/germany/"),
    ("IT", "https://trends24.in/italy/"),
    ("NL", "https://trends24.in/netherlands/"),
    ("PL", "https://trends24.in/poland/"),
    ("IE", "https://trends24.in/ireland/"),
    ("PT", "https://trends24.in/portugal/"),
]
X_MENTIONS_DAYS = 7
X_MENTIONS_MIN = 3  # umbral para 'aparece en X' (menos = mención débil, no ALERTA)
X_TRENDS_HOURS = 12
# Palabras demasiado genéricas: no generan ALERTA aunque haya muchos tweets con esa palabra.
GENERIC_NO_ALERT = {
    "token", "tokens", "jeton", "jetons", "coin", "coins", "meme", "memes",
    "news", "game", "games", "shop", "live", "love", "music", "dance",
}


def now_ms():
    return int(time.time() * 1000)

def iso(ms=None):
    ms = now_ms() if ms is None else ms
    return datetime.fromtimestamp(ms / 1000, CET).strftime("%Y-%m-%d %H:%M CET")

def norm(s):
    return re.sub(r"[^0-9a-z\u00c0-\uffff]", "", (s or "").lower())

def is_shop_noise(term):
    """True si el término es de TikTok Shop, rebajas o compras."""
    raw = (term or "").strip()
    key = norm(raw)
    if not key:
        return False
    if key in SHOP_EXACT:
        return True
    if any(s in key for s in SHOP_SUBSTR):
        return True
    if SHOP_RE.search(raw) or SHOP_RE.search(key):
        return True
    # 1111 / 1212 pegados al hashtag (promomakan1111, tiktokshopbr1212)
    if re.search(r"11\.?11|12\.?12", raw) or re.search(r"(11\s*11|12\s*12|1111|1212)$", key):
        return True
    if key.endswith("haul") or key.endswith("hauls"):
        return True
    return False

def http(url, headers=None, data=None, timeout=20, retries=2):
    h = {"User-Agent": UA, "Accept": "application/json, text/xml, application/rss+xml, text/html, */*"}
    if headers:
        h.update(headers)
    body = None
    if data is not None and not isinstance(data, (bytes, bytearray)):
        body = json.dumps(data).encode()
        h.setdefault("Content-Type", "application/json")
    elif data is not None:
        body = data
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=h)
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                return r.status, r.read(), dict(r.headers), r.geturl()
        except urllib.error.HTTPError as e:
            try:
                b = e.read()
            except Exception:
                b = b""
            if e.code in (429, 500, 502, 503) and i < retries:
                time.sleep(2 + i * 3)
                last = (e.code, b)
                continue
            return e.code, b, {}, url
        except Exception as e:
            last = (None, str(e).encode())
            if i < retries:
                time.sleep(1 + i)
                continue
            return None, last[1], {}, url
    return (last or (None, b"", {}, url))[0], (last or (None, b""))[1], {}, url

# ---------- TikTok Creative Center ----------
def fetch_cc(countries=None, ranges=None):
    countries = countries or CC_COUNTRIES
    ranges = ranges or CC_RANGES
    by = {}
    errors = []
    for tr in ranges:
        for cc in countries:
            code, raw, _, _ = http(
                "https://ads.tiktok.com/CreativeOne/KnowledgeAPI/GetHashtagList",
                CC_HDR, {"timeRange": tr, "countryCode": cc, "page": 1, "limit": 20},
            )
            try:
                d = json.loads(raw)
            except Exception as e:
                errors.append(f"{cc}/{tr}d: {e} HTTP {code}")
                time.sleep(0.2)
                continue
            if (d.get("BaseResp") or {}).get("StatusCode") != 0:
                errors.append(f"{cc}/{tr}d: {d.get('BaseResp')}")
                time.sleep(0.2)
                continue
            for it in d.get("items") or []:
                name = it.get("hashtagName") or ""
                key = norm(name)
                if not key or is_shop_noise(name):
                    continue
                curve = [{"t": int(x.get("timestamp") or 0), "v": float(x.get("value") or 0)}
                         for x in (it.get("popularityCurve") or [])]
                rec = by.setdefault(key, {
                    "term": name, "source": "tiktok_cc", "kind": "hashtag",
                    "countries": [], "period_days": tr, "rank": int(it.get("rankIndex") or 0),
                    "posts": int(it.get("publishCnt") or 0), "views": int(it.get("vv") or 0),
                    "curve": curve, "creators": [], "url": f"https://www.tiktok.com/tag/{urllib.parse.quote(name)}",
                })
                if cc not in rec["countries"]:
                    rec["countries"].append(cc)
                if tr < rec["period_days"]:
                    rec["period_days"] = tr
                    rec["rank"] = int(it.get("rankIndex") or 0)
                    rec["posts"] = int(it.get("publishCnt") or 0)
                    rec["views"] = int(it.get("vv") or 0)
                    rec["curve"] = curve
                for c in it.get("topCreators") or []:
                    if c.get("handleName"):
                        rec["creators"].append(c["handleName"])
            time.sleep(0.25)
    for rec in by.values():
        rec["creators"] = list(dict.fromkeys(rec["creators"]))[:8]
        rec["velocity"] = cc_velocity(rec["curve"])
        rec["rising"] = rec["velocity"] >= 8  # subida clara en la curva de 0-100
    return list(by.values()), errors

def cc_velocity(curve):
    """Puntos de popularidad 0-100 por día. Devuelve la pendiente reciente (últimos vs primeros)."""
    if not curve or len(curve) < 2:
        return 0.0
    vals = [p["v"] for p in curve]
    first, last, peak = vals[0], vals[-1], max(vals)
    mid = vals[len(vals)//2] if vals else 0
    # + si está subiendo hacia el máximo; - si ya bajó
    rise = last - first
    recent = last - mid
    if peak > 0 and last < peak * 0.6:
        return round(rise * 0.3 + recent, 1)
    return round(rise * 0.7 + recent * 0.3, 1)

# ---------- Google Trends ----------
_g_opener = None

def _gtrends_session():
    global _g_opener
    if _g_opener is None:
        cj = CookieJar()
        _g_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        _g_opener.addheaders = [("User-Agent", UA)]
        try:
            _g_opener.open("https://trends.google.com/trending?geo=US", timeout=20)
        except Exception:
            pass
        time.sleep(1)
    return _g_opener

def fetch_gtrends_rss(geos=None):
    geos = geos or GTRENDS_GEOS
    out, errors = [], []
    for geo in geos:
        code, raw, _, _ = http(f"https://trends.google.com/trending/rss?geo={geo}")
        if code != 200 or not raw.startswith(b"<?xml"):
            errors.append(f"rss {geo}: HTTP {code}")
            continue
        try:
            root = ET.fromstring(raw)
        except Exception as e:
            errors.append(f"rss {geo}: {e}")
            continue
        ns = {"ht": "https://trends.google.com/trending/rss"}
        for it in root.findall(".//item"):
            title = (it.findtext("title") or "").strip()
            if is_shop_noise(title):
                continue
            traffic = it.findtext("ht:approx_traffic", namespaces=ns) or it.findtext("{https://trends.google.com/trending/rss}approx_traffic") or ""
            pub = it.findtext("pubDate")
            try:
                pub_dt = parsedate_to_datetime(pub) if pub else None
                pub_ms = int(pub_dt.timestamp() * 1000) if pub_dt else None
            except Exception:
                pub_ms = None
            news = [n.findtext("{https://trends.google.com/trending/rss}news_item_title")
                    for n in it.findall("{https://trends.google.com/trending/rss}news_item")]
            news = [x for x in news if x][:4]
            ntraffic = int(re.sub(r"[^\d]", "", traffic) or 0)
            out.append({
                "term": title, "source": "gtrends_rss", "kind": "search",
                "geo": geo, "traffic": traffic, "traffic_n": ntraffic,
                "pub_ms": pub_ms, "pub": iso(pub_ms) if pub_ms else pub,
                "news": news, "url": f"https://trends.google.com/trends/explore?q={urllib.parse.quote(title)}",
                "velocity": min(ntraffic / 50.0, 100),
            })
        time.sleep(0.2)
    return out, errors

def fetch_gtrends_series(term, window="2026-09-01 2026-11-15"):
    """Serie de interés 0-100. Devuelve (points, first_nonzero_ms, error). Requiere cookie (visita previa)."""
    op = _gtrends_session()
    req = {"comparisonItem": [{"keyword": term, "geo": "", "time": window}], "category": 0, "property": ""}
    url = "https://trends.google.com/trends/api/explore?hl=en-US&tz=-60&req=" + urllib.parse.quote(json.dumps(req))
    try:
        raw = op.open(url, timeout=20).read().decode("utf-8", "replace")
    except Exception as e:
        return [], None, f"explore: {e}"
    if raw.startswith(")]}'"):
        raw = raw[5:]
    try:
        ex = json.loads(raw)
    except Exception as e:
        return [], None, f"explore json: {e} {raw[:120]}"
    widget = None
    for w in ex.get("widgets") or []:
        if (w.get("id") == "TIMESERIES") or (w.get("type") in ("TIMESERIES", "fe_line_chart")):
            widget = w
            break
    if not widget:
        ids = [w.get("id") for w in ex.get("widgets") or []]
        return [], None, f"no timeseries widget {ids}"
    u = ("https://trends.google.com/trends/api/widgetdata/multiline?hl=en-US&tz=-60&req="
         + urllib.parse.quote(json.dumps(widget.get("request")))
         + "&token=" + urllib.parse.quote(widget.get("token") or ""))
    try:
        raw = op.open(u, timeout=20).read().decode("utf-8", "replace")
    except Exception as e:
        return [], None, f"multiline: {e}"
    if raw.startswith(")]}'"):
        raw = raw[5:]
    try:
        d = json.loads(raw)
    except Exception as e:
        return [], None, f"multiline json: {e}"
    pts = []
    first_nz = None
    for p in (d.get("default") or {}).get("timelineData") or []:
        val = (p.get("value") or [0])[0]
        t = int(p.get("time") or 0) * 1000
        pts.append({"t": t, "v": val, "label": p.get("formattedTime")})
        if first_nz is None and val and val > 0:
            first_nz = t
    return pts, first_nz, None

# ---------- Reddit (RSS live, reducido) ----------
def fetch_reddit_rss(subs=None, sorts=("rising",)):
    subs = subs or REDDIT_SUBS
    out, errors = [], []
    seen = set()
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for sub in subs:
        for sort in sorts:
            code, raw, _, _ = http(f"https://www.reddit.com/r/{sub}/{sort}/.rss")
            if code == 429:
                errors.append(f"r/{sub}/{sort} HTTP 429 (se omite el resto de Reddit)")
                return out, errors
            if code != 200 or b"<feed" not in raw[:200] and b"<?xml" not in raw[:50]:
                errors.append(f"r/{sub}/{sort} HTTP {code}")
                time.sleep(0.5)
                continue
            try:
                root = ET.fromstring(raw)
            except Exception as e:
                errors.append(f"r/{sub}/{sort} xml: {e}")
                continue
            for ent in root.findall("a:entry", ns) or root.findall("{http://www.w3.org/2005/Atom}entry"):
                title = (ent.findtext("a:title", default="", namespaces=ns)
                         or ent.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
                # solo títulos cortos tipo nombre de meme, no frases largas
                if not _reddit_title_ok(title) or is_shop_noise(title):
                    continue
                updated = (ent.findtext("a:updated", default="", namespaces=ns)
                           or ent.findtext("{http://www.w3.org/2005/Atom}updated") or "")
                link_el = ent.find("a:link", ns) or ent.find("{http://www.w3.org/2005/Atom}link")
                link = (link_el.get("href") if link_el is not None else "") or ""
                author = (ent.findtext("a:author/a:name", default="", namespaces=ns)
                          or ent.findtext("{http://www.w3.org/2005/Atom}author/{http://www.w3.org/2005/Atom}name") or "")
                key = (sub, title)
                if not title or key in seen:
                    continue
                seen.add(key)
                try:
                    dt = datetime.fromisoformat(updated.replace("Z", "+00:00"))
                    pub_ms = int(dt.timestamp() * 1000)
                except Exception:
                    pub_ms = None
                age_h = (now_ms() - pub_ms) / 3.6e6 if pub_ms else None
                out.append({
                    "term": title, "source": "reddit_rss", "kind": "post",
                    "sub": sub, "sort": sort, "author": author, "url": link,
                    "pub_ms": pub_ms, "pub": iso(pub_ms) if pub_ms else updated,
                    "age_h": round(age_h, 2) if age_h is not None else None,
                    "velocity": 20 if sort == "rising" else (12 if age_h is not None and age_h < 6 else 5),
                })
            time.sleep(0.8)
    return out, errors

def _reddit_title_ok(title):
    t = (title or "").strip()
    if not t or len(t) > 40:
        return False
    if t.endswith("?") or t.count(" ") > 5:
        return False
    # descarta frases tipo "I just saw..." / "when you..."
    if re.match(r"^(i|me|my|we|when|why|how|this|that|just|look)\b", t, re.I):
        return False
    return True

def fetch_reddit_first(term, subs=None, before_ms=None):
    """Primera aparición en arctic-shift (histórico). Devuelve (post, error)."""
    subs = subs or REDDIT_SUBS
    best, err = None, None
    q = urllib.parse.quote(term)
    end = int((before_ms or now_ms()) / 1000)
    start = end - 90 * 86400  # 90 días atrás
    for sub in subs:
        url = (f"https://arctic-shift.photon-reddit.com/api/posts/search?subreddit={sub}"
               f"&query={q}&sort=asc&limit=3&after={start}&before={end}")
        code, raw, _, _ = http(url, timeout=25, retries=1)
        if code == 422 or code == 429:
            time.sleep(3)
            code, raw, _, _ = http(url, timeout=25, retries=0)
        if code != 200:
            err = f"r/{sub} HTTP {code} {raw[:80]}"
            time.sleep(0.8)
            continue
        try:
            d = json.loads(raw)
        except Exception as e:
            err = f"r/{sub} {e}"
            continue
        for p in d.get("data") or []:
            created = p.get("created_utc") or 0
            if created and (best is None or created < best["created_utc"]):
                best = {
                    "sub": p.get("subreddit") or sub,
                    "title": p.get("title"),
                    "created_utc": created,
                    "created_ms": int(created * 1000),
                    "score": p.get("score"),
                    "url": "https://www.reddit.com" + (p.get("permalink") or ""),
                }
        time.sleep(0.8)
    return best, err if best is None else None

# ---------- Know Your Meme ----------
def fetch_kym_rss():
    out, errors = [], []
    for kind, url in (("featured", "https://knowyourmeme.com/memes.rss"),
                      ("submission", "https://knowyourmeme.com/memes/submissions.rss")):
        code, raw, _, _ = http(url)
        if code != 200:
            errors.append(f"{kind} HTTP {code}")
            continue
        try:
            root = ET.fromstring(raw)
        except Exception as e:
            errors.append(f"{kind} xml: {e}")
            continue
        for it in root.findall(".//item"):
            title = (it.findtext("title") or "").strip()
            if is_shop_noise(title):
                continue
            pub = it.findtext("pubDate")
            link = it.findtext("link") or ""
            try:
                pub_ms = int(parsedate_to_datetime(pub).timestamp() * 1000) if pub else None
            except Exception:
                pub_ms = None
            desc = re.sub("<[^>]+>", " ", it.findtext("description") or "")
            desc = html.unescape(re.sub(r"\s+", " ", desc)).strip()[:280]
            out.append({
                "term": title, "source": "kym_rss", "kind": kind,
                "url": link, "pub_ms": pub_ms, "pub": iso(pub_ms) if pub_ms else pub,
                "blurb": desc, "velocity": 15 if kind == "featured" else 8,
            })
        time.sleep(0.3)
    return out, errors

def fetch_kym_entry(term):
    """Busca una entrada cuyo título encaje con el término. Devuelve (entry, error)."""
    url = "https://knowyourmeme.com/search?context=entries&sort=confirmed&q=" + urllib.parse.quote(term)
    code, raw, _, _ = http(url, {"Accept": "text/html", "Referer": "https://knowyourmeme.com/"})
    if code != 200:
        return None, f"HTTP {code}"
    html_s = raw.decode("utf-8", "replace")
    items = re.findall(r'href="(https://knowyourmeme.com/memes/[^"]+)"[^>]*>([^<]{3,120})</a>', html_s)
    if not items:
        items = [(f"https://knowyourmeme.com{m}", t) for m, t in
                 re.findall(r'href="(/memes/[a-z0-9][a-z0-9-]*)"[^>]*>([^<]{3,120})</a>', html_s)]
    nq = norm(term)
    pick = None
    for link, title in items:
        nt = norm(html.unescape(title))
        if nq and (nq in nt or nt in nq or any(w and w in nt for w in nq.split() if len(w) > 4)):
            pick = (link.split("?")[0], html.unescape(title).strip())
            break
    if not pick and items:
        return None, "sin entrada clara en la búsqueda"
    if not pick:
        return None, "sin resultados"
    code, raw, _, _ = http(pick[0], {"Accept": "text/html", "Referer": "https://knowyourmeme.com/"})
    if code != 200:
        return {"title": pick[1], "url": pick[0], "added_ms": None}, f"entry HTTP {code}"
    page = raw.decode("utf-8", "replace")
    added_ms = None
    for pat in (r'Added[^<]{0,40}([A-Z][a-z]+ \d{1,2}, 202[0-9])',
                r'datetime="([^"]+)"',
                r'Published[^<]{0,40}([A-Z][a-z]+ \d{1,2}, 202[0-9])'):
        m = re.search(pat, page, re.I)
        if m:
            s = m.group(1)
            try:
                if "T" in s or s.endswith("Z"):
                    added_ms = int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)
                else:
                    added_ms = int(datetime.strptime(s, "%B %d, %Y").replace(tzinfo=timezone.utc).timestamp() * 1000)
                break
            except Exception:
                continue
    return {"title": pick[1], "url": pick[0], "added_ms": added_ms,
            "added": iso(added_ms) if added_ms else None}, None

# ---------- tikwm (recuento actual, no histórico) ----------
def fetch_tikwm(term):
    url = "https://www.tikwm.com/api/challenge/search?" + urllib.parse.urlencode({"keywords": term, "count": 5})
    code, raw, _, _ = http(url, timeout=15)
    if code != 200:
        return [], f"HTTP {code}"
    try:
        d = json.loads(raw)
    except Exception as e:
        return [], str(e)
    if d.get("code") != 0:
        return [], d.get("msg") or "tikwm error"
    out = []
    for it in (d.get("data") or {}).get("challenge_list") or []:
        out.append({
            "tag": it.get("cha_name"), "videos": it.get("user_count") or it.get("video_count"),
            "views": it.get("view_count"), "id": it.get("id"),
        })
    return out, None

# ---------- X: tendencias oficiales (trends24.in) + menciones (Nitter RSS) ----------
_x_trends_cache = None  # (at_ms, by_region, errors)

def _trend_key(name):
    return norm(name.lstrip("#"))

def _term_matches_trend(term, trend):
    a, b = _trend_key(term), _trend_key(trend)
    if not a or not b:
        return False
    if a == b:
        return True
    # contención solo si ambos son razonablemente largos y parecidos
    if min(len(a), len(b)) >= 6:
        shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
        if shorter in longer and len(shorter) / len(longer) >= 0.7:
            return True
    return False

def fetch_x_official_trends(max_age_h=X_TRENDS_HOURS):
    """Tendencias oficiales de X en US/GB/Europa, vía trends24.in (público, sin login)."""
    global _x_trends_cache
    if _x_trends_cache and now_ms() - _x_trends_cache[0] < 20 * 60 * 1000:
        return _x_trends_cache[1], _x_trends_cache[2]
    by_region, errors = {}, []
    cutoff = now_ms() - int(max_age_h * 3600 * 1000)
    for geo, url in TRENDS24_REGIONS:
        code, raw, _, _ = http(url, {"Accept": "text/html"}, timeout=20, retries=1)
        if code != 200 or not raw:
            errors.append(f"trends24 {geo}: HTTP {code}")
            time.sleep(0.2)
            continue
        html_s = raw.decode("utf-8", "replace")
        # cada columna: <div class=list-container><h3 class=title data-timestamp=...>
        parts = re.split(r'<div class="?list-container"?>', html_s)
        names = []
        for part in parts[1:]:
            tm = re.search(r'data-timestamp="?([0-9.]+)"?', part)
            ts_ms = int(float(tm.group(1)) * 1000) if tm else None
            if ts_ms is not None and ts_ms < cutoff:
                continue
            for q in re.findall(r'class="?trend-link"?[^>]*href="https://twitter.com/search\?q=([^"]+)"', part):
                names.append(urllib.parse.unquote(q).replace("+", " "))
            # href a veces va antes de class
            for q in re.findall(r'href="https://twitter.com/search\?q=([^"]+)"[^>]*class="?trend-link"?', part):
                names.append(urllib.parse.unquote(q).replace("+", " "))
        # si no se parseó por columnas, coge todos los trend-link (incluye histórico: peor)
        if not names:
            for q in re.findall(r'href="https://twitter.com/search\?q=([^"]+)"', html_s):
                names.append(urllib.parse.unquote(q).replace("+", " "))
        uniq = list(dict.fromkeys(n.strip() for n in names if n.strip()))
        if uniq:
            by_region[geo] = uniq
        else:
            errors.append(f"trends24 {geo}: sin tendencias parseadas")
        time.sleep(0.25)
    _x_trends_cache = (now_ms(), by_region, errors)
    return by_region, errors

def match_x_trends(term, by_region=None):
    """Países (US/GB/EU) donde el término sale en tendencias oficiales de X (últimas ~12 h)."""
    if by_region is None:
        by_region, _ = fetch_x_official_trends()
    hits = []
    for geo, names in (by_region or {}).items():
        for n in names:
            if _term_matches_trend(term, n):
                hits.append({"geo": geo, "trend": n})
                break
    return hits

def _parse_nitter_rss(raw):
    try:
        root = ET.fromstring(raw)
    except Exception:
        return None
    items = []
    for it in root.findall(".//item"):
        title = (it.findtext("title") or "").strip()
        link = it.findtext("link") or ""
        pub = it.findtext("pubDate")
        guid = ""
        g = it.find("guid")
        if g is not None:
            guid = (g.text or "").strip()
        try:
            pub_ms = int(parsedate_to_datetime(pub).timestamp() * 1000) if pub else None
        except Exception:
            pub_ms = None
        creator = ""
        for el in it:
            if el.tag.endswith("creator"):
                creator = (el.text or "").strip()
        desc = re.sub("<[^>]+>", " ", it.findtext("description") or "")
        desc = html.unescape(re.sub(r"\s+", " ", desc)).strip()[:200]
        items.append({
            "title": title, "link": link, "pub_ms": pub_ms,
            "pub": iso(pub_ms) if pub_ms else pub, "author": creator,
            "guid": guid, "blurb": desc,
        })
    return items

def mention_is_specific(term, text):
    """True si el tweet habla del término de forma concreta, no solo de la palabra suelta.

    Nitter no filtra bien #hashtag vs palabra, así que lo hacemos aquí:
    vale #term, $TERM, o 'term term' (p. ej. huss huss). Si el término es largo
    (>= 6), también vale como palabra completa.
    """
    t = (term or "").strip().lstrip("#$")
    raw = text or ""
    if not t:
        return False
    try:
        pat = re.escape(t)
    except Exception:
        return False
    if re.search(rf"[#\$]{pat}\b", raw, re.I):
        return True
    if re.search(rf"\b{pat}\s+{pat}\b", raw, re.I):
        return True
    # palabra suelta solo si el término es largo (hashtags tipo mymoonmyman);
    # "blocus"/"token" como palabra normal no cuentan.
    if len(norm(t)) >= 8 and re.search(rf"\b{pat}\b", raw, re.I):
        return True
    return False

def fetch_x_mentions(term, days=X_MENTIONS_DAYS):
    """Menciones recientes en X vía RSS de Nitter (sin login, sin claves).

    Devuelve (payload, error). 404 se interpreta como 0 menciones (no es error).
    """
    q = (term or "").strip().lstrip("#")
    if not q or len(norm(q)) < 3:
        return {"mentions": [], "n": 0, "n_authors": 0, "host": None}, "término corto"
    query = urllib.parse.quote(q)
    last_err = None
    cutoff = now_ms() - int(days * 86400 * 1000)
    nq = norm(q)
    for host in NITTER_HOSTS:
        url = f"{host}/search/rss?f=tweets&q={query}"
        code, raw, _, final = http(url, {"Accept": "application/rss+xml, application/xml, text/xml, */*"},
                                   timeout=18, retries=0)
        if code == 404:
            return {"mentions": [], "n": 0, "n_authors": 0, "host": host, "http": 404}, None
        if code != 200 or not raw or (b"<rss" not in raw[:200] and b"<?xml" not in raw[:80]):
            last_err = f"{host} HTTP {code}"
            time.sleep(0.6)
            continue
        items = _parse_nitter_rss(raw)
        if items is None:
            last_err = f"{host} xml"
            time.sleep(0.6)
            continue
        recents = []
        authors = set()
        for it in items:
            title = it.get("title") or ""
            blurb = it.get("blurb") or ""
            raw = f"{title} {blurb}"
            if it.get("pub_ms") and it["pub_ms"] < cutoff:
                continue
            specific = mention_is_specific(q, raw)
            recents.append({
                "title": title[:160],
                "author": it.get("author"),
                "pub": it.get("pub"),
                "pub_ms": it.get("pub_ms"),
                "link": it.get("link"),
                "specific": specific,
            })
            if it.get("author"):
                authors.add(it["author"].lower())
        # para el umbral de señal usamos solo menciones específicas (#term, $TERM, o el término si es largo)
        specific_recs = [r for r in recents if r.get("specific")]
        specific_authors = {r["author"].lower() for r in specific_recs if r.get("author")}
        time.sleep(1.0)
        return {
            "mentions": recents[:15],
            "n": len(recents),
            "n_authors": len(authors),
            "n_specific": len(specific_recs),
            "n_specific_authors": len(specific_authors),
            "host": host,
            "final": final,
            "http": 200,
        }, None
    return {"mentions": [], "n": 0, "n_authors": 0, "host": None}, last_err or "nitter no disponible"

def x_signal_for(term, by_region=None):
    """Junta tendencias oficiales + menciones. signal=True solo con evidencia clara en X."""
    trend_hits = match_x_trends(term, by_region)
    mentions, err = fetch_x_mentions(term)
    on_trends = bool(trend_hits)
    n = (mentions or {}).get("n") or 0
    n_auth = (mentions or {}).get("n_authors") or 0
    n_spec = (mentions or {}).get("n_specific")
    if n_spec is None:
        # re-evaluación a partir de muestras ya guardadas
        samples = (mentions or {}).get("mentions") or []
        n_spec = sum(1 for s in samples if s.get("specific") or mention_is_specific(term, s.get("title") or ""))
        n_spec_auth = len({(s.get("author") or "").lower() for s in samples
                           if s.get("author") and (s.get("specific") or mention_is_specific(term, s.get("title") or ""))})
    else:
        n_spec_auth = (mentions or {}).get("n_specific_authors") or 0
    key = norm(term)
    generic = key in GENERIC_NO_ALERT
    # señal fuerte: tendencias oficiales (nombre concreto), o varias menciones *específicas*.
    # Las palabras genéricas (token, jeton…) no cuentan aunque Nitter devuelva 20 tweets.
    signal = (not generic) and (on_trends or (n_spec >= X_MENTIONS_MIN and n_spec_auth >= 2)
                                or n_spec >= (X_MENTIONS_MIN + 2))
    weak = (not signal) and (n > 0 or n_spec > 0)
    return {
        "signal": signal,
        "weak": weak,
        "on_trends": on_trends,
        "trend_hits": trend_hits,
        "mentions_7d": n,
        "authors_7d": n_auth,
        "mentions_specific": n_spec,
        "authors_specific": n_spec_auth,
        "generic": generic,
        "sample": (mentions or {}).get("mentions") or [],
        "host": (mentions or {}).get("host"),
        "error": err,
        "search_ok": err is None,
    }

# ---------- ¿ya hay coin en Solana? ----------
def find_coins(term, min_liq=0):
    """Todas las coins Solana que encajan. Devuelve {all, any, real}.

    any: la de más liquidez (haya o no volumen).
    real: la más ANTIGUA con vol 24h >= 10k USD y liquidez real (>= 1k USD),
          no la primera que se creó si está muerta.
    """
    nq = norm(term)
    if not nq or nq in STOP or len(nq) < 3:
        return {"all": [], "any": None, "real": None}
    cands = []
    # DexScreener
    code, raw, _, _ = http("https://api.dexscreener.com/latest/dex/search?q=" + urllib.parse.quote(term))
    if code == 200:
        try:
            d = json.loads(raw)
        except Exception:
            d = {}
        for p in d.get("pairs") or []:
            if p.get("chainId") != "solana":
                continue
            b = p.get("baseToken") or {}
            nn, ns = norm(b.get("name")), norm(b.get("symbol"))
            if not _name_match(nq, nn, ns):
                continue
            liq = ((p.get("liquidity") or {}).get("usd")) or 0
            cands.append({
                "ca": b.get("address"), "name": b.get("name"), "symbol": b.get("symbol"),
                "mc": p.get("marketCap") or p.get("fdv") or 0, "liq": liq,
                "vol24": ((p.get("volume") or {}).get("h24")) or 0,
                "created_ms": p.get("pairCreatedAt"),
                "url": p.get("url") or f"https://dexscreener.com/solana/{b.get('address')}",
                "via": "dexscreener",
            })
    time.sleep(0.15)
    # Jupiter (a menudo no trae vol24; se usa para completar liq/mc)
    code, raw, _, _ = http("https://datapi.jup.ag/v1/assets/search?query=" + urllib.parse.quote(term))
    if code == 200:
        try:
            arr = json.loads(raw)
        except Exception:
            arr = []
        if isinstance(arr, dict):
            arr = arr.get("data") or arr.get("tokens") or []
        for a in arr or []:
            nn, ns = norm(a.get("name")), norm(a.get("symbol"))
            if not _name_match(nq, nn, ns):
                continue
            created = a.get("createdAt") or (a.get("firstPool") or {}).get("createdAt")
            created_ms = None
            if isinstance(created, (int, float)):
                created_ms = int(created if created > 1e12 else created * 1000)
            elif isinstance(created, str):
                try:
                    created_ms = int(datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp() * 1000)
                except Exception:
                    pass
            ca = a.get("id") or a.get("address")
            if any(c["ca"] == ca for c in cands):
                for c in cands:
                    if c["ca"] == ca:
                        c["mc"] = c["mc"] or a.get("mcap") or 0
                        c["liq"] = c["liq"] or a.get("liquidity") or 0
                continue
            cands.append({
                "ca": ca, "name": a.get("name"), "symbol": a.get("symbol"),
                "mc": a.get("mcap") or 0, "liq": a.get("liquidity") or 0, "vol24": 0,
                "created_ms": created_ms,
                "url": f"https://dexscreener.com/solana/{ca}",
                "via": "jupiter",
            })
    cands = [c for c in cands if (c.get("liq") or 0) >= min_liq or (c.get("mc") or 0) > 0]
    by = {}
    for c in cands:
        ca = c.get("ca")
        if not ca:
            continue
        prev = by.get(ca)
        if prev is None:
            by[ca] = c
            continue
        if (c.get("created_ms") or 9e18) < (prev.get("created_ms") or 9e18):
            prev["created_ms"] = c["created_ms"]
        if (c.get("liq") or 0) > (prev.get("liq") or 0):
            prev["liq"] = c["liq"]
            prev["mc"] = c.get("mc") or prev.get("mc")
            prev["url"] = c.get("url") or prev.get("url")
        if (c.get("vol24") or 0) > (prev.get("vol24") or 0):
            prev["vol24"] = c["vol24"]
    cands = list(by.values())
    any_sorted = sorted(cands, key=lambda c: (0 if (c.get("liq") or 0) > 50 else 1, -(c.get("liq") or 0), -(c.get("mc") or 0)))
    real = [c for c in cands if (c.get("vol24") or 0) >= REAL_VOL24 and (c.get("liq") or 0) >= REAL_LIQ]
    real.sort(key=lambda c: (c.get("created_ms") or 9e18, -(c.get("vol24") or 0)))
    return {
        "all": cands,
        "any": any_sorted[0] if any_sorted else None,
        "real": real[0] if real else None,
        "n_real": len(real),
    }

def find_coin(term, min_liq=0):
    """Compatibilidad: la mejor coin por liquidez (haya o no volumen real)."""
    return find_coins(term, min_liq=min_liq).get("any")

def _name_match(nq, nn, ns):
    if not nq:
        return False
    # términos muy cortos o genéricos: solo coincidencia exacta de nombre o símbolo
    if len(nq) <= 4:
        return nq == (nn or "") or nq == (ns or "")
    if nq in (nn or "") or nq in (ns or ""):
        return True
    # el nombre del token está contenido en el término (p. ej. symbol BEAN vs "mr bean")
    if nn and len(nn) >= 4 and nn in nq:
        return True
    if ns and len(ns) >= 4 and ns in nq:
        return True
    return False
