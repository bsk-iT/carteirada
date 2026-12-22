/* Ficha de BDR: programa na B3 e papel de origem (ver src/bdr.py). */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c });
  const dolar = (v) => (v == null ? null : "US$ " + (v >= 1e12 ? n(v / 1e12) + " tri" : v >= 1e9 ? n(v / 1e9) + " bi" : v >= 1e6 ? n(v / 1e6) + " mi" : n(v)));
  const dataBR = (s) => (s ? s.split("-").reverse().join("/") : null);
  const PAIS = { "United States": "Estados Unidos", "United Kingdom": "Reino Unido", Brazil: "Brasil", Canada: "Canadá", China: "China", Ireland: "Irlanda", Switzerland: "Suíça",
    Netherlands: "Países Baixos", "Cayman Islands": "Ilhas Cayman", Taiwan: "Taiwan", Japan: "Japão", Germany: "Alemanha", France: "França", Israel: "Israel", Argentina: "Argentina",
    Mexico: "México", Chile: "Chile", Bermuda: "Bermudas", Luxembourg: "Luxemburgo", Denmark: "Dinamarca", Spain: "Espanha", India: "Índia", Singapore: "Singapura", Uruguay: "Uruguai",
    "South Korea": "Coreia do Sul", Australia: "Austrália", Belgium: "Bélgica", Sweden: "Suécia", Norway: "Noruega", Finland: "Finlândia", Colombia: "Colômbia", Peru: "Peru",
    "Hong Kong": "Hong Kong", Italy: "Itália", "South Africa": "África do Sul", "British Virgin Islands": "Ilhas Virgens Britânicas" };
  const paridade = (p) => (p == null ? null : p < 1 ? `${n(1 / p, 0)} BDRs = 1 papel de origem` : p === 1 ? "1 BDR = 1 papel de origem" : `1 BDR = ${n(p, 0)} papéis de origem`);

  // a página redesenha o resumo quando cada parte chega: a ficha já lida volta na hora
  const lidas = {};
  async function empresa(el, tk) {
    if (lidas[tk]) return pintar(el, lidas[tk]);
    el.innerHTML = '<p class="muted" role="status">Consultando o programa na B3…</p>';
    let d;
    try { d = await (await fetch(`/api/bdr/ficha?ticker=${encodeURIComponent(tk)}`)).json(); } catch (_) { d = { ok: false, erro: "Servidor local não respondeu." }; }
    if (d.ok && d.b3_ok && d.origem) lidas[tk] = d;
    if (!el.isConnected) return;
    if (d.ok) return pintar(el, d);
    el.innerHTML = `<div class="card" role="alert"><p>${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`;
    el.querySelector("button").onclick = () => empresa(el, tk);
  }

  function pintar(el, d) {
    const o = d.origem, grupos = [
      ["Programa", [["Ticker", d.ticker], ["Tipo", d.programa], ["ISIN", d.isin], ["Banco depositário", d.depositario], ["Registro na CVM", dataBR(d.registro)],
        ...(o ? [["Paridade", paridade(o.paridade) || "Não confirmada pelo preço"]] : []), ...(d.categoria ? [["Categoria", d.categoria]] : [])]],
      ...(o ? [["Papel de origem", [["Nome", o.nome], ["Ticker", o.codigo], ["Bolsa", o.bolsa], ["País", PAIS[o.pais] || o.pais], ["Último preço", dolar(o.preco)],
        ...(d.de_etf ? [] : [["Valor de mercado", dolar(o.valor_mercado)]]), ["Dividend yield lá fora, 12 meses", o.dy == null ? null : n(o.dy) + "%"]]]] : []),
    ];
    el.innerHTML = `<section class="card"><div class="card-head-row"><h3>Dados do BDR</h3><span class="muted">B3${o ? " e TradingView" : ""}</span></div>
      ${d.b3_ok ? "" : "<p>O cadastro da B3 não respondeu agora. Reabra a página para tentar de novo.</p>"}
      ${o ? "" : "<p>Não achamos o papel de origem deste BDR com segurança, então P/L, P/VP e valores por ação ficam de fora.</p>"}
      ${grupos.map(([t, itens]) => `<h4 class="fii-cad-tit">${t}</h4><dl class="fii-cadastro">${itens.map(([k, v]) => `<div><dt>${k}</dt><dd>${e(v || "Não informado")}</dd></div>`).join("")}</dl>`).join("")}
      <details><summary>Como ler estes números</summary>
        <p>O BDR é um recibo de papéis guardados lá fora. O preço dele sobe e desce com o papel de origem e com o dólar.</p>
        <p>Patrocinado é o programa pedido pela própria empresa. No não patrocinado, quem lança é um banco, sem participação dela.</p>
        <p>A paridade diz quantos BDRs equivalem a um papel de origem. Ela só aparece quando o preço dos dois lados confirma a conta.</p>
        ${d.de_etf ? "<p>A carteira do ETF de origem ainda não aparece aqui: ela é publicada na SEC, nos Estados Unidos, e o app não lê essa fonte.</p>"
          : "<p>P/L, P/VP, margens e balanços são da empresa de origem, em dólar. O dividend yield do BDR é menor que o de lá fora porque chega sem o imposto retido na origem e sem a tarifa do banco.</p>"}</details></section>`;
  }
  window.Bdr = { empresa };
})();
