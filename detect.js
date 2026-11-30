/*
 * 偵測最新觀察月的實際買賣動作（策略 C ＋ 營收衰退＋連2跌逾10%）
 * 用法：node detect.js output/trades_data.json  → stdout 輸出 JSON
 *   { month, updated, events: [{id, name, action, date, close, reason}], holding: [id...] }
 */
var T = require("./trades.js");
var D = require(require("path").resolve(process.argv[2]));
var RULE = "C", EXIT = "rev3dn";
var latest = D.stocks.reduce(function (a, s) { var m = s.rows[s.rows.length - 1].m; return m > a ? m : a; }, "");
var out = { month: latest, updated: D.updated, rule: RULE, exit: EXIT, events: [], holding: [] };
D.stocks.forEach(function (s) {
  var r = T.run(s.rows, s.start, RULE, 3, EXIT, s.daily), m = r.months[r.months.length - 1];
  if (m.m !== latest) return;   // 該檔最新觀察月還沒有資料（停牌等）
  if (m.action) out.events.push({ id: s.id, name: s.name, action: m.action, date: m.action === "sell" ? m.exitDate : s.rows[m.i].d,
    close: m.action === "sell" ? m.exitPx : m.close, reason: m.reason || "" });
  if (m.holding && m.action !== "sell") out.holding.push(s.id);
});
process.stdout.write(JSON.stringify(out));
