// Verifica acompanhar() com EventSource e temporizadores falsos. Uso: node explant-web/tests/acompanhar.test.js
const fs = require("fs"), vm = require("vm"), path = require("path"), assert = require("assert");
const src = fs.readFileSync(path.join(__dirname, "..", "app.js"), "utf8");
const els = {};
const el = (id) => els[id] || (els[id] = { id, textContent: "", className: "", classList: { add() {} } });
let timers, now, fontes, textos;
class ES {
  constructor(url) { this.url = url; this.readyState = 0; this.l = {}; this.fechado = false; fontes.push(this); }
  addEventListener(t, f) { this.l[t] = f; }
  close() { this.readyState = 2; this.fechado = true; }
  emite(t, d) { this.l[t]({ data: JSON.stringify(d) }); }
}
const ctx = {
  console: { log() {}, error() {} }, JSON, Math, Number, Array, Object, Promise, Error, encodeURIComponent,
  document: { getElementById: el, addEventListener() {}, querySelectorAll: () => [], createElement: () => el("x") },
  window: {}, localStorage: { getItem: () => null, setItem() {} }, EventSource: ES,
  setTimeout: (f, ms) => { const t = { f, at: now + ms, on: true }; timers.push(t); return t; },
  clearTimeout: (t) => { if (t) t.on = false; },
};
vm.createContext(ctx); vm.runInContext(src + "\nthis.__t={acompanhar};", ctx);
const avanca = (ms) => { now += ms; timers.filter((t) => t.on && t.at <= now).forEach((t) => { t.on = false; t.f(); }); };
const novo = () => { timers = []; now = 0; fontes = []; els.status = undefined; };
const pend = (p) => { let r; p.then((v) => (r = { v }), (e) => (r = { e })); return () => r; };
const tick = () => new Promise((r) => setImmediate(r));
(async () => {
  // Etapas visíveis + monotônico + conclusão
  novo(); let p = ctx.__t.acompanhar("abc"); let r = pend(p);
  assert.strictEqual(fontes[0].url, "/api/simulations/abc/events"); assert.strictEqual(el("status").textContent, "Na fila...");
  fontes[0].emite("status", { status: "clima_solicitado" }); assert.strictEqual(el("status").textContent, "Buscando clima...");
  fontes[0].emite("status", { status: "simulando" }); assert.strictEqual(el("status").textContent, "Simulando...");
  fontes[0].emite("status", { status: "clima_solicitado" }); fontes[0].emite("status", { status: "concluida" });
  assert.strictEqual(el("status").textContent, "Simulando...");
  const corpo = { solo: { prod: 1 }, crescimento: [{ alt_cm: 1 }] };
  fontes[0].emite("completed", corpo); await tick();
  assert.deepStrictEqual(r().v, corpo); assert.ok(fontes[0].fechado);
  // Conexão cai e o navegador reconecta (CONNECTING): nada reaberto, sem regressão
  novo(); p = ctx.__t.acompanhar("x"); r = pend(p);
  fontes[0].emite("status", { status: "simulando" }); fontes[0].readyState = 0; fontes[0].onerror();
  avanca(5000); assert.strictEqual(fontes.length, 1); assert.strictEqual(el("status").textContent, "Simulando...");
  fontes[0].emite("status", { status: "recebida" }); assert.strictEqual(el("status").textContent, "Simulando...");
  fontes[0].emite("completed", corpo); await tick(); assert.ok(r().v);
  // Recusada (CLOSED): reabre a cada 3 s, sem novo POST (só EventSource), até o evento final
  novo(); p = ctx.__t.acompanhar("x"); r = pend(p);
  fontes[0].readyState = 2; fontes[0].onerror(); avanca(2999); assert.strictEqual(fontes.length, 1);
  avanca(1); assert.strictEqual(fontes.length, 2);
  fontes[1].readyState = 2; fontes[1].onerror(); avanca(3000); assert.strictEqual(fontes.length, 3);
  fontes[2].emite("completed", corpo); await tick(); assert.ok(r().v); assert.ok(fontes[2].fechado);
  // Espera longa: sem eventos finais, nada reenviado e nada encerrado antes de 200 s
  novo(); p = ctx.__t.acompanhar("x"); r = pend(p); avanca(199000); await tick();
  assert.strictEqual(r(), undefined); assert.strictEqual(fontes.length, 1);
  // Sem resposta em 200 s
  avanca(1000); await tick(); assert.strictEqual(r().e.motivo, "tempo_esgotado"); assert.ok(fontes[0].fechado);
  // Reabertura não passa do limite
  novo(); p = ctx.__t.acompanhar("x"); r = pend(p);
  for (let i = 0; i < 80; i++) { const f = fontes[fontes.length - 1]; if (!f.fechado) { f.readyState = 2; f.onerror(); } avanca(3000); }
  await tick(); assert.strictEqual(r().e.motivo, "tempo_esgotado"); const n = fontes.length; avanca(10000); assert.strictEqual(fontes.length, n);
  // failed: rejeita com motivo/error e fecha
  novo(); p = ctx.__t.acompanhar("x"); r = pend(p);
  fontes[0].emite("failed", { error: "Região inválida", motivo: "parametros_invalidos" }); await tick();
  assert.strictEqual(r().e.motivo, "parametros_invalidos"); assert.strictEqual(r().e.error, "Região inválida"); assert.ok(fontes[0].fechado);
  novo(); p = ctx.__t.acompanhar("x"); r = pend(p);
  fontes[0].emite("failed", { error: "clima_indisponivel", motivo: "clima_indisponivel", datas_ausentes: ["2020-01-01"] }); await tick();
  assert.deepStrictEqual(r().e.datas_ausentes, ["2020-01-01"]);
  console.log("OK");
})().catch((e) => { console.error(e); process.exit(1); });
