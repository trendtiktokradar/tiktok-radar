#!/usr/bin/env python3
"""trends v3: detector de trends TikTok subiendo (sin IA, scripts planos).
Uso: v3.py pass | v3.py status
Reutiliza ../sources.py. Zona: Europe/Madrid.
"""
from __future__ import annotations
import sys, os, re, json, time, html as htmlmod, urllib.parse, urllib.request, urllib.error
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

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

# ---- ganchos desactivados ----
def monid_hook(term):
    """GANCHO (desactivado hasta que exista MONID_API_KEY). Free Social API (freeapi.so): /free/tiktok/search
    para medir visitas y velocidad de vídeos por término. Límite 50 llamadas/h y 200/día. Aún sin implementar:
    falta la clave y probar el formato real de la API."""
    if not os.environ.get("MONID_API_KEY"):
        return None
    return None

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

def alert_text(t, why, level, coins, bonus):
    ico = "🔥" if level >= 2 else "👀"
    cc = ",".join(t.get("countries") or [])
    lines = [f"{ico} <b>#{esc(t['term'])}</b> sube en TikTok ({esc(cc)})", esc(why)]
    if bonus:
        lines.append("➕ " + esc(bonus))
    if coins:
        lines.append(coin_line(coins[0]))
        if len(coins) > 1:
            lines.append(f"(+{len(coins)-1} coins más; la mejor arriba)")
    else:
        lines.append("🪙 Sin coin en Solana todavía (si sale una nueva, te aviso).")
    lines.append(f"<a href=\"https://www.tiktok.com/tag/{urllib.parse.quote(t['term'])}\">Ver en TikTok</a>")
    return "\n".join(lines)

_alert_text_orig = alert_text
def alert_text(*a, **k):
    t = _alert_text_orig(*a, **k)
    if os.environ.get("V3_TEST"):
        t = "🧪 <b>PRUEBA</b> (término reiniciado a propósito para probar el aviso)" + chr(10) + t
    return t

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
        rec = raw_terms.setdefault(k, {"term": term.lstrip("#"), "key": k, "cc": {}, "countries": [], "src": set(), "curve_v": 0.0})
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
        r = add(it["term"]);
        if r: r["src"].add("gt"); gt_terms.setdefault(S.norm(it["term"]), []).append(it["geo"])
    for geo, names in res["x"]["by"].items():
        for n in names:
            r = add(n.lstrip("#"))
            if r: r["src"].add("x"); r.setdefault("x_geos", []).append(geo)
    for it in res["kym"]["items"]:
        r = add(it["term"])
        if r: r["src"].add("kym")
    # 3) agrupar variantes
    groups = group_keys(list(raw_terms))
    G = {}
    for k, rec in raw_terms.items():
        gk = groups[base_key(k)]
        g = G.setdefault(gk, {"gk": gk, "term": rec["term"], "variants": [], "cc": {}, "countries": [], "src": set(), "curve_v": 0.0, "views": 0, "posts": 0, "x_geos": []})
        g["variants"].append(rec["term"])
        if len(rec["term"]) < len(g["term"]) and "cc" in rec["src"]: g["term"] = rec["term"]
        g["src"] |= rec["src"]
        for lk, rk in rec["cc"].items():
            g["cc"][lk] = min(rk, g["cc"].get(lk, 99))
        for c in rec["countries"]:
            if c not in g["countries"]: g["countries"].append(c)
        g["curve_v"] = max(g["curve_v"], rec["curve_v"]); g["views"] = max(g["views"], rec.get("views", 0)); g["posts"] = max(g["posts"], rec.get("posts", 0))
        g["x_geos"] += rec.get("x_geos", [])
    # solo términos con señal de TikTok (CC) se evalúan para alertas; el resto solo se registra
    # 4) tikwm para términos CC (visitas/vídeos -> velocidad entre pasadas)
    tracked = [g for g in G.values() if "cc" in g["src"]]
    prev_terms = st["terms"]
    tt_targets = []
    for g in tracked:
        p = prev_terms.get(g["gk"], {}).get("tt")
        if not p or (t_ms - p["t"]) >= MIN_TT_INTERVAL_S * 1000 or first_pass:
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
    # 5) evaluar subida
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
        if g["curve_v"] >= 8 and in_cc:
            pass
        p["term"] = g["term"]
        p["cc"] = g["cc"]; p["countries"] = g["countries"]; p["last_seen_ms"] = t_ms
        p["variants"] = g["variants"][:6]; p["src"] = sorted(g["src"])
        if score >= 3 and not first_pass:
            candidates.append((score, g, p, why, bonus, vel))
    # 6) coins + alertas
    alerts_sent = 0
    errors = []
    candidates.sort(key=lambda x: -x[0])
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
    for score, g, p, why, bonus, vel in candidates[:8]:
        level = 2 if score >= 6 else 1
        recently = t_ms - p["alerted_ts"] < REALERT_H * 3600000
        if p["alerted_ts"] and recently and level <= p["alerted_level"]:
            continue
        coins = coins_by.get(g["gk"], [])
        txt = alert_text(g, "; ".join(why), level, coins, "; ".join(bonus))
        ok, err = tg_send(txt)
        if ok:
            alerts_sent += 1
            p["alerted_ts"] = t_ms; p["alerted_level"] = level
            p["coins_alerted"] = [c["ca"] for c in coins]
            if coins: p["coin_alert_ts"] = t_ms
            with open(ALERTS_F, "a") as f:
                f.write(json.dumps({"t": t_ms, "iso": ts(t_ms), "type": "trend", "gk": g["gk"], "term": g["term"], "score": score, "level": level,
                                    "why": why, "bonus": bonus, "coins": [c["ca"] for c in coins]}, ensure_ascii=False) + "\n")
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
        txt = (f"🪙 <b>Coin nueva para #{esc(g['term'])}</b> (trend avisado hace {fmt_age(p['alerted_ts'])})\n" + coin_line(new[0]) +
               f"\n<a href=\"https://www.tiktok.com/tag/{urllib.parse.quote(g['term'])}\">Ver en TikTok</a>")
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
    summary = {"t": t_ms, "iso": ts(t_ms), "pass": st["passes"], "baseline": first_pass, "dur_s": dur, "terms": len(G), "new_terms": new_terms,
               "cc_items": len(res["cc"]["items"]), "candidates": len(candidates), "alerts_sent": alerts_sent, "tt_ok": len(tt_res), "tt_err": tt_err,
               "src_ok": src_ok, "errors": (sum((v.get("errors") or [] for v in res.values()), []) + errors)[:12]}
    with open(PASSES_F, "a") as f:
        f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    LATEST_F.write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    HEART_F.write_text(str(int(time.time())))
    print(json.dumps({k: summary[k] for k in ("iso", "pass", "baseline", "dur_s", "terms", "new_terms", "candidates", "alerts_sent", "src_ok")}, ensure_ascii=False))
    return summary

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "pass"
    if cmd == "pass":
        run_pass()
    elif cmd == "status":
        print(LATEST_F.read_text() if LATEST_F.exists() else "sin pasadas")
    elif cmd == "tgtest":
        print(tg_send(sys.argv[2] if len(sys.argv) > 2 else "✅ trends v3: prueba de Telegram"))
