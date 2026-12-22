/* Duas peças usadas pela ficha do ativo e pelo Mercado:
   - Grafico.montar: linhas ou áreas empilhadas, com leitura por mouse, toque e teclado, e legenda que liga e desliga séries
   - Ordem: cabeçalho de tabela que ordena ao clicar (maior primeiro, menor primeiro, ordem original) */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // cores tiradas do tema ativo; as misturas dão tons distintos sem fixar cor fora da paleta
  const mix = (a, p, b) => `color-mix(in oklab, var(--${a}) ${p}%, var(--${b}))`;
  const CORES = ["var(--amber)", "var(--up)", "var(--info)", "var(--warn)", "var(--down)", mix("info", 50, "down"), mix("up", 50, "info"),
    mix("warn", 50, "down"), mix("muted", 65, "surface"), mix("up", 50, "warn"), mix("info", 55, "text"), mix("down", 55, "text"), mix("up", 55, "text"), mix("warn", 55, "text")];

  function passos(lo, hi, n = 4) {
    const bruto = (hi - lo) / n || 1, p = 10 ** Math.floor(Math.log10(bruto));
    const m = [1, 2, 2.5, 5, 10].find((k) => k * p >= bruto * 0.999) * p, out = [];
    for (let v = Math.ceil(lo / m - 1e-9) * m; v <= hi + m * 1e-9; v += m) out.push(Math.abs(v) < m * 1e-9 ? 0 : v);
    return out;
  }

  /* o: {x, series: [{id, nome, cor, v, tracejada}], fmt, fmtEixo, titulo(x), eixoX(x), empilhar, maximo, altura, aria, ocultas: Set, marcar} */
  function montar(el, o) {
    if (!el) return;
    const MAX = 700, ocultas = o.ocultas || new Set();
    const passo = Math.ceil(o.x.length / MAX), idx = [];
    for (let i = 0; i < o.x.length; i += passo) idx.push(i);
    if (idx.length && idx.at(-1) !== o.x.length - 1) idx.push(o.x.length - 1);
    const x = idx.map((i) => o.x[i]), n = x.length;
    const series = o.series.map((s) => ({ ...s, v: idx.map((i) => s.v[i] ?? null) }));
    const titulo = o.titulo || String, eixoX = o.eixoX || titulo, fmtEixo = o.fmtEixo || o.fmt;
    if (n < 2) { el.innerHTML = '<p class="muted">Sem pontos suficientes para desenhar neste período.</p>'; return; }

    el.innerHTML = `<div class="gr-tela" tabindex="0" role="group" aria-label="${e(o.aria)}. Use as setas para ler cada ponto." style="height:${o.altura || 280}px"></div>
      <div class="gr-legenda" role="group" aria-label="Séries do gráfico">${series.map((s) => `<button type="button" data-gr="${e(s.id)}" aria-pressed="${!ocultas.has(s.id)}" title="Clique para mostrar ou esconder. Dois cliques deixam só esta.">
        <i style="background:${s.cor}"></i>${e(s.nome)}</button>`).join("")}</div>`;
    const tela = el.querySelector(".gr-tela");
    let vis = [], topos = [], Y = null, atual = n - 1;
    const X = (i) => (i / (n - 1)) * 100;

    function desenhar() {
      vis = series.filter((s) => !ocultas.has(s.id));
      if (!vis.length) { tela.innerHTML = '<p class="muted gr-vazio">Nenhuma série marcada. Escolha uma na legenda.</p>'; return; }
      const soma = new Array(n).fill(0);
      topos = vis.map((s) => (o.empilhar ? s.v.map((v, i) => (soma[i] += v || 0)) : s.v));
      const todos = topos.flat().filter((v) => v != null);
      if (!todos.length) { tela.innerHTML = '<p class="muted gr-vazio">Sem dados neste período.</p>'; return; }
      let lo = o.empilhar ? 0 : Math.min(...todos), hi = Math.max(...todos);
      if (o.maximo != null) hi = Math.max(o.maximo, hi > o.maximo + 0.5 ? hi : 0);
      else { const pad = (hi - lo) * 0.06 || Math.abs(hi) * 0.05 || 1; hi += pad; if (!o.empilhar) lo -= pad; }
      Y = (v) => (1 - (v - lo) / (hi - lo)) * 100;
      const caminho = (arr) => arr.map((v, i) => (v == null ? "" : `${i === 0 || arr[i - 1] == null ? "M" : "L"}${(X(i) * 10).toFixed(1)},${Y(v).toFixed(2)}`)).join("");
      const eixo = passos(lo, hi);
      const formas = vis.map((s, k) => {
        if (!o.empilhar) return `<path d="${caminho(topos[k])}" fill="none" style="stroke:${s.cor}" class="gr-linha${s.tracejada ? " trac" : ""}"/>`;
        const baixo = k ? topos[k - 1] : new Array(n).fill(0);
        const volta = baixo.map((v, i) => `L${(X(i) * 10).toFixed(1)},${Y(v).toFixed(2)}`).reverse().join("");
        return `<path d="${caminho(topos[k])}${volta}Z" style="fill:${s.cor}" class="gr-area"/><path d="${caminho(topos[k])}" fill="none" style="stroke:${s.cor}" class="gr-linha fina"/>`;
      }).join("");
      const cortes = [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(f * (n - 1))))];
      const marca = o.marcar != null ? x.indexOf(o.marcar) : -1;
      tela.innerHTML = `<svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">
          ${eixo.map((v) => `<line x1="0" x2="1000" y1="${Y(v)}" y2="${Y(v)}" class="gr-grade${v === 0 && lo < 0 ? " zero" : ""}"/>`).join("")}${formas}</svg>
        ${eixo.map((v) => `<span class="gr-y" style="top:${Y(v)}%">${e(fmtEixo(v))}</span>`).join("")}
        ${cortes.map((i, k) => `<span class="gr-x${i === 0 ? " ini" : i === n - 1 ? " fim" : k % 2 ? " meio" : ""}" style="left:${X(i)}%">${e(eixoX(x[i]))}</span>`).join("")}
        ${marca >= 0 ? `<i class="gr-marca" style="left:${X(marca)}%"></i>` : ""}
        <i class="gr-cruz"></i>${vis.map((s) => `<i class="gr-ponto" style="background:${s.cor}"></i>`).join("")}<div class="gr-tip" aria-live="polite"></div>`;
    }

    function ler(i) {
      if (!vis.length || !Y) return;
      atual = Math.min(n - 1, Math.max(0, i));
      const px = X(atual), tip = tela.querySelector(".gr-tip");
      if (!tip) return;
      tela.classList.add("lendo");
      tela.querySelector(".gr-cruz").style.left = px + "%";
      tela.querySelectorAll(".gr-ponto").forEach((p, k) => {
        const v = vis[k].v[atual];
        p.hidden = v == null || (o.empilhar && !v);
        if (!p.hidden) { p.style.left = px + "%"; p.style.top = Y(topos[k][atual]) + "%"; }
      });
      let linhas = vis.map((s) => ({ s, v: s.v[atual] })).filter((l) => l.v != null && !(o.empilhar && !l.v));
      linhas = o.empilhar ? linhas.reverse() : linhas.sort((a, b) => b.v - a.v);
      const total = o.empilhar && o.maximo == null ? linhas.reduce((t, l) => t + l.v, 0) : null;
      tip.innerHTML = `<strong>${e(titulo(x[atual]))}</strong>${linhas.map((l) => `<span><i style="background:${l.s.cor}"></i>${e(l.s.nome)}<b class="num">${e(o.fmt(l.v))}</b></span>`).join("") || "<span>Sem dado</span>"}${
        total != null && linhas.length > 1 ? `<span class="gr-total">Total<b class="num">${e(o.fmt(total))}</b></span>` : ""}`;
      tip.style.left = px + "%";
      tip.classList.toggle("esq", px > 55);
    }
    const daTela = (ev) => { const r = tela.getBoundingClientRect(); ler(Math.round(((ev.clientX - r.left) / r.width) * (n - 1))); };
    const soltar = () => tela.classList.remove("lendo");
    tela.onpointermove = daTela;
    tela.onpointerdown = daTela;
    tela.onpointerleave = (ev) => { if (ev.pointerType === "mouse") soltar(); };
    tela.onblur = soltar;
    tela.onkeydown = (ev) => {
      const alvo = { ArrowLeft: atual - 1, ArrowRight: atual + 1, Home: 0, End: n - 1 }[ev.key];
      if (alvo == null) return;
      ev.preventDefault();
      ler(alvo);
    };
    const leg = el.querySelector(".gr-legenda");
    const atualizar = () => { leg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", !ocultas.has(b.dataset.gr))); soltar(); desenhar(); };
    leg.onclick = (ev) => {
      const id = ev.target.closest("[data-gr]")?.dataset.gr;
      if (!id) return;
      if (!ocultas.delete(id)) ocultas.add(id);
      atualizar();
    };
    leg.ondblclick = (ev) => {
      const id = ev.target.closest("[data-gr]")?.dataset.gr;
      if (!id) return;
      ocultas.clear();
      series.forEach((s) => { if (s.id !== id) ocultas.add(s.id); });
      atualizar();
    };
    desenhar();
  }
  window.Grafico = { montar, CORES };

  // ------------------------------------------------------------ ordenação
  const DIR = { 1: "ascending", "-1": "descending" };
  window.Ordem = {
    // colunas: [chave, rótulo, "num" | ""]
    cabecalho: (colunas, est) => `<tr>${colunas.map(([k, rot, tipo]) => `<th scope="col" data-ord="${e(k)}"${tipo ? ' class="num fc-num"' : ""} aria-sort="${est.k === k ? DIR[est.dir] : "none"}"><button type="button" class="ord-btn">${e(rot)}</button></th>`).join("")}</tr>`,
    // devolve true se o clique foi num cabeçalho; número começa do maior, texto começa do A
    clicar(ev, est) {
      const th = ev.target.closest("th[data-ord]");
      if (!th || !ev.target.closest(".ord-btn")) return false;
      const k = th.dataset.ord, primeira = th.classList.contains("num") ? -1 : 1;
      if (est.k !== k) { est.k = k; est.dir = primeira; }
      else if (est.dir === primeira) est.dir = -primeira;
      else est.k = null;
      th.parentElement.querySelectorAll("th[data-ord]").forEach((x) => x.setAttribute("aria-sort", est.k === x.dataset.ord ? DIR[est.dir] : "none"));
      return true;
    },
    // valor ausente fica sempre no fim: não é zero
    aplicar(lista, est, valor = (x, k) => x[k]) {
      if (!est.k) return lista;
      return [...lista].sort((a, b) => {
        const va = valor(a, est.k), vb = valor(b, est.k), na = va == null || va === "", nb = vb == null || vb === "";
        if (na || nb) return na - nb;
        return est.dir * (typeof va === "string" ? va.localeCompare(vb, "pt-BR", { sensitivity: "base", numeric: true }) : va - vb);
      });
    },
  };
})();
