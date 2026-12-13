/*
 * 買進點品質（不管賣出規則）：買進策略的參數化訊號、事件、波段低點與評分（純函式，網頁與 node 共用；需要 trades.js 的 RULES）
 *
 * 買進參數 p＝{ n, th, k, dd }
 *   n  ：股價方向的回看月數（本期＝t−n→t，前一期＝t−2n→t−n），預設 3
 *   th ：股價方向門檻 %，漲 > +th 為上漲、跌 > th 為下跌，其間為持平，預設 5
 *   k  ：EPS 趨勢要連續成立的財報份數（最新起算），預設 A 2、B 1、C 1
 *   dd ：另外排除「最近兩季單季 EPS 都低於去年同季」，預設 C 是、A／B 否
 *   EPS 與股價方向的可接受集合沿用 trades.js 的 RULES（A：EPS↑、跌→跌；B：EPS↑、跌→漲；C：EPS 非↓、跌或平→跌）
 * 事件：連續出現訊號的月份合併成一個事件，以第一個訊號月為買點
 * 波段低點（視窗 ±W 個月）：觀察日收盤是前後各 W 個月中最低者
 * 每個買點的評分（只計前後資料都足夠的買點：i−W−1 ≥ 0 且 i＋max(W＋1, 12) ≤ 最後一個月）
 *   pos  ：波段位置＝(收盤 − 視窗最低) ÷ (視窗最高 − 視窗最低)，視窗為前後各 W 個月；0＝買在最低
 *   hit  ：前後 1 個月內有波段低點
 *   dist ：距最近的波段低點幾個月（視窗內沒有則為 null）
 *   dd6  ：買進後 6 個月內最低收盤相對買價的跌幅（沒跌過為 0）
 *   ex12 ：買進後 12 個月含息報酬 − 同期 0050 含息報酬
 * 隨機基準：同一段期間所有可評分的月份
 */
(function (root) {
  "use strict";
  var T = root.Trades || (typeof require !== "undefined" ? require("./trades.js") : null);
  var DEF = { A: { n: 3, th: 5, k: 2, dd: false }, B: { n: 3, th: 5, k: 1, dd: false }, C: { n: 3, th: 5, k: 1, dd: true } };
  var GRID = { n: [2, 3, 4, 6], th: [3, 5, 8, 10], k: [1, 2], dd: [false, true] };

  function dir(rows, i, n, th) {
    if (i - n < 0) return null;
    var c = rows[i].close / rows[i - n].close - 1;
    return c > th / 100 ? "U" : c < -th / 100 ? "D" : "F";
  }
  function hist(r) { return r.trendHist || [r.trend]; }
  /* 參數化的買進訊號；預設參數與 trades.js 的 signalAt(rows, i, rule, 3, "buy") 相同 */
  function signal(rows, i, rule, p) {
    var c = T.RULES[rule].buy, h = hist(rows[i]);
    for (var j = 0; j < p.k; j++) if (c.eps[0].indexOf(h[j]) < 0) return false;
    if (p.dd && rows[i].yoyS && rows[i].yoyS.slice(0, 2) === "DD") return false;
    return c.prev.indexOf(dir(rows, i - p.n, p.n, p.th)) >= 0 && c.cur.indexOf(dir(rows, i, p.n, p.th)) >= 0;
  }
  function swingLows(rows, W) {
    var L = rows.length, out = [];
    for (var j = W; j + W < L; j++) {
      var ok = true;
      for (var q = j - W; q <= j + W && ok; q++) if (rows[q].close < rows[j].close) ok = false;
      if (ok) out.push(j);
    }
    return out;
  }
  function eligible(i, L, W) { return i - W - 1 >= 0 && i + Math.max(W + 1, 12) <= L - 1; }
  function score(rows, i, W, lows, mkt) {
    var lo = Infinity, hi = -Infinity;
    for (var q = i - W; q <= i + W; q++) { lo = Math.min(lo, rows[q].close); hi = Math.max(hi, rows[q].close); }
    var dist = null;
    lows.forEach(function (j) { var d = Math.abs(j - i); if (d <= W && (dist === null || d < dist)) dist = d; });
    var m6 = Infinity; for (q = i + 1; q <= i + 6; q++) m6 = Math.min(m6, rows[q].close);
    var r12 = rows[i + 12].tr / rows[i].tr - 1;
    return { i: i, pos: hi > lo ? (rows[i].close - lo) / (hi - lo) : 0.5, hit: dist !== null && dist <= 1, dist: dist,
      dd6: Math.min(0, m6 / rows[i].close - 1), r12: r12, ex12: mkt ? r12 - (mkt[rows[i + 12].d] / mkt[rows[i].d] - 1) : null };
  }
  /* 單一個股：每月是否有訊號、事件（含評分）、波段低點 */
  function analyze(s, rule, p, W, mkt, rows) {
    rows = rows || s.rows;
    var L = rows.length, sig = [], ev = [], lows = swingLows(rows, W);
    for (var i = s.start; i < L; i++) {
      var on = signal(rows, i, rule, p); sig.push(on);
      if (on && (i === s.start || !sig[sig.length - 2])) ev.push(eligible(i, L, W) ? score(rows, i, W, lows, mkt) : { i: i, pos: null });
    }
    return { sig: sig, events: ev, lows: lows };
  }
  function median(a) { if (!a.length) return null; var b = a.slice().sort(function (x, y) { return x - y; }), m = b.length >> 1; return b.length % 2 ? b[m] : (b[m - 1] + b[m]) / 2; }
  function summarize(list) {
    var ok = list.filter(function (e) { return e.pos !== null; });
    var ex = ok.filter(function (e) { return e.ex12 !== null; }).map(function (e) { return e.ex12; });
    return { n: ok.length, pos: median(ok.map(function (e) { return e.pos; })), hit: ok.length ? ok.filter(function (e) { return e.hit; }).length / ok.length : null,
      dd6: median(ok.map(function (e) { return e.dd6; })), ex12: median(ex) };
  }
  function periodRows(stocks, cut) {
    if (stocks._buyPrep && stocks._buyPrep.cut === cut) return stocks._buyPrep.list;
    var list = stocks.map(function (s) {
      var c = -1; for (var i = 0; i < s.rows.length; i++) if (s.rows[i].m <= cut) c = i;
      return { s: s, full: s.rows, part: c >= s.start + 12 ? s.rows.slice(0, c + 1) : null };
    });
    Object.defineProperty(stocks, "_buyPrep", { value: { cut: cut, list: list }, enumerable: false, configurable: true, writable: true });
    return list;
  }
  /* 全部個股 × 兩段：買點評分的彙總，以及隨機基準（所有可評分的月份） */
  function aggregate(stocks, mkt, rule, p, W, cut) {
    var out = {};
    ["full", "part"].forEach(function (per) {
      var all = [];
      periodRows(stocks, cut).forEach(function (pp) { var rows = pp[per]; if (!rows) return; all = all.concat(analyze(pp.s, rule, p, W, mkt, rows).events); });
      out[per] = summarize(all);
    });
    out.score = out.full.pos !== null && out.part.pos !== null ? (out.full.pos + out.part.pos) / 2 : null;
    return out;
  }
  var baseCache = {};
  function baseline(stocks, mkt, W, cut) {
    var key = W + "|" + cut; if (baseCache[key]) return baseCache[key];
    var out = {};
    ["full", "part"].forEach(function (per) {
      var all = [];
      periodRows(stocks, cut).forEach(function (pp) {
        var rows = pp[per]; if (!rows) return;
        var lows = swingLows(rows, W);
        for (var i = pp.s.start; i < rows.length; i++) if (eligible(i, rows.length, W)) all.push(score(rows, i, W, lows, mkt));
      });
      out[per] = summarize(all);
    });
    return (baseCache[key] = out);
  }
  function paramGrid(rule) {
    var out = [];
    GRID.n.forEach(function (n) { GRID.th.forEach(function (th) { GRID.k.forEach(function (k) { GRID.dd.forEach(function (dd) { out.push({ n: n, th: th, k: k, dd: dd }); }); }); }); });
    return out;
  }
  function pname(rule, p) { return rule + "：" + p.n + "月±" + p.th + "%・EPS" + p.k + "份" + (p.dd ? "・排除近2季衰退" : ""); }
  var api = { DEF: DEF, GRID: GRID, signal: signal, dir: dir, swingLows: swingLows, eligible: eligible, analyze: analyze, aggregate: aggregate, baseline: baseline,
    summarize: summarize, median: median, paramGrid: paramGrid, pname: pname };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Buys = api;
})(this);
