/*
 * 偵測最新觀察月的 B4 買進訊號（C：4月±8%・EPS2份・排除近2季衰退；與分析專案 accum.js 相同）
 * 用法：node detect_b4.js output/trades_data.json  → stdout 輸出 JSON
 *   { month, updated, amt, events: [{id, name, date, close, first, k}], sig: {id: [訊號月份 "YYYY-MM"...]} }
 *   first＝上個月沒有訊號（連續訊號的第一個月）；k＝連續第幾個月（往前數到沒有訊號為止，可早於回測起點）
 *   sig＝每檔最近 72 個觀察月中有訊號的月份（網頁走勢圖標示用）
 */
var A = require("./accum.js"), B = require("./buys.js");
var D = require(require("path").resolve(process.argv[2]));
var on = function (rows, i) { return i >= 0 && B.signal(rows, i, A.P4.rule, A.P4.p); };
var latest = D.stocks.reduce(function (a, s) { var m = s.rows[s.rows.length - 1].m; return m > a ? m : a; }, "");
var out = { month: latest, updated: D.updated, amt: A.AMT, events: [], sig: {} };
D.stocks.forEach(function (s) {
  var rows = s.rows, E = rows.length - 1;
  out.sig[s.id] = [];
  for (var i = Math.max(0, E - 71); i <= E; i++) if (on(rows, i)) out.sig[s.id].push(rows[i].m);
  if (rows[E].m !== latest || !on(rows, E)) return;   // 該檔最新觀察月還沒有資料（停牌等）或沒有訊號
  var k = 1; while (on(rows, E - k)) k++;
  out.events.push({ id: s.id, name: s.name, date: rows[E].d, close: rows[E].close, first: k === 1, k: k });
});
process.stdout.write(JSON.stringify(out));
