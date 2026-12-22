// Harness Node: window.FiiRendimentos.montar com DOM falso mínimo (sem jsdom).
import { readFileSync } from "node:fs";
import vm from "node:vm";

const codigo = readFileSync(new URL("../static/fii_rendimentos.js", import.meta.url), "utf8");
const payload = {
  ok: true, ticker: "HGLG11", isin: "BRHGLGCTF004",
  classe: { classe: "fii", subtipo: "FII", nome: '<script>alert(1)</script>', fonte: "CVM (cache)", identificada: true },
  classe_eventos: { nota: "Eventos da classe negociada neste ticker." },
  vp_atual: { valor: 165.02, competencia: "2026-10" },
  dy_patrimonial_12m_pct: 8.01, dy_patrimonial_ano_pct: 6.76, ano_referencia_patrimonial: 2026,
  meses_apurados_12m: 12, meses_apurados_ano: 10, ano_patrimonial_parcial: true,
  valor_12m_ajustado: 13.55, janela_12m: { de: "2025-12-01", ate: "2026-12-01" }, dy_preco_12m_pct: 9.4,
  ultimo_rendimento: { tipo: "rendimento", data_com: "2026-11-30", data_ex: "2026-12-01", pagamento: "2026-12-14", valor_ajustado: 1.17, valor_nominal: 1.17, fator_futuro: 1, fonte: "Fundamentus" },
  proximo_pagamento: null, agenda: [],
  frequencia: { pagamentos_12m: 12, meses_ex_5a: [0, 0, 0, 0, 0, 5, 0, 0, 0, 0, 0, 0] },
  anos: [{ ano: 2026, valor_ajustado: 12.45, pagamentos: 11, dy_preco_pct: null, parcial: true }],
  eventos: [{ tipo: "rendimento", data_com: "2026-11-30", data_ex: "2026-12-01", pagamento: "2026-12-14", valor_ajustado: 1.17, valor_nominal: 1.17, fator_futuro: 1, fonte: "Fundamentus" }],
  splits: [{ tipo: "desdobramento", data_ex: "2018-04-18", fator: 10, proporcao: "10:1", fonte: "B3" }],
  cvm: { disponivel: true, fonte: "Informe mensal FII da CVM", cobertura: { de: "2017-01", ate: "2026-10", meses: 118 },
    meses: [{ competencia: "2026-10", vp_cota: 165.02, dy_declarado_pct: 0.6943, dy_calculado_pct: 0.707, recomendado_pct: 0.6943, origem: "declarado", conferido: true }] },
  cobertura: { fontes: { fundamentus: { atualizado_em: "2026-12-20T15:09:04" } } },
  avisos: ["cobertura de teste"],
};

let urls = [];
let conectado = true;
let proximaResposta = payload;
const sandbox = {
  window: {},
  fetch: async (url) => { urls.push(url); return { json: async () => proximaResposta }; },
  console,
};
vm.runInNewContext(codigo, sandbox);
const montar = sandbox.window.FiiRendimentos?.montar;
if (typeof montar !== "function") throw new Error("window.FiiRendimentos.montar ausente");

function elFalso() {
  return {
    innerHTML: "", isConnected: conectado, _ouvintes: {}, _retry: null,
    addEventListener(tipo, fn) { this._ouvintes[tipo] = fn; },
    querySelector(sel) {
      if (sel.includes("retry")) {
        return (this._retry ??= { textContent: "Tentar de novo", addEventListener(_, fn) { this.fn = fn; } });
      }
      return null;
    },
  };
}
const tick = () => new Promise((r) => setTimeout(r, 0));

// 1) render completo: escape, URL local, DY de mercado do raiox, sem inventar IR/FNET
let el = elFalso();
await montar(el, "hglg11", { indicadores_atuais: { dy_pct: 9.3 } }, null);
await tick();
if (!urls[0].startsWith("/api/fii/rendimentos?ticker=HGLG11")) throw new Error("URL errada: " + urls[0]);
if (el.innerHTML.includes("<script>alert")) throw new Error("nome não escapado");
if (!el.innerHTML.includes("&lt;script&gt;")) throw new Error("escape ausente");
if (!el.innerHTML.includes("9,30%")) throw new Error("DY mercado do raiox ausente");
if (!el.innerHTML.includes("8,01%")) throw new Error("DY patrimonial ausente");
if (/FNET|\bIR\b/.test(el.innerHTML)) throw new Error("inventou FNET/IR");

// 2) elemento removido ao navegar: não renderiza
conectado = false;
el = elFalso();
await montar(el, "HGLG11", null, null);
await tick();
conectado = true;
if (el.innerHTML.includes("DY patrimonial")) throw new Error("renderizou em elemento desconectado");

// 3) erro: botão acessível de nova tentativa refaz o fetch
proximaResposta = { ok: false, erro: "falha <b>grave</b>" };
el = elFalso();
await montar(el, "HGLG11", null, null);
await tick();
if (!el.innerHTML.includes("falha &lt;b&gt;") || !el.innerHTML.includes('data-fr-alvo="retry"')) {
  throw new Error("estado de erro sem escape/botão: " + el.innerHTML.slice(0, 300));
}
proximaResposta = payload;
el._retry.fn();
await tick(); await tick();
if (!el.innerHTML.includes("DY patrimonial")) throw new Error("retry não remontou");

// 4) médias anuais: 10% com dividendos, 4% só a cota e 5% de IPCA ao ano, com 2020 sem pregão em dezembro
{
  const t = [], c = [], a = [], ip = [];
  for (let ano = 2017; ano <= 2023; ano++) for (const mes of ["06-30", ano === 2020 ? "11-30" : "12-28"]) {
    const x = ano - 2017 + (mes === "12-28" ? 1 : mes === "11-30" ? 0.9 : 0.5);
    t.push(`${ano}-${mes}`); c.push(1.04 ** x); a.push(1.1 ** x); ip.push(ano === 2023 && mes === "12-28" ? null : 1.05 ** x);
  }
  const perto = (v, alvo, nome) => { if (Math.abs(v - alvo) > 1e-6) throw new Error(`${nome}: ${v} em vez de ${alvo}`); };
  const { valorizacao } = sandbox.window.FiiRendimentos;
  let r = valorizacao({ t: t.slice(0, -2), c: c.slice(0, -2), a: a.slice(0, -2) }, ip.slice(0, -2));
  if (r.media.n !== 5 || r.anos.filter((x) => x.parcial).map((x) => x.ano).join() !== "2017,2020,2021") throw new Error("anos parciais: " + JSON.stringify(r));
  perto(r.media.dy, (1.1 / 1.04 - 1) * 100, "DY médio");
  perto(r.media.real, (1.1 / 1.05 - 1) * 100, "retorno real");
  r = valorizacao({ t, c, a }, ip);
  if (r.media.real != null || r.anos.at(-1).ipca == null) throw new Error("IPCA sem dezembro não pode virar média");
  if (valorizacao({ t: t.slice(0, 1), c: [1], a: [1] }, [1]).media !== null) throw new Error("média sem ano completo");
}

console.log("fii_rendimentos.js OK");
