/* CRI e CRA: aceite da base de negócios da B3, lista com filtros e ficha (ver src/credito.py). */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const pct = (v) => (v == null ? "—" : n(v) + "%");
  const rs = (v) => (v == null ? "—" : "R$ " + n(v));
  const reais = (v) => (v == null ? "—" : v >= 1e9 ? `R$ ${n(v / 1e9)} bi` : v >= 1e6 ? `R$ ${n(v / 1e6)} mi` : v >= 1e4 ? `R$ ${n(v / 1e3, 0)} mil` : rs(v));
  const dataBR = (s) => (s ? e(s.slice(0, 10).split("-").reverse().join("/")) : "—");
  const mes = (m) => (m ? e(m.split("-").reverse().join("/")) : "—");
  const cnpj = (v) => String(v || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
  const $ = (id) => document.getElementById(id);
  const COLUNAS = [["cod", "Papel", ""], ["taxa", "Paga", ""], ["venc", "Vencimento", "num"], ["preco", "Último preço", "num"], ["taxa_negocio", "Taxa do negócio", "num"], ["volume30", "Negociado em 30 dias", "num"]];
  const S = { id: "", pedido: "", filtro: { q: "", tipo: "", indice: "", atraso: "", todos: "" }, ord: { k: "volume30", dir: -1 }, pagina: 1, relogio: 0, tentou: false, ultimo: null };

  async function pedir(rota, q, metodo = "GET") {
    try {
      return await (await fetch(`/api/credito/${rota}${q ? "?" + new URLSearchParams(q) : ""}`, metodo === "GET" ? {} : { method: metodo, headers: { "Content-Type": "application/json" }, body: "{}" })).json();
    } catch (_) { return { ok: false, erro: "Servidor local não respondeu." }; }
  }

  // ---------------------------------------------------------------- base e lista
  const passo = (est) => `${e(est.etapa)}${est.total ? `: ${est.feito} de ${est.total} dias` : "…"}`;
  async function atualizar() {
    clearTimeout(S.relogio);
    let est = await pedir("estado");
    const el = $("credito-lista");
    if (!est.ok) { el.innerHTML = `<div class="card" role="alert"><p>${e(est.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`; el.querySelector("button").onclick = atualizar; return; }
    // quem já aceitou recebe os dias novos sem pedir; leitura interrompida continua de onde parou
    if (est.aceito && !est.lendo && !S.tentou && est.vencido) { S.tentou = true; est = await pedir("baixar", null, "POST"); }
    if (est.lendo && $("tab-credito").classList.contains("active")) S.relogio = setTimeout(atualizar, 3000);
    if (!est.pronto) { aceite(est); return; }
    if (!$("cr-tabela")) moldura();
    const sit = $("cr-situacao");
    sit.textContent = est.lendo ? `Atualizando. ${passo(est).replace(/&amp;/g, "&")}` : est.erro || `Negócios até ${dataBR(est.ultimo)}`;
    if (est.erro && !est.lendo) {
      sit.insertAdjacentHTML("beforeend", ' <button type="button" class="link-btn">Continuar</button>');
      sit.querySelector("button").onclick = async (ev) => { ev.target.disabled = true; await pedir("baixar", null, "POST"); atualizar(); };
    }
    if (est.ultimo !== S.ultimo || (S.lendo && !est.lendo)) { S.ultimo = est.ultimo; listar(); }
    S.lendo = est.lendo;
  }
  function aceite(est) {
    const el = $("credito-lista"), parte = est.total ? est.feito / est.total * 100 : 0;
    if (est.lendo && $("cr-passo")) { $("cr-passo").innerHTML = passo(est); $("cr-barra").style.width = parte + "%"; return; }
    el.innerHTML = `<section class="card"><h3>CRI e CRA</h3>
      <p>Dívida lastreada em imóveis (CRI) ou no agronegócio (CRA), isenta de IR para pessoa física. Não tem garantia do FGC.</p>
      ${est.lendo ? `<p id="cr-passo" role="status">${passo(est)}</p><div class="sync-progresso"><i id="cr-barra" style="width:${parte}%"></i></div><p class="muted">Pode usar o resto do app. A lista abre com o último mês de negócios; o resto do ano chega depois.</p>`
      : `<p>A B3 publica todos os negócios do dia em um arquivo só. O app baixa cerca de <strong>350 MB</strong> uma vez, com um ano de negócios, e guarda cerca de <strong>50 MB</strong> neste computador. Depois busca os dias novos e, de tempos em tempos, os informes da CVM (cerca de 12 MB).</p>
        ${est.erro ? `<p role="alert">${e(est.erro)}</p>` : ""}<button type="button" class="pill-btn cr-baixar">${est.erro ? "Continuar" : "Baixar os dados de CRI e CRA"}</button>`}</section>`;
    const b = el.querySelector(".cr-baixar");
    if (b) b.onclick = async () => { b.disabled = true; S.tentou = true; await pedir("baixar", null, "POST"); atualizar(); };
  }

  function moldura() {
    const f = S.filtro;
    $("credito-lista").innerHTML = `<section class="card fii-pares"><div><h3>CRI e CRA</h3><div class="muted" id="cr-situacao" role="status"></div></div>
      <form class="fd-filtros sem-ficha sem-escolha" role="search"><input class="fc-inp" type="search" name="q" value="${e(f.q)}" placeholder="Código, ISIN, nome ou securitizadora" aria-label="Buscar CRI ou CRA">
        <select class="fc-sel" name="tipo" aria-label="Tipo"><option value="">CRI e CRA</option><option${f.tipo === "CRI" ? " selected" : ""}>CRI</option><option${f.tipo === "CRA" ? " selected" : ""}>CRA</option></select>
        <select class="fc-sel" name="indice" aria-label="Índice"><option value="">Todos os índices</option></select>
        <label class="fd-todos"><input type="checkbox" name="atraso" value="1"${f.atraso ? " checked" : ""}> Só em atraso</label>
        <label class="fd-todos"><input type="checkbox" name="todos" value="1"${f.todos ? " checked" : ""}> Incluir sem negócio em 30 dias</label></form>
      <p class="muted" id="cr-total" role="status"></p>
      <div class="table-wrap" id="cr-tabela" tabindex="0" role="region" aria-label="CRI e CRA"><table><thead>${Ordem.cabecalho(COLUNAS, S.ord)}</thead><tbody></tbody></table></div>
      <div class="paginador" id="cr-pag"></div>
      <p class="muted at-fonte">Fontes: B3 (negócios) e CVM (informe mensal da securitizadora). “Paga” é a taxa do contrato, como a securitizadora escreveu. “Taxa do negócio” é a que a corretora registrou na B3, e nem todas informam.</p>
      <p class="muted at-fonte">Compra e revenda pela mesma corretora contam como dois negócios. CRI e CRA não têm garantia do FGC: se o devedor não pagar, você pode perder o dinheiro.</p>
      <p class="muted at-fonte">CDB, LCI e LCA não aparecem: os bancos não publicam taxa nem preço por papel.</p></section>`;
    const form = $("credito-lista").querySelector("form");
    let espera = 0;
    const aplicar = () => { const d = new FormData(form); for (const k in f) f[k] = String(d.get(k) || ""); S.pagina = 1; listar(); };
    form.onsubmit = (ev) => { ev.preventDefault(); aplicar(); };
    form.q.oninput = () => { clearTimeout(espera); espera = setTimeout(aplicar, 300); };
    form.onchange = (ev) => { if (ev.target.name !== "q") aplicar(); };
    $("cr-tabela").querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, S.ord)) { S.pagina = 1; listar(); } };
    $("cr-pag").onclick = (ev) => { const b = ev.target.closest("[data-pg]"); if (b) { S.pagina += Number(b.dataset.pg); listar().then(() => $("cr-tabela").scrollIntoView({ block: "nearest" })); } };
  }
  const linha = (x) => `<tr><th scope="row"><button type="button" class="link-btn" data-credito="${e(x.cod)}">${e(x.cod)}</button><small title="${e(x.nome || x.securitizadora)}">${e([x.tipo, x.nome || x.securitizadora].filter(Boolean).join(" · "))}</small>${x.atraso ? '<span class="neg">em atraso, segundo a securitizadora</span>' : ""}</th>
    <td class="cr-taxa" title="${e(x.taxa || "")}">${e(x.taxa || "—")}</td><td class="num">${dataBR(x.venc)}</td><td class="num">${rs(x.preco)}</td><td class="num">${pct(x.taxa_negocio)}</td><td class="num">${reais(x.volume30)}</td></tr>`;
  let vez = 0;
  async function listar() {
    const minha = ++vez, box = $("cr-tabela");
    box.setAttribute("aria-busy", "true");
    const d = await pedir("lista", { ...S.filtro, ordem: S.ord.k || "volume30", dir: S.ord.k ? S.ord.dir : -1, pagina: S.pagina });
    if (minha !== vez || !box.isConnected) return;
    box.removeAttribute("aria-busy");
    if (!d.ok) { $("cr-total").textContent = d.erro; return; }
    S.pagina = d.pagina;
    $("credito-lista").querySelector("[name=indice]").innerHTML = '<option value="">Todos os índices</option>' + d.indices.map((v) => `<option${v === S.filtro.indice ? " selected" : ""}>${e(v)}</option>`).join("");
    $("cr-total").textContent = d.total ? `${n(d.total, 0)} ${d.total === 1 ? "papel" : "papéis"}` : "Nenhum papel com esses filtros. Marque a opção de incluir os sem negócio em 30 dias.";
    box.hidden = !d.total;
    box.querySelector("tbody").innerHTML = d.itens.map(linha).join("");
    $("cr-pag").innerHTML = d.paginas > 1 ? `<button type="button" class="pill-btn" data-pg="-1"${d.pagina <= 1 ? " disabled" : ""}>Anterior</button><span>${n(d.pagina, 0)} de ${n(d.paginas, 0)}</span>
      <button type="button" class="pill-btn" data-pg="1"${d.pagina >= d.paginas ? " disabled" : ""}>Próxima</button>` : "";
  }

  // ---------------------------------------------------------------- ficha
  const kpi = (r, v, s) => `<div class="fc-kpi"><dt>${r}</dt><dd class="fc-kpi-v">${v}</dd><dd class="fc-kpi-d">${s}</dd></div>`;
  const quadro = (titulo, sub, cab, linhas, vazio, por) => `<section class="card fc-card fii-pares"><div class="card-head-row"><h3>${titulo}</h3><span class="muted">${sub}</span></div>
    ${linhas.length ? `<div class="table-wrap" data-paginar="${por}" tabindex="0" role="region" aria-label="${titulo}"><table><thead><tr>${cab.map((t, i) => `<th scope="col"${i ? ' class="num"' : ""}>${t}</th>`).join("")}</tr></thead><tbody>${linhas.join("")}</tbody></table></div>` : `<p>${vazio}</p>`}</section>`;

  async function ficha(id) {
    const el = $("credito-ficha"), voltar = '<button type="button" class="link-btn fd-voltar">‹ Todos os CRIs e CRAs</button>';
    el.innerHTML = `${voltar}<div class="card"><p class="muted" role="status">Abrindo o papel…</p></div>`;
    const d = await pedir("ficha", { ticker: id });
    if (S.id !== id) return;
    if (!d.ok) {
      el.lastElementChild.innerHTML = `<p role="alert">${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button>`;
      el.lastElementChild.querySelector("button").onclick = () => ficha(id);
      return;
    }
    document.title = `${d.cod} · Carteirada`;
    const u = d.negocios[0], g = [...d.negocios].reverse(), sem = "Não informado", com = d.ref ? `informe de ${mes(d.ref)}` : "sem informe na CVM";
    el.innerHTML = `${voltar}<div class="fd-corpo"><section class="card fc-card"><h2 class="fd-nome">${e(d.tipo)} ${e(d.cod)}${d.nome ? ` · ${e(d.nome)}` : ""}</h2>
        <p class="muted">${[d.taxa || "Taxa não informada", d.venc && `vence em ${dataBR(d.venc)}`, "isento de IR para pessoa física", d.classe && `classe ${d.classe.toLowerCase()}`].filter(Boolean).map(e).join(" · ")}</p>
        ${d.atraso ? `<p class="fc-nota neg"><strong>Em atraso.</strong> A securitizadora informou à CVM, em ${mes(d.ref)}, que este papel está em atraso. Fale com o agente fiduciário${d.fiduciario ? ` (${e(d.fiduciario)})` : ""} antes de comprar ou vender.</p>` : ""}
        ${d.publico === "Profissionais" ? '<p class="muted">Oferta feita a investidores profissionais: a corretora pode não liberar para você.</p>' : ""}</section>
      <section class="card fc-card"><h3>Resumo</h3><dl class="fc-kpis fd-kpis">${kpi("Último preço", rs(u?.medio), u ? `média de ${dataBR(u.data)}` : `sem negócio desde ${dataBR(d.desde)}`)}
          ${kpi("Taxa do negócio", pct(u?.taxa), u?.taxa == null ? "a corretora não informou" : "registrada na B3")}
          ${kpi("Valor no informe", rs(d.valor), d.valor == null ? "não publicado ou em outra unidade" : `CVM, ${mes(d.ref)}`)}
          ${kpi("Negociado em 30 dias", reais(d.volume30), d.dias30 ? `em ${d.dias30} ${d.dias30 === 1 ? "dia" : "dias"}` : "difícil vender antes do vencimento")}
          ${kpi("Nota de risco", e(d.nota || "—"), d.nota ? e(d.agencia || "agência não informada") : "sem nota informada")}
          ${kpi("Créditos vencidos", pct(d.vencidos_pct), "do lastro da emissão")}</dl>
        <p class="muted at-fonte">Não há retorno total: a CVM informa os pagamentos por mês, sem o dia, e a conta ficaria errada.</p></section>
      ${g.length > 1 ? `<section class="card fc-card"><div class="card-head-row"><h3>Preço dos negócios</h3><span class="muted">média de cada dia</span></div><div data-graf></div><p class="muted at-fonte">Queda no dia de um pagamento é normal: parte do valor foi para o investidor.</p></section>` : ""}
      ${quadro("Pagamentos por mês", com, ["Mês", "Juros por papel", "Amortização por papel", "Valor do papel"], d.pagamentos.map((x) => `<tr><td>${mes(x.mes)}</td><td class="num">${rs(x.juros)}</td><td class="num">${rs(x.amortizacao)}</td><td class="num">${rs(x.valor)}</td></tr>`), "A securitizadora não informou os pagamentos, ou informou em unidade que não bate com o preço.", 12)}
      ${d.pagamentos.length ? '<p class="muted at-fonte">Fica de fora o mês que a securitizadora informou sem valor ou em unidade que não bate com o preço.</p>' : ""}
      ${quadro("Negócios por dia", `desde ${dataBR(d.desde)}`, ["Data", "Preço médio", "Mínimo", "Máximo", "Taxa", "Papéis", "Negócios"], d.negocios.map((x) => `<tr><td>${dataBR(x.data)}</td><td class="num">${rs(x.medio)}</td><td class="num">${rs(x.minimo)}</td><td class="num">${rs(x.maximo)}</td><td class="num">${pct(x.taxa)}</td><td class="num">${n(x.quantidade, 0)}</td><td class="num">${n(x.negocios, 0)}</td></tr>`), "Nenhum negócio no período. Vender antes do vencimento pode ser difícil.", 15)}
      <section class="card fc-card"><div class="card-head-row"><h3>Quem deve e quem cuida</h3><span class="muted">${com}</span></div>
        <dl class="fii-cadastro">${[["Lastro", d.lastro], ["Setor", d.setor], ["Garantias", d.garantias], ["Securitizadora", d.securitizadora], ["Agente fiduciário", d.fiduciario], ["Emissão e série", d.emissao && `${d.emissao}ª emissão${d.serie ? `, série ${d.serie}` : ""}`], ["Emitido em", d.emitida && dataBR(d.emitida)],
          ["Pagamento", d.periodicidade], ["Em mercado", d.quantidade && `${n(d.quantidade, 0)} papéis`], ["ISIN", d.isin]].map(([k, v]) => `<div><dt>${k}</dt><dd>${e(v || sem)}</dd></div>`).join("")}</dl>
        ${d.devedores.length ? `<h4 class="fii-cad-tit">Devedores</h4><dl class="fii-cadastro">${d.devedores.map((x) => `<div><dt>${cnpj(x.cnpj)}</dt><dd>${x.nome ? e(x.nome) + " · " : ""}${x.pct == null ? "parte não informada" : pct(x.pct) + " do lastro"}</dd></div>`).join("")}</dl>` : ""}</section>
      ${d.mesma_emissao.length ? `<section class="card fii-pares"><h3>Outras séries da mesma emissão</h3><div class="table-wrap" tabindex="0" role="region" aria-label="Outras séries da mesma emissão"><table><thead><tr>${COLUNAS.map(([, t, c]) => `<th scope="col" class="${c}">${t}</th>`).join("")}</tr></thead><tbody>${d.mesma_emissao.map(linha).join("")}</tbody></table></div></section>` : ""}</div>`;
    const alvo = el.querySelector("[data-graf]");
    if (alvo) Grafico.montar(alvo, { x: g.map((x) => x.data), altura: 260, fmt: rs, fmtEixo: (v) => n(v, 0), titulo: dataBR, eixoX: (x) => `${x.slice(5, 7)}/${x.slice(0, 4)}`,
      series: [{ id: "preco", nome: "Preço médio", cor: Grafico.CORES[0], v: g.map((x) => x.medio) }], aria: `Preço de ${d.cod} nos negócios da B3` });
  }

  // ---------------------------------------------------------------- navegação
  function abrir(id) {
    S.pedido = String(id || "").toUpperCase();
    irParaAba("credito");
  }
  $("tab-credito").addEventListener("click", (ev) => {
    const alvo = ev.target.closest("[data-credito], .fd-voltar");
    if (alvo) abrir(alvo.dataset.credito || "");
  });
  // clicar na aba leva à lista; a ficha só abre por `abrir`
  ganchoAba("credito", () => {
    const novo = S.pedido;
    S.pedido = "";
    $("credito-lista").hidden = !!novo;
    $("credito-ficha").hidden = !novo;
    if (novo && novo === S.id) return;
    S.id = novo;
    if (novo) { ficha(novo); return; }
    $("credito-ficha").innerHTML = "";
    atualizar();
  });
  window.Credito = { abrir, atual: () => S.id };
})();
