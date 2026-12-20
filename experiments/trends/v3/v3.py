#!/usr/bin/env python3
"""trends v3: detector de trends TikTok subiendo (sin IA, scripts planos).
Uso: v3.py pass | v3.py status
Reutiliza ../sources.py. Zona: Europe/Madrid.
"""
from __future__ import annotations
import sys, os, re, json, time, html as htmlmod, urllib.parse, urllib.request, urllib.error
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import sources as S  # noqa: E402

REPO = HERE.parent.parent.parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
STATE_F = DATA / "state.json"
PASSES_F = DATA / "passes.jsonl"
FIRST_F = DATA / "first_seen.jsonl"
ALERTS_F = DATA / "alerts.jsonl"
LATEST_F = DATA / "latest.json"
HEART_F = DATA / "last_pass_ok"
TG_STATE = REPO / "state" / "telegram.json"
TOKEN_VAR = "TELEGRAM_BOT_TOKEN_TIKTOK_RADAR"

CC_COUNTRIES = ["US", "GB", "ES", "FR", "DE", "IT"]   # los únicos con datos públicos (NL, PL, PT, IE, BE, AT, SE, CH devuelven 0)
CC_RANGES = [7, 30]
MIN_TT_INTERVAL_S = 8 * 60                  # mínimo entre muestras de tikwm para medir velocidad
TT_MAX_TRACK = 60
TARDE_MC = 1_000_000
TARDE_PREV_H = 6                            # coin creada >6 h antes de ver el trend = vieja
REALERT_H = 12
COIN_REALERT_H = 6

# ---- Monid Free Social API (SOLO endpoint gratuito sft, coste $0.00) ----
MONID_API_URL = "https://api.monid.ai/v1/run"
MONID_PROVIDER = "sft"
MONID_ENDPOINT = "/free/tiktok/search"
MONID_MAX_DAY = 140                         # tope propio por día UTC (límite gratis 200/día; deja 60/día libres para chat)
MONID_MAX_HOUR = 15                         # tope propio por hora (límite gratis 50/h)
MONID_MAX_PER_PASS = 4                      # máx llamadas de fondo por pasada (~10 min)
MONID_CACHE_S = 4 * 3600                    # refresco normal por término CC (4 h)
MONID_CAND_CACHE_S = 30 * 60                # refresco rápido para términos nuevos o candidatos (30 min)
MONID_NON_CC_CACHE_S = 12 * 3600            # refresco largo para términos fuera de CC que no despegaron (12 h)
MONID_MIN_VEL_S = 20 * 60                   # mínimo entre muestras de Monid para medir velocidad

EMPTY_MONID = {
    "videos_24h": 0, "videos_6h": 0, "videos_50k": 0, "secondary_50k": 0,
    "views_24h": 0, "likes_24h": 0, "shares_24h": 0,
    "avg_views": 0, "avg_likes": 0, "avg_shares": 0, "avg_like_ratio": 0.0,
    "top_views": 0, "top_likes": 0, "top_shares": 0, "top_like_ratio": 0.0,
    "top_url": None, "top_by_views": [], "top_by_likes": [], "empty": True,
}

# ---- ruido ----
NOISE = {
    "token", "tokens", "jeton", "jetons", "blocus", "coin", "coins", "crypto", "bitcoin", "nft",
    "fyp", "foryou", "foryoupage", "fy", "viral", "trending", "trend", "trends", "tiktok", "tiktoks",
    "live", "news", "today", "video", "videos", "music", "love", "funny", "happy", "good", "morning",
    "night", "new", "free", "win", "giveaway", "monday", "tuesday", "wednesday", "thursday", "friday",
    "saturday", "sunday", "weekend", "meme", "memes", "comedy", "dance", "challenge", "game", "games",
    "gaming", "football", "soccer", "match", "weather", "election", "vote", "ad", "ads", "sponsored",
    "follow", "like", "share", "subscribe", "photo", "photos", "pic", "pics", "life", "family", "friends",
    "justgolive", "golive", "livestream", "stream", "reels", "shorts", "capcut", "edit", "edits",
}
NON_CC_NOISE_WORDS = {
    # clima, salud, servicios, tráfico, finanzas genéricas
    "weather", "forecast", "symptoms", "pension", "flight", "flights", "traffic", "lottery", "powerball",
    "horoscope", "earthquake", "hurricane", "storm", "whatsapp", "instagram", "facebook", "youtube",
    "google", "amazon", "netflix", "spotify", "apple", "microsoft", "tesla", "nvidia", "stock", "stocks",
    "earnings", "mortgage", "inflation", "tariff", "tariffs", "senate", "congress", "parliament",
    "president", "minister", "mayor", "police", "arrested", "shooting", "murder", "killed", "died",
    "obituary", "funeral", "ceasefire", "gaza", "ukraine", "israel", "russia", "china", "tiempo",
    "eltiempo", "clima", "loteria", "bonoloto", "primitiva", "euromillones", "halted", "recall",
    # deportes rutinarios
    "nba", "nfl", "nhl", "mlb", "wnba", "ufc", "f1", "premier", "laliga", "champions", "europa",
    "bundesliga", "playoffs", "score", "scores", "standings", "fixtures", "lineup", "injury", "transfer",
    "highlights", "quarterback", "touchdown", "goalkeeper", "packers", "bills", "chiefs", "eagles",
    "cowboys", "lakers", "celtics", "warriors", "yankees", "dodgers", "arsenal", "chelsea", "liverpool",
    "manchester", "barcelona", "madrid", "atletico", "juventus", "bayern", "psg", "gophers",
    # saludos / relleno diario en X
    "mondaymotivation", "mondayvibes", "tuesdaythoughts", "wednesdaywisdom", "throwbackthursday",
    "fridayfeeling", "fridayvibes", "saturdayvibes", "sundayvibes", "goodmorning", "goodmonday",
    "happyfriday", "happymonday", "buenosdias", "felizlunes", "felizviernes",
}
NON_CC_NOISE_RE = re.compile(
    r"(?:\bvs\.?\b|\bv\b|\bweather\b|\bsymptoms\b|\bforecast\b|\bscore\b|\bstandings\b|"
    r"\bplayoffs?\b|\bchampions league\b|\bpremier league\b|\bworld cup\b|\bstate pension\b|"
    r"\bthời tiết\b|\bgood (?:morning|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|"
    r"\bhappy (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b)",
    re.IGNORECASE,
)
VARIANT_SUFFIX = ("official", "trend", "challenge", "edit", "memes", "meme", "coin", "new", "video", "fyp", "movie", "game", "online", "trailer")
BIG_ROMAN = ("vi", "iv", "ii", "iii")

def is_noise(term):
    k = S.norm(term)
    if len(k) < 3 or k.isdigit() or k in NOISE:
        return True
    if S.is_shop_noise(term):
        return True
    if not re.search(r"[a-z0-9]", k):
        return False
    return False

def is_non_cc_noise(term, is_kym=False):
    """Filtro extra para candidatos de Google Trends / X / KYM antes de gastar cuota de Monid."""
    if is_noise(term):
        return True
    raw = str(term or "").strip()
    if len(raw) < 3:
        return True
    k = S.norm(raw)
    if k in NON_CC_NOISE_WORDS:
        return True
    if is_kym:
        return False
    if NON_CC_NOISE_RE.search(raw):
        return True
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9]+", raw)]
    if not words:
        return True
    if any(w in NON_CC_NOISE_WORDS for w in words):
        return True
    # Una sola palabra corta (<5 letras) sin camelCase suele ser ruido en GT/X
    if len(words) == 1 and len(words[0]) < 5 and not re.search(r"[a-z][A-Z]", raw):
        return True
    # Frases demasiado largas de titulares de noticias (>6 palabras) rara vez son un trend buscable
    if len(words) > 6:
        return True
    return False

def monid_query_term(term):
    """Limpia títulos largos (ej. KYM 'A / B (Slang)') para consultar mejor en TikTok search."""
    s = str(term or "").strip().lstrip("#")
    if " / " in s:
        part = s.split(" / ", 1)[0].strip()
        if len(part) >= 3:
            s = part
    s = re.sub(r"\s*\([^)]{1,30}\)\s*$", "", s).strip()
    s = s.strip('"\' ')
    return s[:80] if len(s) > 80 else s

def base_key(term):
    k = S.norm(term)
    for _ in range(2):
        m = re.match(r"^(.{3,}?)(\d+|vi|iv|ii|iii)$", k)
        if m:
            k = m.group(1)
    return k

def group_keys(keys):
    """Une variantes: gta, gta6, gtavi, gtaofficial -> 'gta'. Devuelve {base_key: grupo}."""
    bases = sorted({base_key(k) for k in keys}, key=len)
    root = {}
    for b in bases:
        r = None
        for c in root.values():
            if b == c:
                r = c; break
            if b.startswith(c) and len(c) >= 3 and b[len(c):] in VARIANT_SUFFIX:
                r = c; break
        root[b] = r or b
    return root

def now_ms():
    return int(time.time() * 1000)

def ts(ms=None):
    ms = now_ms() if ms is None else ms
    return datetime.fromtimestamp(ms / 1000, S.CET).strftime("%d/%m %H:%M")

def fmt_num(n):
    n = float(n or 0)
    for lim, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(n) >= lim:
            return f"{n/lim:.1f}{suf}".replace(".0", "")
    return f"{int(n)}"

def fmt_age(ms):
    if not ms:
        return "?"
    m = max(0, (now_ms() - ms) / 60000)
    if m < 90: return f"{int(m)} min"
    if m < 48 * 60: return f"{m/60:.0f} h"
    return f"{m/1440:.0f} d"

# ---- fuentes (todas en paralelo) ----
def _cc_one(cc, tr):
    code, raw, _, _ = S.http("https://ads.tiktok.com/CreativeOne/KnowledgeAPI/GetHashtagList", S.CC_HDR,
                             {"timeRange": tr, "countryCode": cc, "page": 1, "limit": 20}, timeout=15, retries=1)
    try:
        d = json.loads(raw)
    except Exception as e:
        return cc, tr, [], f"{cc}/{tr}d HTTP {code}"
    if (d.get("BaseResp") or {}).get("StatusCode") != 0:
        return cc, tr, [], f"{cc}/{tr}d {d.get('BaseResp')}"
    return cc, tr, d.get("items") or [], None

def src_cc():
    items, errs = [], []
    with ThreadPoolExecutor(6) as ex:
        futs = [ex.submit(_cc_one, cc, tr) for tr in CC_RANGES for cc in CC_COUNTRIES]
        for f in as_completed(futs):
            cc, tr, its, err = f.result()
            if err: errs.append(err)
            for it in its:
                name = it.get("hashtagName") or ""
                curve = [float(x.get("value") or 0) for x in (it.get("popularityCurve") or [])]
                items.append({"term": name, "cc": cc, "range": tr, "rank": int(it.get("rankIndex") or 0),
                              "posts": int(it.get("publishCnt") or 0), "views": int(it.get("vv") or 0),
                              "curve": curve, "creators": [c.get("handleName") for c in (it.get("topCreators") or []) if c.get("handleName")][:3]})
    return {"items": items, "errors": errs, "ok": len(items) > 0}

def src_gt():
    try:
        items, errs = S.fetch_gtrends_rss(["US", "GB", "ES", "FR", "DE", "IT"])
        return {"items": [{"term": i["term"], "geo": i["geo"], "traffic": i.get("traffic")} for i in items], "errors": errs, "ok": bool(items)}
    except Exception as e:
        return {"items": [], "errors": [str(e)[:100]], "ok": False}

def src_x():
    try:
        by, errs = S.fetch_x_official_trends()
        return {"by": by, "errors": errs, "ok": bool(by)}
    except Exception as e:
        return {"by": {}, "errors": [str(e)[:100]], "ok": False}

def src_kym():
    try:
        items, errs = S.fetch_kym_rss()
        return {"items": [{"term": i["term"], "url": i["url"]} for i in items], "errors": errs, "ok": bool(items)}
    except Exception as e:
        return {"items": [], "errors": [str(e)[:100]], "ok": False}

def tikwm_stats(term):
    """Visitas y vídeos de un hashtag (tikwm, sin clave). Coge el hashtag de nombre exacto."""
    try:
        code, raw, _, _ = S.http("https://www.tikwm.com/api/challenge/search?" + urllib.parse.urlencode({"keywords": term, "count": 5}),
                                 {"Referer": "https://www.tikwm.com/"}, timeout=15, retries=0)
        if code != 200:
            return None, f"HTTP {code}"
        d = json.loads(raw)
        if d.get("code") != 0:
            return None, str(d.get("msg"))[:60]
        k = S.norm(term)
        for it in (d.get("data") or {}).get("challenge_list") or []:
            if S.norm(it.get("cha_name")) == k:
                return {"videos": int(it.get("user_count") or 0), "views": int(it.get("view_count") or 0)}, None
        return None, "sin hashtag exacto"
    except Exception as e:
        return None, type(e).__name__

# ---- Monid Free Social API (activo cuando existe MONID_API_KEY) ----
def monid_quota(st, now_s=None):
    now_s = time.time() if now_s is None else now_s
    day = datetime.fromtimestamp(now_s, timezone.utc).strftime("%Y-%m-%d")
    q = st.setdefault("monid_quota", {"day": day, "day_calls": 0, "hour_ts": [], "paused_until": 0})
    if q.get("day") != day:
        q["day"] = day
        q["day_calls"] = 0
    q["hour_ts"] = [t for t in (q.get("hour_ts") or []) if now_s - t < 3600]
    return q

def monid_can_call(q, now_s=None):
    now_s = time.time() if now_s is None else now_s
    if not os.environ.get("MONID_API_KEY"):
        return False, "sin MONID_API_KEY"
    if now_s < (q.get("paused_until") or 0):
        return False, "en pausa por límite"
    if (q.get("day_calls") or 0) >= MONID_MAX_DAY:
        return False, f"tope diario ({MONID_MAX_DAY}/día)"
    if len(q.get("hour_ts") or []) >= MONID_MAX_HOUR:
        return False, f"tope horario ({MONID_MAX_HOUR}/h)"
    return True, None

def monid_record(q, now_s=None, counted=True):
    now_s = time.time() if now_s is None else now_s
    if counted:
        q["day_calls"] = int(q.get("day_calls") or 0) + 1
        q.setdefault("hour_ts", []).append(now_s)

def _parse_iso_s(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None

def _vid_created_iso(v):
    for k in ("postedAt", "createTimeISO", "created_at", "publishedAt"):
        val = v.get(k)
        if val:
            return str(val)
    for k in ("createTime", "create_time"):
        val = v.get(k)
        if val:
            try:
                num = float(val)
                if num > 1e12:
                    num = num / 1000.0
                return datetime.fromtimestamp(num, tz=timezone.utc).isoformat().replace("+00:00", "Z")
            except Exception:
                pass
    return None

def _vid_summary(v):
    views = int(v.get("views") or 0)
    likes = int(v.get("likes") or 0)
    shares = int(v.get("shares") or 0)
    auth = v.get("author")
    if isinstance(auth, dict):
        author = auth.get("handle") or auth.get("displayName") or ""
    else:
        author = str(auth or v.get("username") or "")
    desc = str(v.get("text") or v.get("desc") or v.get("description") or v.get("title") or "").strip().replace("\n", " ")[:160]
    return {
        "views": views,
        "likes": likes,
        "like_ratio": round(likes / views, 4) if views > 0 else 0.0,
        "shares": shares,
        "url": v.get("url") or "",
        "desc": desc,
        "author": author,
        "created_iso": _vid_created_iso(v),
    }

def compute_monid_stats(vids, now_s=None):
    """Calcula métricas 24 h por vídeo a partir de la lista devuelta por Monid."""
    if not vids:
        return dict(EMPTY_MONID)
    now_s = time.time() if now_s is None else now_s
    n = len(vids)
    views_24h = sum(int(v.get("views") or 0) for v in vids)
    likes_24h = sum(int(v.get("likes") or 0) for v in vids)
    shares_24h = sum(int(v.get("shares") or 0) for v in vids)
    videos_6h = sum(1 for v in vids if (_parse_iso_s(_vid_created_iso(v)) or 0) >= now_s - 6 * 3600)
    videos_50k = sum(1 for v in vids if int(v.get("views") or 0) >= 50_000)
    top_v = max(vids, key=lambda v: int(v.get("views") or 0))
    top_views = int(top_v.get("views") or 0)
    top_likes = int(top_v.get("likes") or 0)
    top_shares = int(top_v.get("shares") or 0)
    top_like_ratio = round(top_likes / top_views, 4) if top_views > 0 else 0.0
    secondary_50k = max(0, videos_50k - (1 if top_views >= 50_000 else 0))
    avg_views = round(views_24h / n) if n else 0
    avg_likes = round(likes_24h / n) if n else 0
    avg_shares = round(shares_24h / n) if n else 0
    avg_like_ratio = round(likes_24h / views_24h, 4) if views_24h > 0 else 0.0
    top_by_views = [_vid_summary(v) for v in sorted(vids, key=lambda x: int(x.get("views") or 0), reverse=True)[:5]]
    top_by_likes = [_vid_summary(v) for v in sorted(vids, key=lambda x: int(x.get("likes") or 0), reverse=True)[:5]]
    return {
        "videos_24h": n,
        "videos_6h": videos_6h,
        "videos_50k": videos_50k,
        "secondary_50k": secondary_50k,
        "views_24h": views_24h,
        "likes_24h": likes_24h,
        "shares_24h": shares_24h,
        "avg_views": avg_views,
        "avg_likes": avg_likes,
        "avg_shares": avg_shares,
        "avg_like_ratio": avg_like_ratio,
        "top_views": top_views,
        "top_likes": top_likes,
        "top_shares": top_shares,
        "top_like_ratio": top_like_ratio,
        "top_url": top_v.get("url"),
        "top_by_views": top_by_views,
        "top_by_likes": top_by_likes,
    }

def eval_viral_rules(mn):
    """Evalúa las 3 reglas de viralidad temprana con datos Monid 24 h.
    Devuelve (level, label, reason) o (0, None, None).
    Prioridad: Bombazo rápido (N2) > Explotando (N2) > Despegando (N1).
    """
    if not mn or mn.get("empty"):
        return 0, None, None
    views_24h = int(mn.get("views_24h") or 0)
    videos_50k = int(mn.get("videos_50k") or 0)
    top_views = int(mn.get("top_views") or 0)
    top_likes = int(mn.get("top_likes") or 0)
    top_shares = int(mn.get("top_shares") or 0)
    top_like_ratio = mn.get("top_like_ratio")
    if top_like_ratio is None:
        top_like_ratio = (top_likes / top_views) if top_views > 0 else 0.0
    else:
        top_like_ratio = float(top_like_ratio)
    secondary_50k = mn.get("secondary_50k")
    if secondary_50k is None:
        secondary_50k = max(0, videos_50k - (1 if top_views >= 50_000 else 0))
    else:
        secondary_50k = int(secondary_50k)

    # Nivel 2 — 🚀 BOMBAZO RÁPIDO (1 solo vídeo < 24 h >= 5M views)
    if top_views >= 5_000_000:
        reason = (f"1 vídeo <24h supera 5M views: líder {fmt_num(top_views)} views, "
                  f"{fmt_num(top_likes)} likes ({top_like_ratio*100:.1f}%), {fmt_num(top_shares)} shares")
        return 2, "🚀 BOMBAZO RÁPIDO", reason

    # Nivel 2 — 🔥 EXPLOTANDO (trend confirmado)
    r2_leader = (top_views >= 1_000_000 and top_likes >= 80_000 and secondary_50k >= 2)
    r2_wave = (views_24h >= 2_000_000 and videos_50k >= 3)
    if r2_leader or r2_wave:
        if r2_leader:
            reason = (f"líder {fmt_num(top_views)} views / {fmt_num(top_likes)} likes ({top_like_ratio*100:.1f}%) "
                      f"+ {secondary_50k} vídeos secundarios ≥50k (suma 24h: {fmt_num(views_24h)})")
        else:
            reason = (f"{videos_50k} vídeos ≥50k suman {fmt_num(views_24h)} views en 24h "
                      f"(líder {fmt_num(top_views)} views, {fmt_num(top_likes)} likes / {top_like_ratio*100:.1f}%)")
        return 2, "🔥 EXPLOTANDO", reason

    # Nivel 1 — 🟡 DESPEGANDO (ola temprana)
    if (videos_50k >= 3 or views_24h >= 500_000) and top_views >= 150_000 and (top_like_ratio >= 0.10 or top_shares >= 1_500):
        reason = (f"{videos_50k} vídeos ≥50k (suma 24h: {fmt_num(views_24h)}) · "
                  f"líder {fmt_num(top_views)} views, {fmt_num(top_likes)} likes ({top_like_ratio*100:.1f}%), "
                  f"{fmt_num(top_shares)} shares")
        return 1, "🟡 DESPEGANDO", reason

    return 0, None, None

def should_alert(p, level, t_ms):
    """Permite subir de nivel (1 -> 2) incluso dentro de REALERT_H; bloquea mismo/menor nivel en REALERT_H."""
    if level <= 0:
        return False
    alerted_ts = p.get("alerted_ts") or 0
    alerted_level = int(p.get("alerted_level") or 0)
    recently = (t_ms - alerted_ts) < REALERT_H * 3600000
    if alerted_ts and recently and level <= alerted_level:
        return False
    return True

def monid_hook(term):
    """Consulta Monid Free Social API (sft /free/tiktok/search, $0.00): top 20 vídeos de las últimas 24 h.
    Devuelve (stats_dict, err_str, counted_bool). Nunca registra ni devuelve la API key."""
    key = os.environ.get("MONID_API_KEY") or ""
    if not key:
        return None, "sin MONID_API_KEY", False
    q_term = monid_query_term(term)
    payload = json.dumps({
        "provider": MONID_PROVIDER,
        "endpoint": MONID_ENDPOINT,
        "input": {"body": {"query": q_term, "limit": 20, "postedWithin": "yesterday", "sortBy": "most-liked"}},
    }).encode()
    req = urllib.request.Request(
        MONID_API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "tiktok-radar-v3/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return dict(EMPTY_MONID), None, False
        return None, f"HTTP {e.code}", (e.code not in (401, 402, 403, 429))
    except Exception as e:
        return None, type(e).__name__, False
    try:
        d = json.loads(raw)
    except Exception:
        return None, "bad json", True
    pr_status = ((d.get("providerResponse") or {}).get("httpStatus"))
    if pr_status == 404:
        return dict(EMPTY_MONID), None, False
    if d.get("status") != "COMPLETED":
        return None, str(d.get("status") or d.get("message") or "no-completed")[:60], True
    vids = (d.get("output") or {}).get("videos") or []
    if not vids:
        return dict(EMPTY_MONID), None, False
    return compute_monid_stats(vids), None, True

def breakout_hook():
    """GANCHO (desactivado): canciones y sonidos 'Breakout' de Creative Center. Necesita sesión de TikTok
    iniciada en /home/box/chrome-profile (aún no existe). Se activa creando data/breakout_enabled."""
    if not (DATA / "breakout_enabled").exists():
        return None
    return None

# ---- Telegram ----
def tg_send(text):
    token = os.environ.get(TOKEN_VAR) or ""
    try:
        chat = json.loads(TG_STATE.read_text()).get("chat_id")
    except Exception:
        chat = None
    if not token or not chat:
        return False, "sin token o chat_id"
    body = json.dumps({"chat_id": chat, "text": text, "parse_mode": "HTML",
                       "link_preview_options": {"is_disabled": True}}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read())
            return bool(d.get("ok")), None if d.get("ok") else "no-ok"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, type(e).__name__

def esc(s):
    return htmlmod.escape(str(s or ""), quote=False)

# ---- monedas ----
def coin_view(c, first_seen_ms):
    created = c.get("created_ms")
    mc, liq = c.get("mc") or 0, c.get("liq") or 0
    if created and created >= first_seen_ms:
        tag = "temprana"
    elif created and created < first_seen_ms - TARDE_PREV_H * 3600000:
        tag = "tarde"
    else:
        tag = "previa"
    if mc > TARDE_MC:
        tag = "tarde"
    return tag

def best_coins(term, variants, first_seen_ms):
    seen = {}
    for q in [term] + [v for v in variants if S.norm(v) != S.norm(term)][:1]:
        try:
            r = S.find_coins(q)
        except Exception:
            continue
        for c in r.get("all") or []:
            if c.get("ca") and (c.get("liq") or 0) >= 1000:
                seen[c["ca"]] = c
    out = []
    for c in seen.values():
        c = dict(c); c["tag"] = coin_view(c, first_seen_ms); out.append(c)
    order = {"temprana": 0, "previa": 1, "tarde": 2}
    out.sort(key=lambda c: (order[c["tag"]], -(c.get("vol24") or 0)))
    return out[:3]

def coin_line(c):
    ca = c["ca"]
    ic = {"temprana": "🟢 temprana", "previa": "🟡 previa", "tarde": "🔴 TARDE"}[c["tag"]]
    return (f"🪙 {ic}: <b>{esc(c.get('symbol'))}</b> · MC {fmt_num(c.get('mc'))} · liq {fmt_num(c.get('liq'))} · "
            f"vol24 {fmt_num(c.get('vol24'))} · {fmt_age(c.get('created_ms'))}\n"
            f"<code>{esc(ca)}</code>\n"
            f"<a href=\"https://dexscreener.com/solana/{ca}\">DexScreener</a> · <a href=\"https://gmgn.ai/sol/token/{ca}\">GMGN</a>")

def _src_ctx(t):
    src_names = {"cc": "TikTok CC", "gt": "Google Trends", "x": "X", "kym": "Know Your Meme"}
    parts = []
    if t.get("countries"):
        parts.append(",".join(t["countries"][:5]))
    srcs = [src_names.get(s, s) for s in sorted(t.get("src") or []) if s != "cc" or not t.get("countries")]
    if srcs:
        parts.append("+".join(srcs))
    return " · ".join(parts) or "TikTok"

def alert_text(t, why, level, coins, bonus, monid=None, mvel=None, viral_label=None):
    ctx = _src_ctx(t)
    if viral_label:
        header = f"{viral_label} · <b>{esc(t['term'])}</b> ({esc(ctx)})"
    else:
        ico = "🔥" if level >= 2 else "👀"
        header = f"{ico} <b>#{esc(t['term'])}</b> sube en TikTok ({esc(ctx)})"
    lines = [header, esc(why)]
    if monid and (monid.get("views_24h") or 0) > 0:
        top_v = int(monid.get("top_views") or 0)
        top_l = int(monid.get("top_likes") or 0)
        top_s = int(monid.get("top_shares") or 0)
        ratio = monid.get("top_like_ratio")
        if ratio is None:
            ratio = (top_l / top_v) if top_v > 0 else 0.0
        v50 = int(monid.get("videos_50k") or 0)
        v24 = int(monid.get("videos_24h") or 0)
        v6 = int(monid.get("videos_6h") or 0)
        lines.append(
            f"🎬 Vídeo líder 24h: {fmt_num(top_v)} views · {fmt_num(top_l)} likes ({float(ratio)*100:.1f}%) · {fmt_num(top_s)} shares"
        )
        m_parts = [f"{v50} vídeos ≥50k (de {v24} en 24h" + (f", {v6} en 6h)" if v6 else ")")]
        m_parts.append(f"suma 24h {fmt_num(monid['views_24h'])} views")
        if mvel and mvel.get("views_h", 0) > 0:
            m_parts.append(f"+{fmt_num(mvel['views_h'])}/h")
        lines.append("📊 Ola 24h: " + " · ".join(m_parts))
    if bonus:
        lines.append("➕ " + esc(bonus))
    if coins:
        lines.append(coin_line(coins[0]))
        if len(coins) > 1:
            lines.append(f"(+{len(coins)-1} coins más; la mejor arriba)")
    else:
        lines.append("🪙 Sin coin en Solana todavía (si sale una nueva, te aviso).")
    q_enc = urllib.parse.quote(monid_query_term(t["term"]))
    links = [f"<a href=\"https://www.tiktok.com/search?q={q_enc}\">Buscar en TikTok</a>"]
    if "cc" in (t.get("src") or []):
        links.append(f"<a href=\"https://www.tiktok.com/tag/{urllib.parse.quote(t['term'])}\">Hashtag</a>")
    if monid and monid.get("top_url"):
        links.append(f"<a href=\"{esc(monid['top_url'])}\">Vídeo líder 24h</a>")
    lines.append(" · ".join(links))
    out = "\n".join(lines)
    if os.environ.get("V3_TEST"):
        out = "🧪 <b>PRUEBA</b> (término reiniciado a propósito para probar el aviso)\n" + out
    return out

def build_monid_queue(G, prev_terms, tt_res, t_ms):
    """Construye la cola priorizada de candidatos para consultar en Monid (CC + GT + X + KYM).
    Prioridad 0: CC nuevo/subiendo (US/GB primero) o término en >=2 fuentes (sin ruido).
    Prioridad 1: KYM nuevo o GT/X nuevo en US/GB (con filtro anti-ruido) o alerta N1 pendiente de subir a N2.
    Prioridad 2: refresco normal CC y otros países EU (ES, FR, DE, IT).
    """
    mn_queue = []
    for g in G.values():
        gk = g["gk"]
        p = prev_terms.get(gk)
        pm = (p or {}).get("monid")
        age_s = (t_ms - pm["t"]) / 1000 if pm and pm.get("t") else 1e9
        in_cc = "cc" in g["src"]
        in_kym = "kym" in g["src"]
        multi_src = len(g["src"]) >= 2
        geos = set(g.get("countries") or []) | set(g.get("gt_geos") or []) | set(g.get("x_geos") or [])
        usgb = 0 if ("US" in geos or "GB" in geos) else 1
        n1_watching = bool(p and int(p.get("alerted_level") or 0) == 1 and (t_ms - (p.get("alerted_ts") or 0)) < 24 * 3600000)

        if in_cc:
            is_new_cc = p is None
            tt_failed = gk not in tt_res
            rising = g["curve_v"] >= 8 or (p is not None and any((p.get("cc") or {}).get(lk, 0) - rk >= 2 for lk, rk in g["cc"].items()))
            if (is_new_cc or rising or multi_src or tt_failed or n1_watching) and age_s >= MONID_CAND_CACHE_S:
                mn_queue.append((0, usgb, -age_s, g))
            elif age_s >= MONID_CACHE_S:
                mn_queue.append((2, usgb, -age_s, g))
            continue

        # Candidatos fuera de CC: GT, X, KYM
        if is_non_cc_noise(g["term"], is_kym=in_kym):
            continue
        is_new_term = (p is None) or (pm is None)
        if multi_src:
            min_cache = MONID_CAND_CACHE_S if (is_new_term or n1_watching) else MONID_NON_CC_CACHE_S
            if age_s >= min_cache:
                mn_queue.append((0, usgb, -age_s, g))
        elif in_kym:
            min_cache = MONID_CAND_CACHE_S if (is_new_term or n1_watching) else MONID_NON_CC_CACHE_S
            if age_s >= min_cache:
                mn_queue.append((1, 0, -age_s, g))
        elif usgb == 0:
            # GT o X en US/GB
            min_cache = MONID_CAND_CACHE_S if (is_new_term or n1_watching) else MONID_NON_CC_CACHE_S
            if age_s >= min_cache:
                mn_queue.append((1, 0, -age_s, g))
        else:
            # Otros países EU (ES, FR, DE, IT) en GT/X -> prioridad 2 solo si es nuevo o N1
            min_cache = MONID_CAND_CACHE_S if n1_watching else MONID_NON_CC_CACHE_S
            if (is_new_term or n1_watching) and age_s >= min_cache:
                mn_queue.append((2, 1, -age_s, g))

    mn_queue.sort(key=lambda x: (x[0], x[1], x[2]))
    return mn_queue

def load_state():
    try:
        return json.loads(STATE_F.read_text())
    except Exception:
        return {"passes": 0, "baseline_at": None, "terms": {}}

def run_pass():
    t0 = time.time()
    t_ms = now_ms()
    st = load_state()
    first_pass = st.get("passes", 0) == 0
    # 1) fuentes en paralelo
    with ThreadPoolExecutor(4) as ex:
        fs = {"cc": ex.submit(src_cc), "gt": ex.submit(src_gt), "x": ex.submit(src_x), "kym": ex.submit(src_kym)}
        res = {k: f.result() for k, f in fs.items()}
    # 2) términos
    raw_terms = {}   # base key -> info
    def add(term, **kw):
        if is_noise(term):
            return None
        k = S.norm(term)
        rec = raw_terms.setdefault(k, {"term": term.lstrip("#"), "key": k, "cc": {}, "countries": [], "gt_geos": [], "x_geos": [], "src": set(), "curve_v": 0.0})
        return rec
    for it in res["cc"]["items"]:
        r = add(it["term"])
        if not r: continue
        r["src"].add("cc")
        lk = f"{it['cc']}/{it['range']}"
        r["cc"][lk] = it["rank"]
        if it["cc"] not in r["countries"]: r["countries"].append(it["cc"])
        r["views"] = max(r.get("views", 0), it["views"]); r["posts"] = max(r.get("posts", 0), it["posts"])
        if it["curve"]:
            r["curve_v"] = max(r["curve_v"], S.cc_velocity([{"v": v} for v in it["curve"]]))
    gt_terms = {}
    for it in res["gt"]["items"]:
        r = add(it["term"])
        if r:
            r["src"].add("gt")
            if it["geo"] not in r["gt_geos"]: r["gt_geos"].append(it["geo"])
            gt_terms.setdefault(S.norm(it["term"]), []).append(it["geo"])
    for geo, names in res["x"]["by"].items():
        for n in names:
            r = add(n.lstrip("#"))
            if r:
                r["src"].add("x")
                if geo not in r["x_geos"]: r["x_geos"].append(geo)
    for it in res["kym"]["items"]:
        r = add(it["term"])
        if r: r["src"].add("kym")
    # 3) agrupar variantes
    groups = group_keys(list(raw_terms))
    G = {}
    for k, rec in raw_terms.items():
        gk = groups[base_key(k)]
        g = G.setdefault(gk, {"gk": gk, "term": rec["term"], "variants": [], "cc": {}, "countries": [], "gt_geos": [], "x_geos": [], "src": set(), "curve_v": 0.0, "views": 0, "posts": 0})
        g["variants"].append(rec["term"])
        if len(rec["term"]) < len(g["term"]) and "cc" in rec["src"]: g["term"] = rec["term"]
        g["src"] |= rec["src"]
        for lk, rk in rec["cc"].items():
            g["cc"][lk] = min(rk, g["cc"].get(lk, 99))
        for c in rec["countries"]:
            if c not in g["countries"]: g["countries"].append(c)
        for c in rec.get("gt_geos", []):
            if c not in g["gt_geos"]: g["gt_geos"].append(c)
        for c in rec.get("x_geos", []):
            if c not in g["x_geos"]: g["x_geos"].append(c)
        g["curve_v"] = max(g["curve_v"], rec["curve_v"]); g["views"] = max(g["views"], rec.get("views", 0)); g["posts"] = max(g["posts"], rec.get("posts", 0))
    # 4) tikwm para términos CC (visitas/vídeos -> velocidad entre pasadas)
    tracked = [g for g in G.values() if "cc" in g["src"]]
    prev_terms = st["terms"]
    tt_targets = []
    for g in tracked:
        p = prev_terms.get(g["gk"], {}).get("tt")
        if not p or t_ms - p["t"] >= MIN_TT_INTERVAL_S * 1000:
            tt_targets.append(g)
    tt_targets = tt_targets[:TT_MAX_TRACK]
    tt_res, tt_err = {}, 0
    def _tt(g):
        time.sleep(1.1)
        r = tikwm_stats(g["term"])
        if r[0] is None and r[1] and ("HTTP" in r[1] or "limit" in r[1].lower() or "frequen" in r[1].lower()):
            time.sleep(2.5); r = tikwm_stats(g["term"])
        return g["gk"], r
    for g in tt_targets:
        gk, (stt, err) = _tt(g)
        if stt: tt_res[gk] = stt
        else: tt_err += 1
    # 4b) Monid Free Social API (CC + candidatos GT/X/KYM con caché y control estricto de cuota)
    mq = monid_quota(st)
    monid_res, mn_err, mn_errs_list, mn_queried = {}, 0, [], []
    def _call_monid(g):
        nonlocal mn_err
        ok_q, reason = monid_can_call(mq)
        if not ok_q:
            return None, reason
        stt, err, counted = monid_hook(g["term"])
        monid_record(mq, counted=counted)
        mn_queried.append({"term": g["term"], "src": sorted(g["src"])})
        if stt is not None:
            monid_res[g["gk"]] = stt
            return stt, None
        mn_err += 1
        if err in ("HTTP 429", "HTTP 402"):
            mq["paused_until"] = time.time() + 3600
        if err and len(mn_errs_list) < 4:
            mn_errs_list.append(f"monid {g['term']}: {err}")
        return None, err

    mn_queue = build_monid_queue(G, prev_terms, tt_res, t_ms) if os.environ.get("MONID_API_KEY") else []
    mn_queue_non_cc = sum(1 for _, _, _, g in mn_queue if "cc" not in g["src"])
    if os.environ.get("MONID_API_KEY"):
        for _, _, _, g in mn_queue[:MONID_MAX_PER_PASS]:
            ok_q, _ = monid_can_call(mq)
            if not ok_q:
                break
            _call_monid(g)
    # 5) evaluar subida y reglas virales Monid
    candidates = []
    new_terms = 0
    for gk, g in G.items():
        p = prev_terms.get(gk)
        is_new = p is None
        if is_new:
            new_terms += 1
            prev_terms[gk] = p = {"first_seen_ms": t_ms, "first_seen": ts(t_ms), "baseline": first_pass, "term": g["term"],
                                  "cc": {}, "countries": [], "alerted_ts": 0, "alerted_level": 0, "coins_alerted": [], "coin_alert_ts": 0}
            with open(FIRST_F, "a") as f:
                f.write(json.dumps({"gk": gk, "term": g["term"], "t": t_ms, "iso": ts(t_ms), "baseline": first_pass,
                                    "src": sorted(g["src"]), "countries": g["countries"]}, ensure_ascii=False) + "\n")
        score, why = 0, []
        in_cc = "cc" in g["src"]
        if in_cc and not first_pass:
            usgb = any(c in ("US", "GB") for c in g["countries"])
            if is_new:
                score += 3 + (1 if usgb else 0)
                best = min(g["cc"].values()) if g["cc"] else 0
                why.append(f"NUEVO en el top de TikTok ({'/'.join(g['countries'][:5])}), puesto {best}")
            else:
                # salto de puesto
                for lk, rk in g["cc"].items():
                    pr = p["cc"].get(lk)
                    if pr and pr - rk >= 2:
                        score += 2; why.append(f"sube puestos en {lk}: {pr}→{rk}"); break
                newc = [c for c in g["countries"] if c not in p.get("countries", [])]
                if len(newc) >= 2 or (newc and not set(p.get("countries", []))):
                    score += 2; why.append("se extiende a " + ",".join(newc))
            if g["curve_v"] >= 8 and score > 0:
                score += 1; why.append(f"curva sube (+{g['curve_v']:.0f} pts)")
        # velocidad de visitas (tikwm)
        tt = tt_res.get(gk)
        vel = None
        if tt and not first_pass:
            pt = p.get("tt")
            if pt and t_ms - pt["t"] >= MIN_TT_INTERVAL_S * 1000:
                hrs = (t_ms - pt["t"]) / 3600000
                dv = tt["views"] - pt["views"]; dn = tt["videos"] - pt["videos"]
                pct = (dv / pt["views"] * 100 / hrs) if pt["views"] else 0
                vel = {"views_h": dv / hrs, "videos_h": dn / hrs, "pct_h": pct}
                if in_cc and dv / hrs >= 1_000_000 and pct >= 0.5:
                    score += 2; why.append(f"visitas +{fmt_num(dv/hrs)}/h ({pct:.1f}%/h), vídeos +{fmt_num(dn/hrs)}/h")
        if tt:
            p["tt"] = {"t": t_ms, **tt}
        # enriquecimiento, velocidad 24 h y 3 reglas de viralidad temprana (Monid)
        mn = monid_res.get(gk)
        mvel = None
        if mn and not first_pass:
            pm = p.get("monid")
            if pm and pm.get("t") and t_ms - pm["t"] >= MONID_MIN_VEL_S * 1000 and (pm.get("views_24h") or 0) > 0:
                hrs = (t_ms - pm["t"]) / 3600000
                dv = mn["views_24h"] - pm["views_24h"]
                pct = (dv / pm["views_24h"] * 100 / hrs)
                mvel = {"views_h": dv / hrs, "pct_h": pct}
                if in_cc and dv / hrs >= 100_000 and pct >= 5.0 and mn.get("videos_24h", 0) >= 5:
                    score += 2; why.append(f"Monid 24h +{fmt_num(dv/hrs)} visitas/h ({pct:.0f}%/h)")
            if in_cc and score > 0 and mn.get("views_24h", 0) >= 500_000 and mn.get("videos_6h", 0) >= 2:
                score += 1; why.append(f"vídeos 24h calientes ({mn['videos_24h']} vids, {fmt_num(mn['views_24h'])} visitas)")
        if mn:
            p["monid"] = {"t": t_ms, **mn}
        mn_eval = mn
        if mn_eval is None:
            pm_saved = p.get("monid")
            if pm_saved and pm_saved.get("t") and (t_ms - pm_saved["t"]) < 6 * 3600000:
                mn_eval = pm_saved
        v_level, v_label, v_reason = (0, None, None)
        if mn_eval and not first_pass and not is_noise(g["term"]):
            v_level, v_label, v_reason = eval_viral_rules(mn_eval)
            if v_level > 0:
                why.insert(0, v_reason)
                score = max(score, 6 if v_level >= 2 else 4)
        # bonus X / Reddit / GT / KYM (nunca obligatorio)
        bonus = []
        if "x" in g["src"] and g["x_geos"]:
            bonus.append("también en tendencias de X (" + ",".join(sorted(set(g["x_geos"]))[:4]) + ")")
        if g["gk"] in gt_terms or any(S.norm(v) in gt_terms for v in g["variants"]):
            bonus.append("sube en Google")
        if "kym" in g["src"]:
            bonus.append("en Know Your Meme")
        if score >= 3 and bonus:
            score += 2 if any("X" in b for b in bonus) else 1
        p["term"] = g["term"]
        p["cc"] = g["cc"]; p["countries"] = g["countries"]; p["last_seen_ms"] = t_ms
        p["variants"] = g["variants"][:6]; p["src"] = sorted(g["src"])
        if (score >= 3 or v_level > 0) and not first_pass:
            candidates.append((score, g, p, why, bonus, vel, mvel, v_level, v_label))
    # 6) coins + alertas
    alerts_sent = 0
    errors = list(mn_errs_list)
    candidates.sort(key=lambda x: (-x[7], -x[0]))
    # asegurar datos recientes de Monid para los candidatos top antes de alertar (hasta 2 llamadas extra si hay cuota)
    if os.environ.get("MONID_API_KEY"):
        extra = 0
        for idx, cand in enumerate(candidates[:4]):
            if extra >= 2:
                break
            score, g, p, why, bonus, vel, mvel, v_level, v_label = cand
            pm = p.get("monid")
            if pm and pm.get("t") and (t_ms - pm["t"]) < MONID_CAND_CACHE_S * 1000:
                continue
            ok_q, _ = monid_can_call(mq)
            if not ok_q:
                break
            stt, _ = _call_monid(g)
            extra += 1
            if stt:
                p["monid"] = {"t": t_ms, **stt}
                nv_level, nv_label, nv_reason = eval_viral_rules(stt)
                if nv_level > v_level:
                    why = [nv_reason] + why
                    score = max(score, 6 if nv_level >= 2 else 4)
                    candidates[idx] = (score, g, p, why, bonus, vel, mvel, nv_level, nv_label)
    # además: términos ya alertados en las últimas 48 h -> mirar si ha salido coin nueva
    watch = [(gk, p) for gk, p in prev_terms.items() if p.get("alerted_ts") and t_ms - p["alerted_ts"] < 48 * 3600000
             and t_ms - p.get("coin_alert_ts", 0) > COIN_REALERT_H * 3600000 and gk in G]
    cand_keys = {c[1]["gk"] for c in candidates}
    def _coins(gk, g, p):
        return gk, best_coins(g["term"], g["variants"], p["first_seen_ms"])
    jobs = [(c[1]["gk"], c[1], c[2]) for c in candidates[:12]] + [(gk, G[gk], p) for gk, p in watch if gk not in cand_keys][:12]
    coins_by = {}
    with ThreadPoolExecutor(4) as ex:
        for gk, cs in ex.map(lambda a: _coins(*a), jobs):
            coins_by[gk] = cs
    for score, g, p, why, bonus, vel, mvel, v_level, v_label in candidates[:8]:
        level = max(v_level, 2 if score >= 6 else 1)
        if not should_alert(p, level, t_ms):
            continue
        coins = coins_by.get(g["gk"], [])
        pm = p.get("monid")
        monid_for_alert = pm if (pm and pm.get("t") and t_ms - pm["t"] < 6 * 3600000) else None
        txt = alert_text(g, "; ".join(why), level, coins, "; ".join(bonus), monid=monid_for_alert, mvel=mvel, viral_label=v_label)
        ok, err = tg_send(txt)
        if ok:
            alerts_sent += 1
            p["alerted_ts"] = t_ms; p["alerted_level"] = level
            p["coins_alerted"] = [c["ca"] for c in coins]
            if coins: p["coin_alert_ts"] = t_ms
            with open(ALERTS_F, "a") as f:
                f.write(json.dumps({"t": t_ms, "iso": ts(t_ms), "type": "trend", "gk": g["gk"], "term": g["term"], "score": score, "level": level,
                                    "viral_label": v_label, "why": why, "bonus": bonus, "monid": monid_for_alert, "coins": [c["ca"] for c in coins]}, ensure_ascii=False) + "\n")
        else:
            errors.append(f"tg {err}")
        time.sleep(0.4)
    for gk, p in watch:
        if gk in cand_keys or gk not in coins_by:
            continue
        new = [c for c in coins_by[gk] if c["ca"] not in p.get("coins_alerted", []) and c["tag"] != "tarde"]
        if not new:
            continue
        g = G[gk]
        q_enc = urllib.parse.quote(monid_query_term(g["term"]))
        txt = (f"🪙 <b>Coin nueva para {esc(g['term'])}</b> (trend avisado hace {fmt_age(p['alerted_ts'])})\n" + coin_line(new[0]) +
               f"\n<a href=\"https://www.tiktok.com/search?q={q_enc}\">Buscar en TikTok</a>")
        ok, err = tg_send(txt)
        if ok:
            alerts_sent += 1
            p["coins_alerted"] = list(set(p.get("coins_alerted", []) + [c["ca"] for c in new])); p["coin_alert_ts"] = t_ms
            with open(ALERTS_F, "a") as f:
                f.write(json.dumps({"t": t_ms, "iso": ts(t_ms), "type": "coin", "gk": gk, "term": g["term"], "coin": new[0]["ca"],
                                    "lead_min": round(((new[0].get("created_ms") or t_ms) - p["first_seen_ms"]) / 60000)}, ensure_ascii=False) + "\n")
    # 7) guardar
    st["terms"] = prev_terms
    st["passes"] = st.get("passes", 0) + 1
    if first_pass:
        st["baseline_at"] = ts(t_ms)
    # limpiar términos que llevan >14 días sin verse
    for gk in [k for k, v in prev_terms.items() if t_ms - v.get("last_seen_ms", v["first_seen_ms"]) > 14 * 86400000]:
        prev_terms.pop(gk)
    STATE_F.write_text(json.dumps(st, ensure_ascii=False))
    dur = round(time.time() - t0, 1)
    src_ok = {k: v["ok"] for k, v in res.items()}
    src_ok["tikwm"] = (len(tt_res) > 0) or not tt_targets
    has_monid_key = bool(os.environ.get("MONID_API_KEY"))
    src_ok["monid"] = has_monid_key and (len(monid_res) > 0 or (mn_err == 0 and time.time() >= (mq.get("paused_until") or 0)))
    monid_info = {"ok": len(monid_res), "err": mn_err, "day_calls": mq.get("day_calls", 0), "day_cap": MONID_MAX_DAY,
                  "hour_calls": len(mq.get("hour_ts") or []), "hour_cap": MONID_MAX_HOUR,
                  "queue_total": len(mn_queue), "queue_non_cc": mn_queue_non_cc, "queried": mn_queried}
    summary = {"t": t_ms, "iso": ts(t_ms), "pass": st["passes"], "baseline": first_pass, "dur_s": dur, "terms": len(G), "new_terms": new_terms,
               "cc_items": len(res["cc"]["items"]), "candidates": len(candidates), "alerts_sent": alerts_sent, "tt_ok": len(tt_res), "tt_err": tt_err,
               "monid": monid_info, "src_ok": src_ok, "errors": (sum((v.get("errors") or [] for v in res.values()), []) + errors)[:12]}
    with open(PASSES_F, "a") as f:
        f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    LATEST_F.write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    HEART_F.write_text(str(int(time.time())))
    try:
        export_web_trends(st, summary, coins_by)
    except Exception as _ex:
        print(f"warn export_web_trends: {_ex}", file=sys.stderr)
    print(json.dumps({k: summary[k] for k in ("iso", "pass", "baseline", "dur_s", "terms", "new_terms", "candidates", "alerts_sent", "monid", "src_ok")}, ensure_ascii=False))
    return summary


WEB_TRENDS_F = REPO / "web" / "trends.json"
MANUAL_TRENDS_F = DATA / "manual_trends.json"
WEB_DATA_F = REPO / "web" / "data.json"

def _badge_for(v_label):
    if not v_label:
        return "⚪ En observación"
    u = str(v_label).upper()
    if "BOMBAZO" in u:
        return "🚀 Bombazo rápido"
    if "EXPLOTANDO" in u:
        return "🔥 Explotando"
    if "DESPEGANDO" in u:
        return "🟡 Despegando"
    return str(v_label)

def _badge_rank(badge):
    if "Bombazo" in badge:
        return 3
    if "Explotando" in badge:
        return 2
    if "Despegando" in badge:
        return 1
    return 0

def _load_web_coins_index():
    by_ca = {}
    all_coins = []
    if WEB_DATA_F.exists():
        try:
            d = json.loads(WEB_DATA_F.read_text())
            for c in (d.get("coins") or []):
                ca = c.get("ca")
                if not ca:
                    continue
                m = c.get("metrics") or {}
                item = {
                    "ca": ca,
                    "symbol": c.get("symbol") or "",
                    "name": c.get("name") or "",
                    "mc": m.get("mc"),
                    "vol24": (m.get("vol") or {}).get("h24"),
                    "gmgn": f"https://gmgn.ai/sol/token/{ca}",
                    "dexscreener": f"https://dexscreener.com/solana/{ca}",
                    "pumpfun": f"https://pump.fun/coin/{ca}",
                }
                by_ca[ca] = item
                all_coins.append(item)
        except Exception:
            pass
    return by_ca, all_coins

def _build_telegram_alerts(by_ca, limit=50):
    items = []
    # 1) Alerts de trends v3
    if ALERTS_F.exists():
        try:
            lines = ALERTS_F.read_text().splitlines()[-120:]
            for ln in lines:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    a = json.loads(ln)
                except Exception:
                    continue
                t_ms = int(a.get("t") or 0)
                atype = a.get("type") or "trend"
                term = a.get("term") or a.get("gk") or ""
                q_enc = urllib.parse.quote(monid_query_term(term)) if term else ""
                search_url = f"https://www.tiktok.com/search?q={q_enc}" if q_enc else ""
                if atype == "trend":
                    mn = a.get("monid") or {}
                    lvl = int(a.get("level") or 0)
                    badge = _badge_for(a.get("viral_label") or ("🔥 EXPLOTANDO" if lvl >= 2 else "🟡 DESPEGANDO"))
                    why = a.get("why") or []
                    bonus = a.get("bonus") or []
                    summary = " · ".join([x for x in (why + bonus) if x])
                    if not summary and mn.get("views_24h"):
                        summary = f"Suma 24h: {fmt_num(mn['views_24h'])} views (líder {fmt_num(mn.get('top_views', 0))})"
                    items.append({
                        "ts": t_ms,
                        "kind": "trend",
                        "badge": badge,
                        "title": term,
                        "summary": summary,
                        "url": mn.get("top_url") or search_url,
                        "search_url": search_url,
                        "coins": (a.get("coins") or [])[:4],
                    })
                elif atype == "coin":
                    ca = a.get("coin") or ""
                    ci = by_ca.get(ca) or {}
                    lbl = f"${ci['symbol']}" if ci.get("symbol") else (ca[:6] + "…" + ca[-4:] if len(ca) > 10 else ca)
                    items.append({
                        "ts": t_ms,
                        "kind": "coin",
                        "badge": "🪙 Coin de trend",
                        "title": f"{lbl} ({term})",
                        "summary": f"Coin nueva asociada al trend {term}",
                        "ca": ca,
                        "url": f"https://gmgn.ai/sol/token/{ca}" if ca else search_url,
                        "dex_url": f"https://dexscreener.com/solana/{ca}" if ca else "",
                        "search_url": search_url,
                    })
        except Exception:
            pass
    # 2) Alerts del collector / fastwatch (bonding / dex_paid)
    if TG_STATE.exists():
        try:
            tg = json.loads(TG_STATE.read_text())
            for entry in (tg.get("log") or [])[-80:]:
                ca = entry.get("ca") or ""
                if not ca:
                    continue
                t_ms = int(entry.get("at") or entry.get("event") or 0)
                k = entry.get("kind") or "coin"
                ci = by_ca.get(ca) or {}
                sym = ci.get("symbol") or ""
                nm = ci.get("name") or ""
                title = (f"${sym} · {nm}".strip(" ·") if sym else nm) or (ca[:6] + "…" + ca[-4:])
                mc_str = f" · MC ${fmt_num(ci['mc'])}" if ci.get("mc") else ""
                badge = "🎓 Bonding" if k == "bonding" else ("💎 DEX Paid" if k == "dex_paid" else f"🪙 {k}")
                summary = ("Graduada (bonding completado)" if k == "bonding" else "DEX Paid detectado") + mc_str
                items.append({
                    "ts": t_ms,
                    "kind": "coin",
                    "badge": badge,
                    "title": title,
                    "summary": summary,
                    "ca": ca,
                    "url": f"https://gmgn.ai/sol/token/{ca}",
                    "dex_url": f"https://dexscreener.com/solana/{ca}",
                })
        except Exception:
            pass
    items.sort(key=lambda x: -(x.get("ts") or 0))
    return items[:limit]

def export_web_trends(st, summary=None, coins_by=None):
    """Exporta web/trends.json atómicamente con todos los trends enriquecidos y avisos de Telegram."""
    by_ca, all_coins = _load_web_coins_index()
    coins_by = coins_by or {}
    terms = st.get("terms") or {}
    trends_out = []
    seen_gk = set()

    def _coin_list(gk, term_str, p):
        res_c = []
        seen_ca = set()
        for c in (coins_by.get(gk) or []):
            ca = c.get("ca")
            if ca and ca not in seen_ca:
                seen_ca.add(ca)
                res_c.append({
                    "ca": ca,
                    "symbol": c.get("symbol") or "",
                    "name": c.get("name") or "",
                    "mc": c.get("mc"),
                    "vol24": c.get("vol24"),
                    "gmgn": f"https://gmgn.ai/sol/token/{ca}",
                    "dexscreener": f"https://dexscreener.com/solana/{ca}",
                    "pumpfun": f"https://pump.fun/coin/{ca}",
                })
        for ca in (p.get("coins_alerted") or []):
            if ca and ca not in seen_ca:
                seen_ca.add(ca)
                ci = by_ca.get(ca) or {"ca": ca, "symbol": "", "name": "", "mc": None, "vol24": None,
                                       "gmgn": f"https://gmgn.ai/sol/token/{ca}",
                                       "dexscreener": f"https://dexscreener.com/solana/{ca}",
                                       "pumpfun": f"https://pump.fun/coin/{ca}"}
                res_c.append(ci)
        if not res_c and term_str:
            tn = S.norm(term_str)
            if len(tn) >= 4:
                for ci in all_coins:
                    if tn in S.norm(ci["symbol"]) or tn in S.norm(ci["name"]):
                        if ci["ca"] not in seen_ca:
                            seen_ca.add(ci["ca"])
                            res_c.append(ci)
                            if len(res_c) >= 3:
                                break
        return res_c[:4]

    def _trend_entry(gk, p, extra_src=None):
        mn = p.get("monid") or {}
        if not mn or mn.get("empty"):
            return None
        term = p.get("term") or gk
        v_level, v_label, v_reason = eval_viral_rules(mn)
        badge = _badge_for(v_label)
        vids_n = int(mn.get("videos_24h") or 0)
        views_24h = int(mn.get("views_24h") or 0)
        likes_24h = int(mn.get("likes_24h") or 0)
        shares_24h = int(mn.get("shares_24h") or 0)
        avg_views = int(mn.get("avg_views") if mn.get("avg_views") is not None else (round(views_24h / vids_n) if vids_n else 0))
        avg_likes = int(mn.get("avg_likes") if mn.get("avg_likes") is not None else (round(likes_24h / vids_n) if vids_n else 0))
        avg_shares = int(mn.get("avg_shares") if mn.get("avg_shares") is not None else (round(shares_24h / vids_n) if vids_n else 0))
        avg_like_ratio = float(mn.get("avg_like_ratio") if mn.get("avg_like_ratio") is not None else (round(likes_24h / views_24h, 4) if views_24h > 0 else 0.0))
        top_by_views = mn.get("top_by_views") or []
        top_by_likes = mn.get("top_by_likes") or []
        if not top_by_views and mn.get("top_url"):
            fallback_v = {
                "views": int(mn.get("top_views") or 0),
                "likes": int(mn.get("top_likes") or 0),
                "like_ratio": float(mn.get("top_like_ratio") or 0.0),
                "shares": int(mn.get("top_shares") or 0),
                "url": mn.get("top_url") or "",
                "desc": "",
                "author": "",
                "created_iso": None,
            }
            top_by_views = [fallback_v]
            top_by_likes = [fallback_v]
        srcs = list(dict.fromkeys((p.get("src") or []) + ([extra_src] if extra_src else [])))
        q_enc = urllib.parse.quote(monid_query_term(term))
        return {
            "term": term,
            "level": v_level,
            "badge": badge,
            "reason": v_reason or "",
            "sources": srcs,
            "countries": p.get("countries") or [],
            "videos_24h": vids_n,
            "videos_50k": int(mn.get("videos_50k") or 0),
            "views_24h": views_24h,
            "likes_24h": likes_24h,
            "shares_24h": shares_24h,
            "avg_views": avg_views,
            "avg_likes": avg_likes,
            "avg_shares": avg_shares,
            "avg_like_ratio": avg_like_ratio,
            "top_views": int(mn.get("top_views") or 0),
            "top_likes": int(mn.get("top_likes") or 0),
            "top_shares": int(mn.get("top_shares") or 0),
            "top_like_ratio": float(mn.get("top_like_ratio") or 0.0),
            "top_url": mn.get("top_url") or "",
            "search_url": f"https://www.tiktok.com/search?q={q_enc}",
            "monid_updated_ms": mn.get("t") or p.get("last_seen_ms") or 0,
            "top_by_views": top_by_views[:5],
            "top_by_likes": top_by_likes[:5],
            "coins": _coin_list(gk, term, p),
        }

    for gk, p in terms.items():
        ent = _trend_entry(gk, p)
        if ent:
            seen_gk.add(gk)
            trends_out.append(ent)

    # Trends manuales guardados (si existe data/manual_trends.json)
    if MANUAL_TRENDS_F.exists():
        try:
            manual_list = json.loads(MANUAL_TRENDS_F.read_text())
            if isinstance(manual_list, dict):
                manual_list = list(manual_list.values())
            for item in (manual_list or []):
                if not isinstance(item, dict):
                    continue
                mterm = item.get("term") or ""
                mgk = S.norm(mterm)
                if not mterm or mgk in seen_gk:
                    continue
                if "monid" in item:
                    ent = _trend_entry(mgk, item, extra_src="manual")
                else:
                    # ya viene en formato exportado
                    ent = dict(item)
                    ent.setdefault("sources", ["manual"])
                    if "manual" not in ent["sources"]:
                        ent["sources"].append("manual")
                if ent:
                    seen_gk.add(mgk)
                    trends_out.append(ent)
        except Exception:
            pass

    trends_out.sort(key=lambda x: (-int(x.get("level") or 0), -_badge_rank(x.get("badge") or ""), -int(x.get("views_24h") or 0), -int(x.get("top_views") or 0)))

    if summary is None and LATEST_F.exists():
        try:
            summary = json.loads(LATEST_F.read_text())
        except Exception:
            summary = {}
    summary = summary or {}
    mq_info = summary.get("monid") or {}
    mq_st = monid_quota(st)
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    payload = {
        "updated_at": now_iso,
        "updated_ms": int(summary.get("t") or now_ms()),
        "pass_num": int(summary.get("pass") or st.get("passes") or 0),
        "monid_day_calls": int(mq_info.get("day_calls") if mq_info.get("day_calls") is not None else mq_st.get("day_calls", 0)),
        "monid_max_day": MONID_MAX_DAY,
        "errors": summary.get("errors") or [],
        "trends": trends_out[:100],
        "telegram_alerts": _build_telegram_alerts(by_ca, limit=50),
    }
    tmp = WEB_TRENDS_F.parent / ".trends.json.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    os.replace(tmp, WEB_TRENDS_F)
    return payload

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "pass"
    if cmd == "pass":
        run_pass()
    elif cmd == "export":
        p = export_web_trends(load_state())
        print(json.dumps({"trends": len(p["trends"]), "telegram_alerts": len(p["telegram_alerts"]), "updated_at": p["updated_at"]}))
    elif cmd == "status":
        print(LATEST_F.read_text() if LATEST_F.exists() else "sin pasadas")
    elif cmd == "tgtest":
        print(tg_send(sys.argv[2] if len(sys.argv) > 2 else "✅ trends v3: prueba de Telegram"))
