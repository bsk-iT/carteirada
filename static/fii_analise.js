/* Análise de FII: desempenho e risco sobre a memória local da bolsa (ver src/fii_analise.py).
   Monta só dentro do elemento recebido; se a aba some durante o fetch, a resposta é descartada. */
(function () {
  const e = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
  const TRAV = "—";

  const numero = (v, casas = 2) => (v == null || !Number.isFinite(Number(v)) ? TRAV
    : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas }));
  const pct = (v) => (v == null || !Number.isFinite(Number(v)) ? TRAV
    : `${Number(v) > 0 ? "+" : Number(v) < 0 ? "−" : ""}${Math.abs(Number(v)).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`);
  const sinal = (v) => (v == null || !Number.isFinite(Number(v)) || Number(v) === 0 ? "" : Number(v) > 0 ? " pos" : " neg");
  const inteiro = (v) => (v == null || !Number.isFinite(Number(v)) ? TRAV : Number(v).toLocaleString("pt-BR", { maximumFractionDigits: 0 }));
  const brl0 = (v) => (v == null || !Number.isFinite(Number(v)) ? TRAV
    : Number(v).toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 }));
  const dataBR = (d) => (/^\d{4}-\d{2}-\d{2}$/.test(d || "") ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : TRAV);
  const mesBR = (m) => (/^\d{4}-\d{2}$/.test(m || "") ? `${MESES[Number(m.slice(5, 7)) - 1]}/${m.slice(2, 4)}` : TRAV);

  function kpi(rotulo, valor, extra = "", dir = 0) {
    return `<div class="fii-a-kpi"><dt>${e(rotulo)}</dt><dd class="num${sinal(dir || 0)}">${e(valor)}${extra ? `<small>${e(extra)}</small>` : ""}</dd></div>`;
  }

  // os gráficos precisam de um elemento já na tela: aqui só ficam os lugares deles
  const bloco = (id, titulo, texto, controles = "") => `<section class="fii-a-bloco" aria-labelledby="fii-a-${id}-t">
    <div class="fii-a-cab"><div><h3 id="fii-a-${id}-t">${titulo}</h3><p class="fii-a-nota">${texto}</p></div>${controles}</div>
    <div data-fa-graf="${id}"></div></section>`;
  const seletor = (nome, rotulo, itens, atual) => `<div class="seg" role="group" aria-label="${rotulo}">${itens.map(([k, t]) => `<button type="button" class="seg-btn ${k === atual ? "on" : ""}" aria-pressed="${k === atual}" data-fa-${nome}="${k}">${t}</button>`).join("")}</div>`;

  // rentabilidade de cada janela de N anos, desenhado no dia em que ela termina
  function janelas(t, v, anos) {
    let i = -1;
    return t.map((d, j) => {
      const alvo = `${Number(d.slice(0, 4)) - anos}${d.slice(4)}`;
      while (t[i + 1] <= alvo) i++;
      return i < 0 || v[i] == null || v[j] == null ? null : (v[j] / v[i] - 1) * 100;
    });
  }
  function quedas(v) {
    let pico = 0;
    return v.map((x) => { if (x == null) return null; pico = Math.max(pico, x); return (x / pico - 1) * 100; });
  }
  const horizontes = (t) => [1, 3, 5, 10, 15].filter((a) => `${Number(t[0].slice(0, 4)) + a}${t[0].slice(4)}` <= t.at(-1));

  function ligarGraficos(corpo, d, est) {
    const g = d.diaria, C = Grafico.CORES, ind = d.indice_rotulo;
    const eixoX = (x) => `${x.slice(5, 7)}/${x.slice(0, 4)}`, eixoPct = (v) => `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`;
    const fundo = { id: "fundo", nome: d.ticker, cor: C[0] }, indice = { id: "indice", nome: ind, cor: C[2] };
    // C[1] é a linha real do fundo na Acumulação: os índices a mais começam depois da cor do índice de referência
    const extras = (d.extras || []).map((x, i) => ({ id: x.id, nome: x.nome, cor: C[3 + i % (C.length - 3)], tracejada: true, v: x.v }));
    const desenhar = (id, o) => Grafico.montar(corpo.querySelector(`[data-fa-graf="${id}"]`), { x: g.t, titulo: dataBR, eixoX, ocultas: (est.ocultas[id] ??= new Set()), ...o });
    desenhar("acum", { altura: 320, fmt: (v) => numero(v, 1), fmtEixo: (v) => numero(v, 0), aria: `Acumulação de ${d.ticker} com base 100`,
      series: [{ ...fundo, nome: `${d.ticker} nominal`, v: g.nominal }, { id: "real", nome: `${d.ticker} real (acima do IPCA)`, cor: C[1], v: g.real }, { ...indice, tracejada: true, v: g.indice }, ...extras] });
    desenhar("queda", { fmt: pct, fmtEixo: eixoPct, aria: `Quedas de ${d.ticker} e ${ind} em relação ao pico anterior`,
      series: [{ ...fundo, v: quedas(g.nominal) }, { ...indice, v: quedas(g.indice) }, ...extras.map((x) => ({ ...x, v: quedas(x.v) }))] });
    const hs = horizontes(g.t), box = corpo.querySelector('[data-fa-graf="jan"]'), placar = corpo.querySelector("[data-fa-placar]");
    if (!hs.length) { box.innerHTML = '<p class="fii-a-vazio">Escolha pelo menos um ano de histórico para ver janelas móveis.</p>'; placar.textContent = ""; return; }
    if (!hs.includes(est.anos)) est.anos = hs[0];
    const a = janelas(g.t, g.nominal, est.anos), b = janelas(g.t, g.indice, est.anos);
    let total = 0, vit = 0;
    a.forEach((v, i) => { if (v != null && b[i] != null) { total++; if (v > b[i]) vit++; } });
    placar.innerHTML = total ? `Em janelas de ${est.anos} ${est.anos === 1 ? "ano" : "anos"}, ${e(d.ticker)} superou ${e(ind)} em <strong>${inteiro(vit)} de ${inteiro(total)}</strong> (${numero((vit / total) * 100, 0)}%). As janelas se sobrepõem: isto descreve o passado, não a chance futura.` : `Sem ${e(ind)} para comparar nestas janelas.`;
    const k0 = a.findIndex((v) => v != null);
    desenhar("jan", { fmt: pct, fmtEixo: eixoPct, aria: `Rentabilidade em janelas móveis de ${est.anos} anos`, x: g.t.slice(k0),
      series: [{ ...fundo, v: a.slice(k0) }, { ...indice, v: b.slice(k0) }, ...extras.map((x) => ({ ...x, v: janelas(g.t, x.v, est.anos).slice(k0) }))] });
  }

  // intensidade da cor pelo tamanho do número; o texto continua na cor normal para manter o contraste
  const calor = (v, teto) => (v == null || !v ? "" : ` style="background:color-mix(in oklab, var(--${v > 0 ? "up" : "down"}) ${Math.round(8 + Math.min(1, Math.abs(v) / teto) * 34)}%, transparent)"`);

  function tabelaMatriz(d) {
    const { nomes, valores } = d.matriz;
    return `<div class="fii-a-tabela-wrap"><table class="fii-a-tabela">
      <caption>Correlação das rentabilidades mensais. 1,00 anda junto; perto de 0, sem relação; negativo, anda ao contrário.</caption>
      <thead><tr><th scope="col">Série</th>${nomes.map((n) => `<th scope="col">${e(n)}</th>`).join("")}</tr></thead>
      <tbody>${valores.map((l, i) => `<tr><th scope="row">${e(nomes[i])}</th>${l.map((v) => `<td class="num"${calor(v, 1)}>${numero(v, 2)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  function tabelaComparativo(d) {
    const linhas = (d.comparativo || []).map((c) => {
      if (!c.disponivel) {
        return `<tr><th scope="row">${e(c.rotulo)}</th><td class="fii-a-falta" colspan="12">Indisponível — ${e(c.motivo || "sem cobertura local no período")}.</td></tr>`;
      }
      const rec = c.recuperado
        ? `${dataBR(c.recuperacao)}`
        : `não recuperou até ${dataBR(c.fim)}`;
      const sub = c.ativo_na_janela
        ? `<tr class="fii-a-sub"><th scope="row">${e(d.ticker)} nesta janela</th><td>${dataBR(c.ativo_na_janela.inicio)} → ${dataBR(c.ativo_na_janela.fim)}</td><td class="num${sinal(c.ativo_na_janela.retorno_acumulado_pct)}">${pct(c.ativo_na_janela.retorno_acumulado_pct)}</td><td></td><td class="num">${pct(c.ativo_na_janela.cagr_pct)}</td><td colspan="8">mesma janela, para comparar com a linha acima</td></tr>`
        : "";
      return `<tr>
        <th scope="row">${e(c.rotulo)}${c.fonte ? `<small>${e(c.fonte)}${c.nota ? `. ${e(c.nota)}` : ""}</small>` : ""}</th>
        <td>${dataBR(c.inicio)} → ${dataBR(c.fim)}<small>${inteiro(c.pregoes)} pregões</small></td>
        <td class="num${sinal(c.retorno_acumulado_pct)}">${pct(c.retorno_acumulado_pct)}</td>
        <td class="num${sinal(c.retorno_real_pct)}">${pct(c.retorno_real_pct)}<small>${c.cagr_real_pct == null ? "" : `${pct(c.cagr_real_pct)} a.a. até ${dataBR(c.real_ate)}`}</small></td>
        <td class="num${sinal(c.cagr_pct)}">${pct(c.cagr_pct)}</td>
        <td class="num">${pct(c.volatilidade_anualizada_pct)}</td>
        <td class="num${sinal(c.melhor_ano_pct)}">${pct(c.melhor_ano_pct)}<small>${c.melhor_ano || ""}</small></td>
        <td class="num${sinal(c.pior_ano_pct)}">${pct(c.pior_ano_pct)}<small>${c.pior_ano || ""}</small></td>
        <td class="num">${numero(c.sharpe, 2)}</td>
        <td class="num">${numero(c.sortino, 2)}</td>
        <td class="num">${pct(c.ulcer_pct)}</td>
        <td class="num${sinal(c.max_drawdown_pct)}">${pct(c.max_drawdown_pct)}<small>pico ${dataBR(c.pico)} · fundo ${dataBR(c.fundo)}</small></td>
        <td>${e(rec)}${c.dias_de_recuperacao != null ? `<small>${inteiro(c.dias_de_recuperacao)} dias corridos do pico</small>` : ""}</td>
      </tr>${sub}`;
    }).join("");
    return `<div class="fii-a-tabela-wrap"><table class="fii-a-tabela">
      <caption>Comparativo na janela comum de cada série (rentabilidade total de ${e(d.ticker)}${d.fundo ? "" : ", com reinvestimento"})</caption>
      <thead><tr><th scope="col">Série</th><th scope="col">Janela</th><th scope="col">Rentabilidade</th><th scope="col">Rentabilidade real</th><th scope="col">CAGR</th><th scope="col">Volatilidade</th><th scope="col">Melhor ano</th><th scope="col">Pior ano</th><th scope="col">Sharpe</th><th scope="col">Sortino</th><th scope="col">Ulcer</th><th scope="col">Drawdown máximo</th><th scope="col">Recuperação</th></tr></thead>
      <tbody>${linhas}</tbody></table></div>`;
  }

  function tabelaJanelas(d) {
    const v = d.vitorias_mensais || {};
    const linhas = (d.janelas_moveis || []).filter(j => j.n_janelas).map((j) => `<tr>
      <th scope="row">${e(j.horizonte)}</th>
      <td class="num">${inteiro(j.n_janelas)}</td>
      <td class="num">${pct(j.p5_pct)}</td><td class="num">${pct(j.p20_pct)}</td>
      <td class="num${sinal(j.p50_pct)}">${pct(j.p50_pct)}</td>
      <td class="num">${pct(j.p80_pct)}</td><td class="num">${pct(j.p95_pct)}</td>
      <td class="num">${pct(j.melhor_pct)} / <span class="${sinal(j.pior_pct)}">${pct(j.pior_pct)}</span></td>
      <td class="num">${j.pct_vitorias == null ? TRAV : `${numero(j.pct_vitorias, 1)}% (${inteiro(j.vitorias)}/${inteiro(j.janelas_com_indice)})`}</td>
    </tr>`).join("");
    return `<p class="fii-a-nota">Vitórias mensais contra ${e(d.indice_rotulo)}: <strong class="num">${v.meses ? `${numero(v.pct_vitorias, 1)}% (${inteiro(v.vitorias)} de ${inteiro(v.meses)} meses)` : TRAV}</strong></p>
    <div class="fii-a-tabela-wrap"><table class="fii-a-tabela">
      <caption>${linhas ? "Janelas completas de 1 a 15 anos. P50 é a rentabilidade mediana; P5 e P95 delimitam os 90% centrais." : "Sem janelas completas. Escolha pelo menos um ano de histórico."}</caption>
      <thead><tr><th scope="col">Horizonte</th><th scope="col">Janelas</th><th scope="col">P5</th><th scope="col">P20</th><th scope="col">P50</th><th scope="col">P80</th><th scope="col">P95</th><th scope="col">Melhor / pior</th><th scope="col">Vitórias vs. ${e(d.indice_rotulo)}</th></tr></thead>
      <tbody>${linhas}</tbody></table></div>`;
  }

  // limites da cor por coluna: um ano rende mais que um mês, e o acumulado mais que um ano
  const LIMITES = { ret: { mes: [12, 15], ano: [30, 50], acum: [50, 300] }, rel: { mes: [400, 400], ano: [400, 400], acum: [400, 400] } };
  // cinco tons para cada lado e um neutro no zero; o que passa do limite fica no tom mais forte
  const tom = (v, [neg, pos]) => (v == null ? "" : v === 0 ? "fii-t0" : `fii-t${v < 0 ? "n" : "p"}${Math.max(1, Math.ceil(Math.min(1, Math.abs(v) / (v < 0 ? neg : pos)) * 5))}`);
  function termometro(modo) {
    const un = modo === "dif" ? " p.p." : "%", base = modo === "rel" ? 100 : 0, lim = LIMITES[modo === "rel" ? "rel" : "ret"];
    const [neg, pos] = lim.mes, tons = ["n5", "n4", "n3", "n2", "n1", "0", "p1", "p2", "p3", "p4", "p5"];
    return `<div class="fii-a-termo" role="group" aria-label="Escala de cores"><span>${modo === "rel" ? "Escala" : "Mensal"}</span><b class="num">≤ ${numero(base - neg, 0).replace("-", "−")}${un}</b>
      <span class="fii-a-tons" aria-hidden="true">${tons.map((t) => `<i class="fii-t${t}"></i>`).join("")}</span><b class="num">≥ ${base ? "" : "+"}${numero(base + pos, 0)}${un}</b></div>`;
  }

  function tabelaMapa(d, modo) {
    const ind = e(d.indice_rotulo), pp = (v) => (v == null ? TRAV : pct(v).replace("%", " p.p."));
    // relativo ao índice só tem leitura quando o índice subiu: com índice zerado ou negativo o percentual engana
    const relativo = (a, b) => (a == null || b == null || b <= 0 ? null : (a / b) * 100);
    const celula = (a, b, col = "mes") => {
      const lim = LIMITES[modo === "rel" ? "rel" : "ret"][col], sep = col === "mes" ? "" : " fii-a-sep";
      const td = (v, txt, extra = "") => `<td class="${tom(v, lim)}${sep}"><strong class="num">${txt}</strong>${extra}</td>`;
      if (a == null) return `<td class="fii-a-vazio${sep}">${TRAV}</td>`;
      if (modo === "dif") { const v = b == null ? null : a - b; return td(v, pp(v)); }
      if (modo === "rel") { const v = relativo(a, b); return td(v == null ? null : v - 100, v == null ? TRAV : `${numero(v, 0)}%`); }
      return td(a, pct(a), `<small class="num">${pct(b)}</small>`);
    };
    const leitura = { ret: `Em negrito, ${e(d.ticker)}; embaixo, ${ind}. A cor segue ${e(d.ticker)}.`, dif: `${e(d.ticker)} menos ${ind}, em pontos percentuais.`, rel: `Rentabilidade de ${e(d.ticker)} como percentual do ${ind}. “—” também quando o índice ficou zerado ou caiu.` }[modo];
    return `${termometro(modo)}<div class="fii-a-tabela-wrap"><table class="fii-a-tabela fii-a-mapa">
      <caption>${leitura} “—” é mês fora da janela comparável.${modo === "rel" ? "" : " Ano e Acumulado usam as mesmas cores com limites maiores."}</caption>
      <thead><tr><th scope="col">Ano</th>${MESES.map((m) => `<th scope="col">${m}</th>`).join("")}<th scope="col" class="fii-a-sep">Ano</th><th scope="col" class="fii-a-sep">Acumulado</th></tr></thead>
      <tbody>${(d.mapa_mensal || []).map((ano) => `<tr><th scope="row">${ano.ano}</th>${ano.meses.map((m) => celula(m.ativo_pct, m.indice_pct)).join("")}${celula(ano.ano_pct, ano.indice_ano_pct, "ano")}${celula(ano.acumulado_pct, ano.indice_acumulado_pct, "acum")}</tr>`).join("")}</tbody></table></div>`;
  }

  function renderizar(corpo, d, est) {
    const t = d.total || {}, p = d.periodo || {}, pre = d.preco || {}, real = d.real || null, co = d.correlacao || {};
    const risco = [
      ["Correlação diária vs. " + d.indice_rotulo, co.corr_diaria == null ? TRAV : numero(co.corr_diaria, 2), co.n_diario ? `${inteiro(co.n_diario)} pregões` : ""],
      ["Correlação mensal vs. " + d.indice_rotulo, co.corr_mensal == null ? TRAV : numero(co.corr_mensal, 2), co.n_mensal ? `${inteiro(co.n_mensal)} meses` : ""],
      ["Beta mensal vs. " + d.indice_rotulo, numero(co.beta_mensal, 2), ""],
      ["VaR 95% diário", pct(t.var_95_diaria_pct), "perda histórica em 1 dia"],
      ["Shortfall esperado 95%", pct(t.expected_shortfall_95_pct), "média das perdas além do VaR"],
      ["Assimetria / curtose", `${numero(t.assimetria, 2)} / ${numero(t.curtose_excesso, 2)}`, "distribuição dos resultados diários"],
      ["Ulcer", pct(t.ulcer_pct), "sofrimento no caminho, não só o fundo"],
      ["Pico → fundo do pior drawdown", `${dataBR(t.pico)} → ${dataBR(t.fundo)}`, t.dias_ate_o_fundo != null ? `${inteiro(t.dias_ate_o_fundo)} dias corridos até o fundo` : ""],
      ["Recuperação do pico", t.recuperado ? dataBR(t.recuperacao) : "não recuperou até o fim da janela", t.dias_de_recuperacao != null ? `${inteiro(t.dias_de_recuperacao)} dias corridos · ${inteiro(t.pregoes_de_recuperacao)} pregões` : ""],
    ];
    corpo.innerHTML = `
    <section class="fii-a-bloco fii-a-fundo" aria-labelledby="fii-a-titulo">
      <h3 id="fii-a-titulo">${e(d.ticker)} — ${d.fundo ? "rentabilidade no período" : "rentabilidade total reinvestida"}</h3>
      <p class="fii-a-periodo">${dataBR(p.inicio)} → ${dataBR(p.fim)} · comparável desde ${dataBR(p.total_desde)} · ${inteiro(p.pregoes_total)} pregões · fonte: ${e(d.fonte)}</p>
      <dl class="fii-a-kpis">
        ${kpi("Rentabilidade acumulada", pct(t.retorno_acumulado_pct), "", t.retorno_acumulado_pct)}
        ${kpi("CAGR ao ano", pct(t.cagr_pct), "", t.cagr_pct)}
        ${kpi("R$ 1.000 aplicados no início viram", brl0(d.valor_1000), d.fundo ? "nominais, antes do imposto" : "nominais, com reinvestimento")}
        ${kpi("Rentabilidade real (acima do IPCA)", real ? pct(real.retorno_real_pct) : TRAV, real ? `IPCA acumulado ${pct(real.ipca_acumulado_pct)} até ${dataBR(real.fim)}` : "sem IPCA na janela", real?.retorno_real_pct)}
        ${d.fundo ? "" : kpi("Só preço, sem proventos", pct(pre.retorno_comparavel_pct), `${dataBR(p.inicio)} → ${dataBR(p.fim)}`, pre.retorno_comparavel_pct)}
      </dl>
    </section>
    ${bloco("acum", "Acumulação", `Quanto viram 100 reais aplicados em ${dataBR(p.inicio)}${d.fundo ? "" : ", com proventos reinvestidos"}.`)}
    ${bloco("queda", "Quedas em relação ao pico", "Quanto o investimento estava abaixo do ponto mais alto até ali. Zero é recorde.")}
    ${bloco("jan", "Janelas móveis", '<span data-fa-placar></span>', seletor("anos", "Tamanho da janela", horizontes(d.diaria.t).map((a) => [a, `${a} ${a === 1 ? "ano" : "anos"}`]), est.anos))}
    <section class="fii-a-bloco" aria-labelledby="fii-a-cmp-titulo">
      <h3 id="fii-a-cmp-titulo">Comparativo com os índices</h3>
      ${tabelaComparativo(d)}
    </section>
    <section class="fii-a-bloco" aria-labelledby="fii-a-jan-titulo">
      <h3 id="fii-a-jan-titulo">Distribuição da rentabilidade</h3>
      ${tabelaJanelas(d)}
    </section>
    <section class="fii-a-bloco" aria-labelledby="fii-a-risco-titulo">
      <h3 id="fii-a-risco-titulo">Risco e correlação</h3>
      <dl class="fii-a-risco">${risco.map(([r, v, x]) => `<div><dt>${e(r)}</dt><dd class="num">${e(v)}${x ? `<small>${e(x)}</small>` : ""}</dd></div>`).join("")}</dl>
      ${tabelaMatriz(d)}
      ${co.disponivel === false && co.motivo ? `<p class="fii-a-nota">${e(d.indice_rotulo)} indisponível: ${e(co.motivo)}.</p>` : ""}
    </section>
    <section class="fii-a-bloco" aria-labelledby="fii-a-mapa-titulo">
      <div class="fii-a-cab"><h3 id="fii-a-mapa-titulo">Mapa mensal</h3>${seletor("mapa", "O que o mapa mostra", [["ret", "Rentabilidade"], ["dif", "Diferença"], ["rel", `% do ${e(d.indice_rotulo)}`]], est.mapa)}</div>
      <div data-fa-mapa-tab>${tabelaMapa(d, est.mapa)}</div>
    </section>
    ${(d.lacunas || []).length ? `<section class="fii-a-bloco fii-a-lacunas" aria-labelledby="fii-a-lac-titulo">
      <h3 id="fii-a-lac-titulo">O que falta ou foi cortado</h3><ul>${d.lacunas.map((l) => `<li>${e(l)}</li>`).join("")}</ul></section>` : ""}
    <details class="fii-a-metodologia"><summary>Metodologia e fontes</summary>
      <ul>${(d.metodologia || []).map((m) => `<li>${e(m)}</li>`).join("")}</ul>
      <p>Preço e rentabilidade total: ${e(d.fonte)}. A fonte de cada índice está no comparativo.</p>
    </details>`;
    ligarGraficos(corpo, d, est);
    const marcar = (nome, v) => corpo.querySelectorAll(`[data-fa-${nome}]`).forEach((b) => { const on = b.getAttribute(`data-fa-${nome}`) === String(v); b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    marcar("anos", est.anos);
    corpo.onclick = (ev) => {
      const anos = ev.target.closest("[data-fa-anos]"), mapa = ev.target.closest("[data-fa-mapa]");
      if (anos) { est.anos = Number(anos.dataset.faAnos); marcar("anos", est.anos); ligarGraficos(corpo, d, est); }
      if (mapa) { est.mapa = mapa.dataset.faMapa; marcar("mapa", est.mapa); corpo.querySelector("[data-fa-mapa-tab]").innerHTML = tabelaMapa(d, est.mapa); corpo.querySelector("[data-fa-mapa-tab] .fii-a-tabela-wrap").tabIndex = 0; }
    };
  }

  // nome: como chamar o ativo na tela quando o código não diz nada (fundo identificado por CNPJ)
  function montar(el, ticker, nome) {
    if (!el) return;
    const codigo = String(ticker || "").trim().toUpperCase(), tk = nome || codigo;
    let pedido = 0;
    const est = { anos: 1, mapa: "ret", ocultas: {} };
    el.innerHTML = `
    <section class="fii-a" aria-label="Análise de desempenho e risco de ${e(tk)}">
      <form class="fii-a-controles sem-ficha sem-escolha">
        <label>Índice de referência
          <select name="indice" aria-label="Índice de referência">
            <option value="CDI" selected>CDI</option>
          </select></label>
        <label>De <input type="date" name="desde" aria-label="Data inicial"></label>
        <label>Até <input type="date" name="ate" aria-label="Data final"></label>
        <details class="rt-menu fii-a-extras"><summary>Outros índices</summary><div class="rt-lista"></div></details>
        <button type="submit" class="fii-a-btn">Atualizar análise</button>
        <div class="fii-a-info">
          <button type="button" aria-expanded="false" aria-controls="fii-a-info-txt" aria-label="O que o índice de referência muda">i</button>
          <div id="fii-a-info-txt" role="note">
            <strong>O índice escolhido vira a régua da página</strong>
            <p>Ao trocar, ${e(tk)} passa a ser comparado com ele em:</p>
            <ul><li>Acumulação, Quedas e Janelas móveis: a segunda linha dos gráficos.</li>
              <li>Distribuição da rentabilidade: quantas vezes ${e(tk)} ganhou do índice.</li>
              <li>Risco e correlação: correlação e beta.</li>
              <li>Mapa mensal: o número de baixo, a diferença e o percentual.</li></ul>
            <p>Os números de ${e(tk)} não mudam. CDI, IPCA, IFIX e Ibovespa ficam sempre no comparativo; outro índice entra como linha extra.</p>
            <p>Em Outros índices, marque quantos quiser: eles entram como linhas a mais nos gráficos, no comparativo e na correlação, sem mudar a régua.</p>
            <p>De e Até mudam o período de tudo.</p>
          </div>
        </div>
      </form>
      <p class="fii-a-status" role="status" aria-live="polite">${tk ? `Carregando análise de ${e(tk)}…` : "Informe um ticker para ver a análise."}</p>
      <div class="fii-a-corpo"></div>
    </section>`;
    if (!tk) return;
    const form = el.querySelector("form.fii-a-controles");
    // passar o mouse mostra; clicar prende aberto até clicar de novo ou apertar Esc
    const info = form.querySelector(".fii-a-info"), prender = (v) => { info.classList.toggle("preso", v); info.firstElementChild.setAttribute("aria-expanded", v); };
    info.firstElementChild.onclick = () => prender(!info.classList.contains("preso"));
    info.onkeydown = (ev) => { if (ev.key === "Escape" && info.classList.contains("preso")) { ev.stopPropagation(); prender(false); } };
    const status = el.querySelector(".fii-a-status");
    const corpo = el.querySelector(".fii-a-corpo");

    async function carregar() {
      const meu = ++pedido;
      const dados = new FormData(form);
      const q = new URLSearchParams({
        ticker: codigo, indice: String(dados.get("indice") || "CDI"),
        desde: String(dados.get("desde") || ""), ate: String(dados.get("ate") || ""),
        extras: dados.getAll("extra").join(","),
      });
      status.textContent = `Carregando análise de ${tk}…`;
      el.setAttribute("aria-busy", "true");
      try {
        const resp = await fetch(`/api/fii/analise?${q}`, { cache: "no-store" });
        let d = await resp.json();
        if (meu !== pedido || !el.isConnected) return;
        el.removeAttribute("aria-busy");
        if (!resp.ok || !d || !d.ok) throw new Error((d && d.erro) || `HTTP ${resp.status}`);
        status.textContent = "";
        if (nome) d = { ...JSON.parse(JSON.stringify(d).replaceAll(codigo, JSON.stringify(nome).slice(1, -1))), fundo: true };
        renderizar(corpo, d, est);
        corpo.querySelectorAll(".fii-a-tabela-wrap").forEach(box => box.tabIndex = 0);
      } catch (err) {
        if (meu !== pedido || !el.isConnected) return;
        el.removeAttribute("aria-busy");
        status.textContent = "";
        corpo.innerHTML = `<div class="fii-a-erro" role="alert">
          <p><strong>Não deu para montar a análise de ${e(tk)}.</strong> ${e(err.message || err)}</p>
          <button type="button" class="fii-a-btn" data-fii-a-retry>Tentar de novo</button></div>`;
        corpo.querySelector("[data-fii-a-retry]")?.addEventListener("click", carregar);
      }
    }
    form.addEventListener("submit", (ev) => { ev.preventDefault(); carregar(); });
    const menu = form.querySelector(".fii-a-extras");
    // o índice de referência já está nos gráficos: some da lista de extras
    const semRepetir = () => menu.querySelectorAll("input").forEach((i) => {
      const igual = i.value === form.elements.indice.value;
      i.closest("label").hidden = igual;
      if (igual) i.checked = false;
    });
    form.querySelector('[name="indice"]').addEventListener("change", () => { semRepetir(); carregar(); });
    menu.addEventListener("change", carregar);
    menu.onkeydown = (ev) => { if (ev.key === "Escape" && menu.open) { ev.stopPropagation(); menu.open = false; menu.querySelector("summary").focus(); } };
    menu.onfocusout = (ev) => { if (ev.relatedTarget && !menu.contains(ev.relatedTarget)) menu.open = false; };
    carregar();
    window.Rentabilidade.listar().then((itens) => {
      const sel = form.querySelector('[name="indice"]');
      if (itens.length) sel.innerHTML = itens.map((b) => `<option value="${e(b.id)}" title="${e(b.nome)}"${b.id === sel.value ? " selected" : ""}>${e(b.rotulo)}</option>`).join("");
      menu.querySelector(".rt-lista").innerHTML = itens.map((b) => `<label title="${e(b.fonte)}"><input type="checkbox" name="extra" value="${e(b.id)}"><span>${e(b.rotulo)}<small>${e(b.nome)}</small></span></label>`).join("");
      semRepetir();
    });
  }

  window.FiiAnalise = { montar };
})();
