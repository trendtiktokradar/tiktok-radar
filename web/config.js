// Configuración del panel.
// En local (localhost) lee data.json y trends.json de esta misma carpeta.
// Publicado (Vercel) lee la rama "data" de GitHub (actualizada cada 5 min sin redesplegar Vercel).
(function () {
  var GITHUB_USER = "trendtiktokradar";
  var GITHUB_REPO = "tiktok-radar";
  var local = /^(localhost|127\.0\.0\.1|0\.0\.0\.0)$/.test(location.hostname) || location.protocol === "file:";
  var baseRemote = "https://raw.githubusercontent.com/" + GITHUB_USER + "/" + GITHUB_REPO + "/data/";
  window.RADAR_CONFIG = {
    version: "2.4.0",
    dataUrl: local || GITHUB_USER.indexOf("__") === 0 ? "data.json" : baseRemote + "data.json",
    fallbackUrl: "data.json",
    trendsUrl: local || GITHUB_USER.indexOf("__") === 0 ? "trends.json" : baseRemote + "trends.json",
    trendsFallbackUrl: "trends.json",
    trendApiUrl: "/api/trend",
    refreshSeconds: 120
  };
})();
