"""
GitHub Pages 網頁（site/index.html）：本月 B4 買點個股的走勢圖

  每檔一張卡片（id＝股票代號，通知按鈕以 #代號 直接開到該檔）：收盤、第一個月／持續第 N 個月、首次通知日、
  訊號原因（近 4 個月與前 4 個月漲跌、EPS 趨勢〔最新／前一份財報〕、近兩季單季 EPS）、股價近 5 年走勢（對數；本月 ▲、過去訊號 △）
  觀察日之前標示「暫定」；先前通知過、目前不符合的個股另列
"""
import html as _h
import json

TREND = {"U": "上升", "M": "不明", "D": "下降", None: "—"}


def _why(s):
    rows, E = s["rows"], len(s["rows"]) - 1
    c = lambda i: rows[i]["close"]
    th = rows[E].get("trendHist") or []
    yo = (rows[E].get("yoyS") or "")[:2]
    return {"chg4": c(E) / c(E - 4) - 1 if E >= 4 else None, "prev4": c(E - 4) / c(E - 8) - 1 if E >= 8 else None,
            "eps": [TREND.get(x, "—") for x in th[:2]], "yoy": ["高於去年同季" if ch == "U" else "低於去年同季" if ch == "D" else "持平" for ch in yo]}


def build(res, td, notified=None, dropped=(), final=True):
    """notified＝{代號: 首次通知的資料日期}；dropped＝[(代號, 名稱)]；final＝觀察日收盤已確認。"""
    by = {s["id"]: s for s in td["stocks"]}
    notified = notified or {}
    ev = []
    for e in res["events"]:
        s = by[e["id"]]
        rows = s["rows"][-60:]
        ev.append({**e, "px": [[r["m"], r["close"]] for r in rows], "sig": res["sig"].get(e["id"], []), "why": _why(s), "since": notified.get(e["id"])})
    data = {"month": res["month"], "updated": res["updated"], "final": bool(final), "events": ev,
            "dropped": [{"id": i, "name": n, "since": notified.get(i)} for i, n in dropped]}
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    title = _h.escape(f"{res['month']} B4 買點")
    return PAGE.replace("__TITLE__", title).replace("/*__DATA__*/null", js)


PAGE = r"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root { --bg:#f6f6f3; --surface:#fcfcfb; --ink:#0b0b0b; --ink2:#52514e; --muted:#898781; --line:#e8e7e1; --grid:#e1e0d9;
  --price:#2a78d6; --buy:#d03b3b; --mark:#6250d6; --chip:#ecebe6; --warn:#a15c00; color-scheme: light; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg:#0d0d0d; --surface:#1a1a19; --ink:#f0efec; --ink2:#c3c2b7; --muted:#898781; --line:#2c2c2a; --grid:#2c2c2a;
  --price:#3987e5; --buy:#e66767; --mark:#9085e9; --chip:#262624; --warn:#e0a040; color-scheme: dark; } }
:root[data-theme="dark"] { --bg:#0d0d0d; --surface:#1a1a19; --ink:#f0efec; --ink2:#c3c2b7; --muted:#898781; --line:#2c2c2a; --grid:#2c2c2a;
  --price:#3987e5; --buy:#e66767; --mark:#9085e9; --chip:#262624; --warn:#e0a040; color-scheme: dark; }
* { box-sizing: border-box; min-width: 0; }
body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.55 "Noto Sans TC","Microsoft JhengHei","PingFang TC",system-ui,sans-serif;
  padding-block: 22px 40px; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }
main { max-width: 760px; margin: 0 auto; display: grid; gap: 16px; }
h1 { font-size: 1.35rem; margin: 0; } h2 { font-size: 1.02rem; margin: 0; }
.meta { color: var(--ink2); font-size: .88rem; margin: 4px 0 0; }
.prov { display: inline-block; font-size: .8rem; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--warn); color: var(--warn); margin-left: 6px; vertical-align: 2px; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 14px; display: grid; gap: 8px; scroll-margin-top: 12px; }
.card.hit { outline: 2px solid var(--buy); }
.head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 4px 12px; }
.nm { font-weight: 700; font-size: 1.1rem; } .id { color: var(--ink2); font-weight: 400; }
.px { font-variant-numeric: tabular-nums; font-size: 1.1rem; }
.tag { display: inline-block; font-size: .78rem; padding: 1px 8px; border-radius: 999px; background: var(--chip); color: var(--ink2); margin-left: 6px; }
.tag.first { background: var(--buy); color: #fff; }
.why { display: flex; flex-wrap: wrap; gap: 2px 16px; font-size: .84rem; color: var(--ink2); }
.fig { position: relative; height: 220px; }
.fig > svg { position: absolute; inset: 0; width: 100%; height: 100%; }
svg text { font: 11px ui-monospace, Consolas, monospace; fill: var(--muted); }
.legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: .8rem; color: var(--ink2); }
.sw { display: inline-block; width: 12px; height: 3px; vertical-align: 3px; margin-right: 4px; }
.none { color: var(--ink2); margin: 0; }
.drop { font-size: .88rem; color: var(--ink2); }
ul.m { margin: 0; padding-left: 1.2em; font-size: .84rem; color: var(--ink2); }
nav.jump { display: flex; flex-wrap: wrap; gap: 6px; }
nav.jump a { font-size: .85rem; padding: 3px 10px; border-radius: 999px; background: var(--chip); color: var(--ink); text-decoration: none; }
</style></head><body><main>
<header><h1 id="title"></h1><p class="meta" id="meta"></p></header>
<nav class="jump" id="jump" aria-label="本月買點個股"></nav>
<section id="cards" style="display:grid;gap:14px"></section>
<section class="card" id="dropped" hidden></section>
<section class="card"><h2>說明</h2><ul class="m">
  <li>B4 買點：近 4 個月股價跌超過 8%、再之前 4 個月跌超過 8% 或持平，最新兩份財報的 EPS 趨勢都不是下降，且最近兩季單季 EPS 沒有都低於去年同季。</li>
  <li>每月 15～25 日每天晚上檢查：17 日（休市順延）之前以當天收盤「暫定」，17 日起以觀察日收盤確認；財報一抓到就重新檢查，有新的買點個股就通知。</li>
  <li>「第一個月」＝上個月沒有訊號；「持續第 N 個月」＝連續第 N 個月有訊號。EPS（新／前）＝最新一份／前一份財報的 EPS 趨勢（4 季中 ≥3 季高於去年同季為上升、≥3 季低於為下降，其餘不明）。</li>
  <li>回測（2016-12～2026-11）有訊號就買、買了不賣，比每月定額多 17%～20%；過去結果不代表未來，僅供參考。</li>
</ul></section>
</main>
<script>
{
  const D = /*__DATA__*/null;
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const sg = (v, d = 1) => v === null || v === undefined ? "—" : (Math.abs(v) < 0.5 * 10 ** -(d + 2) ? "±" : v > 0 ? "+" : "−") + Math.abs(v * 100).toFixed(d) + "%";
  const md = d => d ? d.slice(5).replace("-", "/") : "";
  $("title").innerHTML = esc(D.month + " B4 買點：" + D.events.length + " 檔") + (D.final ? "" : "<span class=\"prov\">暫定</span>");
  $("meta").textContent = "資料日期 " + D.updated + (D.final ? "（觀察日收盤）" : "（以當天收盤試算，17 日觀察日收盤確認）");
  $("jump").innerHTML = D.events.map(e => "<a href=\"#" + esc(e.id) + "\">" + esc(e.name + " " + e.id) + "</a>").join("");
  $("cards").innerHTML = D.events.length ? D.events.map(e => "<article class=\"card\" id=\"" + esc(e.id) + "\"><div class=\"head\"><span class=\"nm\">" + esc(e.name) + " <span class=\"id\">" + esc(e.id) + "</span>" +
      "<span class=\"tag" + (e.first ? " first" : "") + "\">" + (e.first ? "第一個月" : "持續第 " + e.k + " 個月") + "</span>" + (e.since ? "<span class=\"tag\">" + md(e.since) + " 通知</span>" : "") + "</span><span class=\"px\">收盤 " + e.close + "</span></div>" +
      "<div class=\"why\"><span>近 4 月 " + sg(e.why.chg4) + "</span><span>前 4 月 " + sg(e.why.prev4) + "</span><span>EPS（新／前）" + e.why.eps.join("／") + "</span><span>近兩季 EPS " + e.why.yoy.join("、") + "</span></div>" +
      "<div class=\"fig\"><svg data-id=\"" + esc(e.id) + "\" role=\"img\" aria-label=\"" + esc(e.name) + " 股價近 5 年\"></svg></div>" +
      "<div class=\"legend\"><span><span class=\"sw\" style=\"background:var(--price)\"></span>股價（對數）</span><span style=\"color:var(--buy)\">▲ 本月買點</span><span style=\"color:var(--mark)\">△ 過去訊號</span></div></article>").join("")
    : "<p class=\"none card\">本月目前沒有個股出現 B4 買點。</p>";
  if (D.dropped.length) { $("dropped").hidden = false; $("dropped").innerHTML = "<h2>先前通知、目前不符合</h2><p class=\"drop\">" + D.dropped.map(d => esc(d.name + " " + d.id) + (d.since ? "（" + md(d.since) + " 通知）" : "")).join("、") + "</p>"; }

  function logTicks(lo, hi) { const out = []; for (let k = Math.floor(Math.log10(lo)) - 1; k <= Math.ceil(Math.log10(hi)); k++) [1, 2, 3, 5, 7].forEach(b => { const v = b * 10 ** k; if (v >= lo && v <= hi) out.push(v); }); return out.length > 5 ? out.filter((_, i) => i % Math.ceil(out.length / 5) === 0) : out; }
  const fmtP = v => v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2);
  function drawCard(svg) {
    const e = D.events.find(x => x.id === svg.dataset.id), W = svg.clientWidth, H = svg.clientHeight; if (!W || !H) return;
    const L = 44, R = 10, T = 10, B = 22, n = e.px.length, x = k => L + (W - L - R) * k / Math.max(1, n - 1);
    const v = e.px.map(p => p[1]), lo = Math.min(...v) * 0.9, hi = Math.max(...v) * 1.08;
    const y = p => T + (H - T - B) * (1 - (Math.log(p) - Math.log(lo)) / (Math.log(hi) - Math.log(lo)));
    let h = "";
    logTicks(lo, hi).forEach(t => { h += "<line x1=\"" + L + "\" x2=\"" + (W - R) + "\" y1=\"" + y(t) + "\" y2=\"" + y(t) + "\" stroke=\"var(--grid)\"/><text x=\"" + (L - 5) + "\" y=\"" + (y(t) + 4) + "\" text-anchor=\"end\">" + fmtP(t) + "</text>"; });
    e.px.forEach((p, k) => { if (p[0].endsWith("-01")) h += "<line x1=\"" + x(k) + "\" x2=\"" + x(k) + "\" y1=\"" + T + "\" y2=\"" + (H - B) + "\" stroke=\"var(--grid)\" stroke-dasharray=\"2 3\"/><text x=\"" + x(k) + "\" y=\"" + (H - 6) + "\" text-anchor=\"middle\">" + p[0].slice(0, 4) + "</text>"; });
    h += "<path d=\"" + e.px.map((p, k) => (k ? "L" : "M") + x(k).toFixed(1) + " " + y(p[1]).toFixed(1)).join("") + "\" fill=\"none\" stroke=\"var(--price)\" stroke-width=\"1.8\"/>";
    const idx = Object.fromEntries(e.px.map((p, k) => [p[0], k])), last = e.px[n - 1][0];
    e.sig.forEach(m => { const k = idx[m]; if (k === undefined || m === last) return; h += "<path class=\"ps\" d=\"M" + x(k) + " " + (y(e.px[k][1]) + 6) + "l-5 9h10z\" fill=\"var(--surface)\" stroke=\"var(--mark)\" stroke-width=\"1.4\"><title>過去訊號 " + m + "</title></path>"; });
    h += "<path class=\"now\" d=\"M" + x(n - 1) + " " + (y(e.px[n - 1][1]) + 6) + "l-6 10h12z\" fill=\"var(--buy)\"><title>本月買點 " + e.date + " 收盤 " + e.close + "</title></path>";
    svg.innerHTML = h;
  }
  const hit = () => { document.querySelectorAll(".card.hit").forEach(c => c.classList.remove("hit")); const id = decodeURIComponent(location.hash.slice(1)), el = id && document.getElementById(id); if (el) { el.classList.add("hit"); el.scrollIntoView({ block: "start" }); } };
  window.addEventListener("hashchange", hit);
  const draw = () => document.querySelectorAll("#cards svg").forEach(drawCard);
  new ResizeObserver(draw).observe(document.querySelector("main"));
  draw(); hit();
}
</script></body></html>
"""
