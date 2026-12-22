/* Concorrentes de FII, Fiagro e FI-Infra: mesmo tipo e segmento, com medidas de fundo (ver src/fii_pares.py). */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null ? "—" : v.toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const reais = (v) => (v == null ? "—" : "R$ " + (v >= 1e9 ? n(v / 1e9) + " bi" : v >= 1e6 ? n(v / 1e6) + " mi" : v >= 1e3 ? n(v / 1e3, 0) + " mil" : n(v, 0)));
  const COLUNAS = [["ticker", "Ticker", ""], ["preco", "Preço", "num"], ["pvp", "P/VP", "num"], ["dy_pct", "DY 12 meses", "num"],
    ["patrimonio", "Patrimônio", "num"], ["cotistas", "Cotistas", "num"], ["volume_dia", "Volume por dia", "num"]];
  const valores = (x) => `<td class="num">${x.preco === undefined ? "" : "R$ " + n(x.preco)}</td><td class="num">${n(x.pvp)}</td><td class="num">${x.dy_pct == null ? "—" : n(x.dy_pct) + "%"}</td>
    <td class="num">${reais(x.patrimonio)}</td><td class="num">${n(x.cotistas, 0)}</td><td class="num">${reais(x.volume_dia)}</td>`;

  async function montar(el, tk) {
    el.innerHTML = '<p class="muted" role="status">Procurando fundos parecidos…</p>';
    let d;
    try { d = await (await fetch("/api/fii/pares?ticker=" + encodeURIComponent(tk))).json(); } catch (_) { d = { ok: false, erro: "Servidor local não respondeu." }; }
    if (!el.isConnected) return;
    if (!d.ok) { el.innerHTML = `<p class="card">${e(d.erro)}</p>`; return; }
    const est = { k: null, dir: -1 }, outros = d.fundos.slice(1);
    if (!outros.length) { el.innerHTML = `<p class="card">Nenhum outro fundo do tipo ${e(d.grupo)} teve negócio nos últimos ${d.dias_volume} dias.</p>`; return; }
    el.innerHTML = `<section class="card fii-pares"><div class="card-head-row"><h3>Concorrentes</h3><span class="muted">${e(d.grupo)} · fechamento de ${d.pregao.split("-").reverse().join("/")}</span></div>
      <p class="muted">${outros.length < d.total ? `Os ${outros.length} mais negociados de ${d.total} fundos` : `${d.total} ${d.total === 1 ? "fundo" : "fundos"}`} do mesmo grupo.${d.amplo ? " Poucos fundos têm o mesmo perfil, então a lista reúne um grupo maior." : ""}</p>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Concorrentes de ${e(tk)}"><table><thead>${Ordem.cabecalho(COLUNAS, est)}</thead><tbody></tbody></table></div>
      <p class="muted at-fonte">Mediana é o valor do meio dos ${d.total} fundos do grupo, sem contar ${e(tk)}. Volume é a média dos pregões dos últimos ${d.dias_volume} dias. Patrimônio e cotistas: informe ${e(d.informe)} da CVM. Preço e rendimentos: memória local da B3.</p>
      <p class="muted at-fonte">P/VP menor ou DY maior não significa fundo melhor: pode ser risco maior ou pagamento que não se repete.</p></section>`;
    const corpo = el.querySelector("tbody");
    const pintar = () => {
      corpo.innerHTML = `<tr class="fii-pares-eu"><th scope="row">${e(tk)}<small>este fundo</small></th>${valores(d.fundos[0])}</tr><tr class="fii-pares-med"><th scope="row">Mediana do grupo</th>${valores(d.medianas)}</tr>` +
        Ordem.aplicar(outros, est).map((x) => `<tr><th scope="row"><button type="button" class="link-btn" data-abrir="${e(x.ticker)}">${e(x.ticker)}</button><small>${e(x.nome)}</small></th>${valores(x)}</tr>`).join("");
    };
    el.querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, est)) pintar(); };
    pintar();
  }
  window.FiiPares = { montar };
})();
