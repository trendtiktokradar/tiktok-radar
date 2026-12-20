// Función serverless de Vercel: buscador en vivo de trends de TikTok (Monid Free Social API, $0.00)
// + coins relacionadas en Solana (DexScreener).
//
// GET /api/trend?health=1                               -> { ok, configured }
// GET /api/trend?q=<frase>&window=yesterday|this-week|this-month
"use strict";

const MONID_URL = "https://api.monid.ai/v1/run";
const CACHE_TTL_MS = 15 * 60 * 1000;
const ALLOWED_WINDOWS = new Set(["yesterday", "this-week", "this-month"]);
const cache = new Map();

function send(res, code, obj) {
  res.statusCode = code;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(obj));
}

function fmtNum(n) {
  n = Number(n || 0);
  if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + "k";
  return String(Math.round(n));
}

function parseCreatedIso(v) {
  for (const k of ["postedAt", "createTimeISO", "created_at", "publishedAt"]) {
    if (v && v[k]) {
      const d = new Date(v[k]);
      if (!isNaN(d.getTime())) return d.toISOString();
    }
  }
  for (const k of ["createTime", "create_time"]) {
    if (v && v[k] != null && v[k] !== "") {
      let num = Number(v[k]);
      if (!isNaN(num) && num > 0) {
        if (num < 1e12) num *= 1000;
        const d = new Date(num);
        if (!isNaN(d.getTime())) return d.toISOString();
      }
    }
  }
  return null;
}

function normalizeVideo(v) {
  const views = Math.max(0, Math.round(Number(v?.views || 0)));
  const likes = Math.max(0, Math.round(Number(v?.likes || 0)));
  const shares = Math.max(0, Math.round(Number(v?.shares || 0)));
  const auth = v?.author;
  const author = (auth && typeof auth === "object")
    ? (auth.handle || auth.displayName || "")
    : String(auth || v?.username || "");
  const desc = String(v?.text || v?.desc || v?.description || v?.title || "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 160);
  const created_iso = parseCreatedIso(v);
  return {
    views,
    likes,
    like_ratio: views > 0 ? Number((likes / views).toFixed(4)) : 0,
    shares,
    url: String(v?.url || ""),
    desc,
    author,
    created_iso,
  };
}

function calcSubsetStats(list) {
  const n = list.length;
  if (!n) {
    return {
      videos: 0, videos_50k: 0, secondary_50k: 0,
      views_sum: 0, likes_sum: 0, shares_sum: 0,
      avg_views: 0, avg_likes: 0, avg_shares: 0, avg_like_ratio: 0,
      top_views: 0, top_likes: 0, top_shares: 0, top_like_ratio: 0, top_url: "",
    };
  }
  let views_sum = 0, likes_sum = 0, shares_sum = 0, videos_50k = 0;
  let top = list[0];
  for (const v of list) {
    views_sum += v.views;
    likes_sum += v.likes;
    shares_sum += v.shares;
    if (v.views >= 50000) videos_50k++;
    if (v.views > top.views) top = v;
  }
  const secondary_50k = Math.max(0, videos_50k - (top.views >= 50000 ? 1 : 0));
  return {
    videos: n,
    videos_50k,
    secondary_50k,
    views_sum,
    likes_sum,
    shares_sum,
    avg_views: Math.round(views_sum / n),
    avg_likes: Math.round(likes_sum / n),
    avg_shares: Math.round(shares_sum / n),
    avg_like_ratio: views_sum > 0 ? Number((likes_sum / views_sum).toFixed(4)) : 0,
    top_views: top.views,
    top_likes: top.likes,
    top_shares: top.shares,
    top_like_ratio: top.like_ratio,
    top_url: top.url,
  };
}

function evalViralRules(st) {
  if (!st || !st.videos) {
    return { level: 0, badge: "⚪ Sin tracción todavía", reason: "Sin vídeos suficientes en las últimas 24 h." };
  }
  // Nivel 2 — 🚀 Bombazo rápido
  if (st.top_views >= 5000000) {
    return {
      level: 2,
      badge: "🚀 Bombazo rápido",
      reason: `1 vídeo <24h supera 5M views: líder ${fmtNum(st.top_views)} views, ${fmtNum(st.top_likes)} likes (${(st.top_like_ratio * 100).toFixed(1)}%), ${fmtNum(st.top_shares)} shares`,
    };
  }
  // Nivel 2 — 🔥 Explotando
  const r2Leader = st.top_views >= 1000000 && st.top_likes >= 80000 && st.secondary_50k >= 2;
  const r2Wave = st.views_sum >= 2000000 && st.videos_50k >= 3;
  if (r2Leader || r2Wave) {
    const reason = r2Leader
      ? `Líder ${fmtNum(st.top_views)} views / ${fmtNum(st.top_likes)} likes (${(st.top_like_ratio * 100).toFixed(1)}%) + ${st.secondary_50k} vídeos secundarios ≥50k (suma 24h: ${fmtNum(st.views_sum)})`
      : `${st.videos_50k} vídeos ≥50k suman ${fmtNum(st.views_sum)} views en 24h (líder ${fmtNum(st.top_views)} views, ${fmtNum(st.top_likes)} likes / ${(st.top_like_ratio * 100).toFixed(1)}%)`;
    return { level: 2, badge: "🔥 Explotando", reason };
  }
  // Nivel 1 — 🟡 Despegando
  if ((st.videos_50k >= 3 || st.views_sum >= 500000) && st.top_views >= 150000 && (st.top_like_ratio >= 0.10 || st.top_shares >= 1500)) {
    return {
      level: 1,
      badge: "🟡 Despegando",
      reason: `Ola temprana: ${st.videos_50k} vídeos ≥50k (suma 24h: ${fmtNum(st.views_sum)}), líder ${fmtNum(st.top_views)} views, ${fmtNum(st.top_likes)} likes (${(st.top_like_ratio * 100).toFixed(1)}%), ${fmtNum(st.top_shares)} shares`,
    };
  }
  return {
    level: 0,
    badge: "⚪ Sin tracción todavía",
    reason: `En <24h: ${st.videos} vídeos (líder ${fmtNum(st.top_views)} views, ${(st.top_like_ratio * 100).toFixed(1)}% likes) — aún por debajo de los umbrales de alerta.`,
  };
}

async function fetchWithTimeout(url, opts, ms) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  try {
    return await fetch(url, Object.assign({}, opts, { signal: ctrl.signal }));
  } finally {
    clearTimeout(timer);
  }
}

async function fetchSolanaCoins(query) {
  try {
    const r = await fetchWithTimeout(
      "https://api.dexscreener.com/latest/dex/search?q=" + encodeURIComponent(query),
      { headers: { "User-Agent": "tiktok-radar-web/1.0" } },
      6000
    );
    if (!r.ok) return [];
    const d = await r.json();
    const pairs = Array.isArray(d?.pairs) ? d.pairs : [];
    const byCa = new Map();
    for (const p of pairs) {
      if (p?.chainId !== "solana") continue;
      const ca = p?.baseToken?.address;
      if (!ca) continue;
      const liq = Number(p?.liquidity?.usd || 0);
      const vol24 = Number(p?.volume?.h24 || 0);
      const score = liq + vol24;
      const prev = byCa.get(ca);
      if (!prev || score > prev._score) {
        byCa.set(ca, {
          ca,
          symbol: String(p?.baseToken?.symbol || ""),
          name: String(p?.baseToken?.name || ""),
          mc: p?.marketCap != null ? Number(p.marketCap) : (p?.fdv != null ? Number(p.fdv) : null),
          vol24: vol24 || null,
          liq: liq || null,
          created_ms: p?.pairCreatedAt ? Number(p.pairCreatedAt) : null,
          price_change_24h: p?.priceChange?.h24 != null ? Number(p.priceChange.h24) : null,
          dexscreener: p?.url || ("https://dexscreener.com/solana/" + ca),
          gmgn: "https://gmgn.ai/sol/token/" + ca,
          pumpfun: "https://pump.fun/coin/" + ca,
          _score: score,
        });
      }
    }
    return [...byCa.values()]
      .sort((a, b) => b._score - a._score)
      .slice(0, 5)
      .map(({ _score, ...rest }) => rest);
  } catch (_) {
    return [];
  }
}

module.exports = async (req, res) => {
  if (req.method !== "GET") {
    return send(res, 405, { ok: false, error: "Método no permitido" });
  }
  const url = new URL(req.url || "/api/trend", "http://localhost");
  if (url.searchParams.get("health") === "1") {
    return send(res, 200, { ok: true, configured: Boolean(process.env.MONID_API_KEY) });
  }

  const rawQ = String(url.searchParams.get("q") || "").trim().replace(/^#+/, "").trim();
  if (rawQ.length < 2 || rawQ.length > 80) {
    return send(res, 400, { ok: false, error: "Escribe entre 2 y 80 caracteres (frase libre o palabra)." });
  }
  const rawWin = String(url.searchParams.get("window") || url.searchParams.get("postedWithin") || "yesterday").trim();
  const postedWithin = ALLOWED_WINDOWS.has(rawWin) ? rawWin : "yesterday";

  const key = process.env.MONID_API_KEY || "";
  if (!key) {
    return send(res, 503, {
      ok: false,
      configured: false,
      error: "MONID_API_KEY no configurada en Vercel",
      detail: "Añade la variable MONID_API_KEY en Vercel → proyecto tiktok-radar-web → Settings → Environment Variables y redespliega.",
    });
  }

  const cacheKey = rawQ.toLowerCase() + "|" + postedWithin;
  const cached = cache.get(cacheKey);
  if (cached && Date.now() - cached.at < CACHE_TTL_MS) {
    return send(res, 200, Object.assign({}, cached.data, { cached: true }));
  }

  try {
    const monidPromise = fetchWithTimeout(
      MONID_URL,
      {
        method: "POST",
        headers: {
          Authorization: "Bearer " + key,
          "Content-Type": "application/json",
          "User-Agent": "tiktok-radar-web/1.0",
        },
        body: JSON.stringify({
          provider: "sft",
          endpoint: "/free/tiktok/search",
          input: { body: { query: rawQ, limit: 20, postedWithin, sortBy: "most-liked" } },
        }),
      },
      22000
    );
    const coinsPromise = fetchSolanaCoins(rawQ);
    const [mr, solana_coins] = await Promise.all([monidPromise, coinsPromise]);

    let vidsRaw = [];
    if (mr.status === 404) {
      vidsRaw = [];
    } else if (!mr.ok) {
      const msg = mr.status === 429 ? "Límite de cuota gratis de Monid alcanzado temporalmente." : ("Monid devolvió HTTP " + mr.status);
      return send(res, mr.status === 429 ? 429 : 502, { ok: false, error: msg });
    } else {
      const mj = await mr.json();
      if (mj?.providerResponse?.httpStatus === 404) {
        vidsRaw = [];
      } else if (mj?.status !== "COMPLETED") {
        return send(res, 502, { ok: false, error: "Monid no completó la búsqueda (" + (mj?.status || "error") + ")" });
      } else {
        vidsRaw = Array.isArray(mj?.output?.videos) ? mj.output.videos : [];
      }
    }

    const now = Date.now();
    const vids = vidsRaw.map(normalizeVideo);
    const allStats = calcSubsetStats(vids);

    // Frescura (<24h vs 2-7 días vs >7 días)
    const freshness = { h24: 0, d2_7: 0, older: 0, unknown: 0 };
    const vids24h = [];
    for (const v of vids) {
      if (!v.created_iso) {
        freshness.unknown++;
        if (postedWithin === "yesterday") vids24h.push(v);
        continue;
      }
      const ageH = (now - new Date(v.created_iso).getTime()) / 3600000;
      if (ageH <= 24.5) {
        freshness.h24++;
        vids24h.push(v);
      } else if (ageH <= 7 * 24 + 1) {
        freshness.d2_7++;
      } else {
        freshness.older++;
      }
    }

    const stats24h = postedWithin === "yesterday" ? allStats : calcSubsetStats(vids24h);
    const verdict = evalViralRules(stats24h);
    if (postedWithin !== "yesterday" && verdict.level === 0 && (allStats.views_sum >= 500000 || allStats.top_views >= 500000)) {
      verdict.reason = `Sin ola nueva en <24h (${freshness.h24} vídeos recientes). El pico fue antes: ${allStats.videos} vídeos en la ventana suman ${fmtNum(allStats.views_sum)} views (líder ${fmtNum(allStats.top_views)}).`;
    }

    const top_by_views = [...vids].sort((a, b) => b.views - a.views).slice(0, 5);
    const top_by_likes = [...vids].sort((a, b) => b.likes - a.likes).slice(0, 5);

    const out = {
      ok: true,
      configured: true,
      cached: false,
      query: rawQ,
      window: postedWithin,
      fetched_at: new Date(now).toISOString(),
      level: verdict.level,
      badge: verdict.badge,
      reason: verdict.reason,
      videos_count: allStats.videos,
      videos_24h: stats24h.videos,
      videos_50k: allStats.videos_50k,
      views_total: allStats.views_sum,
      views_24h: stats24h.views_sum,
      likes_total: allStats.likes_sum,
      shares_total: allStats.shares_sum,
      avg_views: allStats.avg_views,
      avg_likes: allStats.avg_likes,
      avg_shares: allStats.avg_shares,
      avg_like_ratio: allStats.avg_like_ratio,
      top_views: allStats.top_views,
      top_likes: allStats.top_likes,
      top_shares: allStats.top_shares,
      top_like_ratio: allStats.top_like_ratio,
      top_url: allStats.top_url,
      search_url: "https://www.tiktok.com/search?q=" + encodeURIComponent(rawQ),
      freshness,
      top_by_views,
      top_by_likes,
      solana_coins,
    };

    if (cache.size > 150) {
      const oldestKey = cache.keys().next().value;
      cache.delete(oldestKey);
    }
    cache.set(cacheKey, { at: now, data: out });
    return send(res, 200, out);
  } catch (e) {
    const isAbort = e && e.name === "AbortError";
    return send(res, 504, { ok: false, error: isAbort ? "Tiempo de espera agotado consultando Monid." : ("Error consultando Monid: " + (e?.message || "desconocido")) });
  }
};
