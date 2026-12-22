/* Debêntures: lista com filtros e ficha (ver src/debentures.py). Dados do Sistema Nacional de Debêntures, da ANBIMA e da CVM.
   Gráficos, retorno, análise e "quem tem" são as mesmas peças das outras fichas. */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const pct = (v) => (v == null ? "—" : n(v) + "%");
  const reais = (v) => {
    if (v == null) return "—";
    return "R$ " + (v >= 1e9 ? n(v / 1e9) + " bi" : v >= 1e6 ? n(v / 1e6) + " mi" : v >= 1e4 ? n(v / 1e3, 0) + " mil" : n(v));
  };
  const dataBR = (s) => (s ? e(s.slice(0, 10).split("-").reverse().join("/")) : "—");
  const cnpj = (v) => String(v || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
  const $ = (id) => document.getElementById(id);
  const COLUNAS = [["codigo", "Papel", ""], ["remuneracao", "Paga", ""], ["venc", "Vencimento", "num"], ["taxa_hoje", "Taxa hoje", "num"], ["pct", "Preço ÷ curva", "num"], ["volume30", "Negociado em 30 dias", "num"]];
  const INDICES = { DI: "DI", IPCA: "IPCA", "PRÉ": "Prefixada", DOLAR: "Dólar", EURO: "Euro", "SEM-ÍNDICE": "Sem índice" };

  const S = { id: "", pedido: "", filtro: { q: "", indice: "", isenta: "", prazo: "", todos: "" }, ord: { k: "volume30", dir: -1 }, pagina: 1 };

  async function pedir(rota, q) {
    try { return await (await fetch(`/api/debentures/${rota}?${new URLSearchParams(q)}`)).json(); } catch (_) { return { ok: false, erro: "Servidor local não respondeu." }; }
  }
  const selo = (x) => (x.falha?.alerta ? '<span class="neg">pagamento em aberto no SND</span>' : "");

  // ---------------------------------------------------------------- lista
  function moldura() {
    const f = S.filtro, sel = (nome, rot, ops) => `<select class="fc-sel" name="${nome}" aria-label="${rot}">${ops.map(([v, t]) => `<option value="${v}"${v === f[nome] ? " selected" : ""}>${t}</option>`).join("")}</select>`;
    $("debentures-lista").innerHTML = `<section class="card fii-pares"><div class="card-head-row"><div><h3>Debêntures</h3><div class="muted" id="db-situacao" role="status"></div></div></div>
      <form class="fd-filtros sem-ficha sem-escolha" role="search"><input class="fc-inp" type="search" name="q" value="${e(f.q)}" placeholder="Código, empresa ou CNPJ" aria-label="Buscar debênture por código, empresa ou CNPJ">
        ${sel("indice", "Índice", [["", "Todos os índices"]])}
        ${sel("isenta", "Imposto", [["", "Com e sem imposto"], ["sim", "Isentas de IR"], ["nao", "Com IR"]])}
        ${sel("prazo", "Prazo até o vencimento", [["", "Qualquer prazo"], ["ate2", "Até 2 anos"], ["2a5", "De 2 a 5 anos"], ["5a10", "De 5 a 10 anos"], ["mais10", "Mais de 10 anos"]])}
        <label class="fd-todos"><input type="checkbox" name="todos" value="1"${f.todos ? " checked" : ""}> Incluir sem negócio em 30 dias</label></form>
      <p class="muted" id="db-total" role="status">Lendo os papéis no Sistema Nacional de Debêntures. A primeira vez leva de 10 segundos a um minuto…</p>
      <div class="table-wrap" id="db-tabela" tabindex="0" role="region" aria-label="Debêntures" hidden><table><thead>${Ordem.cabecalho(COLUNAS, S.ord)}</thead><tbody></tbody></table></div>
      <div class="paginador" id="db-pag"></div>
      <p class="muted at-fonte">“Paga” é a taxa do contrato. “Taxa hoje” é a referência da ANBIMA para quem compra agora: maior que a do contrato quer dizer papel mais barato. Só compare taxas do mesmo índice.</p>
      <p class="muted at-fonte">Preço ÷ curva compara o último negócio com o valor do papel pelo contrato: 100% é igual, abaixo é desconto. “—” é dado não publicado.</p>
      <p class="muted at-fonte">Debênture não tem garantia do FGC: se a empresa não pagar, você pode perder o dinheiro.</p></section>`;
    const form = $("debentures-lista").querySelector("form");
    let espera = 0;
    const aplicar = () => { const d = new FormData(form); for (const k in f) f[k] = String(d.get(k) || ""); S.pagina = 1; listar(); };
    form.onsubmit = (ev) => { ev.preventDefault(); aplicar(); };
    form.q.oninput = () => { clearTimeout(espera); espera = setTimeout(aplicar, 300); };
    form.onchange = (ev) => { if (ev.target.name !== "q") aplicar(); };
    $("db-tabela").querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, S.ord)) { S.pagina = 1; listar(); } };
    $("db-pag").onclick = (ev) => { const b = ev.target.closest("[data-pg]"); if (b) { S.pagina += Number(b.dataset.pg); listar().then(() => $("db-tabela").scrollIntoView({ block: "nearest" })); } };
  }

  const linha = (x) => `<tr><th scope="row"><button type="button" class="link-btn" data-debenture="${e(x.codigo)}">${e(x.codigo)}</button><small title="${e(x.emissor)}">${e(x.emissor)}</small>${selo(x)}</th>
    <td>${e(x.remuneracao || "—")}${x.isenta ? '<small class="db-isenta">isenta de IR</small>' : ""}</td><td class="num">${dataBR(x.venc)}</td><td class="num">${e(x.taxa_hoje_texto || "—")}</td>
    <td class="num">${pct(x.pct)}</td><td class="num">${reais(x.volume30)}</td></tr>`;
  let vez = 0;
  async function listar() {
    const minha = ++vez, box = $("db-tabela");
    box.setAttribute("aria-busy", "true");
    const d = await pedir("lista", { ...S.filtro, ordem: S.ord.k === "remuneracao" ? "taxa" : S.ord.k || "volume30", dir: S.ord.k ? S.ord.dir : -1, pagina: S.pagina });
    if (minha !== vez || !box.isConnected) return;
    box.removeAttribute("aria-busy");
    if (!d.ok) { $("db-total").innerHTML = `${e(d.erro)} <button type="button" class="link-btn">Tentar de novo</button>`; $("db-total").querySelector("button").onclick = listar; return; }
    S.pagina = d.pagina;
    const sel = $("debentures-lista").querySelector("[name=indice]");
    sel.innerHTML = '<option value="">Todos os índices</option>' + d.indices.map((v) => `<option value="${e(v)}"${v === S.filtro.indice ? " selected" : ""}>${e(INDICES[v] || v)}</option>`).join("");
    const velha = Date.now() / 1000 - d.lido_em > 36 * 3600; // o SND falhou nas últimas tentativas: a lista é a última completa
    $("db-situacao").textContent = `Taxas da ANBIMA de ${dataBR(d.anbima_data)}${velha ? `. Última leitura completa em ${new Date(d.lido_em * 1000).toLocaleDateString("pt-BR")}` : ""}${d.faltou.length ? `. Não respondeu agora: ${d.faltou.join(", ")}` : ""}`;
    $("db-total").textContent = d.total ? `${n(d.total, 0)} ${d.total === 1 ? "papel" : "papéis"}` : "Nenhuma debênture com esses filtros. Marque a opção de incluir as sem negócio em 30 dias.";
    box.hidden = !d.total;
    box.querySelector("tbody").innerHTML = d.itens.map(linha).join("");
    $("db-pag").innerHTML = d.paginas > 1 ? `<button type="button" class="pill-btn" data-pg="-1"${d.pagina <= 1 ? " disabled" : ""}>Anterior</button><span>${n(d.pagina, 0)} de ${n(d.paginas, 0)}</span>
      <button type="button" class="pill-btn" data-pg="1"${d.pagina >= d.paginas ? " disabled" : ""}>Próxima</button>` : "";
  }

  // ---------------------------------------------------------------- ficha
  const ABAS = [["geral", "Visão geral"], ["pagamentos", "Pagamentos"], ["negocios", "Negócios"], ["analise", "Análise"], ["quem", "Quem tem"], ["parecidas", "Parecidas"]];
  const kpi = (r, v, s) => `<div class="fc-kpi"><dt>${r}</dt><dd class="fc-kpi-v">${v}</dd><dd class="fc-kpi-d">${s}</dd></div>`;
  const dl = (itens) => `<dl class="fii-cadastro">${itens.map(([k, v]) => `<div><dt>${k}</dt><dd>${e(v || "Não informado")}</dd></div>`).join("")}</dl>`;
  const SEM_HISTORICO = '<section class="card"><p>O Sistema Nacional de Debêntures não respondeu com o histórico deste papel agora. Reabra a ficha em alguns minutos.</p></section>';

  async function ficha(id) {
    const el = $("debentures-ficha"), voltar = '<button type="button" class="link-btn fd-voltar">‹ Todas as debêntures</button>';
    el.innerHTML = `${voltar}<div class="card"><p class="muted" role="status">Lendo pagamentos e negócios de ${e(id)}…</p></div>`;
    const d = await pedir("ficha", { ticker: id });
    if (S.id !== id) return;
    if (!d.ok) {
      el.lastElementChild.innerHTML = `<p role="alert">${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button>`;
      el.lastElementChild.querySelector("button").onclick = () => ficha(id);
      return;
    }
    document.title = `${d.codigo} · Carteirada`;
    el.innerHTML = `${voltar}<section class="card fc-card"><h2 class="fd-nome">${e(d.codigo)} · ${e(d.emissor)}</h2>
        <p class="muted">${[d.remuneracao || "Taxa não informada", `vence em ${dataBR(d.venc)}`, d.isenta ? "isenta de IR para pessoa física (Lei 12.431)" : "com IR sobre o rendimento", d.garantia && `garantia ${d.garantia.toLowerCase()}`].filter(Boolean).map(e).join(" · ")}</p>
        ${!d.falha ? "" : d.falha.alerta ? `<p class="fc-nota neg"><strong>Pagamento em aberto.</strong> O SND marca como inadimplente ${d.falha.vezes > 1 ? `o que venceu em ${d.falha.vezes} datas, de ${dataBR(d.falha.desde)} a ${dataBR(d.falha.ultima)}` : `o pagamento de ${dataBR(d.falha.desde)}`}. Fale com o agente fiduciário${d.fiduciario ? ` (${e(d.fiduciario)})` : ""} antes de comprar ou vender: a dívida pode ter sido renegociada.</p>`
          : `<p class="fc-nota">O SND não registra o pagamento previsto para ${dataBR(d.falha.desde)}. Pode ser atraso, prazo renegociado ou valor não lançado na B3. Confirme com o agente fiduciário${d.fiduciario ? ` (${e(d.fiduciario)})` : ""}.</p>`}
        ${d.acao ? `<p class="muted">A empresa tem ação na bolsa: <button type="button" class="link-btn" data-abrir="${e(d.acao)}">${e(d.acao)}</button></p>` : ""}</section>
      <div class="subnav-abas fd-abas" role="tablist" aria-label="Seções da debênture">${ABAS.map(([k, t]) => `<button type="button" role="tab" id="db-tab-${k}" aria-controls="db-corpo" class="subnav-aba" data-db-aba="${k}">${t}</button>`).join("")}</div>
      <div id="db-corpo" class="fd-corpo" role="tabpanel" tabindex="0"></div>`;
    const abas = [...el.querySelectorAll("[data-db-aba]")];
    const trocar = (k) => {
      abas.forEach((b) => { const on = b.dataset.dbAba === k; b.classList.toggle("active", on); b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
      const novo = document.createElement("div");
      novo.id = "db-corpo"; novo.className = "fd-corpo"; novo.tabIndex = 0; novo.setAttribute("role", "tabpanel"); novo.setAttribute("aria-labelledby", "db-tab-" + k);
      $("db-corpo").replaceWith(novo); // resposta atrasada da aba anterior cai no elemento antigo, fora da página
      if (!d.historico && ["pagamentos", "negocios", "analise"].includes(k)) { novo.innerHTML = SEM_HISTORICO; return; }
      ({ geral: () => geral(novo, d), pagamentos: () => pagamentos(novo, d), negocios: () => negocios(novo, d), quem: () => Acao.quemTemDebenture(novo, d.codigo), parecidas: () => parecidas(novo, d),
        analise: () => FiiAnalise.montar(novo, "DEB-" + d.codigo, d.codigo) })[k]();
    };
    abas.forEach((b, i) => {
      b.onclick = () => trocar(b.dataset.dbAba);
      b.onkeydown = (ev) => { const p = { ArrowRight: 1, ArrowLeft: -1 }[ev.key]; if (p) { ev.preventDefault(); const x = abas[(i + p + abas.length) % abas.length]; trocar(x.dataset.dbAba); x.focus(); } };
    });
    trocar("geral");
  }

  function geral(el, d) {
    const a = d.anbima, g = d.negocio, agio = g?.pct == null ? null : g.pct - 100, s = d.series || {};
    const vistas = [["mercado", "A mercado"], ["curva", "Na curva"]].filter(([k]) => s[k]);
    el.innerHTML = `<section class="card fc-card"><div class="card-head-row"><h3>Para quem compra hoje</h3><span class="muted">${a ? `ANBIMA de ${dataBR(a.data)}` : "Sem taxa de referência da ANBIMA"}</span></div>
        <dl class="fc-kpis fd-kpis">${kpi("Taxa hoje", e(d.taxa_hoje_texto || "—"), d.remuneracao ? `o contrato paga ${e(d.remuneracao)}` : "contrato sem taxa publicada")}
          ${kpi("Último negócio", g ? `R$ ${n(g.preco)}` : "—", g ? `média de ${dataBR(g.data)}` : "nenhum em 30 dias")}
          ${kpi("Valor na curva", d.pu == null ? "—" : `R$ ${n(d.pu)}`, d.pu == null ? d.padrao ? "não publicado" : "o SND não calcula os juros deste papel" : `pelo contrato, em ${dataBR(d.pu_data)}`)}
          ${kpi("Preço ÷ curva", pct(g?.pct), agio == null ? "sem comparação" : Math.abs(agio) < 0.005 ? "igual à curva" : `${pct(Math.abs(agio))} ${agio < 0 ? "de desconto" : "acima da curva"}`)}
          ${kpi("Próximo pagamento", d.proximo ? dataBR(d.proximo.data) : "—", d.proximo ? e(d.proximo.eventos.join(" e ").toLowerCase()) : "agenda não publicada")}
          ${kpi("Prazo médio", a?.duration ? `${n(a.duration / 252, 1)} ${a.duration < 504 ? "ano" : "anos"}` : "—", "duration, pela ANBIMA")}
          ${kpi("Negociado em 30 dias", reais(d.volume30), d.dias30 ? `em ${d.dias30} ${d.dias30 === 1 ? "dia" : "dias"}` : "difícil vender antes do vencimento")}</dl>
        ${d.confere ? "" : `<p class="fc-nota">O valor do SND para este papel não bate com ${a ? "o da ANBIMA. O app usa o da ANBIMA" : "os negócios, por isso não aparece"}, e o retorno na curva fica de fora.</p>`}
        ${a?.min != null && a.max != null ? `<p class="muted at-fonte">A ANBIMA considera normal uma taxa entre ${pct(a.min)} e ${pct(a.max)}. A corretora costuma cobrar uma diferença: peça a taxa final antes de fechar.</p>` : ""}</section>
      ${d.historico ? `<section class="card fc-card"><div class="fc-head"><h3 class="fc-h">Retorno</h3>${vistas.length > 1 ? `<div class="seg" role="group" aria-label="Como medir o retorno">${vistas.map(([k, t], i) => `<button type="button" class="seg-btn${i ? "" : " on"}" aria-pressed="${!i}" data-serie="${k}">${t}</button>`).join("")}</div>` : ""}</div>
        ${vistas.length ? '<p class="muted" data-explica></p><div data-retorno></div>' : "<p>Ainda não há negócios nem valor na curva suficientes para medir o retorno.</p>"}</section>` : SEM_HISTORICO}
      <section class="card fc-card"><div class="card-head-row"><h3>Emissão</h3><span class="muted">SND</span></div>
        ${dl([["Emissão e série", d.emissao && `${d.emissao}ª emissão${d.serie && d.serie !== "UNI" ? `, série ${d.serie}` : ", série única"}`], ["ISIN", d.isin], ["CNPJ da empresa", cnpj(d.cnpj)], ["Emitida em", d.emitida && dataBR(d.emitida)], ["Vencimento", dataBR(d.venc)],
          ["Valor na emissão", d.vne && `R$ ${n(d.vne)}`], ["Principal hoje", d.vna && `R$ ${n(d.vna)}`], ["Em mercado", `${n(d.quantidade, 0)} papéis${d.estoque ? `, ${reais(d.estoque)}` : ""}`], ["Garantia", d.garantia], ["Tipo", d.classe],
          ["Resgate antecipado", d.resgate_antecipado ? "A empresa pode resgatar antes" : "Não previsto no cadastro"], ["Agente fiduciário", d.fiduciario], ["Coordenador", d.coordenador], ["Registro na CVM", d.registro]])}</section>
      ${d.outras.length ? `<section class="card fii-pares"><div class="card-head-row"><h3>Outras da mesma empresa</h3><span class="muted">${d.outras.length}</span></div>${tabela(d.outras, "Outras debêntures da mesma empresa")}</section>` : ""}`;
    ordenavel(el, d.outras);
    const alvo = el.querySelector("[data-retorno]");
    if (!alvo) return;
    const pintar = (k) => {
      const x = s[k];
      el.querySelector("[data-explica]").textContent = (k === "mercado" ? "Preço médio dos negócios de cada dia, com juros e amortizações reinvestidos. É o resultado de quem vende." : "Valor pelo contrato, com juros e amortizações reinvestidos. É o resultado de quem comprou pelo valor da curva e leva até o vencimento.")
        + (x.refeito ? ` O papel teve valor refeito ou pagamento sem confirmação, então a conta começa em ${dataBR(x.t[0])}.` : "");
      Rentabilidade.montar(alvo, { ticker: d.codigo, t: x.t, a: x.a, desde: x.t[0], meses: 12, padrao: [...new Set(["CDI", d.referencia])], risco: k === "mercado" && d.analisa, pctCdi: true, folga: 10,
        nota: `Desde ${dataBR(x.t[0])}, antes do imposto${k === "mercado" ? " e do custo da corretora" : ""}.` });
    };
    pintar(vistas[0][0]);
    el.querySelectorAll("[data-serie]").forEach((b) => (b.onclick = () => {
      el.querySelectorAll("[data-serie]").forEach((y) => { y.classList.toggle("on", y === b); y.setAttribute("aria-pressed", y === b); });
      pintar(b.dataset.serie);
    }));
  }

  const SITUACAO = { pago: ["Pago", ""], falha: ["Sem pagamento no SND", "neg"], incorporado: ["Somado ao principal", "muted"], "sem confirmação": ["Sem confirmação na B3", "muted"] };
  function pagamentos(el, d) {
    const quadro = (titulo, sub, cab, linhas, vazio) => `<section class="card fc-card fii-pares"><div class="card-head-row"><h3>${titulo}</h3><span class="muted">${sub}</span></div>
      ${linhas.length ? `<div class="table-wrap" data-paginar="12" tabindex="0" role="region" aria-label="${titulo}"><table><thead><tr>${cab.map(([t, c]) => `<th scope="col"${c ? ' class="num"' : ""}>${t}</th>`).join("")}</tr></thead><tbody>${linhas.join("")}</tbody></table></div>` : `<p>${vazio}</p>`}</section>`;
    const ano = d.eventos.filter((x) => x.situacao === "pago" && x.data >= umAnoAtras()), soma = ano.reduce((t, x) => t + x.valor, 0);
    el.innerHTML = quadro("Próximos pagamentos", `${d.agenda.length} até o vencimento`, [["Data"], ["O que é"], ["Taxa ou parte do principal", 1]],
      d.agenda.map((x) => `<tr><td>${dataBR(x.data)}</td><td>${e(x.evento)}</td><td class="num">${x.taxa ? n(x.taxa, 4).replace(/,?0+$/, "") + "%" : "—"}</td></tr>`), "O SND não publica a agenda deste papel.")
      + quadro("Já pagos", !ano.length ? "" : ano.some((x) => x.valor == null) ? "falta valor de pagamento no SND" : `R$ ${n(soma)} por papel em 12 meses`, [["Data"], ["O que é"], ["Valor por papel", 1], ["Situação"]],
        d.eventos.map((x) => `<tr><td>${dataBR(x.data)}</td><td>${e(x.evento)}</td><td class="num">${x.valor == null || (x.situacao === "falha" && !x.valor) ? "—" : "R$ " + n(x.valor)}</td><td class="${SITUACAO[x.situacao][1]}">${SITUACAO[x.situacao][0]}</td></tr>`), "Nenhum pagamento até hoje.")
      + `<p class="muted at-fonte">Fonte: SND. Valor bruto por debênture. Amortização é devolução de parte do principal, não rendimento. “Sem confirmação” é pagamento que a B3 não confirmou como liquidado.</p>`;
  }
  const umAnoAtras = () => { const x = new Date(); x.setFullYear(x.getFullYear() - 1); return x.toISOString().slice(0, 10); };

  function negocios(el, d) {
    const N = d.negocios;
    if (!N.length) { el.innerHTML = '<section class="card"><p>O SND não registra negócio com este papel. Vender antes do vencimento pode ser difícil.</p></section>'; return; }
    const g = N.filter((x) => x.pct != null).reverse();
    el.innerHTML = `${g.length > 1 ? `<section class="card fc-card"><div class="card-head-row"><h3>Preço ÷ curva</h3><span class="muted">média de cada dia com negócio</span></div><div data-graf></div>
        <p class="muted at-fonte">100% é o valor pelo contrato. Queda mostra que o mercado passou a pedir taxa maior, por juro ou por risco da empresa.</p></section>` : ""}
      <section class="card fc-card fii-pares"><div class="card-head-row"><h3>Negócios por dia</h3><span class="muted">${d.presenca == null ? "papel com menos de três meses" : `negociada em ${d.presenca}% dos dias úteis do último ano`}</span></div>
        <div class="table-wrap" data-paginar="15" tabindex="0" role="region" aria-label="Negócios por dia"><table><thead><tr><th scope="col">Data</th><th scope="col" class="num">Preço médio</th><th scope="col" class="num">Mínimo</th><th scope="col" class="num">Máximo</th><th scope="col" class="num">Preço ÷ curva</th><th scope="col" class="num">Papéis</th><th scope="col" class="num">Negócios</th></tr></thead>
        <tbody>${N.map((x) => `<tr><td>${dataBR(x.data)}</td><td class="num">R$ ${n(x.medio)}</td><td class="num">R$ ${n(x.min)}</td><td class="num">R$ ${n(x.max)}</td><td class="num">${pct(x.pct)}</td><td class="num">${n(x.quantidade, 0)}</td><td class="num">${n(x.negocios, 0)}</td></tr>`).join("")}</tbody></table></div>
        <p class="muted at-fonte">Fonte: SND, negócios registrados na B3. Diferença grande entre mínimo e máximo no mesmo dia costuma ser o ganho da corretora na venda ao cliente.</p></section>`;
    if (g.length > 1) Grafico.montar(el.querySelector("[data-graf]"), { x: g.map((x) => x.data), altura: 260, fmt: pct, fmtEixo: (v) => n(v, 0) + "%", titulo: dataBR, eixoX: (x) => `${x.slice(5, 7)}/${x.slice(0, 4)}`,
      series: [{ id: "pct", nome: "Preço ÷ curva", cor: Grafico.CORES[0], v: g.map((x) => x.pct) }], aria: `Preço de ${d.codigo} em relação à curva` });
  }

  const tabela = (itens, rotulo) => `<div class="table-wrap" tabindex="0" role="region" aria-label="${rotulo}" data-ordenavel><table><thead>${Ordem.cabecalho(COLUNAS, { k: null })}</thead><tbody>${itens.map(linha).join("")}</tbody></table></div>`;
  function ordenavel(el, itens) {
    const box = el.querySelector("[data-ordenavel]"), est = { k: null, dir: -1 };
    if (box) box.querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, est)) box.querySelector("tbody").innerHTML = Ordem.aplicar(itens, est).map(linha).join(""); };
  }
  function parecidas(el, d) {
    if (!d.parecidas.length) { el.innerHTML = '<section class="card"><p>Não há outra debênture do mesmo índice, imposto e vencimento próximo com negócio nos últimos 30 dias.</p></section>'; return; }
    el.innerHTML = `<section class="card fii-pares"><h3>Debêntures parecidas</h3><p class="muted">Mesmo índice e mesma regra de imposto, vencimento até um ano de diferença, das mais negociadas às menos.</p>${tabela(d.parecidas, "Debêntures parecidas")}
      <p class="muted at-fonte">Taxa maior entre papéis parecidos quase sempre é risco maior da empresa, não oportunidade.</p></section>`;
    ordenavel(el, d.parecidas);
  }

  // ---------------------------------------------------------------- navegação
  function abrir(id) {
    S.pedido = String(id || "").toUpperCase();
    irParaAba("debentures");
  }
  $("tab-debentures").addEventListener("click", (ev) => {
    const alvo = ev.target.closest("[data-debenture], [data-abrir], .fd-voltar");
    if (!alvo) return;
    if (alvo.dataset.debenture) abrir(alvo.dataset.debenture);
    else if (alvo.dataset.abrir) window.AtivoPagina?.abrir(alvo.dataset.abrir);
    else abrir("");
  });
  // clicar na aba Debêntures leva à lista; a ficha só abre por `abrir`
  ganchoAba("debentures", () => {
    const novo = S.pedido;
    S.pedido = "";
    $("debentures-lista").hidden = !!novo;
    $("debentures-ficha").hidden = !novo;
    if (novo && novo === S.id) return;
    S.id = novo;
    if (novo) { ficha(novo); return; }
    $("debentures-ficha").innerHTML = "";
    if (!$("db-tabela")) moldura();
    listar();
  });
  window.Debentures = { abrir, atual: () => S.id };
})();
