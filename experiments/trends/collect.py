#!/usr/bin/env python3
"""Una pasada: candidatos filtrados (US/GB/Europa, sin Shop/rebajas) + señal en X + coin con volumen real."""
from __future__ import annotations
import html as htmlmod
import json, os, sys, time, traceback, urllib.request, urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sources import (
    STOP, now_ms, iso, norm, is_shop_noise, fetch_cc, fetch_gtrends_rss, fetch_reddit_rss,
    fetch_kym_rss, fetch_tikwm, find_coins, fetch_x_official_trends, x_signal_for,
    REAL_VOL24, REAL_LIQ,
)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SNAP = DATA / "snapshots"
LEDGER = DATA / "ledger.jsonl"
LATEST = DATA / "latest.json"
LATEST_MD = DATA / "latest.md"
DEADLINE = DATA / "deadline.txt"
ALERTS_SENT = DATA / "alerts_sent.json"
ALERTS_LOG = DATA / "alerts.jsonl"
TG_STATE = Path(__file__).resolve().parents[2] / "state" / "telegram.json"
TOKEN_VAR = "TELEGRAM_BOT_TOKEN_TIKTOK_RADAR"

# términos genéricos / efemérides que no son un meme accionable
SKIP = STOP | {
    "veteransday", "remembranceday", "happydiwali", "diwali", "outlook", "microsoft",
    "weatherlondon", "finance", "police", "football", "soccer", "news",
}

def load_prev():
    if not LATEST.exists():
        return {}
    try:
        return json.loads(LATEST.read_text())
    except Exception:
        return {}

def read_deadline():
    if not DEADLINE.exists():
        return None
    epoch = None
    until = None
    for line in DEADLINE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("until_epoch="):
            try:
                epoch = int(line.split("=", 1)[1])
            except ValueError:
                pass
        elif line.startswith("until_iso="):
            until = line.split("=", 1)[1].strip()
    return {"until_epoch": epoch, "until_iso": until}

def merge_candidates(groups):
    """Agrupa por término normalizado, guarda de qué fuentes sale."""
    by = {}
    for src, items in groups:
        for it in items:
            term = (it.get("term") or it.get("tag") or "").strip()
            key = norm(term)
            if not key or key in SKIP or len(key) < 3 or is_shop_noise(term):
                continue
            rec = by.setdefault(key, {
                "key": key, "term": term, "sources": [], "signals": [],
                "velocity": 0, "posts": None, "views": None, "countries": [],
            })
            if src not in rec["sources"]:
                rec["sources"].append(src)
            rec["signals"].append({k: it[k] for k in it if k not in ("curve",)})
            rec["velocity"] = max(rec["velocity"] or 0, it.get("velocity") or 0)
            if it.get("posts"):
                rec["posts"] = max(rec["posts"] or 0, it["posts"])
            if it.get("views"):
                rec["views"] = max(rec["views"] or 0, it["views"])
            for c in it.get("countries") or ([] if not it.get("geo") else [it["geo"]]):
                if c not in rec["countries"]:
                    rec["countries"].append(c)
            if len(term) < len(rec["term"]):
                rec["term"] = term
            if it.get("rising"):
                rec["rising"] = True
            if it.get("curve"):
                rec["curve"] = it["curve"]
    return list(by.values())

def _fmt_coin(c):
    if not c:
        return "—"
    vol = c.get("vol24") or 0
    liq = c.get("liq") or 0
    return (f"{c.get('name')} ${c.get('symbol')} · vol 24h ${vol:,.0f} · "
            f"liq ${liq:,.0f} · {(c.get('url') or '')}")

def _fmt_x(c):
    x = c.get("x") or {}
    if not x:
        return "no comprobado"
    if x.get("on_trends"):
        geos = ",".join(h.get("geo") for h in (x.get("trend_hits") or []) if h.get("geo"))
        return f"en trends oficiales X ({geos or '?'})"
    if x.get("signal"):
        n = x.get("mentions_specific")
        a = x.get("authors_specific")
        if n is None:
            n, a = x.get("mentions_7d") or 0, x.get("authors_7d") or 0
        return f"{n} menciones específicas / {a} autores (7 d)"
    if x.get("weak"):
        return f"mención débil ({x.get('mentions_7d') or 0})"
    if x.get("error") and not x.get("search_ok"):
        return f"búsqueda X falló: {x.get('error')}"
    return "no aparece aún"

def write_md(doc):
    dl = (doc.get("deadline") or {}).get("until_iso") or "?"
    n_alert = sum(1 for c in doc["candidates"] if c.get("alerta"))
    lines = [
        f"# Detector de trends — última pasada",
        f"",
        f"Generado: **{doc['at']}**. Fin de la prueba: **{dl}**. Intervalo: 90 min.",
        f"Filtros: solo US/GB/Europa, sin TikTok Shop ni rebajas. ALERTA = TikTok subiendo + aparece en X.",
        f"Fuentes ok: {', '.join(k for k,v in doc['source_ok'].items() if v) or 'ninguna'}.",
        f"Candidatos: **{len(doc['candidates'])}**. Sin coin: **{doc['n_no_coin']}**. "
        f"ALERTAS: **{n_alert}**.",
        f"",
        f"## ALERTAS",
        f"",
        f"TikTok subiendo + aparece en X. El aviso de Telegram solo sale por estas.",
        f"",
        f"| Término | TikTok | X | Coin volumen real |",
        f"|---|---|---|---|",
    ]
    alerts = [c for c in doc["candidates"] if c.get("alerta")]
    alerts.sort(key=lambda c: -c.get("velocity", 0))
    for c in alerts:
        tt = []
        if c.get("rising"):
            tt.append("sube")
        tt.append(f"vel {c.get('velocity', 0):.1f}")
        if c.get("posts"):
            tt.append(f"{c['posts']:,} posts")
        if c.get("countries"):
            tt.append(",".join(c["countries"][:6]))
        real = (c.get("coin_real") or None)
        coin_s = _fmt_coin(real) if real else "todavía no"
        lines.append(
            f"| {c['term']} | {' · '.join(tt)} | {_fmt_x(c)} | {coin_s} |"
        )
    if not alerts:
        lines.append("| — | — | — | ninguna en esta pasada |")

    lines += [
        f"",
        f"## Subiendo en TikTok (aún sin señal clara en X)",
        f"",
        f"| Término | Vel. | Posts | Países | X | Coin real |",
        f"|---|---:|---:|---|---|---|",
    ]
    rising = [c for c in doc["candidates"]
              if "tiktok_cc" in c.get("sources", []) and c.get("rising") and not c.get("alerta")]
    rising.sort(key=lambda c: -c.get("velocity", 0))
    for c in rising[:25]:
        real = c.get("coin_real")
        lines.append(
            f"| {c['term']} | {c.get('velocity', 0):.1f} | {c.get('posts') or '—'} | "
            f"{','.join(c.get('countries') or [])[:20] or '—'} | {_fmt_x(c)} | "
            f"{_fmt_coin(real) if real else ('coin sin vol. real' if c.get('coin') else 'sin coin')} |"
        )
    if not rising:
        lines.append("| — | — | — | — | — | ninguna |")

    lines += [
        f"",
        f"## Otros sin coin (Google Trends / KYM / Reddit corto)",
        f"",
        f"| Término | Fuentes | Vel. | Notas |",
        f"|---|---|---:|---|",
    ]
    no = [c for c in doc["candidates"]
          if c.get("coin_status") == "sin_coin"
          and not c.get("alerta")
          and not (c.get("rising") and "tiktok_cc" in c.get("sources", []))]
    no.sort(key=lambda c: -c.get("velocity", 0))
    for c in no[:20]:
        notes = []
        if c.get("countries"):
            notes.append(",".join(c["countries"][:5]))
        lines.append(f"| {c['term']} | {', '.join(c['sources'])} | {c.get('velocity', 0):.1f} | {' · '.join(notes)} |")
    if not no:
        lines.append("| — | — | — | ninguno |")

    lines += [
        f"",
        f"## Coins con volumen real (vol 24h ≥ ${REAL_VOL24:,.0f}, liq ≥ ${REAL_LIQ:,.0f})",
        f"",
        f"| Término | Coin | Vol 24h | Liq | Creada |",
        f"|---|---|---:|---:|---|",
    ]
    yes_real = [c for c in doc["candidates"] if c.get("coin_real")]
    yes_real.sort(key=lambda c: -((c.get("coin_real") or {}).get("vol24") or 0))
    for c in yes_real[:15]:
        k = c["coin_real"]
        cr = iso(k.get("created_ms")) if k.get("created_ms") else "?"
        lines.append(
            f"| {c['term']} | {k.get('name')} ${k.get('symbol')} | "
            f"{k.get('vol24') or 0:,.0f} | {k.get('liq') or 0:,.0f} | {cr} |"
        )
    if not yes_real:
        lines.append("| — | — | — | — | ninguna en esta pasada |")

    lines += [
        f"",
        f"## Ya tienen alguna coin (sin volumen real todavía)",
        f"",
        f"| Término | Coin | MC | Liq | Vol 24h |",
        f"|---|---|---:|---:|---:|",
    ]
    yes = [c for c in doc["candidates"] if c.get("coin_status") == "con_coin" and not c.get("coin_real")]
    yes.sort(key=lambda c: -((c.get("coin") or {}).get("mc") or 0))
    for c in yes[:10]:
        k = c["coin"]
        lines.append(
            f"| {c['term']} | {k.get('name')} ${k.get('symbol')} | "
            f"{k.get('mc') or 0:,.0f} | {k.get('liq') or 0:,.0f} | {k.get('vol24') or 0:,.0f} |"
        )
    if not yes:
        lines.append("| — | — | — | — | — |")

    lines += ["", "## Errores / notas de fuente", ""]
    notes = doc.get("notes") or []
    for n in notes:
        lines.append(f"- {n}")
    for src, errs in (doc.get("errors") or {}).items():
        if errs:
            if isinstance(errs, list):
                msg = " · ".join(map(str, errs))[:400]
            else:
                msg = str(errs)[:400]
            lines.append(f"- **{src}**: {msg}")
    if not notes and not any((doc.get("errors") or {}).values()):
        lines.append("Ninguno.")
    lines.append("")
    LATEST_MD.write_text("\n".join(lines), encoding="utf-8")

def _load_sent():
    if not ALERTS_SENT.exists():
        return {}
    try:
        return json.loads(ALERTS_SENT.read_text())
    except Exception:
        return {}

def _save_sent(d):
    ALERTS_SENT.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

def _tg_chat_id():
    """Lee solo chat_id del estado del radar. Nunca lee ni imprime el token."""
    try:
        st = json.loads(TG_STATE.read_text(encoding="utf-8"))
        cid = st.get("chat_id")
        return cid if cid else None
    except Exception:
        return None

def _tg_send(text):
    """Envía un mensaje al mismo chat del radar. El token solo vive en el entorno."""
    token = os.environ.get(TOKEN_VAR) or ""
    chat = _tg_chat_id()
    if not token or not chat:
        return False, "sin token o sin chat_id"
    body = json.dumps({
        "chat_id": chat,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }).encode()
    # la URL lleva el token: no se registra ni se incluye en errores
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read())
            return bool(d.get("ok")), None if d.get("ok") else "telegram no-ok"
    except urllib.error.HTTPError as e:
        # no incluir el cuerpo si pudiera filtrar datos; el código basta
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, type(e).__name__

def _esc(s):
    return htmlmod.escape(str(s or ""), quote=False)

def format_alert_tg(c):
    x = c.get("x") or {}
    lines = ["🚨 <b>ALERTA trend</b>", "", f"<b>#{_esc(c['term'])}</b>"]
    tt = [f"vel {c.get('velocity', 0):.1f}"]
    if c.get("posts"):
        tt.append(f"{c['posts']:,} posts")
    if c.get("views"):
        tt.append(f"{c['views']:,} views")
    if c.get("countries"):
        tt.append(", ".join(c["countries"][:6]))
    lines.append("TikTok: subiendo (" + " · ".join(tt) + ")")
    if x.get("on_trends"):
        geos = ", ".join(h.get("geo") for h in (x.get("trend_hits") or []) if h.get("geo"))
        lines.append(f"X: en tendencias oficiales ({_esc(geos) or '?'})")
    else:
        lines.append(
            f"X: {x.get('mentions_7d') or 0} menciones / {x.get('authors_7d') or 0} autores (últimos 7 d)"
        )
    real = c.get("coin_real")
    if real:
        vol = real.get("vol24") or 0
        liq = real.get("liq") or 0
        lines.append(
            f"Coin con volumen real: {_esc(real.get('name'))} ${_esc(real.get('symbol'))} "
            f"(vol 24h ${vol:,.0f}, liq ${liq:,.0f})"
        )
        if real.get("url"):
            lines.append(real["url"])
    elif c.get("coin"):
        lines.append("Hay coin, pero aún no tiene volumen real (vol 24h ≥ 10k y liquidez ≥ 1k).")
    else:
        lines.append("Coin con volumen real: todavía no.")
    if c.get("tikwm") and (c["tikwm"].get("videos") or c["tikwm"].get("views")):
        tw = c["tikwm"]
        extra = []
        if tw.get("videos"):
            extra.append(f"{tw['videos']} vídeos tikwm")
        if tw.get("views"):
            extra.append(f"{tw['views']} views tikwm")
        if extra:
            lines.append(" · ".join(map(str, extra)))
    return "\n".join(lines)

def notify_alerts(cands):
    """Avisa por Telegram solo las ALERTAS nuevas (o si aparece la primera coin real)."""
    sent = _load_sent()
    results = []
    n_sent = 0
    for c in cands:
        if not c.get("alerta"):
            continue
        key = c["key"]
        real_ca = ((c.get("coin_real") or {}).get("ca")) if c.get("coin_real") else None
        prev = sent.get(key) or {}
        # reavisar solo si es nuevo o si aparece por primera vez una coin con volumen real
        if prev and prev.get("ca") == (real_ca or prev.get("ca")) and (real_ca is None or prev.get("ca")):
            # ya avisado, sin upgrade de coin
            if prev.get("at"):
                results.append({"term": c["term"], "status": "ya_enviada"})
                continue
        if n_sent >= 8:
            results.append({"term": c["term"], "status": "aplazada"})
            continue
        ok, err = _tg_send(format_alert_tg(c))
        status = "enviada" if ok else f"fallo:{err}"
        results.append({"term": c["term"], "status": status})
        if ok:
            n_sent += 1
            sent[key] = {"at": iso(), "at_ms": now_ms(), "ca": real_ca,
                         "mentions": (c.get("x") or {}).get("mentions_7d")}
            time.sleep(1.1)
        with ALERTS_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "at": iso(), "term": c["term"], "status": status,
                "alerta": True, "coin_real": real_ca,
            }, ensure_ascii=False) + "\n")
    if n_sent:
        _save_sent(sent)
    return results, n_sent

def run():
    t0 = time.time()
    DATA.mkdir(parents=True, exist_ok=True)
    SNAP.mkdir(parents=True, exist_ok=True)
    errors = {}
    ok = {}
    groups = []
    notes = []

    print(iso(), "CC (US/GB/Europa, sin Shop)…", flush=True)
    items, err = fetch_cc()
    errors["tiktok_cc"] = err
    ok["tiktok_cc"] = bool(items)
    groups.append(("tiktok_cc", items))
    print(f"  {len(items)} hashtags, err={len(err)}", flush=True)

    print(iso(), "Google Trends RSS (US/GB/Europa)…", flush=True)
    items, err = fetch_gtrends_rss()
    errors["gtrends_rss"] = err
    ok["gtrends_rss"] = bool(items)
    groups.append(("gtrends_rss", items))
    print(f"  {len(items)} terms, err={len(err)}", flush=True)

    print(iso(), "Reddit RSS (corto, pocos subs)…", flush=True)
    items, err = fetch_reddit_rss()
    errors["reddit_rss"] = err
    ok["reddit_rss"] = bool(items)
    groups.append(("reddit_rss", items))
    print(f"  {len(items)} posts, err={len(err)}", flush=True)

    print(iso(), "Know Your Meme RSS…", flush=True)
    items, err = fetch_kym_rss()
    errors["kym_rss"] = err
    ok["kym_rss"] = bool(items)
    groups.append(("kym_rss", items))
    print(f"  {len(items)} entries, err={len(err)}", flush=True)

    notes.append("YouTube se omitió: en la prueba anterior no devolvió datos.")
    notes.append("X: tendencias oficiales en trends24.in; menciones en RSS de Nitter (sin login). "
                 "Google/KYM no se usan como prueba de presencia en X.")

    cands = merge_candidates(groups)

    def actionable(c):
        if any(s in c["sources"] for s in ("tiktok_cc", "gtrends_rss", "kym_rss")):
            return True
        t = c.get("term") or ""
        return len(t) <= 40 and t.count(" ") <= 5 and not t.endswith("?")

    enrich = [c for c in cands if "tiktok_cc" in c["sources"]][:25]
    to_check = [c for c in cands if actionable(c)]
    skipped = [c for c in cands if not actionable(c)]
    for c in skipped:
        c["coin_status"] = "no_comprobado"
        c["coin"] = None
        c["coin_real"] = None
    print(iso(), f"tikwm + coins para {len(to_check)}/{len(cands)} candidatos…", flush=True)
    for i, c in enumerate(to_check):
        if c in enrich:
            tw, e = fetch_tikwm(c["term"])
            if tw:
                c["tikwm"] = tw[0]
            time.sleep(0.2)
        found = find_coins(c["term"])
        anyc, real = found.get("any"), found.get("real")
        c["coin"] = anyc
        c["coin_real"] = real
        c["n_real_coins"] = found.get("n_real") or 0
        c["coin_status"] = "con_coin" if anyc else "sin_coin"
        if i % 10 == 0:
            print(f"  {i}/{len(to_check)} {c['term']} {c['coin_status']}"
                  + (" real" if real else ""), flush=True)
        time.sleep(0.2)

    # Señal en X solo para hashtags de TikTok que están subiendo (ALERTA exige las dos)
    rising_tt = [c for c in cands if "tiktok_cc" in c.get("sources", []) and c.get("rising")]
    rising_tt.sort(key=lambda c: -c.get("velocity", 0))
    # cap para no machacar Nitter: los 25 que más suben
    to_x = rising_tt[:25]
    print(iso(), f"X (trends24 + Nitter) para {len(to_x)} trends que suben en TikTok…", flush=True)
    by_region, xerr = fetch_x_official_trends()
    errors["x_trends24"] = xerr
    ok["x_trends24"] = bool(by_region)
    n_regions = len(by_region or {})
    n_names = sum(len(v) for v in (by_region or {}).values())
    print(f"  trends oficiales: {n_regions} países, {n_names} nombres", flush=True)
    x_search_ok = 0
    x_search_fail = 0
    for i, c in enumerate(to_x):
        sig = x_signal_for(c["term"], by_region)
        c["x"] = sig
        if sig.get("search_ok"):
            x_search_ok += 1
        else:
            x_search_fail += 1
        c["alerta"] = bool(c.get("rising") and sig.get("signal"))
        if i % 5 == 0:
            print(f"  {i}/{len(to_x)} {c['term']} x_signal={sig.get('signal')} "
                  f"mentions={sig.get('mentions_7d')} trends={sig.get('on_trends')} "
                  f"err={sig.get('error')}", flush=True)
    ok["x_nitter"] = x_search_ok > 0
    if x_search_fail and not x_search_ok:
        errors["x_nitter"] = [f"todas las búsquedas fallaron ({x_search_fail})"]
        notes.append("Nitter no respondió: no se puede confirmar menciones en X; "
                     "ALERTA solo si el término está en trends oficiales de X.")
    elif x_search_fail:
        errors["x_nitter"] = [f"{x_search_fail} búsquedas fallaron; {x_search_ok} ok"]

    prev = load_prev()
    prev_map = {x["key"]: x for x in (prev.get("candidates") or [])}
    for c in cands:
        p = prev_map.get(c["key"])
        if p and p.get("first_seen_ms"):
            c["first_seen_ms"] = p["first_seen_ms"]
            c["first_seen"] = p.get("first_seen")
        else:
            c["first_seen_ms"] = now_ms()
            c["first_seen"] = iso()
        if p and c.get("posts") and p.get("posts"):
            dt_h = max((now_ms() - (prev.get("at_ms") or now_ms())) / 3.6e6, 0.1)
            c["posts_delta_per_h"] = round((c["posts"] - p["posts"]) / dt_h, 2)
        # conservar alerta previa? no: se recalcula cada pasada
        if "alerta" not in c:
            c["alerta"] = False

    cands.sort(key=lambda c: (
        0 if c.get("alerta") else 1,
        0 if c.get("rising") else 1,
        -(c.get("velocity") or 0),
        0 if c.get("coin_status") == "sin_coin" else 1,
    ))
    n_no = sum(1 for c in cands if c.get("coin_status") == "sin_coin")
    n_alert = sum(1 for c in cands if c.get("alerta"))

    print(iso(), "Telegram (solo ALERTAS nuevas)…", flush=True)
    tg_results, n_tg = notify_alerts(cands)
    if n_alert and n_tg == 0 and any(r.get("status", "").startswith("fallo") for r in tg_results):
        notes.append("No se pudo enviar el aviso de Telegram (token/chat o red). Queda en latest.md.")
    elif n_tg:
        notes.append(f"Telegram: {n_tg} aviso(s) enviado(s).")

    doc = {
        "at": iso(), "at_ms": now_ms(), "took_s": round(time.time() - t0, 1),
        "source_ok": ok, "errors": errors, "notes": notes,
        "deadline": read_deadline() or {},
        "filters": {
            "regions": "US, GB, Europa",
            "shop_excluded": True,
            "alerta": "tiktok_rising AND x_signal",
            "x": "trends24 official trends + nitter RSS mentions",
            "coin_real": {"vol24_usd": REAL_VOL24, "liq_usd": REAL_LIQ},
        },
        "n": len(cands), "n_no_coin": n_no, "n_alerta": n_alert,
        "telegram": tg_results,
        "candidates": cands,
    }
    name = time.strftime("%Y%m%d-%H%M") + ".json"
    path = SNAP / name
    # snapshot completo (puede ser grande); latest igual
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    LATEST.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    write_md(doc)
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "at": doc["at"], "at_ms": doc["at_ms"], "n": doc["n"], "n_no_coin": n_no,
            "n_alerta": n_alert, "ok": ok,
            "top_alerta": [c["term"] for c in cands if c.get("alerta")][:8],
            "top_rising_tt": [c["term"] for c in cands if c.get("rising") and "tiktok_cc" in c.get("sources", [])][:8],
            "file": str(path.name),
        }, ensure_ascii=False) + "\n")
    print(iso(), f"OK {len(cands)} candidatos, {n_no} sin coin, {n_alert} ALERTAS, "
          f"{doc['took_s']}s → {path}", flush=True)
    return 0

if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
