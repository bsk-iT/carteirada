/* Criptoativos: lista das 250 maiores e ficha de cada moeda (ver src/criptoativos.py).
   A ficha é montada pelas peças comuns de ficha.js. */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const sinal = (v) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + n(Math.abs(v)) + "%");
  const tom = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  // moeda de centavos precisa de mais casas: R$ 0,00 esconderia o preço
  const preco = (v, m = "R$") => (v == null ? "—" : `${m} ${Math.abs(v) >= 1 || !v ? n(v) : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumSignificantDigits: 4 })}`);
  const grande = (v) => (v >= 1e12 ? n(v / 1e12) + " tri" : v >= 1e9 ? n(v / 1e9) + " bi" : v >= 1e6 ? n(v / 1e6) + " mi" : n(v, 0));
  const reais = (v) => (v == null ? "—" : "R$ " + grande(v));
  const dataBR = (s) => (s ? e(s.slice(0, 10).split("-").reverse().join("/")) : "—");
  const hora = (s) => { const d = new Date(s * 1000), hoje = d.toDateString() === new Date().toDateString(); return `${hoje ? "" : d.toLocaleDateString("pt-BR") + " às "}${d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`; };
  const $ = (id) => document.getElementById(id);
  const POR_PAGINA = 25, FORA = ["Stablecoin", "Ativo tokenizado"];
  const COLUNAS = [["nome", "Moeda", ""], ["preco", "Preço", "num"], ["d1", "24 horas", "num"], ["d30", "30 dias", "num"], ["m12", "12 meses", "num"], ["valor", "Valor de mercado", "num"], ["volume", "Negociado em 24 h", "num"]];
  const S = { id: "", pedido: "", q: "", grupo: "padrao", real: false, ord: { k: "valor", dir: -1 }, pagina: 1, dados: null, relogio: 0 };

  async function pedir(rota, q) {
    try { return await (await fetch(`/api/cripto/${rota}?${new URLSearchParams(q)}`)).json(); } catch (_) { return { ok: false, erro: "Servidor local não respondeu." }; }
  }

  // ---------------------------------------------------------------- lista
  async function listar() {
    clearTimeout(S.relogio);
    const el = $("cripto-lista");
    if (!S.dados) el.innerHTML = '<div class="card"><p class="muted" role="status">Lendo os preços na CoinGecko…</p></div>';
    const d = await pedir("lista", {});
    if (S.id) return; // abriu uma ficha enquanto a lista carregava
    if (!d.ok) {
      el.innerHTML = `<div class="card" role="alert"><p>${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`;
      el.querySelector("button").onclick = listar;
      S.dados = null;
      return;
    }
    S.dados = d;
    if (!$("cp-tabela")) moldura();
    const sel = $("cripto-lista").querySelector("[name=grupo]");
    sel.innerHTML = [["padrao", "Sem stablecoins nem tokenizados"], ["", "Todas"], ...d.grupos.map((g) => [g, g])].map(([v, t]) => `<option value="${e(v)}"${v === S.grupo ? " selected" : ""}>${e(t)}</option>`).join("");
    $("cp-situacao").textContent = `Preços de ${hora(d.lido)}, da CoinGecko${d.lendo_grupos ? ". Separando os grupos, leva uns três minutos" : ""}`;
    pintar();
    if ($("tab-cripto").classList.contains("active")) S.relogio = setTimeout(() => { if ($("tab-cripto").classList.contains("active") && !S.id && !document.hidden) listar(); }, d.lendo_grupos ? 30000 : 300000);
  }
  function moldura() {
    $("cripto-lista").innerHTML = `<section class="card fii-pares"><div><h3>Criptoativos</h3><div class="muted" id="cp-situacao" role="status"></div></div>
      <form class="fd-filtros sem-ficha sem-escolha" role="search"><input class="fc-inp" type="search" name="q" value="${e(S.q)}" placeholder="Nome ou sigla" aria-label="Buscar moeda por nome ou sigla">
        <select class="fc-sel" name="grupo" aria-label="Grupo"></select>
        <label class="fd-todos"><input type="checkbox" name="real"${S.real ? " checked" : ""}> Só com par em real</label></form>
      <p class="muted" id="cp-total" role="status"></p>
      <div class="table-wrap" id="cp-tabela" tabindex="0" role="region" aria-label="Criptoativos"><table><thead>${Ordem.cabecalho(COLUNAS, S.ord)}</thead><tbody></tbody></table></div>
      <div class="paginador" id="cp-pag"></div>
      <p class="muted at-fonte">As 250 maiores por valor de mercado, em reais. Variações já com o dólar. Par em real: Binance ou Mercado Bitcoin.</p>
      <p class="muted at-fonte">Stablecoin acompanha uma moeda comum, quase sempre o dólar. Ativo tokenizado representa fundo, ouro ou ação. Para vê-los, troque o grupo.</p>
      <p class="muted at-fonte">Cripto não tem garantia do FGC, e quedas de mais de 70% já aconteceram várias vezes.</p></section>`;
    const form = $("cripto-lista").querySelector("form");
    const aplicar = () => { S.q = form.q.value; S.grupo = form.grupo.value; S.real = form.real.checked; S.pagina = 1; pintar(); };
    form.onsubmit = (ev) => ev.preventDefault();
    form.oninput = aplicar;
    $("cp-tabela").querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, S.ord)) { S.pagina = 1; pintar(); } };
    $("cp-pag").onclick = (ev) => { const b = ev.target.closest("[data-pg]"); if (b) { S.pagina += Number(b.dataset.pg); pintar(); $("cp-tabela").scrollIntoView({ block: "nearest" }); } };
  }
  const limpo = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  function pintar() {
    const q = limpo(S.q).trim();
    const itens = Ordem.aplicar(S.dados.itens.filter((x) => (!q || limpo(x.nome).includes(q) || limpo(x.sigla).includes(q)) && (!S.real || x.em_real)
      && (S.grupo === "" || (S.grupo === "padrao" ? q || !FORA.includes(x.grupo) : x.grupo === S.grupo))), S.ord);
    const paginas = Math.max(1, Math.ceil(itens.length / POR_PAGINA));
    S.pagina = Math.min(Math.max(1, S.pagina), paginas);
    $("cp-total").textContent = itens.length ? `${itens.length} ${itens.length === 1 ? "moeda" : "moedas"}` : "Nenhuma moeda com esses filtros entre as 250 maiores.";
    $("cp-tabela").hidden = !itens.length;
    $("cp-tabela").querySelector("tbody").innerHTML = itens.slice((S.pagina - 1) * POR_PAGINA, S.pagina * POR_PAGINA).map((x) => `<tr><th scope="row"><button type="button" class="link-btn" data-moeda="${e(x.id)}">${e(x.nome)}</button><small>${e([x.sigla, x.grupo].filter(Boolean).join(" · "))}</small></th>
      <td class="num">${preco(x.preco)}</td>${["d1", "d30", "m12"].map((k) => `<td class="num ${tom(x[k])}">${sinal(x[k])}</td>`).join("")}<td class="num">${reais(x.valor)}</td><td class="num">${reais(x.volume)}</td></tr>`).join("");
    $("cp-pag").innerHTML = paginas > 1 ? `<button type="button" class="pill-btn" data-pg="-1"${S.pagina <= 1 ? " disabled" : ""}>Anterior</button><span>${S.pagina} de ${paginas}</span>
      <button type="button" class="pill-btn" data-pg="1"${S.pagina >= paginas ? " disabled" : ""}>Próxima</button>` : "";
  }

  // ---------------------------------------------------------------- ficha
  const lista = () => abrir("");
  async function ficha(id) {
    const el = $("cripto-ficha");
    Ficha.carregando(el, lista);
    const d = await pedir("ficha", { id });
    if (S.id !== id) return;
    if (!d.ok) { Ficha.erro(el, lista, d.erro, () => ficha(id)); return; }
    Ficha.montar(el, { id: "cp", lista, sigla: d.sigla, nome: d.nome, tags: ["Cripto", d.grupo, d.posicao && `${d.posicao}ª em valor de mercado`], preco: preco(d.preco), variacao: d.d1, variacaoNota: "em 24 horas", fonte: `CoinGecko · ${hora(d.lido)}`,
      avisos: d.grupo === "Stablecoin" ? '<p class="fc-nota">Feita para acompanhar uma moeda comum. O risco é o emissor não ter o dinheiro que promete.</p>' : "",
      abas: [["geral", "Visão geral", (x) => geral(x, d)], ["analise", "Análise", (x) => FiiAnalise.montar(x, "CR-" + d.id.toUpperCase(), d.nome)]] });
  }

  function geral(el, d) {
    const h = d.historico, r = d.rentabilidade, etf = d.etfs, emitido = d.limite && d.em_circulacao ? d.em_circulacao / d.limite * 100 : null;
    const linhas = [...etf.so.map((x) => ({ ...x, peso: "Só esta moeda" })), ...etf.itens.map((x) => ({ ...x, peso: n(x.pct) + "%" }))];
    el.innerHTML = `<div data-preco></div>
      ${Ficha.indicadores([["Preço em dólar", preco(d.preco_usd, "US$"), "aproximado"], ["7 dias", sinal(d.d7), "em reais", tom(d.d7)], ["30 dias", sinal(d.d30), "em reais", tom(d.d30)], ["12 meses", sinal(d.m12), "em reais", tom(d.m12)],
        ["Valor de mercado", reais(d.valor), "preço × moedas em circulação"], ["Negociado em 24 h", reais(d.volume), "todas as corretoras"], ["Abaixo do recorde", d.do_maximo == null ? "—" : n(Math.abs(d.do_maximo)) + "%", d.maximo ? `${preco(d.maximo)} em ${dataBR(d.maximo_data)}` : "sem recorde publicado"],
        ["Já emitido", emitido == null ? "—" : n(emitido) + "%", d.limite ? `limite de ${grande(d.limite)}` : "sem limite de emissão informado"], ...d.em_real.map((x) => [`Preço ${x.nome === "Binance" ? "na" : "no"} ${e(x.nome)}`, preco(x.preco), `${sinal(x.diferenca)} contra a média mundial`])], `CoinGecko · ${hora(d.lido)}`)}
      ${linhas.length ? `<section class="card fii-pares ac-tem"><div class="card-head-row"><h3>ETFs que têm ${e(d.nome)}</h3><span class="muted">${linhas.length}</span></div>
        <div class="table-wrap" data-paginar="8" tabindex="0" role="region" aria-label="ETFs que têm ${e(d.nome)}"><table><thead><tr><th scope="col">ETF</th><th scope="col" class="num">Peso</th></tr></thead>
        <tbody>${linhas.map((x) => `<tr><th scope="row"><button type="button" class="link-btn" data-abrir="${e(x.ticker)}">${e(x.ticker)}</button><small>${e(x.nome)}</small></th><td class="num">${x.peso}</td></tr>`).join("")}</tbody></table></div>
        <p class="muted at-fonte">Peso na carteira que o ETF entregou à CVM${etf.mes ? ` em ${e(etf.mes.split("-").reverse().join("/"))}` : ""}. Cestas que investem por um fundo lá fora, como HASH11, não detalham as moedas e ficam de fora.</p></section>` : ""}
      <section class="card"><div class="card-head-row"><h3>Imposto</h3></div><p>Em corretora brasileira, vender até R$ 35 mil no mês, somando todas as criptos, é isento. Acima disso, o ganho paga de 15% a 22,5%.</p><p class="muted at-fonte">Trocar uma moeda por outra conta como venda. Corretora no exterior segue outra regra, sem essa isenção. Confira na Receita Federal antes de declarar.</p></section>`;
    const eixo = (v) => (v >= 100 ? n(v, 0) : Number(v).toLocaleString("pt-BR", { maximumSignificantDigits: 3 }));
    const fecha = h && `Fechamento de cada dia à meia-noite UTC (21h em Brasília). Fonte: ${e(h.fonte)}.`;
    Ficha.preco(el.querySelector("[data-preco]"), { nome: d.nome, ref: "IBOV", padrao: ["CDI", "IBOV"], risco: true, simNome: `Em ${e(d.nome)}`,
      series: !h ? [] : [{ id: "cotacao", rotulo: "Cotação", ...h.brl, fmt: (v) => preco(v), fmtEixo: eixo, nota: `${fecha} Em reais pelo dólar PTAX do Banco Central.` },
        { id: "dolar", rotulo: "Em dólar", estrangeira: true, ...h.usd, fmt: (v) => preco(v, "US$"), fmtEixo: eixo, nota: fecha },
        ...(r ? [{ id: "rentabilidade", rotulo: "Rentabilidade", rent: true, t: r.t, v: r.a, nota: "Em reais, com a variação do dólar. Só dias úteis, para comparar com os índices: a variação do fim de semana entra no dia útil seguinte." }] : [])],
      notas: [!h ? "Não há histórico confiável desta moeda: a Binance não a negocia em dólar, usa a sigla para outra moeda ou não respondeu agora." : !r && "Rentabilidade indisponível: o Banco Central não respondeu com a cotação do dólar."] });
  }

  // ---------------------------------------------------------------- navegação
  function abrir(id) {
    S.pedido = String(id || "").toLowerCase();
    irParaAba("cripto");
  }
  $("tab-cripto").addEventListener("click", (ev) => {
    const alvo = ev.target.closest("[data-moeda], [data-abrir]");
    if (!alvo) return;
    if (alvo.dataset.moeda) abrir(alvo.dataset.moeda);
    else window.AtivoPagina?.abrir(alvo.dataset.abrir);
  });
  // clicar na aba leva à lista; a ficha só abre por `abrir`
  ganchoAba("cripto", () => {
    const novo = S.pedido;
    S.pedido = "";
    $("cripto-lista").hidden = !!novo;
    $("cripto-ficha").hidden = !novo;
    if (novo && novo === S.id) return;
    S.id = novo;
    if (novo) { ficha(novo); return; }
    $("cripto-ficha").innerHTML = "";
    listar();
  });
  window.Cripto = { abrir, atual: () => S.id };
})();
