/* Simulação de R$ 1.000 das fichas (static/ficha.js): trecho comum entre as séries e moeda. Rode com: node tests/ficha_js_test.mjs */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

globalThis.window = {};
(0, eval)(readFileSync(new URL("../static/ficha.js", import.meta.url), "utf8"));
const { simulacao } = window.Ficha;
const serie = (pares, extra = {}) => ({ t: pares.map(([d]) => d), v: pares.map(([, v]) => v), ...extra });

const rent = serie([["2026-01-01", 1], ["2026-06-01", 1.1], ["2026-12-22", 1.2]]), cota = serie([["2026-01-02", 100], ["2026-06-01", 105], ["2026-12-21", 90]]);
const a = simulacao(["2025-12-01", "2026-12-22"], [rent, cota]);
assert.deepEqual([a.de, a.fim], ["2026-01-02", "2026-12-21"], "só o trecho que as duas cobrem");
assert.deepEqual(a.finais.map(([, v]) => Math.round(v)), [1100, 900], "último valor até cada ponta");
assert.equal(simulacao(["2024-01-01", "2026-12-22"], [serie([["2024-01-01", 1], ["2024-02-01", 2]]), serie([["2025-01-02", 1], ["2025-02-01", 2]])]), null, "séries sem trecho comum");
assert.equal(simulacao(["2026-01-01", "2026-12-22"], [{ ...rent, estrangeira: true }]), null, "dólar não vira real");
assert.equal(simulacao(["2026-01-01", "2026-12-22"], [undefined]), null, "sem série");
assert.equal(simulacao(["2026-01-01", "2026-12-22"], [undefined, cota]).finais.length, 1, "papel sem rentabilidade mostra só a cotação");
console.log("ficha.js OK");
