/* Peças comuns das fichas de ativo, para Bolsa, fundos, Tesouro, debêntures, CRI/CRA e cripto terem a mesma cara:
   cabeçalho, abas, cartão de preço (cotação e rentabilidade no mesmo gráfico) e indicadores. */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const sinal = (v, c = 2) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + n(Math.abs(v), c) + "%");
  const tom = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  const dataBR = (s) => (s ? s.slice(0, 10).split("-").reverse().join("/") : "—");
  const PERIODOS = [["1M", 1], ["6M", 6], ["1A", 12], ["3A", 36], ["5A", 60], ["10A", 120], ["MÁX", 0]];
  const meses = (periodo) => (PERIODOS.find(([k]) => k === periodo) || PERIODOS[2])[1];
  // o período e o tipo escolhidos valem para a próxima ficha aberta, como na Bolsa
  const est = { periodo: "1A", modo: "cotacao" };

  const botoes = (itens, atual, rotulo, attr) => `<div class="seg" role="group" aria-label="${rotulo}">${itens.map(([k, r]) => `<button type="button" class="seg-btn ${k === atual ? "on" : ""}" aria-pressed="${k === atual}" data-${attr}="${k}">${r}</button>`).join("")}</div>`;

  /* o: {titulo, modos: [[id, rótulo]], modo, periodo, grafico (HTML do lugar do gráfico), sim: {de, ate, itens: [[rótulo, valor final, nota, destaque]]}, notas: [HTML]} */
  function cartao(o) {
    const item = ([rotulo, v, sub, destaque]) => (v == null ? `<div class="sim-item"><span>${rotulo}</span><strong class="muted">…</strong></div>`
      : `<div class="sim-item ${destaque ? "on" : ""}"><span>${rotulo}</span><strong class="num ${tom(v - 1000)}">R$ ${n(v)}</strong><small class="num ${tom(v - 1000)}">${sinal((v / 1000 - 1) * 100, 1)}</small>${sub ? `<em>${sub}</em>` : ""}</div>`);
    return `<div class="card at-preco-card">
        <div class="card-head-row"><h3>${o.titulo}</h3><div class="at-preco-ctl">${o.modos.length > 1 ? botoes(o.modos, o.modo, "Tipo de gráfico", "modo-preco") : ""}${botoes(PERIODOS.map(([k]) => [k, k]), o.periodo, "Período", "per")}</div></div>
        ${o.grafico}
        ${o.sim ? `<div class="sim"><div class="sim-tit">R$ 1.000 de ${dataBR(o.sim.de)} a ${dataBR(o.sim.ate)}</div>${o.sim.itens.map(item).join("")}</div>` : ""}
        ${o.notas.filter(Boolean).map((x) => `<p class="muted at-fonte">${x}</p>`).join("")}
      </div>`;
  }

  // gráfico de cotação: verde se subiu no período, vermelho se caiu
  function cotacao(t, v, { fmt = (x) => n(x), fmtEixo, nome }) {
    const em = new Map(t.map((d, i) => [d, v[i]])), longo = (Date.parse(t.at(-1)) - Date.parse(t[0])) / 864e5 > 400;
    return { x: t, titulo: dataBR, eixoX: (s) => (longo ? s.slice(5, 7) + "/" + s.slice(0, 4) : s.slice(8, 10) + "/" + s.slice(5, 7)), altura: 260, fmt, fmtEixo, aria: `Cotação de ${nome}`,
      nota: (d) => `${sinal((em.get(d) / v[0] - 1) * 100, 1)} no período`, series: [{ id: "cotacao", nome: "Cotação", cor: v.at(-1) >= v[0] ? "var(--up)" : "var(--down)", v, area: true }] };
  }

  const ate = (t, v, data) => { let r = null; for (let i = 0; i < t.length && t[i] <= data; i++) if (v[i] != null) r = v[i]; return r; };

  /* R$ 1.000 no trecho que todas as séries cobrem dentro de `t`: {de, fim, finais: [[série, valor]]}, ou null se não há trecho comum.
     Preço em outra moeda fica de fora: sem o câmbio, a conta em reais sairia errada. */
  function simulacao(t, series) {
    const usa = series.filter((x) => x && !x.estrangeira);
    if (!usa.length) return null;
    const de = [t[0], ...usa.map((x) => x.t[0])].sort().at(-1), fim = [t.at(-1), ...usa.map((x) => x.t.at(-1))].sort()[0];
    return de < fim ? { de, fim, finais: usa.map((x) => [x, 1000 * ate(x.t, x.v, fim) / ate(x.t, x.v, de)]) } : null;
  }

  /* Cartão com cotação e rentabilidade no mesmo lugar.
     o: {nome, series: [{id, rotulo, t, v, rent, fmt, fmtEixo, nota, base: como a rentabilidade é medida}], ref: "CDI"|"IBOV", padrao, pctCdi, risco, simNome, notas: [HTML]}
     `estrangeira` marca preço em outra moeda; série com `rent` é índice de rentabilidade (compara com CDI e bolsa); sem ele, é preço. */
  function preco(el, o) {
    const series = o.series.filter((s) => s.t.length > 1);
    if (!series.length) {
      el.innerHTML = `<div class="card at-preco-card"><div class="card-head-row"><h3>Cotação</h3></div><div class="vazio-bloco"><b>Ainda sem histórico de preço</b>${o.notas.filter(Boolean).map((x) => `<p>${x}</p>`).join("")}</div></div>`;
      return;
    }
    const pintar = (foco) => {
      const s = series.find((x) => x.id === est.modo) || series.find((x) => !!x.rent === (est.modo !== "cotacao")) || series[0], m = meses(est.periodo);
      const i0 = Math.max(0, Rentabilidade.inicio(s.t, m)), t = s.t.slice(i0), v = s.v.slice(i0);
      const rent = s.rent ? s : series.find((x) => x.rent), cota = series.find((x) => !x.rent);
      const trecho = simulacao(t, o.pagamentos ? [rent, cota] : [cota || rent]), nomeRef = o.ref === "IBOV" ? "No Ibovespa" : "No CDI";
      const itens = trecho && trecho.finais.map(([x, valor]) => (o.pagamentos ? x.rent ? ["Reinvestindo pagamentos", valor, "", true] : ["Só pela cotação", valor, "sem pagamentos"] : [o.simNome, valor, "", true]));
      // ref: linha do índice; sem ela, o quadro espera a resposta
      const html = (ref = [[nomeRef, null]]) => cartao({ titulo: s.rent ? "Rentabilidade" : "Cotação", modos: series.map((x) => [x.id, x.rotulo]), modo: s.id, periodo: est.periodo, grafico: '<div class="sem-escolha" data-ficha-graf></div>',
        sim: trecho && { de: trecho.de, ate: trecho.fim, itens: [...itens, ...ref] }, notas: [s.nota, ...o.notas] });
      el.innerHTML = html();
      const vez = (el._vez = (el._vez || 0) + 1);
      const graf = el.querySelector("[data-ficha-graf]");
      if (s.rent) Rentabilidade.montar(graf, { ticker: o.nome, t: s.t, a: s.v, desde: s.t[0], meses: m, padrao: o.padrao, risco: o.risco, pctCdi: o.pctCdi, folga: 10, nota: s.base || `Desde ${dataBR(s.t[0])}, antes do imposto.` });
      else Grafico.montar(graf, cotacao(t, v, { fmt: s.fmt, fmtEixo: s.fmtEixo, nome: o.nome }));
      if (foco) el.querySelector(foco)?.focus({ preventScroll: true });
      if (trecho) Rentabilidade.serie(o.ref).then((b) => {
        if (vez !== el._vez || !el.isConnected) return;
        const x = b.ok && simulacao([trecho.de, trecho.fim], [b]), novo = document.createElement("div");
        novo.innerHTML = html(x && x.de === trecho.de ? [[nomeRef, x.finais[0][1], x.fim === trecho.fim ? "mesmo período" : `até ${dataBR(x.fim)}`]] : []);
        el.querySelector(".sim").replaceWith(novo.querySelector(".sim"));
      });
    };
    el.onclick = (ev) => {
      const b = ev.target.closest("[data-per], [data-modo-preco]");
      if (!b) return;
      if (b.dataset.per) { est.periodo = b.dataset.per; pintar(`[data-per="${b.dataset.per}"]`); } else { est.modo = b.dataset.modoPreco; pintar(`[data-modo-preco="${b.dataset.modoPreco}"]`); }
    };
    pintar();
  }

  // itens: [rótulo, valor em HTML, nota, classe do valor]. Mesmo quadro da aba Rendimentos
  const indicadores = (itens, fonte, titulo = "Indicadores") => `<section class="ficha-ind"><div class="fr-topo"><h3 class="fr-titulo">${titulo}</h3><span class="muted">${fonte}</span></div>
    <div class="fr-kpis" role="group" aria-label="${titulo}">${itens.filter(Boolean).map(([r, v, s, c = ""]) => `<div class="fr-kpi"><span class="fr-kpi-rotulo">${r}</span><strong class="num ${c}">${v}</strong><span class="fr-kpi-sub">${s}</span></div>`).join("")}</div></section>`;
  // itens: [rótulo, texto]
  const dados = (itens) => `<dl class="fii-cadastro">${itens.filter(Boolean).map(([k, v]) => `<div><dt>${k}</dt><dd>${e(v || "Não informado")}</dd></div>`).join("")}</dl>`;

  const voltarHtml = '<div class="at-voltar"><button type="button" class="link-btn" data-ficha-voltar>← Voltar</button></div>';
  function ligarVoltar(el, lista) { el.querySelector("[data-ficha-voltar]").onclick = () => (history.state?.interno ? history.back() : lista()); }
  function carregando(el, lista) {
    el.innerHTML = `${voltarHtml}<div class="esq-wrap" aria-busy="true" aria-label="Carregando"><div class="card"><i class="esq esq-t"></i>${'<i class="esq esq-linha"></i>'.repeat(5)}<p class="muted esq-legenda" role="status">Carregando a ficha…</p></div></div>`;
    ligarVoltar(el, lista);
  }
  function erro(el, lista, texto, repetir) {
    el.innerHTML = `${voltarHtml}<div class="card"><p role="alert">${e(texto)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`;
    ligarVoltar(el, lista);
    el.querySelector(".fc-btn").onclick = repetir;
  }

  /* o: {id, lista, sigla, nome, tags: [texto], preco, variacao, variacaoNota, fonte, avisos: HTML, abas: [[id, rótulo, fn(elemento)]]} */
  function montar(el, o) {
    document.title = `${o.sigla} · Carteirada`;
    el.innerHTML = `${voltarHtml}
      <div class="at-head at-fii"><div class="at-id"><h2 class="at-ticker">${e(o.sigla)}</h2><div class="at-nome">${e(o.nome)}</div><div class="at-tags">${o.tags.filter(Boolean).map((x) => `<span class="tag">${e(x)}</span>`).join("")}</div></div>
        <div class="at-preco"><div class="at-px num">${o.preco}</div>${o.variacao == null ? "" : `<div class="at-perf num ${tom(o.variacao)}">${sinal(o.variacao)} ${o.variacaoNota}</div>`}<div class="at-px-fonte muted">${o.fonte}</div></div>
        ${o.avisos?.trim() ? `<div class="ficha-avisos">${o.avisos}</div>` : ""}</div>
      <div class="subnav-abas at-abas" role="tablist" aria-label="Seções do ativo">${o.abas.map(([k, t]) => `<button type="button" role="tab" id="${o.id}-tab-${k}" aria-controls="${o.id}-corpo" class="subnav-aba" data-ficha-aba="${k}">${t}</button>`).join("")}</div>
      <div data-ficha-corpo></div>`;
    ligarVoltar(el, o.lista);
    const abas = [...el.querySelectorAll("[data-ficha-aba]")];
    const trocar = (k) => {
      abas.forEach((b) => { const on = b.dataset.fichaAba === k; b.classList.toggle("active", on); b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
      const novo = document.createElement("div");
      novo.dataset.fichaCorpo = ""; novo.id = o.id + "-corpo"; novo.className = "ficha-corpo fii-conteudo sem-escolha"; novo.tabIndex = 0; novo.setAttribute("role", "tabpanel"); novo.setAttribute("aria-labelledby", `${o.id}-tab-${k}`);
      el.querySelector("[data-ficha-corpo]").replaceWith(novo); // resposta atrasada da aba anterior cai no elemento antigo, fora da página
      o.abas.find((x) => x[0] === k)[2](novo);
    };
    abas.forEach((b, i) => {
      b.onclick = () => trocar(b.dataset.fichaAba);
      b.onkeydown = (ev) => {
        const j = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: abas.length - 1 }[ev.key];
        if (j == null) return;
        ev.preventDefault();
        const x = abas[(j + abas.length) % abas.length];
        trocar(x.dataset.fichaAba);
        x.focus();
      };
    });
    trocar(o.abas[0][0]);
  }

  window.Ficha = { PERIODOS, meses, botoes, simulacao, cartao, cotacao, preco, indicadores, dados, carregando, erro, montar };
})();
