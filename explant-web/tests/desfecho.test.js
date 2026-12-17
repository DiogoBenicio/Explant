// onSimulate com acompanhar real, EventSource/fetch/temporizadores falsos. Uso: node explant-web/tests/desfecho.test.js
const fs = require("fs"), vm = require("vm"), path = require("path"), assert = require("assert");
const src = fs.readFileSync(path.join(__dirname, "..", "app.js"), "utf8");
const els = {};
const el = (id) => els[id] || (els[id] = { id, textContent: "", innerHTML: "", hidden: false, disabled: false, className: "", classList: { add(c) { this.o.className += " " + c; }, o: null }, value: "", addEventListener() {} });
let timers, now, fontes, saves;
class ES {
  constructor(url) { this.url = url; this.readyState = 0; this.l = {}; fontes.push(this); }
  addEventListener(t, f) { this.l[t] = f; }
  close() { this.readyState = 2; }
  emite(t, d) { this.l[t]({ data: JSON.stringify(d) }); }
}
const ctx = {
  console: { log() {}, error() {} }, JSON, Math, Number, Array, Object, Promise, Error, AbortController, encodeURIComponent,
  document: { getElementById: (i) => { const e = el(i); e.classList.o = e; return e; }, addEventListener() {}, querySelectorAll: () => [], createElement: () => el("x") },
  window: {}, localStorage: { getItem: () => null, setItem() { saves++; } }, EventSource: ES,
  setTimeout: (f, ms) => { const t = { f, at: now + ms, on: true }; timers.push(t); return t; },
  clearTimeout: (t) => { if (t) t.on = false; },
  fetch: async () => ({ ok: true, status: 202, headers: { get: () => null, entries: () => [] }, text: async () => '{"id":"i1"}', json: async () => ({ id: "i1" }) }),
};
vm.createContext(ctx); vm.runInContext(src + "\nthis.__t={onSimulate};", ctx);
vm.runInContext("playError=playBeep=playChord=renderChart=function(){}; validateInputs=()=>({regiao:1,dt_i:'a',dt_f:'b',daily:true,agua:'FC',crop:'milho'});", ctx);
const tick = () => new Promise((r) => setImmediate(r));
const rodar = async (evento) => {
  timers = []; now = 0; fontes = []; saves = 0; el("demoBadge").hidden = false; el("status").className = "status";
  const p = ctx.__t.onSimulate(); await tick(); await tick();
  assert.strictEqual(el("simulateBtn").disabled, true);
  if (evento) fontes[0].emite(...evento); else { now = 200000; timers.filter((t) => t.on && t.at <= now).forEach((t) => t.f()); }
  await p; assert.strictEqual(el("simulateBtn").disabled, false);
};
(async () => {
  await rodar(["failed", { error: "Região inválida", motivo: "parametros_invalidos" }]);
  assert.strictEqual(el("status").textContent, "Região inválida"); assert.ok(el("status").className.includes("error"));
  assert.strictEqual(el("demoBadge").hidden, true); assert.strictEqual(saves, 0);
  await rodar(["failed", { error: "clima_indisponivel", motivo: "clima_indisponivel", datas_ausentes: ["d"] }]);
  assert.ok(el("status").textContent.startsWith("Dados climáticos indisponíveis para esse período. Usando dados simulados."));
  assert.ok(el("status").className.includes("warn")); assert.strictEqual(el("demoBadge").hidden, false); assert.strictEqual(saves, 0);
  await rodar(["failed", { error: "x", motivo: "algo_novo" }]);
  assert.ok(el("status").textContent.startsWith("Erro no servidor. Tente novamente. Usando dados simulados."));
  await rodar(null);
  assert.ok(el("status").textContent.startsWith("A simulação demorou demais. Tente novamente. Usando dados simulados."));
  await rodar(["completed", { solo: { efic: 2.5, stress: 10, prod: 8.5 }, crescimento: [{ alt_cm: 1, bio_ton: 1 }] }]);
  assert.strictEqual(el("demoBadge").hidden, true); assert.ok(!el("status").textContent.includes("simulados")); assert.ok(saves > 0);
  console.log("OK");
})().catch((e) => { console.error(e); process.exit(1); });
