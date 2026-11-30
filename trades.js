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
 * 賣出規則（exit）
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

  /* 與持倉無關的賣出條件（觀察日判斷）：不管有沒有持股都可以判斷，用來在圖上標記 */
  function exitCondition(rows, i, rule, exit, n) {
    var r = rows[i];
    var mirror = signalAt(rows, i, rule, n, "mirror") ? "反邏輯訊號" : null;
    switch (exit) {
      case "mirror": case "mirror_trail": return mirror;
      case "dec2": return r.yoyS && r.yoyS.slice(0, 2) === "DD" ? "EPS 連兩季低於去年同季" : null;
      case "rev3":
        return revBad(r) ? "營收近 3 月年增連 " + REVN + " 個月 < " + (REVY * 100) + "%（最新 " + (r.rev3[0] * 100).toFixed(1) + "%）" : null;
      case "rev3dn":
        if (i < 2 || !revBad(r)) return null;
        var dn2 = rows[i].close < rows[i - 1].close && rows[i - 1].close < rows[i - 2].close;
        var drop2 = rows[i].close / rows[i - 2].close - 1;
        return dn2 && drop2 < -0.10
          ? "營收近 3 月年增連 " + REVN + " 個月 < " + (REVY * 100) + "%，股價連 2 個月下跌 " + (drop2 * 100).toFixed(1) + "%" : null;
      case "mirror_rev3d":
        return mirror && revBad(r) && r.rev3[0] < REVDEEP ? "反邏輯訊號，且營收近 3 月年增連 " + REVN + " 個月 < " + (REVY * 100) + "%、最新 " + (r.rev3[0] * 100).toFixed(1) + "%（< " + (REVDEEP * 100) + "%）" : null;
      case "mirror_rev3": case "mirror_rev3_rp": case "mirror_rev3_rr":
        return mirror && revBad(r) ? "反邏輯訊號，且營收近 3 月年增連 " + REVN + " 個月 < " + (REVY * 100) + "%（最新 " + (r.rev3[0] * 100).toFixed(1) + "%）" : null;
      case "dec2p3":
        if (i < 3) return null;
        var down3 = rows[i].close < rows[i - 1].close && rows[i - 1].close < rows[i - 2].close && rows[i - 2].close < rows[i - 3].close;
        return down3 && r.yoyS && r.yoyS.slice(0, 2) === "DD" ? "EPS 連兩季衰退且股價連 3 個月下跌" : null;
    }
    return null;   /* hold12、trail30 需要持倉資訊，空手時沒有定義 */
  }

  /* 賣飛回補：本策略賣出後（last＝最近一次賣出的 trade），空手時的買回條件 */
  function rebuyReason(rows, i, exit, last, win) {
    if (!last) return null;
    if (i - last.exit > win) return null;   /* 回補期限：賣出後超過 win 個月就不再回補 */
    var r = rows[i];
    if (exit === "mirror_rev3_rp" && r.tr > last.exitTr)
      return "賣飛回補：含息股價比 " + last.exitDate + " 賣出時高 " + ((r.tr / last.exitTr - 1) * 100).toFixed(1) + "%";
    if (exit === "mirror_rev3_rr" && revState(r) === "U")
      return "賣飛回補：營收回升（近 3 月年增連 " + REVN + " 個月 > " + (-REVY * 100) + "%，最新 " + (r.rev3[0] * 100).toFixed(1) + "%）";
    return null;
  }

  function monthEndReason(rows, i, rule, exit, pos, n, dailyTrail) {
    var dd = rows[i].tr / pos.peak - 1;
    var trail = !dailyTrail && dd <= -TRAIL ? "自高點回落 " + (-dd * 100).toFixed(1) + "%" : null;
    var cond = exitCondition(rows, i, rule, exit, n);
    switch (exit) {
      case "mirror": case "dec2": case "dec2p3": case "rev3": case "rev3dn": case "mirror_rev3": case "mirror_rev3d": case "mirror_rev3_rp": case "mirror_rev3_rr": return cond;
      case "mirror_trail": return cond || trail;
      case "hold12": return i - pos.i >= HOLD ? "持有滿 12 個月" : null;
      case "trail30": return trail;
    }
    return null;
  }

  function run(rows, start, rule, n, exit, daily, opt) {
    var win = exit === "mirror_rev3_rr" ? (opt && opt.rebuyWin !== undefined ? opt.rebuyWin : REBUYWIN) : Infinity;
    n = n || 3; exit = exit || "mirror";
    var D = decodeDaily(daily);
    var dailyTrail = !!D && (exit === "trail30" || exit === "mirror_trail");
    var months = [], trades = [], pos = null, lastSell = null;
    for (var i = start; i < rows.length; i++) {
      var cur = stateAt(rows, i, n), prev = prevStateAt(rows, i, n);
      var buySig = signalAt(rows, i, rule, n, "buy");
      var mirrorSig = signalAt(rows, i, rule, n, "mirror");
      var action = null, reason = null, sold = null, rebuy = null;
      var condSig = exitCondition(rows, i, rule, exit, n);   /* 符合賣出條件（不論持倉） */
      if (pos) {
        if (dailyTrail) {
          /* 逐日檢查：從上一個觀察日的隔天掃到本月觀察日；更新最高點，收盤自高點回落 ≥ 30% 就在當天賣出 */
          var kObs = D.index[rows[i].d];
          if (kObs === undefined) kObs = D.tr.length - 1;
          for (var k = pos.scan + 1; k <= kObs; k++) {
            pos.peak = Math.max(pos.peak, D.tr[k]);
            var ddd = D.tr[k] / pos.peak - 1;
            if (ddd <= -TRAIL) { sold = { k: k, reason: "自高點回落 " + (-ddd * 100).toFixed(1) + "%" }; break; }
          }
          pos.scan = kObs;
        } else {
          pos.peak = Math.max(pos.peak, rows[i].tr);
        }
        if (sold) {
          trades.push(trade(rows, pos, i, false, sold.reason, D, sold.k)); pos = null; action = "sell"; reason = sold.reason;
        } else {
          reason = monthEndReason(rows, i, rule, exit, pos, n, dailyTrail);
          if (reason) { trades.push(trade(rows, pos, i, false, reason, D, null)); pos = null; action = "sell"; }
        }
        if (action === "sell") lastSell = trades[trades.length - 1];
      } else if (buySig || (rebuy = rebuyReason(rows, i, exit, lastSell, win))) {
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
        exitFrac: last ? last.exitFrac : null });
    }
    if (pos) trades.push(trade(rows, pos, rows.length - 1, true, "持有中", D, null));
    return { months: months, trades: trades, stats: stats(rows, start, trades, months) };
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

  var api = { BUY: BUY, RULES: RULES, EPSK: EPSK, EXITS: EXITS, REVN: REVN, REVY: REVY, REVDEEP: REVDEEP, REBUYWIN: REBUYWIN, TRAIL: TRAIL, PTH: PTH, stateAt: stateAt, prevStateAt: prevStateAt, signalAt: signalAt, priceDir: priceDir, revState: revState, revBad: revBad, run: run, decodeDaily: decodeDaily };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Trades = api;
})(this);
