/*
 * 訊號定額累積：出現買進訊號就投入固定金額、買進後不賣（純函式，node 預先計算與網頁共用；需要 buys.js）
 *
 * 買進訊號：B4＝C：4月±8%・EPS2份・排除近2季衰退（買進點檢查的參數；與 buys.js signal 相同）
 * 買法
 *   every：訊號成立的每個月都買
 *   first：只買連續訊號的第一個月（前一個月沒有訊號）；回測起點當月有訊號也算第一個月
 * 每次投入 AMT 元，以觀察日收盤成交；市值用含息報酬指數（股利再投入），不含交易成本
 * 比較（同一檔、同一段期間）
 *   每月定額（同總額）：把同樣的總投入平均分到每個月（起點～期末每月 總投入 ÷ 月數）
 *   同時點買 0050：同樣的日期、同樣的金額改買 0050
 * 報酬：倍數＝期末市值 ÷ 總投入；IRR＝以月現金流求年化內部報酬率
 */
(function (root) {
  "use strict";
  var B = typeof require !== "undefined" ? require("./buys.js") : root.Buys;
  var P4 = { rule: "C", p: { n: 4, th: 8, k: 2, dd: true } }, AMT = 10000;

  function sigMonths(rows, start) {
    var out = [];
    for (var i = start; i < rows.length; i++) if (B.signal(rows, i, P4.rule, P4.p)) out.push(i);
    return out;
  }
  function buysOf(sig, mode) {
    if (mode === "every") return sig.slice();
    var set = {}; sig.forEach(function (i) { set[i] = 1; });
    return sig.filter(function (i, k) { return k === 0 || !set[i - 1]; });
  }
  /* 年化 IRR：flows＝[[月序, 金額]]（投入為負、期末市值為正） */
  function irr(flows) {
    var f = function (r) { return flows.reduce(function (a, x) { return a + x[1] / Math.pow(1 + r, x[0] / 12); }, 0); };
    var lo = -0.99, hi = 5;
    if (f(lo) * f(hi) > 0) return null;
    for (var k = 0; k < 200; k++) { var m = (lo + hi) / 2; if (f(m) > 0) lo = m; else hi = m; }
    return (lo + hi) / 2;
  }
  /* 一檔一段：rows 已截到該段最後一個月；回傳每月序列與摘要 */
  function run(rows, start, mkt, buys, amt) {
    amt = amt || AMT;
    var E = rows.length - 1, nb = buys.length, nm = E - start + 1, a = nb * amt / nm;
    var set = {}; buys.forEach(function (i) { set[i] = 1; });
    var cost = [], val = [], dval = [], dcost = [], eval_ = [], u = 0, du = 0, eu = 0, c = 0, sh = 0;
    for (var t = start; t <= E; t++) {
      if (set[t]) { c += amt; u += amt / rows[t].tr; eu += amt / mkt[rows[t].d]; sh += amt / rows[t].close; }
      du += a / rows[t].tr;
      cost.push(c); val.push(u * rows[t].tr); dcost.push(a * (t - start + 1)); dval.push(du * rows[t].tr); eval_.push(eu * mkt[rows[t].d]);
    }
    var fl = buys.map(function (i) { return [i - start, -amt]; }); fl.push([E - start, u * rows[E].tr]);
    var fd = []; for (var t2 = start; t2 <= E; t2++) fd.push([t2 - start, -a]); fd.push([E - start, du * rows[E].tr]);
    var V = u * rows[E].tr, DV = du * rows[E].tr, EV = eu * mkt[rows[E].d];
    return { n: nb, cost: c, value: V, mult: nb ? V / c : null, irr: nb ? irr(fl) : null, dValue: DV, dIrr: nb ? irr(fd) : null, eValue: EV,
      vsD: nb ? V / DV - 1 : null, vsE: nb ? V / EV - 1 : null, avgPx: nb ? c / sh : null, lastPx: rows[E].close,
      series: { cost: cost, val: val, dcost: dcost, dval: dval, eval: eval_ } };
  }
  /* 期間：full＝全部；part＝截到 cut（含）為止，需比起點多 12 個月 */
  function rowsOf(s, per, cut) {
    if (per === "full") return s.rows;
    var c = -1; for (var i = 0; i < s.rows.length; i++) if (s.rows[i].m <= cut) c = i;
    return c >= s.start + 12 ? s.rows.slice(0, c + 1) : null;
  }
  /* 全部（或指定）個股、一種買法、一段期間的彙總；組合 IRR 用合併現金流（以各月月份對齊） */
  function portfolio(stocks, mkt, mode, per, cut, amt) {
    amt = amt || AMT;
    var months = {}, per_ = {}, flows = {}, dflows = {};
    stocks.forEach(function (s) {
      var rows = rowsOf(s, per, cut); if (!rows) return;
      var sig = sigMonths(rows, s.start), b = buysOf(sig, mode), r = run(rows, s.start, mkt, b, amt);
      per_[s.id] = r;
      r.series.cost.forEach(function (_, k) {
        var m = rows[s.start + k].m, o = months[m] || (months[m] = { cost: 0, val: 0, dcost: 0, dval: 0, eval: 0 });
        o.cost += r.series.cost[k]; o.val += r.series.val[k]; o.dcost += r.series.dcost[k]; o.dval += r.series.dval[k]; o.eval += r.series.eval[k];
      });
      b.forEach(function (i) { var m = rows[i].m; flows[m] = (flows[m] || 0) - amt; });
      var E = rows.length - 1, a = b.length * amt / (E - s.start + 1);
      for (var t = s.start; t <= E; t++) dflows[rows[t].m] = (dflows[rows[t].m] || 0) - a;
    });
    var ms = Object.keys(months).sort(), last = ms[ms.length - 1], m0 = ms[0];
    var mi = function (m) { return (+m.slice(0, 4) - +m0.slice(0, 4)) * 12 + (+m.slice(5, 7) - +m0.slice(5, 7)); };
    var T = months[last];
    var fl = Object.keys(flows).map(function (m) { return [mi(m), flows[m]]; }); fl.push([mi(last), T.val]);
    var fd = Object.keys(dflows).map(function (m) { return [mi(m), dflows[m]]; }); fd.push([mi(last), T.dval]);
    var ids = Object.keys(per_).filter(function (id) { return per_[id].n > 0; });
    var vs = ids.map(function (id) { return per_[id].vsD; }).sort(function (x, y) { return x - y; });
    return { months: ms, series: ms.map(function (m) { return months[m]; }), per: per_, cost: T.cost, value: T.val, dValue: T.dval, eValue: T.eval,
      mult: T.val / T.cost, irr: irr(fl), dIrr: irr(fd), vsD: T.val / T.dval - 1, vsE: T.val / T.eval - 1,
      n: ids.reduce(function (a, id) { return a + per_[id].n; }, 0), nStocks: ids.length,
      medVsD: vs.length ? vs[vs.length >> 1] : null, winVsD: vs.length ? vs.filter(function (x) { return x > 0; }).length / vs.length : null };
  }

  var api = { P4: P4, AMT: AMT, sigMonths: sigMonths, buysOf: buysOf, irr: irr, run: run, rowsOf: rowsOf, portfolio: portfolio };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Accum = api;
})(this);
