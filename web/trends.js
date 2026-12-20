(() => {
  "use strict";
  const CFG = Object.assign({
    version: "2.4.0",
    trendsUrl: "trends.json",
    trendsFallbackUrl: "trends.json",
    trendApiUrl: "/api/trend",
    refreshSeconds: 120,
  }, window.RADAR_CONFIG || {});

  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? esc(u) : "");
  const num = (v) => {
    if (v == null || isNaN(v)) return "–";
    v = Number(v);
    if (v >= 1e9) return (v / 1e9).toFixed(1) + "B";
    if (v >= 1e6) return (v / 1e6).toFixed(1) + "M";
    if (v >= 1e3) return (v / 1e3).toFixed(1) + "k";
    return String(Math.round(v));
  };
  const money = (v) => v == null || isNaN(v) ? "–" : v >= 1e9 ? "$" + (v / 1e9).toFixed(2) + "B" : v >= 1e6 ? "$" + (v / 1e6).toFixed(2) + "M" : v >= 1e3 ? "$" + (v / 1e3).toFixed(1) + "K" : "$" + Math.round(v);
  const pctStr = (r) => r == null || isNaN(r) ? "–" : (Number(r) * 100).toFixed(1) + "%";
  const shortCa = (a) => a && a.length > 10 ? a.slice(0, 4) + "…" + a.slice(-4) : (a || "");

  function fmtAgeFromIso(iso) {
    if (!iso) return "sin fecha";
    const ms = new Date(iso).getTime();
    if (isNaN(ms)) return "sin fecha";
    return fmtAgeMs(ms);
  }
  function fmtAgeMs(ms) {
    if (!ms) return "sin fecha";
    const diffMin = Math.max(0, (Date.now() - ms) / 60000);
    if (diffMin < 60) return "hace " + Math.max(1, Math.round(diffMin)) + " min";
    const diffH = diffMin / 60;
    if (diffH < 24) return "hace " + (diffH < 10 ? diffH.toFixed(1) : Math.round(diffH)) + " h";
    const diffD = diffH / 24;
    if (diffD < 2) return "hace 1 día";
    return "hace " + Math.round(diffD) + " días";
  }
  function fmtLocalTime(ms) {
    if (!ms) return "–";
    try {
      return new Date(ms).toLocaleString("es-ES", {
        day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit",
      });
    } catch (_) {
      return new Date(ms).toISOString();
    }
  }
  function toastMsg(t) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = t;
    el.classList.remove("act");
    el.classList.add("show");
    clearTimeout(window._ttrToastTimer);
    window._ttrToastTimer = setTimeout(() => el.classList.remove("show"), 1800);
  }
  async function copyText(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {}
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch (_) {
      return false;
    }
  }

  // ---------- Diagnóstico global (botón "Copiar diagnóstico")
  const DIAG_ERRORS = [];
  function logErr(msg) {
    DIAG_ERRORS.push(new Date().toISOString().slice(11, 19) + " " + String(msg).slice(0, 180));
    if (DIAG_ERRORS.length > 10) DIAG_ERRORS.shift();
  }
  window.addEventListener("error", (e) => logErr("JS: " + (e.message || "error")));
  window.addEventListener("unhandledrejection", (e) => logErr("Promise: " + (e.reason?.message || e.reason || "rejected")));

  const STATE = {
    trendsData: null,
    trendsSource: null,
    trendsError: null,
    apiStatus: "comprobando",
    lastSearch: null,
    filter: "all",
    sort: "level",
    alertFilter: "all",
    liveMode: "views",
    liveData: null,
  };

  async function checkApiHealth() {
    try {
      const r = await fetch(CFG.trendApiUrl + "?health=1", { cache: "no-store" });
      if (!r.ok) {
        STATE.apiStatus = "HTTP " + r.status;
        return;
      }
      const j = await r.json();
      STATE.apiStatus = j.configured ? "activo (MONID_API_KEY ok)" : "sin MONID_API_KEY en Vercel (503)";
    } catch (e) {
      STATE.apiStatus = "error red: " + (e?.message || "desconocido");
    }
  }

  function buildDiagText() {
    const dDiag = window.TTR_DATA_DIAG || {};
    const td = STATE.trendsData || {};
    const lines = [
      "=== TikTok Radar · Diagnóstico ===",
      "Versión web: " + (CFG.version || "2.4.0"),
      "URL: " + location.href,
      "Hora navegador: " + new Date().toLocaleString("es-ES") + " (" + Intl.DateTimeFormat().resolvedOptions().timeZone + ")",
      "Pantalla: " + window.innerWidth + "x" + window.innerHeight,
      "data.json: " + (dDiag.generated_at ? ("ok · " + dDiag.coins + " coins · update " + dDiag.generated_at) : "sin cargar / pendiente"),
      "trends.json: " + (STATE.trendsData
        ? ("ok (" + STATE.trendsSource + ") · pass #" + (td.pass_num ?? "?") + " · " + (td.trends || []).length + " trends · " + (td.telegram_alerts || []).length + " avisos · Monid " + (td.monid_day_calls ?? "?") + "/" + (td.monid_max_day ?? 140) + " · update " + (td.updated_at || "?"))
        : ("error: " + (STATE.trendsError || "sin datos"))),
      "Buscador /api/trend: " + STATE.apiStatus + (STATE.lastSearch ? (" · última búsqueda: " + STATE.lastSearch) : ""),
      "Errores recientes (" + DIAG_ERRORS.length + "): " + (DIAG_ERRORS.length ? "\n  - " + DIAG_ERRORS.join("\n  - ") : "ninguno"),
    ];
    return lines.join("\n");
  }

  const copyDiagBtn = $("#copyDiag");
  if (copyDiagBtn) {
    copyDiagBtn.addEventListener("click", async () => {
      const ok = await copyText(buildDiagText());
      if (ok) {
        const orig = copyDiagBtn.textContent;
        copyDiagBtn.textContent = "Copiado ✓";
        copyDiagBtn.classList.add("copied");
        toastMsg("Diagnóstico copiado ✓");
        setTimeout(() => {
          copyDiagBtn.textContent = orig;
          copyDiagBtn.classList.remove("copied");
        }, 1600);
      } else {
        toastMsg("No se pudo copiar");
      }
    });
  }

  // ---------- Helpers de renderizado
  function badgeCls(badge) {
    const b = String(badge || "").toLowerCase();
    if (b.includes("bombazo")) return "tb-bombazo";
    if (b.includes("explotando")) return "tb-explotando";
    if (b.includes("despegando")) return "tb-despegando";
    if (b.includes("bonding")) return "tb-bonding";
    if (b.includes("dex paid")) return "tb-paid";
    return "tb-obs";
  }

  function renderVideoList(vids) {
    if (!vids || !vids.length) return '<div class="note">Sin vídeos disponibles.</div>';
    return '<div class="tr-vids">' + vids.map((v, i) => {
      const u = safeUrl(v.url);
      const age = fmtAgeFromIso(v.created_iso);
      const auth = v.author ? "@" + esc(String(v.author).replace(/^@/, "")) : "";
      const desc = v.desc ? esc(v.desc) : "";
      return `<div class="tr-vid">
        <div class="tr-vid-top">
          <span class="tr-rank">#${i + 1}</span>
          <span class="tr-vstat"><b>${num(v.views)}</b> views</span>
          <span class="tr-vstat"><b>${num(v.likes)}</b> likes (${pctStr(v.like_ratio)})</span>
          <span class="tr-vstat"><b>${num(v.shares)}</b> shares</span>
          <span class="tr-vage">${esc(age)}</span>
        </div>
        <div class="tr-vid-sub">
          <span class="tr-vdesc">${auth ? "<b>" + auth + "</b> " : ""}${desc}</span>
          ${u ? `<a class="tr-vlink" href="${u}" target="_blank" rel="noopener">Ver vídeo ↗</a>` : ""}
        </div>
      </div>`;
    }).join("") + "</div>";
  }

  function renderCoinsRow(coins, emptyText) {
    if (!coins || !coins.length) {
      return emptyText ? `<div class="tr-coins-empty">${esc(emptyText)}</div>` : "";
    }
    return '<div class="tr-coins">' + coins.map((c) => {
      const ca = c.ca || "";
      const sym = c.symbol ? "$" + esc(c.symbol) : shortCa(ca);
      const nm = c.name ? " · " + esc(c.name) : "";
      const mc = c.mc != null ? "MC " + money(c.mc) : "";
      const vol = c.vol24 != null ? "Vol 24h " + money(c.vol24) : "";
      const age = c.created_ms ? fmtAgeMs(c.created_ms) : "";
      const meta = [mc, vol, age].filter(Boolean).join(" · ");
      return `<div class="tr-coin">
        <div class="tr-coin-info">
          <b>${sym}</b><span class="note">${nm}</span>
          ${meta ? `<div class="tr-coin-meta">${esc(meta)}</div>` : ""}
        </div>
        <div class="tr-coin-acts">
          ${ca ? `<button type="button" class="tr-copy-ca" data-ca="${esc(ca)}">Copiar CA</button>` : ""}
          ${safeUrl(c.gmgn) ? `<a href="${safeUrl(c.gmgn)}" target="_blank" rel="noopener">GMGN</a>` : ""}
          ${safeUrl(c.dexscreener) ? `<a href="${safeUrl(c.dexscreener)}" target="_blank" rel="noopener">DexS</a>` : ""}
        </div>
      </div>`;
    }).join("") + "</div>";
  }

  // ---------- Buscador en vivo (/api/trend)
  function renderLiveCard(d) {
    const box = $("#trLiveResult");
    if (!box) return;
    if (!d) { box.innerHTML = ""; return; }
    const winLabel = { yesterday: "Últimas 24 h", "this-week": "Últimos 7 días", "this-month": "Últimos 30 días" }[d.window] || d.window;
    const fr = d.freshness || {};
    const freshParts = [
      `<span class="fr-pill fr-hot">&lt;24 h: <b>${fr.h24 || 0}</b></span>`,
      `<span class="fr-pill">2–7 días: <b>${fr.d2_7 || 0}</b></span>`,
    ];
    if (fr.older) freshParts.push(`<span class="fr-pill">&gt;7 días: <b>${fr.older}</b></span>`);
    if (fr.unknown) freshParts.push(`<span class="fr-pill">sin fecha: <b>${fr.unknown}</b></span>`);
    const vids = STATE.liveMode === "likes" ? d.top_by_likes : d.top_by_views;
    const sUrl = safeUrl(d.search_url);

    box.innerHTML = `<article class="card tr-card tr-live-card">
      <div class="tr-card-head">
        <div class="tr-title-wrap">
          <span class="tr-badge ${badgeCls(d.badge)}">${esc(d.badge)}</span>
          <h3 class="tr-term">${esc(d.query)}</h3>
          <span class="b">${esc(winLabel)}${d.cached ? " · caché" : ""}</span>
        </div>
        ${sUrl ? `<a class="tr-tt-btn" href="${sUrl}" target="_blank" rel="noopener">TikTok ↗</a>` : ""}
      </div>
      ${d.reason ? `<div class="tr-reason">${esc(d.reason)}</div>` : ""}
      <div class="stats tr-stats-6">
        <div class="stat"><div class="k">Media views</div><div class="v">${num(d.avg_views)}</div></div>
        <div class="stat"><div class="k">Media likes</div><div class="v">${num(d.avg_likes)}</div></div>
        <div class="stat"><div class="k">Ratio likes</div><div class="v">${pctStr(d.avg_like_ratio)}</div></div>
        <div class="stat"><div class="k">Media shares</div><div class="v">${num(d.avg_shares)}</div></div>
        <div class="stat"><div class="k">Suma views</div><div class="v">${num(d.views_total)}</div></div>
        <div class="stat"><div class="k">Vídeos</div><div class="v">${d.videos_count || 0} <span class="note">(${d.videos_50k || 0} ≥50k)</span></div></div>
      </div>
      <div class="tr-fresh">
        <span class="note">Frescura:</span> ${freshParts.join(" ")}
      </div>
      <div class="tr-subtabs">
        <button type="button" class="tr-subtab ${STATE.liveMode === "views" ? "active" : ""}" data-lmode="views">Top 5 por views</button>
        <button type="button" class="tr-subtab ${STATE.liveMode === "likes" ? "active" : ""}" data-lmode="likes">Top 5 por likes</button>
      </div>
      ${renderVideoList(vids)}
      <div class="tr-coins-sec">
        <div class="tr-coins-ttl">🪙 Coins de Solana relacionadas (DexScreener en vivo)</div>
        ${renderCoinsRow(d.solana_coins, "Sin coin en Solana todavía")}
      </div>
    </article>`;
  }

  const trForm = $("#trForm");
  if (trForm) {
    trForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const qEl = $("#trQ"), winEl = $("#trWin"), btn = $("#trBtn"), box = $("#trLiveResult");
      const q = (qEl.value || "").trim().replace(/^#+/, "").trim();
      const win = winEl ? winEl.value : "yesterday";
      if (q.length < 2) {
        toastMsg("Escribe al menos 2 caracteres");
        return;
      }
      btn.disabled = true;
      btn.textContent = "Analizando…";
      box.innerHTML = '<div class="card tr-loading">Consultando TikTok (Monid) y Solana (DexScreener)…</div>';
      try {
        const r = await fetch(CFG.trendApiUrl + "?q=" + encodeURIComponent(q) + "&window=" + encodeURIComponent(win), { cache: "no-store" });
        const j = await r.json().catch(() => ({ ok: false, error: "Respuesta no válida (HTTP " + r.status + ")" }));
        if (!r.ok || !j.ok) {
          STATE.lastSearch = q + " -> HTTP " + r.status + " (" + (j.error || "error") + ")";
          logErr("/api/trend " + r.status + ": " + (j.error || ""));
          box.innerHTML = `<div class="card tr-err"><b>No se pudo analizar “${esc(q)}”</b><div class="note">${esc(j.error || ("HTTP " + r.status))}${j.detail ? "<br>" + esc(j.detail) : ""}</div></div>`;
        } else {
          STATE.lastSearch = q + " (" + win + ") -> " + j.badge + " (" + j.videos_count + " vids)";
          STATE.liveMode = "views";
          STATE.liveData = j;
          renderLiveCard(j);
        }
      } catch (err) {
        STATE.lastSearch = q + " -> error red";
        logErr("/api/trend fetch: " + (err?.message || err));
        box.innerHTML = `<div class="card tr-err"><b>Error de conexión</b><div class="note">${esc(err?.message || "No se pudo conectar con /api/trend")}</div></div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = "Analizar";
      }
    });
  }

  // ---------- Lista automática de trends 24 h (trends.json)
  function srcLabel(s) {
    return { cc: "Creative Center", gt: "Google Trends", x: "X", kym: "Know Your Meme", manual: "Manual" }[s] || s;
  }

  function renderTrendsList() {
    const metaEl = $("#trMeta"), listEl = $("#trList");
    if (!listEl) return;
    const td = STATE.trendsData;
    if (!td) {
      if (metaEl) metaEl.textContent = STATE.trendsError ? ("Error cargando trends.json: " + STATE.trendsError) : "Cargando trends…";
      listEl.innerHTML = '<div class="empty">Sin datos de trends todavía.</div>';
      return;
    }
    const upd = td.updated_ms ? fmtAgeMs(td.updated_ms) : (td.updated_at ? fmtAgeFromIso(td.updated_at) : "–");
    if (metaEl) {
      metaEl.innerHTML = `Actualizado <b>${esc(upd)}</b> · Pasada #${esc(td.pass_num || 0)} · Monid hoy <b>${esc(td.monid_day_calls ?? 0)}/${esc(td.monid_max_day ?? 140)}</b> · <b>${(td.trends || []).length}</b> trends`;
    }
    let items = (td.trends || []).slice();
    if (STATE.filter === "bombazo") items = items.filter((x) => String(x.badge || "").toLowerCase().includes("bombazo"));
    else if (STATE.filter === "explotando") items = items.filter((x) => String(x.badge || "").toLowerCase().includes("explotando"));
    else if (STATE.filter === "despegando") items = items.filter((x) => String(x.badge || "").toLowerCase().includes("despegando"));

    if (STATE.sort === "avg_views") items.sort((a, b) => (b.avg_views || 0) - (a.avg_views || 0));
    else if (STATE.sort === "avg_likes") items.sort((a, b) => (b.avg_likes || 0) - (a.avg_likes || 0));
    else if (STATE.sort === "views_24h") items.sort((a, b) => (b.views_24h || 0) - (a.views_24h || 0));
    else {
      const rank = (b) => b.includes("Bombazo") ? 3 : b.includes("Explotando") ? 2 : b.includes("Despegando") ? 1 : 0;
      items.sort((a, b) => (b.level || 0) - (a.level || 0) || rank(b.badge || "") - rank(a.badge || "") || (b.views_24h || 0) - (a.views_24h || 0));
    }

    if (!items.length) {
      listEl.innerHTML = '<div class="empty">Ningún trend coincide con este filtro ahora mismo.</div>';
      return;
    }

    listEl.innerHTML = items.map((t, idx) => {
      const srcs = (t.sources || []).map((s) => `<span class="b">${esc(srcLabel(s))}</span>`).join("");
      const ctry = (t.countries || []).length ? `<span class="b info">${esc(t.countries.join(", "))}</span>` : "";
      const sUrl = safeUrl(t.search_url);
      const tUrl = safeUrl(t.top_url);
      const coinsHtml = t.coins && t.coins.length
        ? `<div class="tr-coins-sec"><div class="tr-coins-ttl">🪙 Coins Solana asociadas</div>${renderCoinsRow(t.coins, "")}</div>`
        : "";
      const hasTop = (t.top_by_views && t.top_by_views.length) || (t.top_by_likes && t.top_by_likes.length);
      return `<article class="card tr-card">
        <div class="tr-card-head">
          <div class="tr-title-wrap">
            <span class="tr-badge ${badgeCls(t.badge)}">${esc(t.badge)}</span>
            <h3 class="tr-term">${esc(t.term)}</h3>
          </div>
          <div class="tr-head-links">
            ${sUrl ? `<a class="tr-tt-btn" href="${sUrl}" target="_blank" rel="noopener">TikTok ↗</a>` : ""}
          </div>
        </div>
        <div class="badges">${srcs}${ctry}</div>
        ${t.reason ? `<div class="tr-reason">${esc(t.reason)}</div>` : ""}
        <div class="stats">
          <div class="stat"><div class="k">Media views</div><div class="v">${num(t.avg_views)}</div></div>
          <div class="stat"><div class="k">Media likes</div><div class="v">${num(t.avg_likes)}</div></div>
          <div class="stat"><div class="k">Ratio likes</div><div class="v">${pctStr(t.avg_like_ratio)}</div></div>
          <div class="stat"><div class="k">Views 24 h</div><div class="v">${num(t.views_24h)}</div></div>
        </div>
        <div class="tr-leader">
          <span><b>Líder:</b> ${num(t.top_views)} views · ${num(t.top_likes)} likes (${pctStr(t.top_like_ratio)}) · ${num(t.top_shares)} shares · <b>${t.videos_50k || 0}</b> vídeos ≥50k</span>
          ${tUrl ? `<a href="${tUrl}" target="_blank" rel="noopener">Vídeo líder ↗</a>` : ""}
        </div>
        ${coinsHtml}
        ${hasTop ? `<details class="tr-details" data-tidx="${idx}">
          <summary>Ver Top vídeos por views y por likes (${(t.top_by_views || []).length})</summary>
          <div class="tr-subtabs">
            <button type="button" class="tr-subtab active" data-cmode="views">Top por views</button>
            <button type="button" class="tr-subtab" data-cmode="likes">Top por likes</button>
          </div>
          <div class="tr-panel-views">${renderVideoList(t.top_by_views)}</div>
          <div class="tr-panel-likes" hidden>${renderVideoList(t.top_by_likes)}</div>
        </details>` : ""}
      </article>`;
    }).join("");
  }

  // ---------- Avisos Telegram
  function renderAlerts() {
    const metaEl = $("#alMeta"), listEl = $("#alList");
    if (!listEl) return;
    const td = STATE.trendsData;
    const all = (td && td.telegram_alerts) ? td.telegram_alerts : [];
    const items = STATE.alertFilter === "all" ? all : all.filter((a) => a.kind === STATE.alertFilter);
    if (metaEl) {
      metaEl.textContent = `Mostrando ${items.length} de ${all.length} avisos recientes (hora local).`;
    }
    if (!items.length) {
      listEl.innerHTML = '<div class="empty">Sin avisos de Telegram en esta categoría todavía.</div>';
      return;
    }
    listEl.innerHTML = items.map((a) => {
      const u = safeUrl(a.url);
      const su = safeUrl(a.search_url);
      const du = safeUrl(a.dex_url);
      const ca = a.ca || "";
      return `<article class="card al-card">
        <div class="al-head">
          <span class="tr-badge ${badgeCls(a.badge)}">${esc(a.badge)}</span>
          <span class="b info">${a.kind === "trend" ? "Trend" : "Coin"}</span>
          <span class="al-time">${esc(fmtLocalTime(a.ts))} · ${esc(fmtAgeMs(a.ts))}</span>
        </div>
        <div class="al-title">${esc(a.title)}</div>
        ${a.summary ? `<div class="al-sum">${esc(a.summary)}</div>` : ""}
        <div class="links">
          ${ca ? `<button type="button" class="tr-copy-ca" data-ca="${esc(ca)}">Copiar CA (${esc(shortCa(ca))})</button>` : ""}
          ${u ? `<a class="${a.kind === "trend" ? "tt" : ""}" href="${u}" target="_blank" rel="noopener">${a.kind === "trend" ? "Abrir vídeo / TikTok ↗" : "GMGN ↗"}</a>` : ""}
          ${du ? `<a href="${du}" target="_blank" rel="noopener">DexScreener ↗</a>` : ""}
          ${su && su !== u ? `<a href="${su}" target="_blank" rel="noopener">Buscar en TikTok ↗</a>` : ""}
        </div>
      </article>`;
    }).join("");
  }

  // ---------- Delegación de clics
  document.addEventListener("click", async (e) => {
    const fBtn = e.target.closest("#trFilter button");
    if (fBtn) {
      STATE.filter = fBtn.dataset.f;
      document.querySelectorAll("#trFilter button").forEach((b) => b.classList.toggle("active", b === fBtn));
      renderTrendsList();
      return;
    }
    const afBtn = e.target.closest("#alFilter button");
    if (afBtn) {
      STATE.alertFilter = afBtn.dataset.af;
      document.querySelectorAll("#alFilter button").forEach((b) => b.classList.toggle("active", b === afBtn));
      renderAlerts();
      return;
    }
    const lMode = e.target.closest("[data-lmode]");
    if (lMode && STATE.liveData) {
      STATE.liveMode = lMode.dataset.lmode;
      renderLiveCard(STATE.liveData);
      return;
    }
    const cMode = e.target.closest("[data-cmode]");
    if (cMode) {
      const det = cMode.closest("details");
      if (det) {
        const mode = cMode.dataset.cmode;
        det.querySelectorAll("[data-cmode]").forEach((b) => b.classList.toggle("active", b.dataset.cmode === mode));
        const pv = det.querySelector(".tr-panel-views");
        const pl = det.querySelector(".tr-panel-likes");
        if (pv) pv.hidden = mode !== "views";
        if (pl) pl.hidden = mode !== "likes";
      }
      return;
    }
    const cp = e.target.closest(".tr-copy-ca");
    if (cp) {
      const ok = await copyText(cp.dataset.ca || "");
      toastMsg(ok ? "CA copiada ✓" : "No se pudo copiar");
    }
  });

  const trSort = $("#trSort");
  if (trSort) {
    trSort.addEventListener("change", () => {
      STATE.sort = trSort.value;
      renderTrendsList();
    });
  }

  // ---------- Carga de trends.json
  async function loadTrends() {
    const urls = [CFG.trendsUrl].concat(CFG.trendsFallbackUrl && CFG.trendsFallbackUrl !== CFG.trendsUrl ? [CFG.trendsFallbackUrl] : []);
    let lastErr = null;
    for (const u of urls) {
      try {
        const sep = u.includes("?") ? "&" : "?";
        const r = await fetch(u + sep + "t=" + Math.floor(Date.now() / 60000), { cache: "no-store" });
        if (!r.ok) throw new Error("HTTP " + r.status);
        STATE.trendsData = await r.json();
        STATE.trendsSource = u.startsWith("http") ? "GitHub data" : "local";
        STATE.trendsError = null;
        renderTrendsList();
        renderAlerts();
        return;
      } catch (e) {
        lastErr = e;
      }
    }
    STATE.trendsError = lastErr ? lastErr.message : "error";
    logErr("trends.json: " + STATE.trendsError);
    renderTrendsList();
    renderAlerts();
  }

  window.TTR_RELOAD_TRENDS = loadTrends;
  checkApiHealth();
  loadTrends();
  setInterval(loadTrends, (CFG.refreshSeconds || 120) * 1000);
})();
