/* Tesouro Direto: lista do que está à venda e ficha de cada título (ver src/titulos_publicos.py).
   A ficha é montada pelas peças comuns de ficha.js. */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const pct = (v) => (v == null ? "—" : n(v) + "%");
  const sinal = (v) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + n(Math.abs(v)) + "%");
  const tom = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  const rs = (v) => (v == null ? "—" : "R$ " + n(v));
  const reais = (v) => (v >= 1e9 ? `R$ ${n(v / 1e9)} bi` : v >= 1e6 ? `R$ ${n(v / 1e6)} mi` : rs(v));
  const dataBR = (s) => (s ? e(s.slice(0, 10).split("-").reverse().join("/")) : "—");
  const $ = (id) => document.getElementById(id);
  const COLUNAS = [["nome", "Título", ""], ["taxa", "Taxa para comprar", "num"], ["pu", "Preço de compra", "num"], ["minimo", "Mínimo", "num"], ["pu_resgate", "Preço de venda", "num"], ["venc", "Vencimento", "num"], ["m12", "12 meses", "num"]];
  const JUROS = { semestral: "juros a cada seis meses", mensal: "renda mensal no fim", "no fim": "paga tudo no vencimento" };
  const EXPLICA = {
    "Tesouro Selic": "Acompanha a Selic e quase não oscila. É o título público mais usado para reserva de emergência.",
    "Tesouro Reserva": "Acompanha a Selic, com compra a partir de R$ 1.",
    "Tesouro Prefixado": "A taxa fica travada no dia da compra. Quem vende antes do vencimento pode ganhar ou perder.",
    "Tesouro Prefixado com Juros Semestrais": "A taxa fica travada e parte do ganho cai na conta a cada seis meses, já com imposto.",
    "Tesouro IPCA+": "Paga a inflação mais uma taxa travada no dia da compra. Quanto mais longo, mais o preço oscila até o vencimento.",
    "Tesouro IPCA+ com Juros Semestrais": "Paga a inflação mais uma taxa travada, com juros na conta a cada seis meses, já com imposto.",
    "Tesouro IGPM+ com Juros Semestrais": "Paga o IGP-M mais uma taxa travada. Não é mais vendido.",
    "Tesouro Renda+ Aposentadoria Extra": "Acumula inflação mais juros e depois devolve o dinheiro em 240 parcelas mensais corrigidas.",
    "Tesouro Educa+": "Acumula inflação mais juros e depois devolve o dinheiro em 60 parcelas mensais corrigidas.",
  };
  const S = { id: "", pedido: "", tipo: "", venda: "sim", ord: { k: null, dir: -1 }, dados: null };

  async function pedir(rota, q) {
    try { return await (await fetch(`/api/tesouro/${rota}?${new URLSearchParams(q)}`)).json(); } catch (_) { return { ok: false, erro: "Servidor local não respondeu." }; }
  }

  // ---------------------------------------------------------------- lista
  async function listar() {
    const el = $("tesouro-lista");
    if (!S.dados) el.innerHTML = '<div class="card"><p class="muted" role="status">Lendo os títulos no Tesouro. A primeira vez leva alguns segundos…</p></div>';
    const d = await pedir("lista", {});
    if (!d.ok) {
      el.innerHTML = `<div class="card" role="alert"><p>${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`;
      el.querySelector("button").onclick = listar;
      return;
    }
    S.dados = d;
    if (!d.tipos.includes(S.tipo)) S.tipo = "";
    el.innerHTML = `<section class="card fii-pares"><div><h3>Tesouro Direto</h3><div class="muted" role="status">${d.agora ? "Taxas e preços de agora, do site do Tesouro" : `O site do Tesouro não respondeu agora. Valores de ${dataBR(d.ultimo)}`}</div></div>
      <form class="fd-filtros sem-ficha sem-escolha"><select class="fc-sel" name="tipo" aria-label="Tipo de título"><option value="">Todos os tipos</option>${d.tipos.map((t) => `<option value="${e(t)}"${t === S.tipo ? " selected" : ""}>${e(t)}</option>`).join("")}</select>
        ${d.agora ? `<select class="fc-sel" name="venda" aria-label="Disponibilidade"><option value="sim">À venda agora</option><option value=""${S.venda ? "" : " selected"}>Todos, com os que só aceitam resgate</option></select>` : ""}</form>
      <p class="muted" id="td-total" role="status"></p>
      <div class="table-wrap" id="td-tabela" tabindex="0" role="region" aria-label="Títulos do Tesouro"><table><thead>${Ordem.cabecalho(COLUNAS, S.ord)}</thead><tbody></tbody></table></div>
      <p class="muted at-fonte">A taxa vale para quem compra agora e fica até o vencimento. Quem vende antes recebe o preço de venda do dia, que sobe quando a taxa cai e cai quando a taxa sobe.</p>
      <p class="muted at-fonte">12 meses é o que o título rendeu a quem já tinha, com os juros reinvestidos, antes do imposto e da custódia. “—” é título com menos de um ano ou sem dado para a conta.</p></section>`;
    const form = el.querySelector("form");
    form.onsubmit = (ev) => ev.preventDefault();
    form.onchange = () => { S.tipo = form.tipo.value; if (form.venda) S.venda = form.venda.value; pintar(); };
    $("td-tabela").querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, S.ord)) pintar(); };
    pintar();
  }
  function pintar() {
    const d = S.dados, itens = Ordem.aplicar(d.itens.filter((x) => (!S.tipo || x.tipo === S.tipo) && (!d.agora || !S.venda || x.a_venda)), S.ord);
    $("td-total").textContent = itens.length ? `${itens.length} ${itens.length === 1 ? "título" : "títulos"}` : "Nenhum título deste tipo à venda agora. Escolha “Todos” para ver os que só aceitam resgate.";
    $("td-tabela").hidden = !itens.length;
    $("td-tabela").querySelector("tbody").innerHTML = itens.map((x) => `<tr><th scope="row"><button type="button" class="link-btn" data-titulo="${e(x.id)}">${e(x.nome)}</button><small>${JUROS[x.paga]}</small></th>
      <td class="num">${e(x.taxa_texto || (x.a_venda === false ? "Não está à venda" : "—"))}</td><td class="num">${rs(x.pu)}</td><td class="num">${rs(x.minimo)}</td><td class="num">${rs(x.pu_resgate)}</td><td class="num">${dataBR(x.venc)}</td><td class="num ${tom(x.m12)}">${sinal(x.m12)}</td></tr>`).join("");
  }

  // ---------------------------------------------------------------- ficha
  const lista = () => abrir("");
  async function ficha(id) {
    const el = $("tesouro-ficha");
    Ficha.carregando(el, lista);
    const d = await pedir("ficha", { ticker: id });
    if (S.id !== id) return;
    if (!d.ok) { Ficha.erro(el, lista, d.erro, () => ficha(id)); return; }
    Ficha.montar(el, { id: "td", lista, sigla: d.nome, nome: EXPLICA[d.tipo] || "", tags: ["Título público", `Vence em ${dataBR(d.venc)}`, JUROS[d.paga], d.a_venda == null ? "" : d.a_venda ? "À venda agora" : "Só aceita resgate"],
      preco: rs(d.pu_resgate), fonte: `Preço de venda · Tesouro, ${quando(d)}`,
      abas: [["geral", "Visão geral", (x) => geral(x, d)], ["analise", "Análise", (x) => FiiAnalise.montar(x, "TD-" + d.id, d.nome)]] });
  }
  const quando = (d) => (d.quando.length > 10 ? `${dataBR(d.quando)} às ${e(d.quando.slice(11, 16))}` : dataBR(d.quando));

  function geral(el, d) {
    const r = d.rentabilidade, tx = d.taxas, etfs = d.etfs.itens, paga = d.paga !== "no fim";
    el.innerHTML = `<div data-preco></div>
      ${Ficha.indicadores([...(d.a_venda === false ? [] : [["Taxa para comprar", e(d.taxa_texto || "—"), "se ficar até o vencimento"], ["Preço de compra", rs(d.pu), "um título inteiro"], d.minimo != null && ["Mínimo", rs(d.minimo), "menor compra"]]),
        ["Preço de venda", rs(d.pu_resgate), "o que você recebe se vender, antes do IR"], ["Taxa para vender", e(d.resgate_texto || "—"), "usada no preço de venda"], ["12 meses", sinal(d.m12), "de quem já tinha, com juros", tom(d.m12)]], `Tesouro · ${quando(d)}`)}
      ${tx && tx.t.length > 1 ? `<section class="card"><div class="card-head-row"><h3>Histórico da taxa</h3><span class="muted">${d.correcao ? `acima ${d.correcao === "SELIC" ? "da Selic" : `do ${e(d.correcao)}`}` : "ao ano"}</span></div><div data-taxa></div><p class="muted at-fonte">Quando a taxa sobe, o preço de quem já tem o título cai.</p></section>` : ""}
      <section class="card"><div class="card-head-row"><h3>Dados do título</h3><span class="muted">Tesouro</span></div>${Ficha.dados([["Vencimento", dataBR(d.venc)], d.conversao && ["Primeira parcela", dataBR(d.conversao)], ["ISIN", d.isin], ["Correção", d.correcao || "Taxa fixa"], [d.proximos.length > 1 ? "Próximos pagamentos" : "Pagamento", d.proximos.map(dataBR).join(", ")]])}
        <p class="muted at-fonte">IR de 22,5% até 180 dias, caindo até 15% depois de 720 dias. ${d.paga === "mensal" || d.tipo === "Tesouro Reserva" ? "A custódia deste título tem regra própria: confira no site do Tesouro." : `A B3 cobra custódia de 0,20% ao ano${d.tipo === "Tesouro Selic" ? ", só sobre o que passa de R$ 10 mil" : ""}.`}</p></section>
      ${etfs.length ? `<section class="card fii-pares ac-tem"><div class="card-head-row"><h3>ETFs que têm este título</h3><span class="muted">${etfs.length} · ${e(d.etfs.mes.split("-").reverse().join("/"))}</span></div>
        <div class="table-wrap" data-paginar="8" tabindex="0" role="region" aria-label="ETFs que têm este título"><table><thead><tr><th scope="col">ETF</th><th scope="col" class="num">Peso</th><th scope="col" class="num">Valor</th></tr></thead>
        <tbody>${etfs.map((x) => `<tr><th scope="row"><button type="button" class="link-btn" data-abrir="${e(x.ticker)}">${e(x.ticker)}</button><small>${e(x.nome)}</small></th><td class="num">${pct(x.pct)}</td><td class="num">${reais(x.valor)}</td></tr>`).join("")}</tbody></table></div>
        <p class="muted at-fonte">Fonte: CVM, carteira mensal dos ETFs. Peso acima de 100% é de ETF que tem contas a pagar.</p></section>` : ""}`;
    Ficha.preco(el.querySelector("[data-preco]"), { nome: d.nome, ref: "CDI", padrao: d.correcao === "IPCA" ? ["CDI", "IPCA"] : ["CDI"], risco: true, pctCdi: true, pagamentos: paga, simNome: "Neste título",
      series: !r ? [] : [{ id: "cotacao", rotulo: "Cotação", ...d.cotacao, fmt: rs, fmtEixo: (v) => n(v, 0), nota: "Preço de venda de cada dia. Fonte: Tesouro Transparente." },
        { id: "rentabilidade", rotulo: "Rentabilidade", rent: true, t: r.t, v: r.a, nota: `Preço de venda de cada dia${paga ? ", com os pagamentos reinvestidos no próprio título" : ""}, antes da custódia. Fonte: Tesouro Transparente.` }],
      notas: [!r ? "O Tesouro ainda não publica o histórico de preços deste título." : e(r.aviso)] });
    const g = el.querySelector("[data-taxa]");
    if (g) Grafico.montar(g, { x: tx.t, altura: 260, fmt: pct, fmtEixo: pct, titulo: dataBR, eixoX: (x) => `${x.slice(5, 7)}/${x.slice(0, 4)}`,
      series: [{ id: "compra", nome: "Taxa para comprar", cor: Grafico.CORES[0], v: tx.compra }], aria: `Taxa de ${d.nome} ao longo do tempo` });
  }

  // ---------------------------------------------------------------- navegação
  function abrir(id) {
    S.pedido = String(id || "").toUpperCase();
    irParaAba("tesouro");
  }
  $("tab-tesouro").addEventListener("click", (ev) => {
    const alvo = ev.target.closest("[data-titulo], [data-abrir]");
    if (!alvo) return;
    if (alvo.dataset.titulo) abrir(alvo.dataset.titulo);
    else window.AtivoPagina?.abrir(alvo.dataset.abrir);
  });
  // clicar na aba leva à lista; a ficha só abre por `abrir`
  ganchoAba("tesouro", () => {
    const novo = S.pedido;
    S.pedido = "";
    $("tesouro-lista").hidden = !!novo;
    $("tesouro-ficha").hidden = !novo;
    if (novo && novo === S.id) return;
    S.id = novo;
    if (novo) { ficha(novo); return; }
    $("tesouro-ficha").innerHTML = "";
    listar();
  });
  window.Tesouro = { abrir, atual: () => S.id };
})();
