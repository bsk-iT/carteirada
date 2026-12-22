/* Fundos de investimento fora da bolsa: aceite da base da CVM, lista com filtros e ficha (ver src/fundos.py).
   Gráficos, análise e composição são os mesmos das fichas da bolsa; aqui o fundo é identificado pelo CNPJ. */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, c = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c }));
  const pct = (v) => (v == null ? "—" : n(v) + "%");
  const sinal = (v) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + n(Math.abs(v)) + "%");
  const tom = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  const reais = (v) => {
    if (v == null) return "—";
    const a = Math.abs(v), s = v < 0 ? "−R$ " : "R$ ";
    return s + (a >= 1e9 ? n(a / 1e9) + " bi" : a >= 1e6 ? n(a / 1e6) + " mi" : a >= 1e3 ? n(a / 1e3, 0) + " mil" : n(a));
  };
  const dataBR = (s) => (s ? e(s.slice(0, 10).split("-").reverse().join("/")) : "—");
  const cnpj = (v) => String(v || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2}).*$/, "$1.$2.$3/$4-$5");
  // "NU RESERVA IMEDIATA FIF CIC RENDA FIXA…" -> "NU RESERVA IMEDIATA", para caber em legenda e tabela
  const curto = (nome) => nome.split(/\s+(?=-\s|FI\b|FIF\b|FIC\b|CIC\b|FUNDO\b|CLASSE\b|SUBCLASSE\b|RENDA FIXA\b|MULTIMERCADO\b)/)[0].slice(0, 32).trim();
  const $ = (id) => document.getElementById(id);
  const RET = ["m12", "m36", "m60"];
  const COLUNAS = [["nome", "Fundo", ""], ["pl", "Patrimônio", "num"], ["cotistas", "Cotistas", "num"], ["taxa", "Taxa ao ano", "num"], ["m12", "12 meses", "num"],
    ["m36", "3 anos", "num"], ["m60", "5 anos", "num"], ["vol12", "Oscilação", "num"]];

  const S = { id: "", pedido: "", aba: "geral", filtro: { q: "", classe: "", tipo: "", publico: "Público Geral", todos: "" }, ord: { k: "pl", dir: -1 }, pagina: 1, relogio: 0, tentou: false, ultimo: null };

  async function pedir(rota, q, metodo = "GET") {
    try {
      const r = await fetch(`/api/fundos/${rota}${q ? "?" + new URLSearchParams(q) : ""}`, metodo === "GET" ? {} : { method: metodo, headers: { "Content-Type": "application/json" }, body: "{}" });
      return await r.json();
    } catch (_) { return { ok: false, erro: "Servidor local não respondeu." }; }
  }
  const visivel = () => $("tab-fundos").classList.contains("active");

  // ---------------------------------------------------------------- lista
  async function atualizar() {
    clearTimeout(S.relogio);
    let est = await pedir("estado");
    if (!est.ok) { $("fundos-lista").innerHTML = `<div class="card" role="alert"><p>${e(est.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button></div>`; $("fundos-lista").querySelector("button").onclick = atualizar; return; }
    // quem já aceitou a base recebe os dias novos sem pedir; uma leitura interrompida continua de onde parou
    if (est.desde && !est.lendo && !S.tentou && (est.vencido || !est.completo)) { S.tentou = true; est = await pedir("baixar", null, "POST"); }
    if (est.lendo && visivel()) S.relogio = setTimeout(atualizar, 3000);
    if (!est.pronto) { aceite(est); return; }
    if (!$("fd-tabela")) moldura();
    const situacao = $("fd-situacao");
    situacao.textContent = est.lendo ? `Atualizando pela CVM${est.total ? `: ${est.feito} de ${est.total} arquivos` : "…"}` : est.erro || `Cotas até ${dataBR(est.ultimo)}`;
    if (est.erro && !est.lendo) {
      situacao.insertAdjacentHTML("beforeend", ' <button type="button" class="link-btn">Continuar</button>');
      situacao.querySelector("button").onclick = async (ev) => { ev.target.disabled = true; await pedir("baixar", null, "POST"); atualizar(); };
    }
    if (est.ultimo !== S.ultimo || (S.lendo && !est.lendo)) { S.ultimo = est.ultimo; listar(); }
    S.lendo = est.lendo;
  }

  function aceite(est) {
    const el = $("fundos-lista"), parte = est.total ? est.feito / est.total * 100 : 0;
    if (est.lendo && $("fd-passo")) {
      $("fd-passo").textContent = passo(est);
      $("fd-barra").style.width = parte + "%";
      return;
    }
    el.innerHTML = `<section class="card"><h3>Fundos de investimento</h3>
      <p>Renda fixa, multimercado, ações e cambial: os fundos que você compra no banco ou na corretora, fora da bolsa.</p>
      ${est.lendo ? `<p id="fd-passo" role="status">${passo(est)}</p><div class="sync-progresso"><i id="fd-barra" style="width:${parte}%"></i></div>
        <p class="muted">Pode usar o resto do app. A lista abre assim que o último ano estiver lido; os anos anteriores chegam depois.</p>`
      : `<p>A CVM publica as cotas de todos os fundos juntas. O app baixa cerca de <strong>1,1 GB</strong> uma vez e guarda cerca de <strong>400 MB</strong> neste computador, com o histórico desde 2016. Depois só busca os dias novos.</p>
        ${est.erro ? `<p role="alert">${e(est.erro)}</p>` : ""}<button type="button" class="pill-btn fd-baixar">${est.erro ? "Continuar" : "Baixar os dados dos fundos"}</button>`}</section>`;
    const b = el.querySelector(".fd-baixar");
    if (b) b.onclick = async () => { b.disabled = true; S.tentou = true; await pedir("baixar", null, "POST"); atualizar(); };
  }
  const passo = (est) => `${e(est.etapa)}${est.total ? `: ${est.feito} de ${est.total} arquivos` : "…"}`;

  function moldura() {
    const f = S.filtro, op = (v, t, a) => `<option value="${e(v)}"${v === a ? " selected" : ""}>${e(t)}</option>`;
    $("fundos-lista").innerHTML = `<section class="card fii-pares"><div class="card-head-row"><div><h3>Fundos de investimento</h3><div class="muted" id="fd-situacao" role="status"></div></div></div>
      <form class="fd-filtros sem-ficha sem-escolha" role="search"><input class="fc-inp" type="search" name="q" value="${e(f.q)}" placeholder="Nome, gestora ou CNPJ" aria-label="Buscar fundo por nome, gestora ou CNPJ">
        <select class="fc-sel" name="classe" aria-label="Classe"><option value="">Todas as classes</option></select>
        <select class="fc-sel" name="tipo" aria-label="Tipo"><option value="">Todos os tipos</option></select>
        <select class="fc-sel" name="publico" aria-label="Quem pode investir">${[["Público Geral", "Aberto a qualquer pessoa"], ["Qualificado", "Investidor qualificado"], ["Profissional", "Investidor profissional"], ["", "Qualquer público"]].map(([v, t]) => op(v, t, f.publico)).join("")}</select>
        <label class="fd-todos"><input type="checkbox" name="todos" value="1"${f.todos ? " checked" : ""}> Incluir exclusivos e com menos de 10 cotistas</label></form>
      <p class="muted" id="fd-total" role="status"></p>
      <div class="table-wrap" id="fd-tabela" tabindex="0" role="region" aria-label="Fundos de investimento"><table><thead>${Ordem.cabecalho(COLUNAS, S.ord)}</thead><tbody></tbody></table></div>
      <div class="paginador" id="fd-pag"></div>
      <p class="muted at-fonte">Fonte: CVM. Retorno da cota, já sem as taxas do fundo e antes do imposto. Oscilação é a volatilidade de 12 meses, ao ano. A taxa é a que o fundo declarou à CVM: a data está na ficha.</p>
      <p class="muted at-fonte">* Só a variação da cota. O fundo paga rendimento ao cotista, tem um salto sem explicação ou é fechado e pode ter pago algo que a CVM não registrou. Nos dois primeiros casos ele fica no fim quando você ordena por retorno.</p></section>`;
    const form = $("fundos-lista").querySelector("form");
    let espera = 0;
    const aplicar = () => { const d = new FormData(form); for (const k in f) f[k] = String(d.get(k) || ""); S.pagina = 1; listar(); };
    form.onsubmit = (ev) => { ev.preventDefault(); aplicar(); };
    form.q.oninput = () => { clearTimeout(espera); espera = setTimeout(aplicar, 300); };
    form.onchange = (ev) => { if (ev.target.name === "classe") form.tipo.value = ""; if (ev.target.name !== "q") aplicar(); };
    $("fd-tabela").querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, S.ord)) { S.pagina = 1; listar(); } };
    $("fd-tabela").querySelector("tbody").onclick = (ev) => { const b = ev.target.closest("[data-fundo]"); if (b) abrir(b.dataset.fundo); };
    $("fd-pag").onclick = (ev) => { const b = ev.target.closest("[data-pg]"); if (b) { S.pagina += Number(b.dataset.pg); listar().then(() => $("fd-tabela").scrollIntoView({ block: "nearest" })); } };
  }

  const nomeDe = (x) => `<th scope="row"><button type="button" class="link-btn" data-fundo="${e(x.chave)}" title="${e(x.nome)}">${e(x.nome)}</button>
    <small>${e([x.tipo || x.classe, x.fechado ? "fechado" : "", x.previdencia ? "previdência" : ""].filter(Boolean).join(" · "))}</small></th>`;
  const retorno = (x, k) => `<td class="num ${x.pagou || x.salto ? "muted" : tom(x[k])}">${sinal(x[k])}${x[k] != null && (x.pagou || x.salto || x.fechado) ? " *" : ""}</td>`;
  let vez = 0;
  async function listar() {
    const minha = ++vez, box = $("fd-tabela");
    box.setAttribute("aria-busy", "true");
    const d = await pedir("lista", { ...S.filtro, ordem: S.ord.k || "pl", dir: S.ord.k ? S.ord.dir : -1, pagina: S.pagina });
    if (minha !== vez || !box.isConnected) return;
    box.removeAttribute("aria-busy");
    if (!d.ok) { $("fd-total").textContent = d.erro; return; }
    S.pagina = d.pagina;
    const form = $("fundos-lista").querySelector("form");
    for (const [k, itens, todos] of [["classe", d.classes, "Todas as classes"], ["tipo", d.tipos, "Todos os tipos"]])
      form[k].innerHTML = `<option value="">${todos}</option>` + itens.map((v) => `<option${v === S.filtro[k] ? " selected" : ""}>${e(v)}</option>`).join("");
    $("fd-total").textContent = d.total ? `${n(d.total, 0)} ${d.total === 1 ? "fundo" : "fundos"}` : "Nenhum fundo com esses filtros. Tente outro público ou marque a opção de incluir exclusivos.";
    box.hidden = !d.total;
    box.querySelector("tbody").innerHTML = d.itens.map((x) => `<tr>${nomeDe(x)}<td class="num">${reais(x.pl)}</td><td class="num">${n(x.cotistas, 0)}</td><td class="num">${pct(x.taxa)}</td>
      ${RET.map((k) => retorno(x, k)).join("")}<td class="num">${pct(x.vol12)}</td></tr>`).join("");
    $("fd-pag").innerHTML = d.paginas > 1 ? `<button type="button" class="pill-btn" data-pg="-1"${d.pagina <= 1 ? " disabled" : ""}>Anterior</button><span>${n(d.pagina, 0)} de ${n(d.paginas, 0)}</span>
      <button type="button" class="pill-btn" data-pg="1"${d.pagina >= d.paginas ? " disabled" : ""}>Próxima</button>` : "";
  }

  // ---------------------------------------------------------------- ficha
  const ABAS = [["geral", "Visão geral"], ["analise", "Análise"], ["composicao", "Composição"], ["parecidos", "Parecidos"]];
  const kpi = (r, v, s) => `<div class="fc-kpi"><dt>${r}</dt><dd class="fc-kpi-v">${v}</dd><dd class="fc-kpi-d">${s}</dd></div>`;
  const lista = (itens) => `<dl class="fii-cadastro">${itens.map(([k, v]) => `<div><dt>${k}</dt><dd>${e(v || "Não informado")}</dd></div>`).join("")}</dl>`;
  const prazo = (d, tipo) => (d == null ? null : d === 0 ? "no mesmo dia" : `${n(d, 0)} ${d === 1 ? { "dias úteis": "dia útil", "dias corridos": "dia corrido" }[tipo] || "dia" : tipo || "dias"}`);

  async function ficha(id) {
    const el = $("fundos-ficha");
    S.aba = "geral";
    const voltar = '<button type="button" class="link-btn fd-voltar">‹ Todos os fundos</button>';
    el.innerHTML = `${voltar}<div class="card"><p class="muted" role="status">Abrindo o fundo…</p></div>`;
    el.querySelector(".fd-voltar").onclick = () => abrir("");
    const d = await pedir("ficha", { ticker: id });
    if (S.id !== id) return;
    if (!d.ok) {
      el.lastElementChild.innerHTML = `<p role="alert">${e(d.erro)}</p><button type="button" class="fc-btn">Tentar de novo</button>`;
      el.lastElementChild.querySelector("button").onclick = () => ficha(id);
      return;
    }
    document.title = `${d.nome} · Carteirada`;
    const r = d.resumo;
    el.innerHTML = `${voltar}<section class="card fc-card"><h2 class="fd-nome">${e(d.nome)}</h2>
        <p class="muted">${[d.classe, d.tipo, d.publico && { "Público Geral": "Aberto a qualquer pessoa", Qualificado: "Só investidor qualificado", Profissional: "Só investidor profissional" }[d.publico], d.fechado ? "Fundo fechado" : "Fundo aberto", d.previdencia && "Previdência", d.exclusivo && "Exclusivo", `CNPJ ${cnpj(d.cnpj)}`].filter(Boolean).map(e).join(" · ")}</p>
        ${d.classe_mae ? `<p class="muted">Subclasse de ${e(d.classe_mae)}. A carteira é a da classe inteira.</p>` : ""}
        ${d.ticker ? `<p class="fc-nota">Este fundo tem cotas na bolsa. <button type="button" class="link-btn" data-abrir="${e(d.ticker)}">Abrir a ficha de ${e(d.ticker)}</button></p>` : ""}
        ${r?.parado ? `<p class="fc-nota">A última cota informada à CVM é de ${dataBR(r.data)}.</p>` : ""}</section>
      <div class="subnav-abas fd-abas" role="tablist" aria-label="Seções do fundo">${ABAS.map(([k, t]) => `<button type="button" role="tab" id="fd-tab-${k}" aria-controls="fd-corpo" class="subnav-aba" data-fd-aba="${k}">${t}</button>`).join("")}</div>
      <div id="fd-corpo" role="tabpanel" tabindex="0"></div>`;
    el.querySelector(".fd-voltar").onclick = () => abrir("");
    const abas = [...el.querySelectorAll("[data-fd-aba]")];
    const trocar = (k) => {
      S.aba = k;
      abas.forEach((b) => { const on = b.dataset.fdAba === k; b.classList.toggle("active", on); b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
      const novo = document.createElement("div");
      novo.id = "fd-corpo"; novo.tabIndex = 0; novo.setAttribute("role", "tabpanel"); novo.setAttribute("aria-labelledby", "fd-tab-" + k);
      $("fd-corpo").replaceWith(novo); // resposta atrasada da aba anterior cai no elemento antigo, fora da página
      ({ geral: () => geral(novo, d), analise: () => FiiAnalise.montar(novo, id, curto(d.nome)), composicao: () => Etf.carteira(novo, id), parecidos: () => parecidos(novo, d) })[k]();
    };
    abas.forEach((b, i) => {
      b.onclick = () => trocar(b.dataset.fdAba);
      b.onkeydown = (ev) => { const p = { ArrowRight: 1, ArrowLeft: -1 }[ev.key]; if (p) { ev.preventDefault(); const x = abas[(i + p + abas.length) % abas.length]; trocar(x.dataset.fdAba); x.focus(); } };
    });
    trocar("geral");
  }

  function geral(el, d) {
    const r = d.resumo, x = d.extrato, de2016 = r && r.inicio < "2016-01-15";
    if (!r) { el.innerHTML = '<section class="card"><p>A CVM ainda não tem cota informada deste fundo.</p></section>'; return; }
    el.innerHTML = `<section class="card fc-card"><div class="card-head-row"><h3>Hoje</h3><span class="muted">Informe diário de ${dataBR(r.data)}</span></div>
        <dl class="fc-kpis fd-kpis">${kpi("Patrimônio", reais(r.pl), "no dia do informe")}${kpi("Cotistas", n(r.cotistas, 0), "no dia do informe")}
          ${kpi("Entrou menos saiu", reais(r.captacao12), "aplicações menos resgates em 12 meses")}${kpi("Cota", `R$ ${n(r.cota)}`, "já sem as taxas do fundo")}</dl></section>
      <section class="card fc-card"><h3>Retorno</h3>${d.precos ? `${d.fechado ? '<p class="fc-nota">Fundo fechado. Se ele pagou rendimento ao cotista e a CVM não registrou, o retorno real é maior que o mostrado.</p>' : ""}
        ${r.salto ? '<p class="fc-nota">A cota tem um salto sem explicação no informe da CVM nos últimos 12 meses. O retorno abaixo pode estar errado.</p>' : ""}<div data-fd-retorno></div>`
        : `<p class="fc-nota">Este fundo paga rendimento ou amortização ao cotista, e a cota cai no dia do pagamento. A CVM não publica todos os valores pagos, então o app não calcula o retorno: ele sairia menor do que o real.</p>
          <p class="muted">Só a cota, sem os pagamentos: ${sinal(r.m12)} em 12 meses.</p>`}</section>
      <section class="card fc-card"><div class="fc-head"><h3 class="fc-h">Evolução por mês</h3><div class="seg" role="group" aria-label="O que mostrar na evolução">
          ${[["pl", "Patrimônio"], ["cotistas", "Cotistas"], ["fluxo", "Entrou menos saiu"]].map(([k, t], i) => `<button type="button" class="seg-btn${i ? "" : " on"}" aria-pressed="${!i}" data-evolui="${k}">${t}</button>`).join("")}</div></div>
        <div data-evolucao></div><p class="muted at-fonte">Fim de cada mês, pelo informe diário da CVM.${de2016 ? " O app guarda o histórico desde janeiro de 2016." : ""}</p></section>
      <section class="card fc-card"><div class="card-head-row"><h3>Taxas e resgate</h3>${x ? `<span class="muted">Declarado à CVM em ${dataBR(x.data)}</span>` : ""}</div>
        ${x ? `${lista([["Taxa de administração", x.taxa_adm == null ? null : `${pct(x.taxa_adm)} ao ano`], ["Taxa de performance", !x.tem_performance ? "Não cobra" : x.taxa_performance == null ? "Cobra, percentual não informado" : `${pct(x.taxa_performance)} do que passar de ${x.performance_sobre && x.performance_sobre !== "OUTROS" ? x.performance_sobre : "um índice próprio"}`],
          ["Aplicação mínima", !x.aplicacao_minima ? "Sem mínimo declarado" : `R$ ${n(x.aplicacao_minima)}`], ["Cota do resgate", prazo(x.dias_cota_resgate, "dias")], ["Dinheiro na conta", prazo(x.dias_pagamento, x.tipo_dia)], ["Taxa de saída", x.taxa_saida ? "Cobra" : "Não cobra"]])}
          <p class="muted at-fonte">O prazo do dinheiro conta a partir da cota do resgate. O fundo só reenvia estes dados quando muda algo: confira no regulamento ou na sua corretora antes de aplicar.</p>${d.cotas_de_fundos ? '<p class="muted at-fonte">Ele investe em outros fundos, que podem cobrar as próprias taxas. A cota já desconta tudo.</p>' : ""}`
        : "<p>Este fundo não entregou à CVM o extrato com taxas e prazos.</p>"}</section>
      <section class="card fc-card"><div class="card-head-row"><h3>Dados do fundo</h3><span class="muted">CVM</span></div>
        ${lista([["Gestor", d.gestor], ["Administrador", d.administrador], ["Custodiante", d.custodiante], ["Auditor", d.auditor], ["Constituído em", d.constituicao && dataBR(d.constituicao)], ["Primeira cota no app", dataBR(r.inicio)], ["Situação", d.situacao]])}</section>`;
    const alvo = el.querySelector("[data-fd-retorno]");
    if (alvo) Rentabilidade.montar(alvo, { ticker: curto(d.nome), t: d.precos.t, a: d.precos.a, desde: d.precos.t[0], meses: 12, padrao: [...new Set(["CDI", d.indice])], risco: true, pctCdi: true, folga: 10,
      nota: `Cota diária da CVM desde ${dataBR(d.precos.t[0])}, já sem as taxas do fundo e antes do imposto.` });
    const K = { pl: ["Patrimônio", reais], cotistas: ["Cotistas", (v) => n(v, 0)], fluxo: ["Entrou menos saiu", reais] };
    const pintar = (k) => Grafico.montar(el.querySelector("[data-evolucao]"), { x: d.meses.map((m) => `${m.mes.slice(5)}/${m.mes.slice(0, 4)}`), altura: 260, fmt: K[k][1], fmtEixo: K[k][1],
      series: [{ id: k, nome: K[k][0], cor: Grafico.CORES[0], v: d.meses.map((m) => m[k]) }], aria: `${K[k][0]} do fundo por mês` });
    pintar("pl");
    el.querySelectorAll("[data-evolui]").forEach((b) => (b.onclick = () => {
      el.querySelectorAll("[data-evolui]").forEach((y) => { y.classList.toggle("on", y === b); y.setAttribute("aria-pressed", y === b); });
      pintar(b.dataset.evolui);
    }));
  }

  function parecidos(el, d) {
    if (!d.parecidos.length) { el.innerHTML = '<section class="card"><p>Não há outro fundo do mesmo tipo e do mesmo público com cota recente.</p></section>'; return; }
    const cols = COLUNAS.filter(([k]) => k !== "m60"), est = { k: null, dir: -1 };
    el.innerHTML = `<section class="card fii-pares"><div class="card-head-row"><h3>Fundos do mesmo tipo</h3><span class="muted">${e(d.tipo)}</span></div>
      <p class="muted">Mesmo tipo na ANBIMA e mesmo público, dos que têm mais cotistas aos que têm menos.</p>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Fundos do mesmo tipo"><table><thead>${Ordem.cabecalho(cols, est)}</thead><tbody></tbody></table></div>
      <p class="muted at-fonte">* Só a variação da cota: o fundo paga rendimento, tem um salto sem explicação ou é fechado e pode ter pago algo que a CVM não registrou.</p></section>`;
    const linha = (x) => `<tr>${nomeDe(x)}<td class="num">${reais(x.pl)}</td><td class="num">${n(x.cotistas, 0)}</td><td class="num">${pct(x.taxa)}</td>${retorno(x, "m12")}${retorno(x, "m36")}<td class="num">${pct(x.vol12)}</td></tr>`;
    // como na lista: retorno que não vale como desempenho não disputa posição
    const vale = (x) => !x.pagou && !x.salto;
    const emOrdem = () => (["m12", "m36", "vol12"].includes(est.k) ? [...Ordem.aplicar(d.parecidos.filter(vale), est), ...Ordem.aplicar(d.parecidos.filter((x) => !vale(x)), est)] : Ordem.aplicar(d.parecidos, est));
    const eu = d.resumo && { ...d.resumo, taxa: d.extrato?.taxa_adm }, corpo = el.querySelector("tbody");
    const pintar = () => { corpo.innerHTML = (eu ? `<tr class="fii-pares-eu"><th scope="row">Este fundo</th>${linha(eu).split("</th>")[1]}` : "") + emOrdem().map(linha).join(""); };
    el.querySelector("thead").onclick = (ev) => { if (Ordem.clicar(ev, est)) pintar(); };
    corpo.onclick = (ev) => { const b = ev.target.closest("[data-fundo]"); if (b) abrir(b.dataset.fundo); };
    pintar();
  }

  // ---------------------------------------------------------------- navegação
  function abrir(id) {
    S.pedido = String(id || "").toUpperCase();
    irParaAba("fundos");
  }
  $("fundos-ficha").addEventListener("click", (ev) => { const b = ev.target.closest("[data-abrir]"); if (b) window.AtivoPagina?.abrir(b.dataset.abrir); });
  // clicar na aba Fundos leva à lista; a ficha só abre por `abrir`
  ganchoAba("fundos", () => {
    const novo = S.pedido;
    S.pedido = "";
    $("fundos-lista").hidden = !!novo;
    $("fundos-ficha").hidden = !novo;
    if (novo && novo === S.id) return;
    S.id = novo;
    if (novo) ficha(novo); else { $("fundos-ficha").innerHTML = ""; atualizar(); }
  });
  window.Fundos = { abrir, atual: () => S.id };
})();
