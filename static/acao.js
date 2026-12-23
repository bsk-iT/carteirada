/* Ação: balanços oficiais da CVM, cadastro da empresa e quem tem o papel na carteira (ver src/acao_cvm.py). */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c });
  const reais = (v) => {
    if (v == null) return "—";
    const a = Math.abs(v), s = v < 0 ? "−R$ " : "R$ ";
    return s + (a >= 1e12 ? n(a / 1e12) + " tri" : a >= 1e9 ? n(a / 1e9) + " bi" : a >= 1e6 ? n(a / 1e6) + " mi" : a >= 1e3 ? n(a / 1e3, 0) + " mil" : n(a));
  };
  const FMT = { r: reais, p: (v) => (v == null ? "—" : n(v, 1).replace("-", "−") + "%"), x: (v) => (v == null ? "—" : n(v).replace("-", "−") + "×"), a: (v) => (v == null ? "—" : (v < 0 ? "−R$ " : "R$ ") + n(Math.abs(v))) };
  const dataBR = (s) => (s ? e(s.slice(0, 10).split("-").reverse().join("/")) : "—");
  const cnpj = (v) => String(v || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
  async function pedir(rota, q) {
    try { return await (await fetch(`/api/acao/${rota}?${new URLSearchParams(q)}`)).json(); } catch (_) { return { ok: false, erro: "Servidor local não respondeu." }; }
  }
  const espera = (el, txt) => { el.innerHTML = `<p class="muted" role="status">${txt}</p>`; };
  function falha(el, d, denovo) {
    el.innerHTML = `<div class="card" role="alert"><p>${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`;
    el.querySelector("button").onclick = denovo;
  }

  // ------------------------------------------------------------ balanços
  const GRUPOS = [
    ["Resultado", [["receita", "Receita", "r"], ["lucro_bruto", "Lucro bruto", "r"], ["ebit", "EBIT", "r"], ["lucro_liquido", "Lucro líquido", "r"], ["lpa", "Lucro por ação", "a"]]],
    ["Margens", [["margem_bruta", "Margem bruta", "p"], ["margem_ebit", "Margem EBIT", "p"], ["margem_liquida", "Margem líquida", "p"]]],
    ["Balanço", [["ativo_total", "Ativo total", "r"], ["pl_controladores", "Patrimônio líquido", "r"], ["divida_total", "Empréstimos e financiamentos", "r"], ["caixa", "Caixa", "r"], ["ativo_circulante", "Ativo circulante", "r"], ["passivo_circulante", "Passivo circulante", "r"]]],
    ["Rentabilidade e estrutura", [["roe", "ROE · 12 meses", "p"], ["roa", "ROA · 12 meses", "p"], ["liquidez_corrente", "Liquidez corrente", "x"], ["endividamento", "Passivo sobre o ativo", "p"]]],
    ["Caixa", [["fco", "Caixa das operações", "r"], ["fci", "Caixa de investimentos", "r"], ["fcf", "Caixa de financiamentos", "r"], ["conversao", "Caixa das operações ÷ lucro", "x"]]],
    ["Para onde foi a riqueza criada", [["valor_adicionado", "Valor adicionado", "r"], ["parcela_pessoal", "Pessoal", "p"], ["parcela_impostos", "Impostos", "p"], ["parcela_terceiros", "Juros e aluguéis", "p"], ["parcela_proprios", "Sócios e lucro retido", "p"]]],
    ["Proventos", [["declarados", "Dividendos e JCP declarados", "r"], ["payout", "Payout", "p"]]],
  ];

  async function balancos(el, tk) {
    const est = { modo: "anos", linha: "lucro_liquido" };
    espera(el, "Lendo os balanços da CVM…");
    let d;
    async function carregar() {
      const novo = await pedir("balancos", { ticker: tk });
      if (!el.isConnected) return;
      if (!novo.ok && novo.lendo) { espera(el, "Baixando os balanços na CVM pela primeira vez. Leva cerca de um minuto…"); setTimeout(carregar, 4000); return; }
      if (!novo.ok) { falha(el, novo, () => balancos(el, tk)); return; }
      const mudou = !d || novo.anos.length !== d.anos.length || novo.trimestres.length !== d.trimestres.length || novo.lendo !== d.lendo;
      d = novo;
      if (mudou) pintar();
      if (d.lendo) setTimeout(() => { if (el.isConnected) carregar(); }, 5000);
    }
    function pintar() {
      const docs = el.querySelector("[data-doc]"), aberto = docs?.value;
      if (!d[est.modo].length) est.modo = est.modo === "anos" ? "trimestres" : "anos";
      const periodos = d[est.modo], tem = (k) => periodos.some((x) => x[k] != null);
      const linhas = GRUPOS.map(([g, itens]) => [g, itens.filter(([k]) => tem(k))]).filter(([, i]) => i.length);
      const faltam = GRUPOS.flatMap(([, i]) => i).filter(([k]) => !tem(k)).map(([, r]) => r);
      if (!linhas.length) { falha(el, { erro: `O balanço de ${tk} na CVM não tem as contas que esta tela usa.` }, () => balancos(el, tk)); return; }
      if (!tem(est.linha)) est.linha = linhas[0][1][0][0];
      const quando = (k) => periodos.filter((x) => x[k]).map((x) => e(x.rotulo)).join(", ");
      const nome = (k, r) => (k === "receita" && d.financeiro ? d.nome_receita : k === "lpa" && d.por_unit ? "Lucro por unit" : r);
      const base = [...new Set(periodos.map((x) => x.base))];
      el.innerHTML = `<div class="fc-wrap">
        <section class="card fc-card"><div class="fc-head"><div class="fc-id"><h3 class="fc-titulo" data-titulo></h3><p class="muted">Clique numa linha da tabela para ver no gráfico.</p></div>
          <div class="seg" role="group" aria-label="Período">${[["anos", "Anual"], ["trimestres", "Trimestral"]].map(([k, t]) => `<button type="button" class="seg-btn${est.modo === k ? " on" : ""}" aria-pressed="${est.modo === k}" data-modo="${k}"${d[k].length ? "" : " disabled"}>${t}</button>`).join("")}</div></div>
          ${d.lendo ? '<p class="fc-nota" role="status">Ainda baixando exercícios antigos. A tabela cresce sozinha.</p>' : ""}<div data-graf></div></section>
        <section class="card fc-card"><h4 class="fc-h">${est.modo === "anos" ? "Por exercício" : "Por trimestre"}</h4>
          <div class="table-wrap" tabindex="0" role="region" aria-label="Indicadores de ${e(tk)}"><table class="ind-tab bl-tab"><thead><tr><th scope="col">Indicador</th>${periodos.map((x) => `<th scope="col" class="num">${e(x.rotulo)}</th>`).join("")}</tr></thead>
          ${linhas.map(([g, itens]) => `<tbody><tr class="bl-grupo"><th scope="colgroup" colspan="${periodos.length + 1}"><span>${g}</span></th></tr>${itens.map(([k, r, f]) => `<tr class="ind-linha${k === est.linha ? " on" : ""}" data-linha="${k}"><th scope="row"><button type="button" class="link-btn" aria-pressed="${k === est.linha}">${e(nome(k, r))}</button></th>${periodos.map((x) => `<td class="num${x[k] < 0 ? " neg" : ""}">${FMT[f](x[k])}</td>`).join("")}</tr>`).join("")}</tbody>`).join("")}</table></div>
          <p class="muted at-fonte">Fonte: CVM, ${est.modo === "anos" ? "demonstrações anuais (DFP)" : "informações trimestrais (ITR). O 4º trimestre é o ano menos os nove meses anteriores"}. ${base.length > 1 ? "Consolidado quando a empresa publica; senão, individual." : base[0] === "ind" ? "Balanço individual: a empresa não publica consolidado." : "Balanço consolidado."}</p>
          ${quando("sem_divisao") ? `<p class="muted at-fonte">Em ${quando("sem_divisao")} a empresa não separou a parte dos sócios minoritários: o lucro mostrado é o total. O ROE de ${quando("roe_total")} usa lucro e patrimônio totais.</p>` : ""}
          ${faltam.length ? `<p class="muted at-fonte">Sem dado nesta empresa: ${e(faltam.join(", ").toLowerCase())}.${d.financeiro ? " Banco e seguradora usam outro plano de contas, onde essas medidas não existem ou não fazem sentido." : ""}</p>` : ""}
          <details><summary>Como ler estes números</summary>
            <p>Lucro líquido, ROE e patrimônio são a parte dos acionistas da empresa, sem os sócios minoritários das controladas. Quando a empresa não informa essa divisão, um aviso abaixo da tabela diz em quais períodos.</p>
            <p>ROE e ROA usam o lucro de 12 meses sobre o patrimônio e o ativo do fim do período.</p>
            <p>Lucro por ação é o que a empresa declarou na época, sem ajuste por desdobramento. Para comparar anos, use o da aba Indicadores.</p>
            <p>Caixa de investimentos inclui aplicações financeiras e compra de empresas. Por isso não aparece aqui um “caixa livre” somando os dois.</p>
            <p>Dividendos e JCP declarados vêm da demonstração do valor adicionado e pertencem ao lucro daquele ano, mesmo que pagos depois. Dividendo tirado de reservas de anos anteriores não entra, por isso o payout pode ficar abaixo do que caiu na conta.</p></details></section>
        <section class="card fc-card"><div class="fc-head"><h4 class="fc-h">Demonstrativos completos</h4><select class="fc-sel" data-doc aria-label="Documento">${d.documentos.map((x) => `<option value="${x.doc}|${x.ref}">${x.doc === "DFP" ? "Ano" : "Trimestre"} até ${dataBR(x.ref)}</option>`).join("")}</select></div><div data-demo></div></section></div>`;
      if (aberto) el.querySelector("[data-doc]").value = aberto;
      const wrap = el.querySelector(".bl-tab").parentElement;
      wrap.scrollLeft = wrap.scrollWidth;
      el.querySelectorAll("[data-modo]").forEach((b) => (b.onclick = () => { est.modo = b.dataset.modo; pintar(); el.querySelector(`[data-modo="${est.modo}"]`).focus({ preventScroll: true }); }));
      el.querySelector(".bl-tab").onclick = (ev) => {
        const l = ev.target.closest("[data-linha]");
        if (!l) return;
        est.linha = l.dataset.linha;
        el.querySelectorAll("[data-linha]").forEach((x) => { const on = x === l; x.classList.toggle("on", on); x.querySelector("button").setAttribute("aria-pressed", on); });
        grafico();
      };
      const grafico = () => {
        const [, r, f] = GRUPOS.flatMap(([, i]) => i).find(([k]) => k === est.linha), rot = nome(est.linha, r);
        el.querySelector("[data-titulo]").textContent = rot;
        Grafico.montar(el.querySelector("[data-graf]"), { x: periodos.map((x) => x.rotulo), barras: true, altura: 240, fmt: FMT[f], fmtEixo: (v) => FMT[f](v).replace("R$ ", "").replace(/,00(?!\d)/, ""), aria: `${rot} de ${tk} por período`,
          series: [{ id: est.linha, nome: rot, cor: Grafico.CORES[0], v: periodos.map((x) => x[est.linha]) }] });
      };
      grafico();
      const sel = el.querySelector("[data-doc]");
      sel.onchange = () => demonstrativo(el.querySelector("[data-demo]"), tk, sel.value);
      demonstrativo(el.querySelector("[data-demo]"), tk, sel.value);
    }
    carregar();
  }

  let tabelaAberta = "DRE";
  async function demonstrativo(el, tk, valor) {
    const [doc, ref] = valor.split("|"), pedido = (el._pedido = (el._pedido || 0) + 1);
    const d = await pedir("demonstrativo", { ticker: tk, doc, ref });
    if (!el.isConnected || pedido !== el._pedido) return;
    if (!d.ok) { falha(el, d, () => demonstrativo(el, tk, valor)); return; }
    let ativa = (d.tabelas.find((t) => t.id === tabelaAberta) || d.tabelas.find((t) => t.id.startsWith(tabelaAberta.replace(/\d+$/, ""))) || d.tabelas[0]).id, busca = "";
    el.innerHTML = `<div class="seg bl-demos" role="group" aria-label="Demonstrativo">${d.tabelas.map((t) => `<button type="button" class="seg-btn" data-t="${t.id}">${e(t.nome)}</button>`).join("")}</div>
      <div class="fc-filtros"><input class="fc-inp" type="search" aria-label="Buscar conta" placeholder="Buscar conta pelo nome ou código"></div><div class="fc-twrap" tabindex="0" role="region" aria-label="Contas"></div>
      <p class="muted at-fonte">${d.base === "con" ? "Consolidado" : "Individual"} · versão ${d.versao} entregue à CVM. Contas zeradas ficam de fora.</p>`;
    const pintar = () => {
      const t = d.tabelas.find((x) => x.id === ativa), q = busca.trim().toLowerCase();
      tabelaAberta = ativa;
      el.querySelectorAll("[data-t]").forEach((b) => { const on = b.dataset.t === ativa; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
      const contas = t.contas.filter(([cd, ds]) => !q || `${cd} ${ds}`.toLowerCase().includes(q));
      el.querySelector(".fc-twrap").innerHTML = `<table class="fc-tab"><thead><tr><th scope="col">Conta</th><th scope="col">Descrição</th><th scope="col" class="fc-num">Valor</th></tr></thead><tbody>${contas.map(([cd, ds, v]) => {
        const nivel = cd.split(".").length - 1;
        return `<tr${nivel <= 1 ? ' class="bl-raiz"' : ""}><td class="num">${e(cd)}</td><td style="padding-left:${10 + Math.max(0, nivel - 1) * 14}px">${e(ds)}</td><td class="fc-num${v < 0 ? " neg" : ""}" title="R$ ${n(v)}">${cd.startsWith("3.99") ? FMT.a(v) : reais(v)}</td></tr>`;
      }).join("") || '<tr><td colspan="3" class="muted">Nenhuma conta com essa busca.</td></tr>'}</tbody></table>`;
    };
    el.querySelector(".bl-demos").onclick = (ev) => { const b = ev.target.closest("[data-t]"); if (b) { ativa = b.dataset.t; pintar(); } };
    el.querySelector("input").oninput = (ev) => { busca = ev.target.value; pintar(); };
    pintar();
  }

  // ------------------------------------------------------------ empresa e quem tem
  const guardado = {};   // a página redesenha o Resumo quando preços e crises chegam
  async function comMemoria(el, tk, rota, pintar, txt) {
    const k = rota + tk;
    if (guardado[k]) { pintar(el, guardado[k], tk); return; }
    espera(el, txt);
    const d = await pedir(rota, { ticker: tk });
    if (d.ok && !d.lendo) guardado[k] = d;
    if (!el.isConnected) return;
    if (!d.ok) { el.innerHTML = ""; return; }
    pintar(el, d, tk);
    if (d.lendo) setTimeout(() => { if (el.isConnected) comMemoria(el, tk, rota, pintar, txt); }, 8000);
  }
  function pintarEmpresa(el, d) {
    const site = d.site && (/^https?:\/\//i.test(d.site) ? d.site : /^[\w.-]+\.[a-z]{2,}(\/|$)/i.test(d.site) ? "https://" + d.site : "");
    const grupos = [
      ["Identificação", [["Nome", d.nome], ["CNPJ", cnpj(d.cnpj)], ["Código CVM", d.codigo_cvm], ["Setor na CVM", d.setor], ["Constituída em", d.constituicao && dataBR(d.constituicao)], ["Controle", d.controle], ["Site", site]]],
      ["Papel", [["Tipo", d.papel], ["Composição da unit", d.composicao], ["ISIN", d.isin], ["Segmento de listagem", d.segmento], ["Listada desde", d.listagem && dataBR(d.listagem)],
        [d.acoes ? `Ações em circulação em ${e(d.acoes_ano)}` : "Ações em circulação", d.acoes && Math.round(d.acoes).toLocaleString("pt-BR")]]],
      ["Quem cuida", [["Auditor", d.auditor], ["Escriturador", d.escriturador]]],
    ];
    const item = ([k, v]) => (v ? `<div><dt>${k}</dt><dd>${k === "Site" ? `<a href="${e(v)}" target="_blank" rel="noopener noreferrer">${e(v.replace(/^https?:\/\/|\/$/g, ""))}</a>` : e(v)}</dd></div>` : "");
    el.innerHTML = `<section class="card"><div class="card-head-row"><h3>Dados da empresa</h3><span class="muted">CVM · cadastro de ${e((d.referencia || "").slice(0, 4))}</span></div>${d.atividade ? `<p>${e(d.atividade)}</p>` : ""}
      ${grupos.map(([t, i]) => `<h4 class="fii-cad-tit">${t}</h4><dl class="fii-cadastro">${i.map(item).join("")}</dl>`).join("")}</section>`;
  }

  const mes = (m) => (m ? `${m.slice(5, 7)}/${m.slice(0, 4)}` : "");
  function pintarQuemTem(el, d, tk) {
    const bloco = (itens, titulo, sub, linha, vazio) => `<section class="card fii-pares ac-tem"><div class="card-head-row"><h3>${titulo}</h3><span class="muted">${sub}</span></div>
      ${itens.length ? `<div class="table-wrap" tabindex="0" role="region" aria-label="${titulo}"><table><thead><tr><th scope="col">${linha}</th><th scope="col" class="num">Peso</th><th scope="col" class="num">Valor</th></tr></thead><tbody></tbody></table></div>${itens.length > 8 ? '<button type="button" class="link-btn" data-mais></button>' : ""}` : `<p class="muted">${vazio}</p>`}</section>`;
    const etfs = d.etfs.itens;
    el.innerHTML = `<div class="at-grid2">${bloco(etfs, "ETFs que têm " + e(tk), etfs.length ? `${etfs.length} · ${mes(d.etfs.mes)}` : "", "ETF", d.etfs.mes ? "Nenhum ETF brasileiro com posição direta." : "A carteira dos ETFs ainda não foi lida. Abra a aba Composição de qualquer ETF.")}
      ${bloco(d.fundos, "Fundos que têm " + e(tk), d.mes ? `${Number(d.total).toLocaleString("pt-BR")} · ${mes(d.mes)}` : "", "Fundo", d.lendo ? "Lendo a carteira dos fundos na CVM…" : "Nenhum fundo com posição direta.")}</div>
      <p class="muted at-fonte">Fonte: CVM, carteira mensal dos fundos. Só posição direta: fundo que investe por meio de outro não entra.${d.mes ? ` Os fundos podem esconder a carteira por 90 dias, por isso o mês é ${mes(d.mes)}.` : ""}${d.total > d.fundos.length ? ` A lista mostra os ${d.fundos.length} com maior peso.` : ""}</p>`;
    [[etfs, (x) => `<button type="button" class="link-btn" data-abrir="${e(x.ticker)}">${e(x.ticker)}</button><small>${e(x.nome)}</small>`], [d.fundos, (x) => `${e(x.nome)}<small>${cnpj(x.cnpj)}</small>`]].forEach(([itens, nome], i) => {
      const box = el.querySelectorAll(".fii-pares")[i], corpo = box.querySelector("tbody"), mais = box.querySelector("[data-mais]");
      if (!corpo) return;
      let todos = false;
      const pintar = () => {
        corpo.innerHTML = itens.slice(0, todos ? undefined : 8).map((x) => `<tr><th scope="row">${nome(x)}</th><td class="num">${n(x.pct)}%</td><td class="num">${reais(x.valor)}</td></tr>`).join("");
        if (mais) mais.textContent = todos ? "Mostrar menos" : `Ver os ${itens.length}`;
      };
      if (mais) mais.onclick = () => { todos = !todos; pintar(); };
      pintar();
    });
  }
  window.Acao = {
    balancos,
    empresa: (el, tk) => comMemoria(el, tk, "empresa", pintarEmpresa, "Consultando o cadastro na CVM…"),
    quemTemDebenture: (el, tk) => comMemoria(el, tk, "../debentures/quem-tem", pintarQuemTem, "Vendo quem tem o papel na carteira…"),
    quemTem: (el, tk) => comMemoria(el, tk, "quem-tem", pintarQuemTem, "Vendo quem tem o papel na carteira…"),
  };
})();
