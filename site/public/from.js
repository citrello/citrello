// Where someone found Citrello, as one word ("linkedin", "google"...), so sign-ups can be counted by source.
// Kept only in this tab (sessionStorage: gone when the tab closes) and sent only with a sign-up, where the server
// adds one to that day's total for the word: never the page's address, and never who signed up.
// A link can say it itself: citrello.app/?ref=tiktok (needed for apps that hide where a click comes from).
(function () {
  "use strict";
  const KEY = "citrelloFrom";
  // the first match wins: AI assistants before the search engines (gemini.google.com, copilot.microsoft.com)
  const PLACES = [
    ["claude", /(^|\.)claude(\.ai|\.com)?$/], ["chatgpt", /(^|\.)(chatgpt|openai|chat\.openai)(\.com)?$/],
    ["other_ai", /(^|\.)(perplexity(\.ai)?|gemini(\.google\.com)?|copilot(\.microsoft\.com)?|deepseek(\.com)?|grok(\.com)?|x\.ai|mistral\.ai)$/],
    ["email", /^(e-?mail|newsletter|mail\.google\.com|outlook\.(live|office)\.com|outlook\.office365\.com|mail\.yahoo\.com)$/],
    ["linkedin", /(^|\.)(linkedin(\.com|\.android)?|lnkd\.in)$/], ["tiktok", /(^|\.)tiktok(\.com)?$/],
    ["instagram", /(^|\.)(instagram(\.com)?|ig)$/], ["facebook", /(^|\.)(facebook(\.com)?|fb(\.com)?)$/],
    ["youtube", /(^|\.)(youtube(\.com)?|youtu\.be)$/], ["reddit", /(^|\.)reddit(\.com)?$/],
    ["x", /(^|\.)(x(\.com)?|twitter(\.com)?|t\.co)$/], ["whatsapp", /(^|\.)whatsapp(\.com)?$/],
    ["github", /(^|\.)github(\.com)?$/], ["producthunt", /(^|\.)producthunt(\.com)?$/],
    ["extension", /^(extension|chromewebstore\.google\.com|addons\.mozilla\.org|microsoftedge\.microsoft\.com)$/],
    ["word", /^(word|appsource\.microsoft\.com|marketplace\.microsoft\.com)$/],
    ["google", /(^|\.)google(\.[a-z]{2,3}){0,2}$|^com\.google\.android\.googlequicksearchbox$/],
    ["other_search", /(^|\.)(bing(\.com)?|duckduckgo(\.com)?|ecosia(\.org)?|yahoo(\.com)?|baidu(\.com)?|yandex(\.[a-z]+)?|search\.brave\.com|qwant(\.com)?)$/],
  ];
  const place = (s) => { s = String(s || "").trim().toLowerCase().replace(/^www\./, ""); const p = PLACES.find(([, rx]) => rx.test(s)); return p && p[0]; };

  function read() {
    const q = new URLSearchParams(location.search);
    const said = q.get("ref") || q.get("utm_source") || (q.get("from") === "extension" ? "extension" : "");
    if (said) return place(said) || "other_link";
    let host = "";
    try { host = document.referrer ? new URL(document.referrer).hostname : ""; } catch (e) { /* not an address */ }
    // Google's sign-in window isn't where they came from; neither is Citrello itself
    if (!host || host === location.hostname || /(^|\.)citrello\.app$/.test(host) || host === "accounts.google.com") return "direct";
    return place(host) || "other_site";
  }
  let from = "direct";
  try {
    from = sessionStorage.getItem(KEY) || "";
    const here = read();
    if (!from || (from === "direct" && here !== "direct")) { from = here; sessionStorage.setItem(KEY, from); }
  } catch (e) { from = read(); }  // no storage: this page's own answer
  window.citrelloFrom = () => from;
})();
