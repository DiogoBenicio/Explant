// Verifica enviarPedido/onSimulate com fetch falso. Uso: node explant-web/tests/envio.test.js
const fs = require("fs"), vm = require("vm"), path = require("path"), assert = require("assert");
const src = fs.readFileSync(path.join(__dirname, "..", "app.js"), "utf8");
const els = {};
const el = (id) => els[id] || (els[id] = { id, textContent: "", innerHTML: "", hidden: false, disabled: false, className: "", classList: { add() {} }, value: "", addEventListener() {} });
let calls, respostas, status;
const ctx = {
  console: { log() {}, error() {} }, JSON, Math, Number, Array, Object, Promise, Error, AbortController,
  document: { getElementById: el, addEventListener() {}, querySelectorAll: () => [], createElement: () => el("x") },
  window: { AudioContext: function () { return { createOscillator: () => ({ connect() {}, start() {}, stop() {}, frequency: { setValueAtTime() {} }, type: "", }), createGain: () => ({ connect() {}, gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {}, value: 0 } }), destination: {}, currentTime: 0, state: "running", resume() {} }; } }, localStorage: { getItem: () => null, setItem() {} },
  setTimeout: (f) => setTimeout(f, 0), clearTimeout,  // atrasos zerados
  fetch: async (url, opt) => { calls.push({ url, opt }); const r = respostas.shift(); if (r instanceof Error) throw r; return r; },
};
vm.createContext(ctx); vm.runInContext(src + "\nthis.__t={enviarPedido,APP_CONFIG,onSimulate};", ctx);
const { enviarPedido, APP_CONFIG } = ctx.__t;
const resp = (st, body, h = {}) => ({ ok: st < 400, status: st, statusText: "", url: "", headers: { get: (k) => h[k] ?? null, entries: () => Object.entries(h) }, text: async () => JSON.stringify(body), json: async () => body });
(async () => {
  assert.strictEqual(APP_CONFIG.apiBaseUrl, "/api/simulations"); assert.strictEqual(APP_CONFIG.requestTimeoutMs, 15000);
  // 503 temporário
  calls = []; respostas = [resp(503, {}), resp(202, { id: "abc" })];
  assert.deepStrictEqual(await enviarPedido({}), { id: "abc" }); assert.strictEqual(calls.length, 2);
  // 400: sem nova tentativa, mensagem do corpo
  calls = []; respostas = [resp(400, { error: "Região 99 não existe" })];
  await enviarPedido({}).then(() => assert.fail(), (e) => { assert.strictEqual(e.message, "Região 99 não existe"); assert.ok(e.validacao); });
  assert.strictEqual(calls.length, 1);
  // 503 esgotado: 4 chamadas, sem validação
  calls = []; respostas = [1, 2, 3, 4].map(() => resp(503, {}));
  await enviarPedido({}).then(() => assert.fail(), (e) => assert.ok(!e.validacao)); assert.strictEqual(calls.length, 4);
  // Timeout: AbortError na 1a, sucesso na 2a
  calls = []; const ab = new Error("abort"); ab.name = "AbortError"; respostas = [ab, resp(202, { id: "z" })];
  assert.deepStrictEqual(await enviarPedido({}), { id: "z" }); assert.strictEqual(calls.length, 2);
  // onSimulate com 400: status de erro, sem selo de demonstração, botão reabilitado
  el("simulateBtn"); el("demoBadge").hidden = false; calls = []; respostas = [resp(400, { error: "Parâmetro inválido" })];
  ctx.validateInputs = () => ({ regiao: 1, dt_i: "a", dt_f: "b", daily: true, agua: "FC", crop: "milho" });
  vm.runInContext("validateInputs=this.validateInputs", ctx);
  vm.runInContext("playError=playBeep=function(){}", ctx);
  await ctx.__t.onSimulate();
  assert.strictEqual(el("status").textContent, "Parâmetro inválido"); assert.strictEqual(el("demoBadge").hidden, true);
  assert.strictEqual(el("simulateBtn").disabled, false); assert.strictEqual(calls.length, 1);
  console.log("OK");
})().catch((e) => { console.error(e); process.exit(1); });
