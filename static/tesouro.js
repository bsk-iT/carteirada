/* Tesouro Direto: lista do que está à venda e ficha de cada título (ver src/titulos_publicos.py).
   Gráficos, retorno e análise são as mesmas peças das outras fichas. */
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
  const kpi = (r, v, s) => `<div class="fc-kpi"><dt>${r}</dt><dd class="fc-kpi-v">${v}</dd><dd class="fc-kpi-d">${s}</dd></div>`;
  async function ficha(id) {
    const el = $("tesouro-ficha"), voltar = '<button type="button" class="link-btn fd-voltar">‹ Todos os títulos</button>';
    el.innerHTML = `${voltar}<div class="card"><p class="muted" role="status">Lendo o título…</p></div>`;
    const d = await pedir("ficha", { ticker: id });
    if (S.id !== id) return;
    if (!d.ok) {
      el.lastElementChild.innerHTML = `<p role="alert">${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button>`;
      el.lastElementChild.querySelector("button").onclick = () => ficha(id);
      return;
    }
    document.title = `${d.nome} · Carteirada`;
    el.innerHTML = `${voltar}<section class="card fc-card"><h2 class="fd-nome">${e(d.nome)}</h2>
        <p class="muted">${[`vence em ${dataBR(d.venc)}`, JUROS[d.paga], d.a_venda == null ? "" : d.a_venda ? "à venda agora" : "só aceita resgate"].filter(Boolean).join(" · ")}</p><p>${EXPLICA[d.tipo] || ""}</p></section>
      <div class="subnav-abas fd-abas" role="tablist" aria-label="Seções do título">${[["geral", "Visão geral"], ["analise", "Análise"]].map(([k, t]) => `<button type="button" role="tab" id="td-tab-${k}" aria-controls="td-corpo" class="subnav-aba" data-td-aba="${k}">${t}</button>`).join("")}</div>
      <div id="td-corpo" class="fd-corpo" role="tabpanel" tabindex="0"></div>`;
    const abas = [...el.querySelectorAll("[data-td-aba]")];
    const trocar = (k) => {
      abas.forEach((b) => { const on = b.dataset.tdAba === k; b.classList.toggle("active", on); b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
      const novo = document.createElement("div");
      novo.id = "td-corpo"; novo.className = "fd-corpo"; novo.tabIndex = 0; novo.setAttribute("role", "tabpanel"); novo.setAttribute("aria-labelledby", "td-tab-" + k);
      $("td-corpo").replaceWith(novo); // resposta atrasada da aba anterior cai no elemento antigo, fora da página
      if (k === "geral") geral(novo, d); else FiiAnalise.montar(novo, "TD-" + d.id, d.nome);
    };
    abas.forEach((b, i) => {
      b.onclick = () => trocar(b.dataset.tdAba);
      b.onkeydown = (ev) => { if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") { ev.preventDefault(); const x = abas[1 - i]; trocar(x.dataset.tdAba); x.focus(); } };
    });
    trocar("geral");
  }

  function geral(el, d) {
    const r = d.retorno, tx = d.taxas, etfs = d.etfs.itens, quando = d.quando.length > 10 ? `Tesouro, ${dataBR(d.quando)} às ${e(d.quando.slice(11, 16))}` : `Tesouro, ${dataBR(d.quando)}`;
    el.innerHTML = `<section class="card fc-card"><div class="card-head-row"><h3>${d.a_venda ? "Para quem compra agora" : d.a_venda === false ? "Para quem já tem" : "Último valor publicado"}</h3><span class="muted">${quando}</span></div>
        <dl class="fc-kpis fd-kpis">${d.a_venda === false ? "" : kpi("Taxa para comprar", e(d.taxa_texto || "—"), "se ficar até o vencimento") + kpi("Preço de compra", rs(d.pu), "um título inteiro") + (d.minimo == null ? "" : kpi("Mínimo", rs(d.minimo), "menor compra"))}
          ${kpi("Preço de venda", rs(d.pu_resgate), "o que você recebe se vender, antes do IR")}${kpi("Taxa para vender", e(d.resgate_texto || "—"), "usada no preço de venda")}
          ${kpi("12 meses", sinal(d.m12), "de quem já tinha, com juros")}</dl>
        <p class="muted at-fonte">IR de 22,5% até 180 dias, caindo até 15% depois de 720 dias. ${d.paga === "mensal" || d.tipo === "Tesouro Reserva" ? "A custódia deste título tem regra própria: confira no site do Tesouro." : `A B3 cobra custódia de 0,20% ao ano${d.tipo === "Tesouro Selic" ? ", só sobre o que passa de R$ 10 mil" : ""}.`}</p></section>
      ${r && r.t.length > 1 ? `<section class="card fc-card"><h3 class="fc-h">Retorno</h3><p class="muted">Preço de venda de cada dia${d.paga === "no fim" ? "" : ", com os pagamentos reinvestidos no próprio título"}.</p>${r.aviso ? `<p class="fc-nota">${e(r.aviso)}</p>` : ""}<div data-retorno></div></section>` : '<section class="card"><p>O Tesouro ainda não publica o histórico de preços deste título.</p></section>'}
      ${tx && tx.t.length > 1 ? `<section class="card fc-card"><div class="card-head-row"><h3>Histórico da taxa</h3><span class="muted">${d.correcao ? `acima ${d.correcao === "SELIC" ? "da Selic" : `do ${e(d.correcao)}`}` : "ao ano"}</span></div><div data-taxa></div><p class="muted at-fonte">Quando a taxa sobe, o preço de quem já tem o título cai.</p></section>` : ""}
      <section class="card fc-card"><h3>Dados do título</h3><dl class="fii-cadastro">${[["Vencimento", dataBR(d.venc)], d.conversao && ["Primeira parcela", dataBR(d.conversao)], ["ISIN", e(d.isin || "Não informado")], ["Correção", d.correcao ? e(d.correcao) : "Taxa fixa"],
        [d.proximos.length > 1 ? "Próximos pagamentos" : "Pagamento", d.proximos.map(dataBR).join(", ")]].filter(Boolean).map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl></section>
      ${etfs.length ? `<section class="card fii-pares ac-tem"><div class="card-head-row"><h3>ETFs que têm este título</h3><span class="muted">${etfs.length} · ${e(d.etfs.mes.split("-").reverse().join("/"))}</span></div>
        <div class="table-wrap" data-paginar="8" tabindex="0" role="region" aria-label="ETFs que têm este título"><table><thead><tr><th scope="col">ETF</th><th scope="col" class="num">Peso</th><th scope="col" class="num">Valor</th></tr></thead>
        <tbody>${etfs.map((x) => `<tr><th scope="row"><button type="button" class="link-btn" data-abrir="${e(x.ticker)}">${e(x.ticker)}</button><small>${e(x.nome)}</small></th><td class="num">${pct(x.pct)}</td><td class="num">${reais(x.valor)}</td></tr>`).join("")}</tbody></table></div>
        <p class="muted at-fonte">Fonte: CVM, carteira mensal dos ETFs. Peso acima de 100% é de ETF que tem contas a pagar.</p></section>` : ""}`;
    const alvo = el.querySelector("[data-retorno]");
    if (alvo) Rentabilidade.montar(alvo, { ticker: d.nome, t: r.t, a: r.a, desde: r.t[0], meses: 12, padrao: d.correcao === "IPCA" ? ["CDI", "IPCA"] : ["CDI"], risco: true, pctCdi: true, folga: 10, nota: `Desde ${dataBR(r.t[0])}, antes do imposto e da custódia.` });
    const g = el.querySelector("[data-taxa]");
    if (g) Grafico.montar(g, { x: tx.t, altura: 260, fmt: pct, fmtEixo: (v) => n(v, 1) + "%", titulo: dataBR, eixoX: (x) => `${x.slice(5, 7)}/${x.slice(0, 4)}`,
      series: [{ id: "compra", nome: "Taxa para comprar", cor: Grafico.CORES[0], v: tx.compra }], aria: `Taxa de ${d.nome} ao longo do tempo` });
  }

  // ---------------------------------------------------------------- navegação
  function abrir(id) {
    S.pedido = String(id || "").toUpperCase();
    irParaAba("tesouro");
  }
  $("tab-tesouro").addEventListener("click", (ev) => {
    const alvo = ev.target.closest("[data-titulo], [data-abrir], .fd-voltar");
    if (!alvo) return;
    if (alvo.dataset.titulo) abrir(alvo.dataset.titulo);
    else if (alvo.dataset.abrir) window.AtivoPagina?.abrir(alvo.dataset.abrir);
    else abrir("");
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
