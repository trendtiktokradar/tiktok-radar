#!/usr/bin/env python3
"""Backtest: ¿el término de la tendencia se veía en las fuentes ANTES de que se creara la coin?"""
from __future__ import annotations
import json, sys, time, traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sources import (
    iso, now_ms, fetch_gtrends_series, fetch_reddit_first, fetch_kym_entry,
    fetch_tikwm, find_coin, CET,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "backtest.json"
OUT_MD = ROOT / "data" / "backtest.md"

# Coins TikTok-temáticas que corrieron. Oct 12: del state archivado del radar (ATH real).
# Posteriores: DexScreener/Jupiter (MC actual, no ATH — el radar llevaba caído desde el 12-oct).
# lead_h = (creación de la coin - primera aparición en la fuente) / 1h. Positivo = la fuente se adelantó.
COINS = [
    # name, symbol, ca, created_ms, ath_or_mc, ath_kind, trend, note
    dict(name="The King of Comedy", symbol="Mr. Bean",
         ca="1337yLr5eHXLL3WfW4bdvG1s8LfsS5vY6p1hYx" ,  # filled below from archive
         created=None, ath=617495, ath_kind="ath_radar", trend="Mr Bean",
         note="12-oct; flagged wash+rug, pero el meme Mr Bean es real"),
]

def load_archive_coins():
    p = ROOT / "data" / "archive" / "state_2026-10-12.json"
    st = json.loads(p.read_text())
    return st["coins"]

def pick():
    """Lista final de 15 coins con CA y created exactos."""
    coins = load_archive_coins()
    # (name_substr, trend, prefer_ca_prefix)
    wanted = [
        ("The King of Comedy", "Mr Bean", "1337yLr5eHXLL3WfW4bd"),
        ("MissBean", "Miss Bean", "GtcZuRzgp8U4qCkF2sBe"),
        ("Douyin Reggie", "Douyin Reggie", "4iLtUpr5qFdBhj6yJ7Wu"),
        ("Green Chonk", "Green Chonk", "RkjcLPAtjbKUXSi7Ln9R"),
        ("Knight Cat", "Knight Cat", "qwTdLaYXmwMwVTKZQ1dS"),
        ("The fat wizard cat", "fat wizard cat", "8KKHDdWRX3NY9gTgnxCP"),
        ("Kuntilanak", "Kuntilanak", "7K14hcnWpUZgZEiyCUUN"),
        ("Pablo", "comodopablo", "BiuvGRcUJV4RkxTiPcbu"),
        ("พลอย", "Ploy crocodile", "7yFWsN3Gii1zeBP4uy2X"),
        ("Nun Cat", "Nun Cat", "6VoxmtxKr74qrtiAWzsg"),
        ("Tom Pearl", "Tom Pearl", "DvUiQ5kmXrYSoT8Ck9CK"),
        ("Twelve the Bulldog", "Twelve the Bulldog", "8cjtyuhycvQhhixwuPEu"),
        ("Kyle Nostalgia", "Kyle Nostalgia", "9yo4dir6VDgmJ5emdvN5"),
    ]
    out = []
    used = set()
    for name, trend, prefix in wanted:
        found = None
        for ca, c in coins.items():
            if c.get("name") == name and ca.startswith(prefix):
                found = (ca, c)
                break
        if not found:
            for ca, c in coins.items():
                if c.get("name") == name and ca not in used:
                    found = (ca, c)
                    break
        if not found:
            print("NO ENCONTRADA", name)
            continue
        ca, c = found
        used.add(ca)
        out.append({
            "name": c["name"], "symbol": c.get("symbol"), "ca": ca,
            "created_ms": c.get("created") or c.get("first_seen"),
            "ath": c.get("ath"), "ath_kind": "ath_radar_2026-10-12",
            "trend": trend, "tiktok": (c.get("links") or {}).get("tiktok"),
            "rf": c.get("rf"), "when": "12-oct (radar)",
        })
    # recientes (no están en el state de oct). created_ms se confirma con DexScreener.
    out += [
        dict(name="Pirate Shop Token", symbol="PIRATE",
             ca=None, created_ms=None, ath=110405, ath_kind="mc_now",
             trend="pirate token", search="Pirate Shop Token",
             when="2-nov (DexScreener MC actual)", note="el hashtag piratetoken está hoy en CC 30d"),
        dict(name="Anakin Skywalker", symbol="Anakin",
             ca=None, created_ms=None, ath=58727, ath_kind="mc_now",
             trend="Anakin Skywalker Gen Z", search="Anakin Skywalker",
             when="29-oct (DexScreener MC actual)", note="entrada KYM el 30-oct"),
    ]
    return out

def hours(a, b):
    if not a or not b:
        return None
    return round((b - a) / 3.6e6, 1)

def run():
    rows = pick()
    # resolver las recientes
    for r in rows:
        if r.get("ca") and r.get("created_ms"):
            continue
        q = r.get("search") or r["name"]
        coin = find_coin(q)
        print("resolve", q, "→", (coin or {}).get("ca"), (coin or {}).get("created_ms"))
        if coin:
            r["ca"] = r.get("ca") or coin["ca"]
            r["created_ms"] = r.get("created_ms") or coin.get("created_ms")
            r["mc_now"] = coin.get("mc")
            r["coin_url"] = coin.get("url")
        time.sleep(0.4)

    results = []
    for i, r in enumerate(rows):
        print(f"\n=== {i+1}/{len(rows)} {r['name']}  trend={r['trend']!r} created={iso(r.get('created_ms'))} ===", flush=True)
        created = r.get("created_ms")
        rec = dict(r)
        rec["created"] = iso(created) if created else None
        sources = {}

        # Google Trends series
        time.sleep(2.5)
        pts, first_nz, err = fetch_gtrends_series(r["trend"], window="2026-09-01 2026-11-15")
        if err:
            time.sleep(4)
            pts, first_nz, err = fetch_gtrends_series(r["trend"], window="today 3-m")
        # si hay created, qué interés había el día de la coin y los 3 días previos
        around = None
        if pts and created:
            # puntos en ±7 días
            win = [p for p in pts if abs(p["t"] - created) <= 7 * 86400 * 1000]
            pre = [p for p in pts if 0 < created - p["t"] <= 7 * 86400 * 1000]
            around = {
                "n": len(win),
                "max_pre7": max((p["v"] for p in pre), default=None),
                "at_create": min(pts, key=lambda p: abs(p["t"] - created)) if pts else None,
            }
        sources["gtrends"] = {
            "first_nz": iso(first_nz) if first_nz else None,
            "first_nz_ms": first_nz,
            "lead_h": hours(first_nz, created),
            "n_points": len(pts),
            "around": around,
            "error": err,
        }
        print("  gtrends first_nz", sources["gtrends"]["first_nz"], "lead_h", sources["gtrends"]["lead_h"], "err", err)

        # Reddit histórico
        time.sleep(1.0)
        post, rerr = fetch_reddit_first(r["trend"], before_ms=created or now_ms())
        sources["reddit"] = {
            "post": post, "error": rerr,
            "first": iso(post["created_ms"]) if post else None,
            "lead_h": hours(post["created_ms"], created) if post else None,
        }
        print("  reddit", sources["reddit"]["first"], "lead_h", sources["reddit"]["lead_h"], "err", rerr)

        # KYM
        time.sleep(0.8)
        entry, kerr = fetch_kym_entry(r["trend"])
        sources["kym"] = {
            "entry": entry, "error": kerr,
            "first": (entry or {}).get("added"),
            "lead_h": hours((entry or {}).get("added_ms"), created) if entry else None,
        }
        print("  kym", sources["kym"]["first"], "lead_h", sources["kym"]["lead_h"], "err", kerr)

        # tikwm: solo estado actual, no sirve para lead time
        time.sleep(0.4)
        tw, terr = fetch_tikwm(r["trend"])
        sources["tikwm_now"] = {"tags": tw[:3], "error": terr}

        # veredicto
        leads = []
        for k, s in sources.items():
            if k == "tikwm_now":
                continue
            h = s.get("lead_h")
            if h is not None and s.get("first") or s.get("first_nz"):
                leads.append((k, h, s.get("first") or s.get("first_nz")))
        # lead positivo = fuente antes que la coin
        pre = [(k, h, t) for k, h, t in leads if h is not None and h > 0]
        rec["sources"] = sources
        rec["best_source"] = max(pre, key=lambda x: x[1])[0] if pre else None
        rec["best_lead_h"] = max((h for _, h, _ in pre), default=None)
        rec["verdict"] = (
            "sí, se veía antes" if pre else
            "no hay rastro previo en las fuentes con historia" if not leads else
            "la fuente solo aparece después de la coin"
        )
        results.append(rec)

    doc = {"at": iso(), "at_ms": now_ms(), "n": len(results), "rows": results,
           "caveats": [
               "Creative Center no tiene archivo: solo el top 3 actual por país/ventana 7-30-90d, no se puede saber si un hashtag estaba en esa lista el día X.",
               "El radar lleva parado desde el 12-oct-2026 (se relanzó solo el 15-nov y reescribió state.json; este backtest usa la copia en experiments/trends/data/archive/).",
               "Las coins posteriores al 12-oct no tienen ATH del radar: se usa el MC actual de DexScreener/Jupiter (subestima a las que ya cayeron).",
               "Google Trends: interés 0-100 relativo a esa ventana, no volumen absoluto. Un 0 no significa 'nadie buscó', significa por debajo del umbral o fuera de la ventana.",
               "Reddit JSON está bloqueado en el box; el histórico va por arctic-shift (a veces timeout). El RSS solo cubre el 'ahora'.",
               "tikwm y Creative Center solo dicen cómo está el hashtag HOY, no cuándo empezó.",
               "Buscador (fechas de vídeos TikTok) está caído y no se ha tocado en este test.",
           ]}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    write_md(doc)
    print("\nescrito", OUT, OUT_MD)
    return 0

def write_md(doc):
    lines = [
        "# Backtest: tendencia vs creación de la coin",
        "",
        f"Generado: **{doc['at']}**.",
        "",
        "| Coin | Tendencia | Creación de la coin | ATH/MC | GTrends (1ª vez >0) | lead h | Reddit 1ª post | lead h | KYM | lead h | Veredicto |",
        "|---|---|---|---:|---|---:|---|---:|---|---:|---|",
    ]
    for r in doc["rows"]:
        g = r["sources"]["gtrends"]
        rd = r["sources"]["reddit"]
        k = r["sources"]["kym"]
        ath = r.get("ath") or r.get("mc_now") or 0
        kind = "ATH" if r.get("ath_kind", "").startswith("ath") else "MC ahora"
        def cell(s):
            return (s or "—").replace("|", "/")
        lines.append(
            f"| {r['name']} ${r.get('symbol') or ''} | {r['trend']} | {r.get('created') or '—'} | "
            f"{ath:,.0f} ({kind}) | {cell(g.get('first_nz'))} | {g.get('lead_h') if g.get('lead_h') is not None else '—'} | "
            f"{cell(rd.get('first'))} | {rd.get('lead_h') if rd.get('lead_h') is not None else '—'} | "
            f"{cell(k.get('first'))} | {k.get('lead_h') if k.get('lead_h') is not None else '—'} | {r['verdict']} |"
        )
    lines += ["", "## Limitaciones", ""]
    for c in doc["caveats"]:
        lines.append(f"- {c}")
    lines.append("")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")

if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
