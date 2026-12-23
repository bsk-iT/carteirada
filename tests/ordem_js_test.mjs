// A ordenação das tabelas lê o valor do texto da célula: node tests/ordem_js_test.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const window = {};
vm.runInNewContext(fs.readFileSync(new URL("../static/graficos.js", import.meta.url), "utf8"), { window, document: { addEventListener() {} } });
const { numero, valor, aplicar } = window.Ordem;

const casos = {
  "R$ 1.234,56": 1234.56, "R$ -98,70": -98.7, "− R$ 10,00": -10, "+1,25%": 1.25, "-10,50%": -10.5, "7": 7, "1.000": 1000, "0,8700": 0.87,
  "R$ 1,5 mil": 1500, "3 bi": 3e9, "2/2": 1, "1/2": 0.5, "0/0": 0, "15/03/2024": 20240315, "15/03/24": 20240315, "16/03/2024 *": 20240316,
  "jan/2025": 202500, "dez/25": 202511, "—": null, "": null,
};
for (const [texto, valor] of Object.entries(casos)) assert.equal(numero(texto), valor, texto);
for (const texto of ["AAAA11", "07 · 03", "informar", "11.222.333/0001-81"]) assert.ok(Number.isNaN(numero(texto)), texto);

// data-v é número do JavaScript, não texto brasileiro
for (const [v, esperado] of [["1.125", 1.125], ["-1234.5", -1234.5], ["1e-7", 1e-7], ["0", 0], ["", null], ["null", null]]) assert.equal(valor({ dataset: { v } }), esperado, v);

// valor ausente fica no fim nos dois sentidos
const lista = [{ v: null }, { v: 2 }, { v: 3 }, { v: 1 }];
assert.equal(aplicar(lista, { k: "v", dir: -1 }).map((x) => x.v).join(), "3,2,1,");
assert.equal(aplicar(lista, { k: "v", dir: 1 }).map((x) => x.v).join(), "1,2,3,");
console.log("ordem ok");
