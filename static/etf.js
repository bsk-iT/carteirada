/* Ficha de ETF: cadastro, composição da carteira e fundos parecidos (ver src/etf_cvm.py).
   A composição também serve ao Fiagro (totais por tipo) e ao FI-Infra (aberta por dentro dos fundos investidos). */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const pct = (v, c = 2) => (v == null ? "—" : n(v, c) + "%");
  const sinal = (v) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + n(Math.abs(v)) + "%");
  const reais = (v) => {
    if (v == null) return "—";
    const a = Math.abs(v), s = v < 0 ? "−R$ " : "R$ ";
    return s + (a >= 1e9 ? n(a / 1e9) + " bi" : a >= 1e6 ? n(a / 1e6) + " mi" : a >= 1e3 ? n(a / 1e3, 0) + " mil" : n(a));
  };
  const dataBR = (s) => (s ? e(s.slice(0, 10).split("-").reverse().join("/")) : "—");
  const mesBR = (m) => (m ? `${m.slice(5, 7)}/${m.slice(0, 4)}` : "—");
  const cnpj = (v) => String(v || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
  const PAG = 15;

  async function pedir(rota, q) {
    const area = /^\d{14}/.test(q.ticker) ? "fundos" : "etf"; // fundo fora da bolsa é identificado pelo CNPJ
    try { return await (await fetch(`/api/${area}/${rota}?${new URLSearchParams(q)}`)).json(); } catch (_) { return { ok: false, erro: "Servidor local não respondeu." }; }
  }
  const espera = (el, txt) => { el.innerHTML = `<p class="muted" role="status">${txt}</p>`; };
  function falha(el, d, denovo) {
    el.innerHTML = `<div class="card" role="alert"><p>${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`;
    el.querySelector("button").onclick = denovo;
  }

  // a página redesenha a aba quando preços e índices chegam: a ficha já lida volta na hora
  const fichas = {};
  async function ficha(el, tk) {
    if (!fichas[tk]) {
      espera(el, "Consultando o cadastro na B3 e na CVM…");
      const d = await pedir("ficha", { ticker: tk });
      if (d.ok && d.cadastro_cvm) fichas[tk] = d;
      if (!el.isConnected) return;
      if (!d.ok) { falha(el, d, () => ficha(el, tk)); return; }
      pintarFicha(el, d);
    } else pintarFicha(el, fichas[tk]);
  }
  function pintarFicha(el, d) {
    const grupos = [
      ["Identificação", [["Nome", d.nome], ["Ticker", d.ticker], ["ISIN", d.isin], ["CNPJ", cnpj(d.cnpj)], ["Bolsa", "B3 (BVMF)"], ["Moeda", "Real (BRL)"]]],
      ["Fundo", [["Tipo na B3", d.tipo], ["Índice seguido", d.indice], ["Patrimônio líquido", d.patrimonio == null ? null : `${reais(d.patrimonio)}${d.patrimonio_data ? ` em ${dataBR(d.patrimonio_data)}` : ""}`],
        ["Constituído em", d.constituicao && dataBR(d.constituicao)], ["Situação", d.situacao]]],
      ["Quem cuida", [["Gestor", d.gestor], ["Administrador", d.administrador], ["Custodiante", d.custodiante], ["Auditor", d.auditor]]],
    ];
    el.innerHTML = `<section class="card"><div class="card-head-row"><h3>Dados do fundo</h3><span class="muted">B3 e CVM</span></div>
      ${d.cadastro_cvm ? "" : "<p>O cadastro da CVM não respondeu agora. Reabra a página para tentar de novo.</p>"}
      ${grupos.map(([t, itens]) => `<h4 class="fii-cad-tit">${t}</h4><dl class="fii-cadastro">${itens.map(([k, v]) => `<div><dt>${k}</dt><dd>${e(v || "Não informado")}</dd></div>`).join("")}</dl>`).join("")}
      <details><summary>O que ainda não aparece aqui</summary>
        <p>O que há dentro dos fundos do exterior (as ações do IVV, no IVVB11) e a taxa cobrada por eles. Os documentos entregues no Brasil não trazem esses dados.</p></details></section>
      <div data-etf-informes></div>`;
    informes(el.querySelector("[data-etf-informes]"), d.ticker);
  }

  const lidos = {};
  async function informes(el, tk) {
    if (!lidos[tk]) {
      espera(el, "Lendo os informes diários do fundo. A primeira vez leva de 10 segundos a um minuto…");
      const d = await pedir("informes", { ticker: tk });
      if (d.ok && !d.pendentes) lidos[tk] = d;
      if (!el.isConnected) return;
      if (!d.ok) { falha(el, d, () => informes(el, tk)); return; }
      pintarInformes(el, d);
    } else pintarInformes(el, lidos[tk]);
  }

  const pontos = (v) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + n(Math.abs(v)) + " p.p.");
  const tom = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  function pintarInformes(el, d) {
    if (d.vazio) { el.innerHTML = '<section class="card"><p>Este ETF ainda não entregou informe diário no sistema de documentos da B3 (FNET).</p></section>'; return; }
    const kpi = (r, v, s) => `<div class="fc-kpi"><dt>${r}</dt><dd class="fc-kpi-v">${v}</dd><dd class="fc-kpi-d">${s}</dd></div>`;
    const c = d.custo, r = d.retorno, ind = d.indice, comIndice = r.inicio?.indice_pct != null;
    const varia = d.cotistas && d.cotistas_ano ? (d.cotistas / d.cotistas_ano - 1) * 100 : null;
    const linha = (nome, x, sufixo = "") => `<tr><th scope="row">${nome}</th><td class="num ${tom(x[`fundo${sufixo}`])}">${sinal(x[`fundo${sufixo}`])}</td>${comIndice
      ? `<td class="num ${tom(x[`indice${sufixo}`])}">${sinal(x[`indice${sufixo}`])}</td><td class="num ${tom(x[`diferenca${sufixo === "_aa" ? "_aa" : ""}`])}">${pontos(x[`diferenca${sufixo === "_aa" ? "_aa" : ""}`])}</td>` : ""}</tr>`;
    const linhas = [r.doze_meses && linha("12 meses", r.doze_meses, "_pct"), r.inicio && linha(`Desde ${dataBR(r.inicio.de)}`, r.inicio, "_pct"),
      r.inicio?.fundo_aa != null && linha("Média ao ano", r.inicio, "_aa"), ...r.anos.map((x) => linha(`${x.ano}${x.parcial ? " *" : ""}`, x, "_pct"))].filter(Boolean);
    const vistas = [["cotistas", "Cotistas"], ["patrimonio", "Patrimônio"], ["cota", "Cota"]].filter(([k]) => k !== "cotistas" || d.cotistas != null);
    const teto = c ? Math.max(0.0001, ...c.partes.map((x) => Math.abs(x.pct))) : 1;
    el.innerHTML = `<section class="card fc-card"><div class="card-head-row"><h3>Cota, patrimônio e cotistas</h3><span class="muted">Informe diário de ${dataBR(d.dia)}</span></div>
        <dl class="fc-kpis">${kpi("Cota oficial", `R$ ${n(d.cota)}`, "patrimônio ÷ cotas")}${kpi("Patrimônio", reais(d.patrimonio), "no dia do informe")}
          ${kpi("Cotistas", n(d.cotistas, 0), d.cotistas == null ? "o fundo declara só a depositária" : varia == null ? "sem informe de um ano atrás" : `${sinal(varia)} em 12 meses`)}
          ${d.agio ? kpi("Preço contra a cota", sinal(d.agio.pct), `média de ${d.agio.dias} pregões`) : ""}</dl>
        <div class="fc-head"><h4 class="fc-h">Evolução por mês</h4><div class="seg" role="group" aria-label="O que mostrar na evolução">
          ${vistas.map(([k, t], i) => `<button type="button" class="seg-btn${i ? "" : " on"}" aria-pressed="${!i}" data-evolui="${k}">${t}</button>`).join("")}</div></div>
        <div data-evolucao></div>
        <p class="muted at-fonte">Fonte: informe diário que o administrador entrega à B3 e à CVM (FNET). A cota já considera desdobramentos.${d.agio ? " Preço acima da cota é ágio; abaixo, desconto. Em fundo do exterior, parte da diferença é o horário de cada mercado." : ""}</p></section>
      <section class="card fc-card"><div class="card-head-row"><h3>Quanto o fundo custa</h3>${d.regulamento ? `<a href="${e(d.regulamento.url)}" target="_blank" rel="noopener">Regulamento de ${dataBR(d.regulamento.data)}</a>` : ""}</div>
        ${c ? `<dl class="fc-kpis">${kpi("Custo ao ano", pct(c.pct), c.meses < 12 ? `projeção com ${c.meses} meses` : `de ${mesBR(c.de)} a ${mesBR(c.ate)}`)}${kpi("Em R$ 10.000", `R$ ${n(c.por_10_mil)}`, "por ano")}
          ${kpi("Patrimônio médio", reais(c.patrimonio_medio), "no período")}</dl>
        ${c.partes.map((x) => `<div class="fc-setor"><span class="fc-setor-nome">${e(x.nome)}</span><span class="fc-setor-trilha"><i style="width:${(Math.max(0, x.pct) / teto * 100).toFixed(1)}%"></i></span><b class="fc-num">${pct(x.pct, 3)}</b></div>`).join("")}
        <p class="muted at-fonte">É o que o fundo gastou de fato, pelos balancetes mensais, dividido pelo patrimônio médio. A cota já vem com esse custo descontado. A taxa anunciada está no regulamento.</p>
        <p class="muted at-fonte">Não entra: a taxa dos fundos em que ele investe, o imposto retido no exterior e o câmbio. A diferença para o índice mostra o efeito de tudo.${c.meses < 12 ? " Fundo novo gasta mais no começo: a projeção tende a cair." : ""}</p>`
          : "<p>Ainda não há três balancetes seguidos para medir o custo com segurança.</p>"}</section>
      <section class="card fc-card"><div class="card-head-row"><h3>${comIndice ? "Diferença para o índice" : "Rentabilidade da cota"}</h3><span class="muted">${e(ind?.nome || "Índice não informado")}</span></div>
        ${linhas.length ? `<div class="table-wrap" tabindex="0" role="region" aria-label="Rentabilidade da cota${comIndice ? " e do índice" : ""}"><table><thead><tr><th scope="col">Período</th><th scope="col" class="num">Fundo</th>${comIndice
          ? '<th scope="col" class="num">Índice</th><th scope="col" class="num">Diferença</th>' : ""}</tr></thead><tbody>${linhas.join("")}</tbody></table></div>` : `<p>${d.sem_valor ? "A B3 marcou proventos deste ETF, mas nenhuma fonte tem os valores: a rentabilidade sairia errada." : "O fundo ainda não tem dois informes para comparar."}</p>`}
        <p class="muted at-fonte">Rentabilidade da cota oficial com os proventos reinvestidos, não do preço na bolsa.${r.anos.some((x) => x.parcial) ? " * Ano incompleto." : ""}${comIndice ? ` Diferença em pontos percentuais. Índice: ${e(ind.fonte)}.${ind.nota ? ` ${e(ind.nota)}` : ""}`
          : ind?.sem_serie ? " O índice não respondeu agora: reabra a página para comparar." : " Este índice não tem série oficial aberta, e o app não compara com um parecido."}</p>
        ${d.retorno_desde ? `<p class="fc-nota">A conta começa em ${dataBR(d.retorno_desde)}: o fundo pagou proventos antes disso e o valor deles não foi publicado.</p>` : ""}
        ${d.pendentes ? '<p class="fc-nota">O histórico diário antigo ainda está sendo baixado. Até lá, o custo e os anos anteriores usam o fim de cada mês e podem mudar um pouco.</p>' : ""}</section>`;
    const K = { cotistas: [3, "Cotistas", (v) => n(v, 0)], patrimonio: [2, "Patrimônio", reais], cota: [1, "Cota", (v) => `R$ ${n(v)}`] };
    const pintar = (k) => {
      const [i, nome, fmt] = K[k];
      Grafico.montar(el.querySelector("[data-evolucao]"), { x: d.meses.map((m) => mesBR(m[0])), altura: 260, fmt, fmtEixo: k === "cota" ? (v) => n(v, 0) : k === "cotistas" ? (v) => n(v, 0) : (v) => reais(v).replace("R$ ", "").replace(/,0+(?!\d)/, ""),
        series: [{ id: k, nome, cor: Grafico.CORES[0], v: d.meses.map((m) => m[i]) }], aria: `${nome} de ${d.ticker} por mês` });
    };
    pintar(vistas[0][0]);
    el.querySelectorAll("[data-evolui]").forEach((b) => (b.onclick = () => {
      el.querySelectorAll("[data-evolui]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
      pintar(b.dataset.evolui);
    }));
  }

  const COLUNAS = [["nome", "Ativo", ""], ["tipo", "Tipo", ""], ["vencimento", "Vencimento", "num"], ["quantidade", "Quantidade", "num"], ["valor", "Valor", "num"], ["pct", "% do patrimônio", "num"]];

  async function carteira(el, tk, mes = "") {
    if (!el.querySelector("[data-etf-mes]")) espera(el, "Lendo a carteira na CVM. A primeira vez pode levar até um minuto…");
    el.setAttribute("aria-busy", "true");
    const pedido = (el._pedido = (el._pedido || 0) + 1), d = await pedir("carteira", { ticker: tk, mes });
    if (!el.isConnected || pedido !== el._pedido) return;
    el.removeAttribute("aria-busy");
    if (!d.ok) { falha(el, d, () => carteira(el, tk, mes)); return; }
    const est = { k: null, dir: -1 };
    let busca = "", pagina = 1, modo = "valor";
    const soma = d.tipos.reduce((s, t) => s + (t.pct || 0), 0);
    const temVenc = d.posicoes.some((p) => p.vencimento), cols = COLUNAS.filter(([k]) => k !== "vencimento" || temVenc), i = d.meses.indexOf(d.mes);
    const barras = (itens, nome) => { const teto = Math.max(0.01, ...itens.map((x) => Math.abs(x.pct || 0))); return itens.map((x) => `<div class="fc-setor"><span class="fc-setor-nome">${e(x[nome])}</span>
      <span class="fc-setor-trilha"><i style="width:${(Math.max(0, x.pct || 0) / teto * 100).toFixed(1)}%"></i></span><b class="fc-num">${pct(x.pct)}</b></div>`).join(""); };
    const kpi = (r, v, s) => `<div class="fc-kpi"><dt>${r}</dt><dd class="fc-kpi-v">${v}</dd><dd class="fc-kpi-d">${s}</dd></div>`;
    el.innerHTML = `<div class="fc-wrap">
      <section class="card fc-card"><div class="fc-head"><div class="fc-id"><h3 class="fc-titulo">Carteira de ${mesBR(d.mes)}</h3><p class="muted">Fonte: CVM, ${d.agregada ? "informe mensal de Fiagro" : "composição mensal da carteira (CDA)"}</p></div>
        <div class="fc-nav" role="group" aria-label="Escolha do mês"><button type="button" class="fc-btn" data-passo="-1" aria-label="Mês anterior" ${i <= 0 ? "disabled" : ""}>‹</button>
          <select class="fc-sel" data-etf-mes aria-label="Mês">${d.meses.map((m) => `<option value="${m}"${m === d.mes ? " selected" : ""}>${mesBR(m)}</option>`).reverse().join("")}</select>
          <button type="button" class="fc-btn" data-passo="1" aria-label="Mês seguinte" ${i >= d.meses.length - 1 ? "disabled" : ""}>›</button></div></div>
        ${d.ultimo_sigilo_ate && d.mes !== d.ultimo ? `<p class="fc-nota">Em ${mesBR(d.ultimo)} o fundo pediu sigilo dos itens à CVM${d.ultimo_sigilo_ate === "sim" ? "" : ` até ${dataBR(d.ultimo_sigilo_ate)}`}. O mês mostrado é o que você escolheu ou o último com a lista aberta.</p>` : ""}
        ${d.sigilo_ate ? `<p class="fc-nota">${pct(100 - d.aberta_pct, 1)} dos valores deste mês estão em sigilo: a CVM mostra o tipo, mas não o item.</p>` : ""}
        ${d.so_um_fundo && !d.por_dentro ? "<p class=\"fc-nota\">Este ETF investe quase tudo em outro fundo. A CVM mostra só a cota desse fundo, não o que há dentro dele.</p>" : ""}
        ${d.por_dentro ? `<p class="fc-nota">${d.por_dentro.length ? `Este fundo investe por meio de outros fundos da gestora. A lista mostra o que há dentro deles, na parte que cabe a ${/^\d{14}/.test(tk) ? "ele" : e(tk)}.`
          : "Este fundo investe por meio de outro fundo que não dá para abrir neste mês: a cota está em sigilo ou as posições publicadas não fecham com o patrimônio dele. A lista mostra só a cota."}</p>` : ""}
        ${d.agregada ? '<p class="fc-nota">A CVM publica o total de cada tipo de ativo, não os papéis um a um.</p>' : ""}
        ${Math.abs(soma - 100) >= 1 ? `<p class="fc-nota">Os itens publicados somam ${pct(soma, 1)} do patrimônio declarado. A diferença está no arquivo da CVM, então leia os pesos com cautela.</p>` : ""}
        <dl class="fc-kpis">${kpi("Patrimônio", reais(d.patrimonio), d.patrimonio == null ? "Não publicado neste mês" : "no fim do mês")}
          ${d.agregada ? kpi("Créditos vencidos", pct(d.vencidos_pct, 1), "do patrimônio, declarados à CVM") + kpi("Contas a pagar", pct(d.passivo_pct, 1), "do patrimônio")
            : kpi("Itens na carteira", n(d.itens, 0), "sem contar caixa, contas e futuros") + kpi("10 maiores", pct(d.top10_pct, 1), "do patrimônio")}</dl></section>
      <section class="card fc-card"><h4 class="fc-h">Por tipo</h4>${barras(d.tipos, "tipo")}
        <p class="muted at-fonte">Percentual ${d.base === "patrimonio" ? "do patrimônio" : "da soma da carteira"}. Contas a pagar entram com sinal negativo.${d.por_dentro && d.tipos.some((t) => t.tipo === "Caixa" && t.pct > 20) ? " Caixa e contas a pagar altos ao mesmo tempo costumam ser operações compromissadas nas duas pontas, que quase se anulam." : ""}${d.emprestado_pct > 0 ? ` ${pct(d.emprestado_pct, 1)} do patrimônio está em ativos emprestados, que continuam sendo do fundo.` : ""}</p></section>
      ${d.prazos?.length ? `<section class="card fc-card"><h4 class="fc-h">Prazo dos ativos</h4>${barras(d.prazos, "prazo")}<p class="muted at-fonte">Percentual do patrimônio, pelo prazo de recebimento que o fundo declara à CVM. Alguns fundos incluem caixa e cotas nessa conta.</p></section>` : ""}
      ${d.indices?.length ? `<section class="card fc-card"><h4 class="fc-h">Debêntures por índice</h4>${barras(d.indices, "indice")}<p class="muted at-fonte">Percentual do patrimônio, pelo índice de emissão de cada debênture. Índice e emissor: Sistema Nacional de Debêntures. O fundo pode trocar o índice com derivativos, que não entram aqui.</p></section>` : ""}
      ${d.por_dentro?.length ? `<section class="card fc-card"><h4 class="fc-h">Fundos por onde investe</h4>${barras(d.por_dentro, "nome")}</section>` : ""}
      ${d.setores.length ? `<section class="card fc-card"><h4 class="fc-h">Ações por setor</h4>${barras(d.setores, "setor")}<p class="muted at-fonte">Percentual do patrimônio. O setor vem do catálogo do Mercado, não da CVM.</p></section>` : ""}
      <section class="card fc-card"><div class="fc-head"><h4 class="fc-h">Evolução desde ${mesBR(d.meses[0])}</h4><div class="seg" role="group" aria-label="Unidade da evolução">
        <button type="button" class="seg-btn on" aria-pressed="true" data-modo="valor">R$</button><button type="button" class="seg-btn" aria-pressed="false" data-modo="pct">% da carteira</button></div></div><div data-serie></div>
        <p class="muted at-fonte">Soma dos ativos do fundo, sem descontar contas a pagar.</p></section>
      <section class="card fc-card"><h4 class="fc-h">Lista completa</h4><div class="fc-filtros"><input class="fc-inp" type="search" aria-label="Buscar na carteira" placeholder="Buscar por ativo, empresa ou tipo"></div><div data-lista></div></section></div>`;

    const lista = el.querySelector("[data-lista]");
    const pintar = () => {
      const q = busca.trim().toLowerCase(), todos = Ordem.aplicar(d.posicoes.filter((p) => `${p.nome} ${p.empresa || ""} ${p.tipo}`.toLowerCase().includes(q)), est);
      const paginas = Math.max(1, Math.ceil(todos.length / PAG));
      pagina = Math.min(pagina, paginas);
      const cel = { nome: (p) => `<th scope="row">${p.codigo ? `<button type="button" class="link-btn" data-abrir="${e(p.codigo)}">${e(p.nome)}</button>` : e(p.nome)}${p.empresa ? `<small>${e(p.empresa)}</small>` : ""}</th>`,
        tipo: (p) => `<td>${e(p.tipo)}${p.emprestado_pct ? `<small class="fc-sub">${pct(p.emprestado_pct, 1)} emprestado</small>` : ""}</td>`, vencimento: (p) => `<td class="num">${dataBR(p.vencimento)}</td>`,
        quantidade: (p) => `<td class="num">${p.quantidade ? n(p.quantidade, Number.isInteger(p.quantidade) ? 0 : 2) : "—"}</td>`, valor: (p) => `<td class="num" title="R$ ${n(p.valor)}">${reais(p.valor)}</td>`, pct: (p) => `<td class="num">${pct(p.pct)}</td>` };
      lista.innerHTML = `<div class="table-wrap fii-pares" tabindex="0" role="region" aria-label="Carteira de ${e(tk)}"><table><thead>${Ordem.cabecalho(cols, est)}</thead>
        <tbody>${todos.slice((pagina - 1) * PAG, pagina * PAG).map((p) => `<tr>${cols.map(([k]) => cel[k](p)).join("")}</tr>`).join("") || `<tr><td colspan="${cols.length}" class="muted">Nada encontrado com essa busca.</td></tr>`}</tbody></table></div>
        <div class="fc-pager"><button type="button" class="fc-btn" data-pag="-1" ${pagina <= 1 ? "disabled" : ""}>Anterior</button><span class="muted" role="status">Página ${pagina} de ${paginas} · ${todos.length} ${todos.length === 1 ? "item" : "itens"}</span>
        <button type="button" class="fc-btn" data-pag="1" ${pagina >= paginas ? "disabled" : ""}>Próxima</button></div>`;
    };
    lista.onclick = (ev) => {
      const p = ev.target.closest("[data-pag]"), th = ev.target.closest("th[data-ord]");
      if (p) { pagina += Number(p.dataset.pag); pintar(); }
      else if (Ordem.clicar(ev, est)) { pagina = 1; pintar(); lista.querySelector(`th[data-ord="${th.dataset.ord}"] button`)?.focus({ preventScroll: true }); }
    };
    el.querySelector("input[type=search]").oninput = (ev) => { busca = ev.target.value; pagina = 1; pintar(); };
    pintar();

    const total = {};
    d.serie.forEach((p) => Object.entries(p.tipos).forEach(([t, v]) => { total[t] = (total[t] || 0) + v; }));
    const tipos = Object.keys(total).sort((a, b) => total[b] - total[a]), ocultas = new Set();
    const serie = () => {
      const p100 = modo === "pct", soma = d.serie.map((p) => Object.values(p.tipos).reduce((s, v) => s + v, 0));
      Grafico.montar(el.querySelector("[data-serie]"), { x: d.serie.map((p) => mesBR(p.mes)), empilhar: true, maximo: p100 ? 100 : null, altura: 300, ocultas, marcar: mesBR(d.mes),
        series: tipos.map((t, k) => ({ id: t, nome: t, cor: Grafico.CORES[k % Grafico.CORES.length], v: d.serie.map((p, j) => (p100 ? ((p.tipos[t] || 0) / soma[j]) * 100 : p.tipos[t] || 0)) })),
        fmt: p100 ? (v) => pct(v) : reais, fmtEixo: p100 ? (v) => pct(v, 0) : reais, aria: `Evolução da carteira de ${tk} por tipo de ativo` });
    };
    serie();
    el.querySelectorAll("[data-modo]").forEach((b) => (b.onclick = () => {
      modo = b.dataset.modo;
      el.querySelectorAll("[data-modo]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
      serie();
    }));
    el.querySelector("[data-etf-mes]").onchange = (ev) => carteira(el, tk, ev.target.value);
    el.querySelectorAll("[data-passo]").forEach((b) => (b.onclick = () => carteira(el, tk, d.meses[i + Number(b.dataset.passo)])));
  }

  const COL_SIM = [["ticker", "Ticker", ""], ["comum_pct", "Carteira em comum", "num"], ["patrimonio", "Patrimônio", "num"], ["preco", "Preço", "num"], ["ano_pct", "Preço em 12 meses", "num"], ["volume_dia", "Volume no dia", "num"]];
  async function similares(el, tk) {
    espera(el, "Comparando carteiras. A primeira vez pode levar meio minuto…");
    const d = await pedir("similares", { ticker: tk });
    if (!el.isConnected) return;
    if (!d.ok) { falha(el, d, () => similares(el, tk)); return; }
    const est = { k: null, dir: -1 }, [eu, ...outros] = d.fundos;
    const linha = (x, este) => `<tr${este ? ' class="fii-pares-eu"' : ""}><th scope="row">${este ? e(x.ticker) : `<button type="button" class="link-btn" data-abrir="${e(x.ticker)}">${e(x.ticker)}</button>`}<small>${este ? "este fundo" : e(x.nome)}</small></th>
      <td class="num">${pct(x.comum_pct, 1)}</td><td class="num">${reais(x.patrimonio)}</td><td class="num">${x.preco == null ? "—" : "R$ " + n(x.preco)}</td>
      <td class="num ${x.ano_pct > 0 ? "pos" : x.ano_pct < 0 ? "neg" : ""}">${sinal(x.ano_pct)}</td><td class="num">${reais(x.volume_dia)}</td></tr>`;
    el.innerHTML = `<section class="card fii-pares"><div class="card-head-row"><h3>ETFs similares</h3><span class="muted">${e(d.grupo)} na B3${d.mes ? ` · carteiras de ${mesBR(d.mes)}` : ""}</span></div>
      <p class="muted">${outros.length < d.total ? `${outros.length} de ${d.total}` : d.total} ETFs do mesmo tipo, ${d.comparou ? "dos que têm mais carteira em comum aos que têm menos" : "começando pelos que também investem por meio de outro fundo, do maior patrimônio ao menor. A CVM não mostra o que há dentro desses fundos, então não dá para comparar o conteúdo"}.</p>
      <div class="table-wrap" tabindex="0" role="region" aria-label="ETFs similares a ${e(tk)}"><table><thead>${Ordem.cabecalho(COL_SIM, est)}</thead><tbody></tbody></table></div>
      <p class="muted at-fonte">Carteira em comum soma, ativo por ativo, o menor dos dois pesos: 100% é carteira igual, 0% é nada em comum. “—” é carteira em sigilo, não publicada ou aplicada em outro fundo.</p>
      <p class="muted at-fonte">Carteira e patrimônio: CVM. Preço, variação e volume: catálogo do Mercado${d.cotacao ? ` de ${dataBR(d.cotacao)}` : ", ainda não sincronizado"}. A variação não inclui proventos.</p></section>`;
    const corpo = el.querySelector("tbody"), pintar = () => { corpo.innerHTML = linha(eu, true) + Ordem.aplicar(outros, est).map((x) => linha(x)).join(""); };
    el.querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, est)) pintar(); };
    pintar();
  }
  window.Etf = { ficha, carteira, similares };
})();
