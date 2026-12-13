/*
 * 轉折買賣點交易邏輯（純函式，網頁與 node 驗證共用）
 *
 * EPS 趨勢：rows[i].trendHist＝[最新財報, 前一份, 前兩份, 前三份] 各自的趨勢
 *   'U'（最近 4 季中 ≥3 季單季EPS 高於去年同季）/'D'（≥3 季低於）；'M' 或缺值＝無法分類
 *   「連續 K 份財報」＝trendHist[0..K-1] 都符合；EPSK：A 要 2 份（最新＋前一份）、B 只看最新 1 份
 * 股價方向：rows[i].close 與 rows[i-n].close 比較，漲幅 > +5% 為上漲、跌幅 > 5% 為下跌，其間為持平（無狀態）
 *   前一期股價＝t−2n→t−n，本期股價＝t−n→t（n＝3 個月）
 *
 * 買進規則（每月觀察日判斷、觀察日收盤價成交；觀察日＝17 日，遇休市順延）
 *   A：EPS 上升（最新與前一份財報）＋ 股價前一期跌、本期跌（上升趨勢中股價連跌兩期）
 *   B：EPS 上升（最新財報）＋ 股價前一期跌、本期漲（上升趨勢中股價由跌轉漲）
 *   C：EPS 非下降（最新財報為上升或不明）且最近兩季不是都衰退 ＋ 股價前一期不漲（跌或持平）、本期跌（獲利止跌、股價急跌）
 *      反邏輯賣出：EPS 非上升（下降或不明）＋ 股價前一期不跌（漲或持平）、本期漲
 * 賣出規則（exit）：可傳舊規則代號（下列，對應 PRESETS 的積木組合）或自訂積木組合 spec（見下方「賣出積木引擎」）
 *   mirror       ：買進的反邏輯（A：EPS 下降連 2 份財報＋股價兩期都漲；B：EPS 下降（最新財報）＋股價先漲後跌），觀察日判斷
 *   mirror_trail ：反邏輯（觀察日），或回落停損（每日）
 *   dec2         ：EPS 連兩季衰退（最近兩季的單季EPS 都低於去年同季，看 rows[i].yoyS 前兩碼），觀察日判斷
 *   dec2p3       ：EPS 連兩季衰退（yoyS 前兩碼 DD）且觀察日收盤連續 3 個月下跌，觀察日判斷
 *   rev3         ：近 3 月營收年增率連續 4 個月 < −5%（不看股價）
 *   rev3dn       ：營收衰退（同上），且觀察日收盤連續 2 個月下跌、兩個月合計跌幅 > 10%
 *   mirror_rev3  ：反邏輯訊號與營收衰退（同上）在同一個觀察日同時成立
 *   mirror_rev3d ：同 mirror_rev3，另要求最新一個近 3 月營收年增率 < −10%（衰退仍深，不是快要回升）
 *   mirror_rev3_rp：賣出同 mirror_rev3；賣出後若某觀察日含息股價高於賣出時，就買回（賣飛回補）
 *   mirror_rev3_rr：賣出同 mirror_rev3；賣出後 12 個月內若營收回升（近 3 月年增率連 4 個月 > +5%），就買回
 *   回補（_rp／_rr）：只在本策略賣出後、尚未再買進前有效，買回一次後重設；原本的買進訊號照常有效。
 *   回補期限：賣出後 REBUYWIN（12）個月內（含第 12 個月）才回補；run(..., daily, { rebuyWin: W }) 可改成 W，Infinity＝不限。
 *            期限只用於 mirror_rev3_rr；mirror_rev3_rp（賣飛回補）不限期限。
 *   hold12       ：持有滿 12 個月，觀察日
 *   trail30      ：回落停損（每日）
 *   回落停損：持有期間逐日追蹤「含息收盤（還原權息股價）」的最高點，
 *            某日收盤自最高點回落 ≥ 30% 即以當日收盤賣出。需傳入 daily；未傳入時退回觀察日檢查。
 * 一次只持有一個部位；賣出當月不再買進；期末仍持有以最後一個月計算（持有中）。
 *
 * daily（每日資料，壓縮格式）：{ d0: "YYYY-MM-DD", dd: [與前一日相差天數], c: [還原收盤價], tr: [含息指數] }
 *   tr 與 rows[i].tr 同一尺度（觀察日那天的值相同）。
 */
(function (root) {
  "use strict";
  /* 股價方向 [前一期, 本期]；EPSK＝EPS 趨勢要連續成立的財報份數 */
  /* 規則表：eps＝[可接受的 EPS 趨勢, 需連續成立的財報份數]；prev／cur＝可接受的股價方向（U 漲、D 跌、F 持平） */
  var RULES = {
    A: { buy:  { eps: [["U"], 2],      prev: ["D"],      cur: ["D"] },
         sell: { eps: [["D"], 2],      prev: ["U"],      cur: ["U"] } },
    B: { buy:  { eps: [["U"], 1],      prev: ["D"],      cur: ["U"] },
         sell: { eps: [["D"], 1],      prev: ["U"],      cur: ["D"] } },
    C: { buy:  { eps: [["U", "M"], 1], prev: ["D", "F"], cur: ["D"],
                 /* 另要求最近兩季單季EPS 不是都低於去年同季（避免獲利正在轉弱時買進） */
                 extra: function (r) { return !(r.yoyS && r.yoyS.slice(0, 2) === "DD"); } },
         sell: { eps: [["D", "M"], 1], prev: ["U", "F"], cur: ["U"] } }
  };
  var BUY = RULES;   /* 相容舊介面：Trades.BUY 的鍵即可用的買進策略 */
  var EPSK = { A: 2, B: 1, C: 1 };
  var EXITS = ["mirror", "dec2", "dec2p3", "rev3", "rev3dn", "mirror_rev3", "mirror_rev3d", "mirror_rev3_rp", "mirror_rev3_rr", "mirror_trail", "hold12", "trail30"];
  var REVN = 4, REVY = -0.05;   /* 營收衰退：近 3 月營收年增率連續 4 個月低於 −5% */
  var TRAIL = 0.30, HOLD = 12;
  var REBUYWIN = 12;     /* 營收回升回補的期限（月） */
  var REVDEEP = -0.10;   /* mirror_rev3d：最新一個近 3 月營收年增率要低於 −10% */
  var PTH = 0.05;   /* 股價方向門檻：漲 > +5% 為上漲、跌 > 5% 為下跌，其間為持平（不形成狀態） */

  function decodeDaily(daily) {
    if (!daily) return null;
    if (daily._dec) return daily._dec;
    var t = Date.UTC(+daily.d0.slice(0, 4), +daily.d0.slice(5, 7) - 1, +daily.d0.slice(8, 10));
    var dates = [], byMonth = {}, index = {};
    for (var k = 0; k < daily.dd.length; k++) {
      t += daily.dd[k] * 86400000;
      var s = new Date(t).toISOString().slice(0, 10);
      dates.push(s); index[s] = k;
      (byMonth[s.slice(0, 7)] = byMonth[s.slice(0, 7)] || []).push(k);
    }
    var dec = { date: dates, c: daily.c, tr: daily.tr, byMonth: byMonth, index: index };
    Object.defineProperty(daily, "_dec", { value: dec, enumerable: false });
    return dec;
  }

  function priceDir(rows, i, n) {
    if (i - n < 0) return null;
    var pc = rows[i].close / rows[i - n].close - 1;
    return pc > PTH ? "U" : pc < -PTH ? "D" : "F";   /* F＝±5% 內持平 */
  }
  function hist(r) { return r.trendHist || [r.trend]; }
  function epsDir(t) { return t === "U" || t === "D" ? t : null; }
  /* EPS 趨勢在最近 k 份財報都是 sign */
  function epsAll(r, sign, k) { var h = hist(r); for (var j = 0; j < k; j++) if (h[j] !== sign) return false; return true; }
  /* 買進訊號（kind="buy"）或反邏輯賣出訊號（kind="mirror"） */
  function signalAt(rows, i, rule, n, kind) {
    var c = RULES[rule][kind === "buy" ? "buy" : "sell"], h = hist(rows[i]);
    for (var j = 0; j < c.eps[1]; j++) if (c.eps[0].indexOf(h[j]) < 0) return false;
    if (c.extra && !c.extra(rows[i])) return false;
    return c.prev.indexOf(priceDir(rows, i - n, n)) >= 0 && c.cur.indexOf(priceDir(rows, i, n)) >= 0;
  }
  /* 顯示用狀態：本期＝最新財報 EPS × 本期股價；前一期＝前一份財報 EPS × 前一期股價 */
  function ud(p) { return p === "U" || p === "D" ? p : null; }
  function stateAt(rows, i, n) { var e = epsDir(hist(rows[i])[0]), p = ud(priceDir(rows, i, n)); return e && p ? e + p : null; }
  function prevStateAt(rows, i, n) { var e = epsDir(hist(rows[i])[1]), p = ud(priceDir(rows, i - n, n)); return e && p ? e + p : null; }

  /* 營收衰退：以上個月…上 REVN 個月為結尾的近 3 月營收年增率都低於 REVY */
  function revBad(r) {
    if (!r.rev3 || r.rev3.length < REVN) return false;
    for (var k = 0; k < REVN; k++) if (r.rev3[k] === null || !(r.rev3[k] < REVY)) return false;
    return true;
  }

  /* 營收狀態（圖下方方塊用，與 revBad 同一定義）：近 3 月營收年增率連續 REVN 個月
     全部 < REVY＝"D" 營收衰退；全部 > −REVY＝"U" 營收成長；其餘＝"M"；資料不足＝null */
  function revState(r) {
    var v = r.rev3;
    if (!v || v.length < REVN) return null;
    for (var k = 0; k < REVN; k++) if (v[k] === null) return null;
    var dn = true, up = true;
    for (k = 0; k < REVN; k++) { if (!(v[k] < REVY)) dn = false; if (!(v[k] > -REVY)) up = false; }
    return dn ? "D" : up ? "U" : "M";
  }

  /* ================= 賣出積木引擎 =================
   * 賣出組合 spec = { name, groups: [{ op: "and"|"or", conds: [積木...] }], rebuy: 回補設定 }
   *   條件組之間為「或」：任一組成立就賣出；組內依 op 為「且」（全部成立）或「或」（任一成立）。
   * 積木（參數單位：% 以整數或小數表示，例如 -5 代表 −5%）
   *   運算子 cmp：lt 小於、le 小於或等於、gt 大於、ge 大於或等於
   *   rev    營收：近 3 月營收年增率，最近 x 個月（1～4）中至少 k 個月的值 cmp y%
   *   px     股價：觀察日收盤近 n 個月合計漲跌幅 cmp d%（負值為下跌）；each＝每個月都比前一個月低
   *          （舊格式 {n, d, each} 沒有 cmp，d 是跌幅：自動轉成 cmp="lt"、d＝−d）
   *   eps    EPS：最近 q 季中，單季 EPS 低於去年同季的季數 cmp k
   *   mirror 反邏輯：所選買進策略的反向訊號
   *   trail  自高點回落：持有期間含息高點回落 ≥ p%（需持倉）。單獨成組或在「或」組內時逐日檢查、當天賣出；
   *          在「且」組內與其他條件併用時，於觀察日檢查（高點含每日資料）
   *   hold   持有期間：持有滿 m 個月（需持倉）
   *   entry  相對買進價：含息報酬 ≥ g%（停利）或 ≤ −l%（停損），g、l 可只設一個（需持倉）
   * 回補 rebuy（賣出後、尚未再買進前；買進訊號照常有效）
   *   { t: "none" } ｜ { t: "rev", x, k, y, win }：營收積木（高於 y%）成立就買回 ｜ { t: "above", r, win }：含息股價高於賣出價 r% 就買回
   *   win＝賣出後幾個月內有效（null＝不限）；run(..., { rebuyWin: W }) 可覆寫
   * 舊規則代號（EXITS）都對應到 PRESETS 裡的組合，結果與改版前完全相同。 */
  var BLOCKS = {
    rev:    { label: "營收", pos: false, params: { x: [1, 4, 4], k: [1, 4, 4], cmp: [["lt", "le", "gt", "ge"], "lt"], y: [-50, 50, -5] } },
    px:     { label: "股價", pos: false, params: { n: [1, 6, 2], cmp: [["lt", "le", "gt", "ge"], "lt"], d: [-50, 50, -10], each: [[true, false], true] } },
    eps:    { label: "EPS", pos: false, params: { q: [1, 4, 2], cmp: [["ge", "gt", "le", "lt"], "ge"], k: [0, 4, 2] } },
    mirror: { label: "反邏輯", pos: false, params: {} },
    trail:  { label: "自高點回落", pos: true, params: { p: [5, 80, 30] } },
    hold:   { label: "持有期間", pos: true, params: { m: [1, 60, 12] } },
    entry:  { label: "相對買進價", pos: true, params: { g: [1, 500, null], l: [1, 90, 20] } }
  };
  var REBUYS = { none: "不回補", rev: "營收回升回補", above: "賣飛回補" };
  var R4 = { t: "rev", x: 4, k: 4, cmp: "lt", y: -5 }, MIR = { t: "mirror" };
  function g1(conds) { return [{ op: "and", conds: conds }]; }
  var PRESETS = {
    rev3dn:         { name: "最佳：營收衰退＋連2跌逾10%", groups: g1([R4, { t: "px", n: 2, cmp: "lt", d: -10, each: true }]), rebuy: { t: "none" } },
    mirror:         { name: "反邏輯", groups: g1([MIR]), rebuy: { t: "none" } },
    dec2:           { name: "EPS 連兩季衰退", groups: g1([{ t: "eps", q: 2, k: 2 }]), rebuy: { t: "none" } },
    dec2p3:         { name: "EPS連兩季衰退＋股價連3跌", groups: g1([{ t: "eps", q: 2, k: 2 }, { t: "px", n: 3, cmp: "lt", d: 0, each: true }]), rebuy: { t: "none" } },
    rev3:           { name: "營收衰退", groups: g1([R4]), rebuy: { t: "none" } },
    mirror_rev3:    { name: "反邏輯＋營收衰退", groups: g1([MIR, R4]), rebuy: { t: "none" } },
    mirror_rev3d:   { name: "反邏輯＋營收深度衰退", groups: g1([MIR, R4, { t: "rev", x: 1, k: 1, cmp: "lt", y: -10 }]), rebuy: { t: "none" } },
    mirror_rev3_rp: { name: "反邏輯＋營收衰退，賣飛回補", groups: g1([MIR, R4]), rebuy: { t: "above", r: 0, win: null } },
    mirror_rev3_rr: { name: "反邏輯＋營收衰退，營收回升回補", groups: g1([MIR, R4]), rebuy: { t: "rev", x: 4, k: 4, y: 5, win: REBUYWIN } },
    mirror_trail:   { name: "反邏輯＋回落30%", groups: [{ op: "and", conds: [MIR] }, { op: "and", conds: [{ t: "trail", p: 30 }] }], rebuy: { t: "none" } },
    hold12:         { name: "持有 12 個月", groups: g1([{ t: "hold", m: 12 }]), rebuy: { t: "none" } },
    trail30:        { name: "回落 30%", groups: g1([{ t: "trail", p: 30 }]), rebuy: { t: "none" } }
  };
  var BEST = "rev3dn";

  function clamp(v, lo, hi, def) { v = +v; return isFinite(v) ? Math.min(hi, Math.max(lo, v)) : def; }
  function normCond(c) {
    var b = BLOCKS[c && c.t]; if (!b) return null;
    if (c.t === "px" && c.cmp === undefined && c.d !== undefined) c = Object.assign({}, c, { cmp: "lt", d: -(+c.d || 0) });   /* 舊格式：d 是跌幅 */
    var o = { t: c.t };
    for (var k in b.params) {
      var sp = b.params[k];
      if (Array.isArray(sp[0])) o[k] = sp[0].indexOf(c[k]) >= 0 ? c[k] : sp[1];
      else o[k] = c[k] === null || c[k] === undefined || c[k] === "" ? (c.t === "entry" ? null : sp[2]) : Math.round(clamp(c[k], sp[0], sp[1], sp[2]) * 10) / 10;
    }
    if (o.t === "rev") { o.x = Math.round(o.x); o.k = Math.min(Math.round(o.k), o.x); }
    if (o.t === "eps") { o.q = Math.round(o.q); o.k = Math.min(Math.round(o.k), o.q); }
    if (o.t === "px") o.n = Math.round(o.n);
    if (o.t === "hold") o.m = Math.round(o.m);
    if (o.t === "entry" && o.g === null && o.l === null) o.l = 20;
    return o;
  }
  function normSpec(s) {
    s = s || PRESETS[BEST];
    var groups = (s.groups || []).map(function (g) {
      return { op: g.op === "or" ? "or" : "and", conds: (g.conds || []).map(normCond).filter(Boolean) };
    }).filter(function (g) { return g.conds.length; });
    var rb = s.rebuy && REBUYS[s.rebuy.t] ? s.rebuy : { t: "none" }, r;
    if (rb.t === "rev") r = { t: "rev", x: Math.round(clamp(rb.x, 1, 4, 4)), k: 0, cmp: ["lt", "le", "gt", "ge"].indexOf(rb.cmp) >= 0 ? rb.cmp : "gt", y: clamp(rb.y, -50, 50, 5), win: rb.win === null ? null : Math.round(clamp(rb.win, 1, 120, REBUYWIN)) };
    else if (rb.t === "above") r = { t: "above", r: clamp(rb.r, 0, 100, 0), win: rb.win === null || rb.win === undefined ? null : Math.round(clamp(rb.win, 1, 120, 12)) };
    else r = { t: "none" };
    if (r.t === "rev") r.k = Math.min(Math.round(clamp(rb.k, 1, 4, r.x)), r.x);
    return { name: s.name || "自訂組合", groups: groups, rebuy: r };
  }
  function specOf(exit) { return typeof exit === "string" || !exit ? (PRESETS[exit || "mirror"] || PRESETS.mirror) : exit; }

  /* 運算子 */
  var OPSYM = { lt: "<", le: "≤", gt: ">", ge: "≥" };
  function cmpOk(v, cmp, th) { return cmp === "lt" ? v < th : cmp === "le" ? v <= th : cmp === "gt" ? v > th : v >= th; }
  /* 營收積木：最近 x 個值中符合的個數 */
  function revCount(r, x, cmp, y) {
    var v = r.rev3, c = 0; if (!v || v.length < x) return -1;
    for (var k = 0; k < x; k++) if (v[k] !== null && cmpOk(v[k], cmp, y / 100)) c++;
    return c;
  }
  var pct1 = function (v) { return (v * 100).toFixed(1) + "%"; };
  function sgn(v) { return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v) + "%"; }
  function revWords(x, k, cmp, y) { return "營收近 3 月年增" + (k === x ? "連 " + x + " 個月" : x + " 個月中 " + k + " 個月") + " " + OPSYM[cmp] + " " + sgn(y); }

  /* 單一積木：成立時回傳理由文字，不成立回傳 null。pos＝持倉（空手為 null）；atObs＝trail 在觀察日檢查 */
  function evalCond(c, rows, i, rule, n, pos, trailObs) {
    var r = rows[i], k;
    switch (c.t) {
      case "rev":
        return revCount(r, c.x, c.cmp, c.y) >= c.k ? revWords(c.x, c.k, c.cmp, c.y) + "（最新 " + pct1(r.rev3[0]) + "）" : null;
      case "px":
        if (i < c.n) return null;
        if (c.each) for (k = 0; k < c.n; k++) if (!(rows[i - k].close < rows[i - k - 1].close)) return null;
        var chg = rows[i].close / rows[i - c.n].close - 1;
        return cmpOk(chg, c.cmp, c.d / 100) ? "股價" + (c.each ? "連 " + c.n + " 個月下跌、" : " ") + c.n + " 個月漲跌 " + (chg >= 0 ? "+" : "") + pct1(chg) : null;
      case "eps":
        if (!r.yoyS) return null;
        var dn = 0; for (k = 0; k < c.q; k++) if (r.yoyS[k] === "D") dn++;
        return cmpOk(dn, c.cmp, c.k) ? "EPS 最近 " + c.q + " 季中 " + dn + " 季低於去年同季" : null;
      case "mirror":
        return signalAt(rows, i, rule, n, "mirror") ? "反邏輯訊號" : null;
      case "trail":
        if (!pos || !trailObs) return null;
        var dd = rows[i].tr / pos.peak - 1;
        return dd <= -c.p / 100 ? "自高點回落 " + pct1(-dd) : null;
      case "hold":
        return pos && i - pos.i >= c.m ? "持有滿 " + c.m + " 個月" : null;
      case "entry":
        if (!pos) return null;
        var ret = rows[i].tr / rows[pos.i].tr - 1;
        if (c.g !== null && ret >= c.g / 100) return "停利：含息報酬 " + sgn(+(ret * 100).toFixed(1));
        if (c.l !== null && ret <= -c.l / 100) return "停損：含息報酬 " + sgn(+(ret * 100).toFixed(1));
        return null;
    }
    return null;
  }
  /* trail 是否逐日檢查：單獨成組，或在「或」組內 */
  function dailyCapable(g) { return g.op === "or" || g.conds.length === 1; }
  /* 評估所有條件組。回傳 { hits: [成立的組序號], reason, gs: [[組是否成立, [各條件是否成立]]] } */
  function evalGroups(spec, rows, i, rule, n, pos, hasDaily) {
    var hits = [], reasons = [], gs = [];
    spec.groups.forEach(function (g, gi) {
      var rs = g.conds.map(function (c) {
        var trailObs = !(c.t === "trail" && hasDaily && dailyCapable(g));   /* 逐日檢查的 trail 不在觀察日重複判斷 */
        return evalCond(c, rows, i, rule, n, pos, trailObs);
      });
      var ok = g.op === "or" ? rs.some(Boolean) : rs.every(Boolean);
      gs.push([ok, rs.map(Boolean)]);
      if (ok) { hits.push(gi); reasons.push(rs.filter(Boolean).join(g.op === "or" ? "；" : "，")); }
    });
    return { hits: hits, reason: hits.length ? reasons.join("；") : null, gs: gs };
  }
  /* 賣出條件是否成立（不需持倉；只看與持倉無關的積木，需持倉的積木視為不成立）：賣出點檢查頁用 */
  function condFlat(spec, rows, i, rule, n) { return evalGroups(spec, rows, i, rule, n || 3, null, false).hits.length > 0; }
  function rebuyCheck(rows, i, rb, last, win) {
    if (!rb || rb.t === "none" || !last || i - last.exit > win) return null;
    var r = rows[i];
    if (rb.t === "above" && r.tr > last.exitTr * (1 + rb.r / 100))
      return "賣飛回補：含息股價比 " + last.exitDate + " 賣出時高 " + pct1(r.tr / last.exitTr - 1);
    if (rb.t === "rev" && revCount(r, rb.x, rb.cmp || "gt", rb.y) >= rb.k)
      return "回補：營收回升（" + revWords(rb.x, rb.k, rb.cmp || "gt", rb.y) + "，最新 " + pct1(r.rev3[0]) + "）";
    return null;
  }
  function describeCond(c) {
    switch (c.t) {
      case "rev": return revWords(c.x, c.k, c.cmp, c.y);
      case "px": return "股價" + (c.each ? "連 " + c.n + " 個月下跌、" : "近 ") + c.n + " 個月合計漲跌 " + OPSYM[c.cmp] + " " + sgn(c.d);
      case "eps": return "EPS 最近 " + c.q + " 季中，低於去年同季的季數 " + OPSYM[c.cmp] + " " + c.k;
      case "mirror": return "反邏輯（依買進策略）";
      case "trail": return "持有期間自高點回落 " + c.p + "%";
      case "hold": return "持有滿 " + c.m + " 個月";
      case "entry": return "相對買進價" + (c.g !== null ? " 漲 " + c.g + "%" : "") + (c.g !== null && c.l !== null ? " 或" : "") + (c.l !== null ? " 跌 " + c.l + "%" : "");
    }
    return "";
  }
  /* 自動名稱（短）：營收4/4<−5%＋股價連跌2月<−10%；組內「或」用｜、組間用「 或 」 */
  function shortCond(c) {
    switch (c.t) {
      case "rev": return "營收" + c.k + "/" + c.x + OPSYM[c.cmp] + sgn(c.y);
      case "px": return "股價" + (c.each ? "連跌" : "") + c.n + "月" + OPSYM[c.cmp] + sgn(c.d);
      case "eps": return "EPS" + c.q + "季衰" + OPSYM[c.cmp] + c.k;
      case "mirror": return "反邏輯";
      case "trail": return "回落" + c.p + "%";
      case "hold": return "持有" + c.m + "月";
      case "entry": return (c.g !== null ? "停利" + c.g + "%" : "") + (c.g !== null && c.l !== null ? "/" : "") + (c.l !== null ? "停損" + c.l + "%" : "");
    }
    return "";
  }
  function specName(s) {
    s = normSpec(s);
    var g = s.groups.map(function (g) { var x = g.conds.map(shortCond).join(g.op === "or" ? "｜" : "＋"); return s.groups.length > 1 && g.conds.length > 1 ? "(" + x + ")" : x; }).join(" 或 ");
    var rb = s.rebuy.t === "rev" ? "，營收回升回補" : s.rebuy.t === "above" ? "，賣飛回補" : "";
    return (g || "不賣出") + rb;
  }
  function describeGroup(g) { return g.conds.map(describeCond).join(g.op === "or" ? " 或 " : " 且 "); }
  function describeRebuy(rb) {
    if (!rb || rb.t === "none") return "不回補";
    var w = rb.win === null || rb.win === undefined ? "（不限期限）" : "（賣出後 " + rb.win + " 個月內）";
    return rb.t === "rev" ? "營收回升回補：" + revWords(rb.x, rb.k, rb.cmp || "gt", rb.y) + w : "賣飛回補：含息股價高於賣出價" + (rb.r ? " " + rb.r + "%" : "") + w;
  }

  function run(rows, start, rule, n, exit, daily, opt) {
    n = n || 3;
    var spec = normSpec(specOf(exit));
    var rb = spec.rebuy;
    var win = rb.t === "none" ? Infinity : opt && opt.rebuyWin !== undefined ? opt.rebuyWin : rb.win === null ? Infinity : rb.win;
    var D = decodeDaily(daily);
    /* 逐日檢查的回落積木：[組序號, 門檻] */
    var dailyTrails = [];
    spec.groups.forEach(function (g, gi) { if (dailyCapable(g)) g.conds.forEach(function (c) { if (c.t === "trail") dailyTrails.push([gi, c.p / 100]); }); });
    var hasDaily = !!D;
    /* 只有含「自高點回落」積木時才需要逐日追蹤高點（其他積木不用，省下逐日掃描的時間） */
    var needDaily = hasDaily && spec.groups.some(function (g) { return g.conds.some(function (c) { return c.t === "trail"; }); });
    var months = [], trades = [], pos = null, lastSell = null;
    for (var i = start; i < rows.length; i++) {
      var cur = stateAt(rows, i, n), prev = prevStateAt(rows, i, n);
      var buySig = signalAt(rows, i, rule, n, "buy");
      var mirrorSig = signalAt(rows, i, rule, n, "mirror");
      var action = null, reason = null, sold = null, rebuy = null, ev = null, sellGroups = null;
      var flat = evalGroups(spec, rows, i, rule, n, null, hasDaily);   /* 與持倉無關的條件是否成立（圖上空心標記用） */
      var condSig = flat.reason;
      if (pos) {
        if (needDaily) {
          /* 逐日：從上一個觀察日的隔天掃到本月觀察日，更新最高點；逐日回落積木成立就在當天賣出 */
          var kObs = D.index[rows[i].d];
          if (kObs === undefined) kObs = D.tr.length - 1;
          for (var k = pos.scan + 1; k <= kObs; k++) {
            pos.peak = Math.max(pos.peak, D.tr[k]);
            var ddd = D.tr[k] / pos.peak - 1;
            var hitG = dailyTrails.filter(function (x) { return ddd <= -x[1]; });
            if (hitG.length) { sold = { k: k, reason: "自高點回落 " + (-ddd * 100).toFixed(1) + "%", groups: hitG.map(function (x) { return x[0]; }) }; break; }
          }
          pos.scan = kObs;
        } else {
          pos.peak = Math.max(pos.peak, rows[i].tr);
        }
        if (sold) {
          trades.push(trade(rows, pos, i, false, sold.reason, D, sold.k)); pos = null; action = "sell"; reason = sold.reason;
          sellGroups = sold.groups.filter(function (x, j, a) { return a.indexOf(x) === j; });
        } else {
          ev = evalGroups(spec, rows, i, rule, n, pos, hasDaily);
          if (ev.hits.length) { reason = ev.reason; sellGroups = ev.hits; trades.push(trade(rows, pos, i, false, reason, D, null)); pos = null; action = "sell"; }
        }
        if (action === "sell") lastSell = trades[trades.length - 1];
      } else if (buySig || (rebuy = rebuyCheck(rows, i, rb, lastSell, win))) {
        if (!buySig) reason = rebuy;
        lastSell = null;
        var k0 = D ? D.index[rows[i].d] : undefined;
        pos = { i: i, k: k0 === undefined ? -1 : k0, scan: k0 === undefined ? -1 : k0, peak: rows[i].tr }; action = "buy";
      }
      var last = action === "sell" ? trades[trades.length - 1] : null;
      months.push({ i: i, m: rows[i].m, close: rows[i].close, cur: cur, prev: prev,
        pc: i - n >= 0 ? rows[i].close / rows[i - n].close - 1 : null,
        buySig: buySig, rebuy: !!rebuy && !buySig, sellSig: action === "sell" || !!condSig, condReason: condSig, mirrorSig: mirrorSig,
        action: action, reason: reason, holding: !!pos || action === "sell",
        exitDate: last ? last.exitDate : null, exitPx: last ? last.exitPx : null, exitTr: last ? last.exitTr : null,
        exitFrac: last ? last.exitFrac : null,
        /* 依條件組：groupHits＝本月成立的組（持有中以持倉判斷，含逐日回落；空手只看與持倉無關的條件）、gs＝各組與各條件是否成立 */
        groupHits: sellGroups || flat.hits, sellGroups: sellGroups, gs: (ev || flat).gs });
    }
    if (pos) trades.push(trade(rows, pos, rows.length - 1, true, "持有中", D, null));
    return { months: months, trades: trades, stats: stats(rows, start, trades, months), spec: spec };
  }

  /* ================= 組合績效（全部個股 × 兩段期間）=================
   * stocks＝[{rows, start, daily}]；mkt＝{觀察日: 0050 含息指數}；cut＝第二段的截止月（例 "2022-09"）
   * 每檔：比一直持有（年化）＝(策略對數成長 − 一直持有對數成長) ÷ 年數；空手轉 0050 時策略成長另加空手期間 0050 的對數成長
   * 回傳各段 { etf, cash（皆為各檔平均的年化對數值）, exp 在場率, trades, sells, win, n }、score＝兩段 etf 平均、valid＝全期賣出 ≥ minSells */
  function perfAll(stocks, mkt, rule, spec, cut, minSells) {
    var out = {};
    var prep = stocks._perfPrep && stocks._perfPrep.cut === cut ? stocks._perfPrep : null;
    if (!prep) {
      prep = { cut: cut, list: stocks.map(function (s) {
        var c = -1; for (var i = 0; i < s.rows.length; i++) if (s.rows[i].m <= cut) c = i;
        return { s: s, full: s.rows, part: c >= s.start + 12 ? s.rows.slice(0, c + 1) : null };
      }) };
      Object.defineProperty(stocks, "_perfPrep", { value: prep, enumerable: false, configurable: true, writable: true });
    }
    ["full", "part"].forEach(function (per) {
      var sE = 0, sC = 0, sX = 0, n = 0, tr = 0, sells = 0, wins = 0;
      prep.list.forEach(function (pp) {
        var rows = pp[per]; if (!rows) return;
        var st = pp.s.start, L = rows.length, span = L - 1 - st; if (span < 12) return;
        var res = run(rows, st, rule, 3, spec, pp.s.daily);
        var yrs = span / 12, gH = Math.log(rows[L - 1].tr / rows[st].tr), gA = 0, held = 0, gI = 0, prev = st;
        res.trades.forEach(function (t) {
          gA += Math.log(1 + t.ret); held += t.exit - t.entry;
          if (mkt && t.entry > prev) gI += Math.log(mkt[rows[t.entry].d] / mkt[rows[prev].d]);
          prev = t.exit;
          if (!t.open) { sells++; if (t.ret > 0) wins++; }
        });
        if (mkt && L - 1 > prev) gI += Math.log(mkt[rows[L - 1].d] / mkt[rows[prev].d]);
        sE += (gA + gI - gH) / yrs; sC += (gA - gH) / yrs; sX += held / span; n++; tr += res.trades.length;
      });
      out[per] = { etf: sE / n, cash: sC / n, exp: sX / n, trades: tr, sells: sells, win: sells ? wins / sells : null, n: n };
    });
    out.score = (out.full.etf + out.part.etf) / 2;
    out.valid = out.full.sells >= (minSells === undefined ? 20 : minSells);
    return out;
  }

  /* 一筆交易；kExit 為日資料索引（盤中停損日），null 表示觀察日成交 */
  function trade(rows, pos, b, open, reason, D, kExit) {
    var a = pos.i, day = kExit !== null && kExit !== undefined;
    var exitTr = day ? D.tr[kExit] : rows[b].tr, exitPx = day ? D.c[kExit] : rows[b].close;
    var exitDate = day ? D.date[kExit] : rows[b].d;
    var frac = 1;
    /* 盤中停損在圖上的位置：介於上一個觀察日與本月觀察日之間，依交易日比例 */
    if (day) { var kA = D.index[rows[b - 1].d], kB = D.index[rows[b].d]; frac = kA === undefined || kB === undefined || kB === kA ? 1 : (kExit - kA) / (kB - kA); }
    /* 持有期間最高點（有日資料用每日，否則用觀察日）與賣出時的回落 */
    var pkTr = rows[a].tr, pkPx = rows[a].close;
    if (D && pos.k >= 0) {
      var kEnd = day ? kExit : D.index[rows[b].d];
      if (kEnd === undefined) kEnd = D.tr.length - 1;
      for (var k = pos.k; k <= kEnd; k++) { pkTr = Math.max(pkTr, D.tr[k]); pkPx = Math.max(pkPx, D.c[k]); }
    } else {
      for (var j = a; j <= b; j++) { pkTr = Math.max(pkTr, rows[j].tr); pkPx = Math.max(pkPx, rows[j].close); }
    }
    return { entry: a, exit: b, entryM: rows[a].m, exitM: rows[b].m, exitDate: exitDate, exitFrac: frac, intramonth: day,
      entryPx: rows[a].close, exitPx: exitPx, exitTr: exitTr,
      months: b - a, priceRet: exitPx / rows[a].close - 1, ret: exitTr / rows[a].tr - 1, open: open, reason: reason,
      ddTr: exitTr / pkTr - 1, ddPx: exitPx / pkPx - 1,
      after6: !open && b + 6 < rows.length ? rows[b + 6].tr / exitTr - 1 : null,
      after12: !open && b + 12 < rows.length ? rows[b + 12].tr / exitTr - 1 : null };
  }

  function stats(rows, start, trades, months) {
    var closed = trades.filter(function (t) { return !t.open; });
    var comp = trades.reduce(function (a, t) { return a * (1 + t.ret); }, 1) - 1;
    var held = months.filter(function (m) { return m.holding && m.action !== "sell"; }).length;
    /* 策略淨值的最大回落（觀察日；盤中停損以賣出價計；空手時淨值不變） */
    var nav = 1, peak = 1, mdd = 0, ref = null;
    for (var k = 0; k < months.length; k++) {
      var m = months[k], i = m.i;
      if (ref !== null) { nav *= (m.action === "sell" ? m.exitTr : rows[i].tr) / ref; ref = rows[i].tr; }
      if (m.action === "buy") ref = rows[i].tr;
      if (m.action === "sell") ref = null;
      peak = Math.max(peak, nav); mdd = Math.min(mdd, nav / peak - 1);
    }
    return {
      trades: trades.length, closed: closed.length,
      win: closed.length ? closed.filter(function (t) { return t.ret > 0; }).length / closed.length : null,
      avg: trades.length ? trades.reduce(function (a, t) { return a + t.ret; }, 0) / trades.length : null,
      total: trades.length ? comp : 0,
      hold: rows[rows.length - 1].tr / rows[start].tr - 1,
      exposure: held / months.length, mdd: mdd
    };
  }

  var api = { BUY: BUY, RULES: RULES, EPSK: EPSK, EXITS: EXITS, REVN: REVN, REVY: REVY, REVDEEP: REVDEEP, REBUYWIN: REBUYWIN, TRAIL: TRAIL, PTH: PTH,
    BLOCKS: BLOCKS, REBUYS: REBUYS, PRESETS: PRESETS, BEST: BEST, normSpec: normSpec, specName: specName, perfAll: perfAll, condFlat: condFlat, OPSYM: OPSYM, shortCond: shortCond, describeCond: describeCond, describeGroup: describeGroup, describeRebuy: describeRebuy,
    stateAt: stateAt, prevStateAt: prevStateAt, signalAt: signalAt, priceDir: priceDir, revState: revState, revBad: revBad, run: run, decodeDaily: decodeDaily };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Trades = api;
})(this);
