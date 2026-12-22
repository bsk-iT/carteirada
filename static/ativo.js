/* Página do ativo: tudo sobre uma empresa num lugar só.
   Resumo · Indicadores · Resultados · Dividendos · Estratégias · Lobos · Crises · Concorrentes */
(function () {
  const $ = (id) => document.getElementById(id);
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const n = (v, d = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const brl = (v) => (v == null ? "—" : "R$ " + n(v));
  const pct = (v, d = 1) => (v == null ? "—" : (v > 0 ? "+" : "") + n(v, d) + "%");
  const cls = (v) => (v == null ? "" : v > 0 ? "pos" : v < 0 ? "neg" : "");
  const meses = (m) => { const v = Math.max(1, Math.round(m || 0)); return v === 1 ? "1 mês" : v + " meses"; };
  const ROTULO_CLASSE = { acao_br: "Ação", fii: "FII", fiagro: "Fiagro", fi_infra: "FI-Infra", fip: "FIP", etf: "ETF", bdr: "BDR", cripto: "Cripto",
    exterior: "Exterior", renda_fixa: "Renda fixa", outros: "Outro" };
  const RISCO = { BAIXO_RISCO_OBSERVADO: "Baixo", ATENCAO: "Atenção", ALTO_RISCO: "Alto" };
  const risco = (v) => RISCO[v] || v || "—";
  // textos do servidor chegam com ponto decimal; ponto seguido de três dígitos é milhar e fica
  const txt = (s) => e(String(s ?? "").replace(/\b0\.(?=\d)|(\d)\.(?=\d)(?!\d{3}(?!\d))/g, (m) => m.slice(0, -1) + ","));
  const dataBR = (s) => (s ? s.slice(0, 10).split("-").reverse().join("/") : "—");
  const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
  const compacto = (v) => {
    if (v == null || isNaN(v)) return "—";
    const a = Math.abs(v), s = v < 0 ? "−" : "";
    if (a >= 1e12) return s + n(a / 1e12, 2) + " tri";
    if (a >= 1e9) return s + n(a / 1e9, a >= 1e11 ? 0 : 1) + " bi";
    if (a >= 1e6) return s + n(a / 1e6, a >= 1e8 ? 0 : 1) + " mi";
    if (a >= 1e3) return s + n(a / 1e3, 0) + " mil";
    return s + n(a, 0);
  };

  const S = {
    tk: null, aba: "resumo", raiox: null, crises: null, lentes: null, trap: null, hist: null, estr: null,
    periodo: "1A", modoPreco: "cotacao", resModo: "anual", resMet: "rl", indSel: "pl", provTodos: false, carregando: {},
  };
  let IBOV = null; // preços do Ibovespa, compartilhado entre empresas

  async function json(url) {
    const r = await fetch(url);
    return r.json();
  }

  function abrir(ticker, aba) {
    const tk = (ticker || "").trim().toUpperCase();
    if (!tk) return;
    if (tk !== S.tk) Object.assign(S, { tk, raiox: null, crises: null, lentes: null, trap: null, hist: null, estr: null, provTodos: false, carregando: {} });
    S.aba = aba || "resumo";
    irParaAba("ativo");
    renderCasca();
    renderAba(); // mostra o esqueleto na hora
    carregarRaioX();
    carregarHist();
    carregarIbov();
  }

  // ------------------------------------------------------------ carga
  async function carregar(chave, url, abas) {
    if (S[chave] || S.carregando[chave]) return;
    const tk = S.tk;
    S.carregando[chave] = true;
    let d;
    try { d = await json(url); } catch (_) { d = { ok: false, erro: "Servidor local não respondeu." }; }
    if (tk !== S.tk) return; // usuário já abriu outra empresa
    S[chave] = d;
    S.carregando[chave] = false;
    if (chave === "raiox") {
      if (d.ok && !["fii", "fiagro", "fi_infra", "etf", "fip", "pendente"].includes(classe())) {
        carregarCrises();
        if (!bdrDeEtf()) { carregarEstr(); carregarLentes(); carregarTrap(); }
      }
      if (deCota() && S.aba === "lobos") S.aba = "analise";
      renderCabecalho();
      vigiarPreco();
    }
    if (chave === "hist" && deCota()) {
      atualizarMetricas();
      if (!["resumo", "bola"].includes(S.aba)) return;
    }
    if (chave === "hist" && classe() === "etf") {
      pintarAbas(); // as abas de rendimentos e simulação dependem do histórico
      if (!["resumo", "bola", "dividendos"].includes(S.aba)) return;
    }
    if (!abas || abas.includes(S.aba)) renderAba();
  }
  const q = () => encodeURIComponent(S.tk);
  const carregarRaioX = () => carregar("raiox", `/api/ativo/raio-x?ticker=${q()}`);
  const carregarHist = () => carregar("hist", `/api/ativo/historico?ticker=${q()}`);
  const carregarEstr = () => carregar("estr", `/api/ativo/estrategias?ticker=${q()}`, ["resumo", "estrategias"]);
  const carregarCrises = () => carregar("crises", `/api/ativo/crises?ticker=${q()}`, ["resumo", "crises"]);
  const carregarLentes = () => carregar("lentes", `/api/lentes?ticker=${q()}`, ["lobos"]);
  const carregarTrap = () => carregar("trap", `/api/dividendos/trap?ticker=${q()}`, ["dividendos"]);
  async function carregarIbov() {
    if (IBOV) return;
    IBOV = { carregando: true };
    try { IBOV = await json("/api/ativo/precos?ticker=IBOV"); } catch (_) { IBOV = { ok: false }; }
    if (S.aba === "resumo") renderAba();
  }

  // ------------------------------------------------------------ casca
  const ABAS = [
    ["resumo", "Resumo"], ["indicadores", "Indicadores"], ["resultados", "Resultados"], ["balancos", "Balanços"], ["dividendos", "Dividendos"], ["analise", "Análise"],
    ["bola", "Simulação"], ["estrategias", "Estratégias"], ["lobos", "Lobos"], ["crises", "Crises"], ["concorrentes", "Concorrentes"],
  ];
  const SO_ACAO = ["balancos", "analise"]; // balanço na CVM e pregão na B3: só empresa brasileira tem os dois
  const bdrDeEtf = () => classe() === "bdr" && /39$/.test(S.tk);
  const cifrao = () => (S.hist?.moeda === "USD" ? "US$ " : "R$ "); // o balanço do BDR vem do papel de origem, em dólar
  const naMoeda = (v) => (v == null ? "—" : cifrao() + n(v));

  const SEM_BALANCO = ["indice", "cripto", "moeda"];
  const semBalanco = () => SEM_BALANCO.includes((((S.raiox || {}).visao_geral || {}).classe || "").toLowerCase());
  const classe = () => S.raiox?.visao_geral?.classe;
  const deCota = () => ["fii", "fiagro", "fi_infra"].includes(classe()); // fundos fechados com renda por cota: mesma ficha
  const ABAS_FII = [["resumo", "Visão geral"], ["analise", "Análise"], ["composicao", "Composição"], ["dividendos", "Rendimentos"], ["crises", "Crises"], ["pares", "Concorrentes"], ["bola", "Simulação"]];
  function abasDoEtf() {
    const p = S.hist?.precos, distribui = S.hist?.proventos?.length > 0 || p?.total_desde === null;
    // simulação e crises pedem histórico longo e confiável: ETF de renda fixa só tem o do Yahoo, com trechos parados
    const b3 = !S.hist || /^B3/.test(S.hist.fontes?.precos || ""), simula = b3 && p?.total_desde !== null;
    return [["resumo", "Visão geral"], ["analise", "Análise"], ["composicao", "Composição"], ...(!S.hist || distribui ? [["dividendos", "Rendimentos"]] : []),
      ...(b3 ? [["crises", "Crises"]] : []), ["pares", "Similares"], ...(simula ? [["bola", "Simulação"]] : [])];
  }
  function abasDoAtivo() {
    if (!S.raiox?.ok || ["pendente", "fip"].includes(classe())) return [["resumo", "Resumo"]];
    if (deCota()) return ABAS_FII;
    if (classe() === "etf") return abasDoEtf();
    if (semBalanco()) return ABAS.filter(([k]) => ["resumo", "dividendos", "bola", "crises"].includes(k));
    if (bdrDeEtf()) return ABAS.filter(([k]) => ["resumo", "dividendos", "analise", "bola", "crises"].includes(k));
    if (classe() === "bdr") return ABAS.filter(([k]) => k !== "balancos");
    return classe() === "acao_br" ? ABAS : ABAS.filter(([k]) => !SO_ACAO.includes(k));
  }
  function pintarAbas() {
    const box = document.querySelector("#subnav .at-abas");
    if (!box) return;
    const abas = abasDoAtivo();
    if (S.raiox && !abas.some(([k]) => k === S.aba)) S.aba = "resumo";
    box.innerHTML = abas.map(([k, t]) => `<button role="tab" id="at-tab-${k}" aria-controls="at-corpo" class="subnav-aba ${k === S.aba ? "active" : ""}" aria-selected="${k === S.aba}" tabindex="${k === S.aba ? 0 : -1}" data-at-aba="${k}">${t}</button>`).join("");
    box.onkeydown = ev => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(ev.key)) return;
      ev.preventDefault();
      ev.stopPropagation();
      if (ev.key === "Home" || ev.key === "End") irAba(abas.at(ev.key === "Home" ? 0 : -1)[0]);
      else proxAba(ev.key === "ArrowLeft" ? -1 : 1);
    };
    box.querySelectorAll("[data-at-aba]").forEach((b) => (b.onclick = () => irAba(b.dataset.atAba)));
  }

  function irAba(aba) {
    if (S.aba === aba) return;
    S.aba = aba;
    pintarAbas();
    renderAba();
    document.querySelector(".at-abas .active")?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }

  function renderCasca() {
    $("subnav").innerHTML = `
      <div class="at-voltar"><button class="link-btn" id="at-voltar">← Voltar</button></div>
      <div class="at-head" id="at-head"></div>
      <div class="subnav-abas at-abas" role="tablist" aria-label="Seções do ativo"></div>`;
    $("at-voltar").onclick = () => history.state?.interno ? history.back() : irParaArea("mercado");
    renderCabecalho();
    $("tab-ativo").innerHTML = '<div id="at-corpo" role="tabpanel" tabindex="0"></div>';
  }

  function renderCabecalho() {
    const el = $("at-head");
    if (!el) return;
    const d = S.raiox || {};
    const vg = d.visao_geral || {}, cot = d.cotacao_atual || {};
    const rotClasse = vg.classe ? (ROTULO_CLASSE[vg.classe] || rotuloClasse(vg.classe)) : "";
    const fii = deCota();
    el.classList.toggle("at-fii", fii);
    const setor = vg.setor && String(vg.setor).toLowerCase() !== String(rotClasse).toLowerCase() && String(vg.setor).toLowerCase() !== "geral" ? vg.setor : "";
    el.innerHTML = `
      <div class="at-id">
        <div class="at-ticker">${e(S.tk)}</div>
        <div class="at-nome">${e((fii && lenteFundo().nome_cvm) || vg.nome_comercial || (d.ok === false ? d.erro : "Carregando…"))}</div>
        <div class="at-tags">${rotClasse ? `<span class="tag">${e(rotClasse)}</span>` : ""}${setor ? `<span class="tag">${e(setor)}</span>` : ""}${d.na_carteira ? '<span class="tag tag-ok">Na sua carteira</span>' : ""}</div>
      </div>
      <div class="at-preco" id="at-preco">${precoHtml(cot)}</div>
      ${fii ? '<div id="fii-metricas"></div>' : ""}
      <div class="at-acoes">
        <button class="pill-btn pill-orange" data-acao="carteira">${fii ? (d.posicao_fii?.cotas > 0 ? "Ver posição" : "Adicionar") : "Adicionar à carteira"}</button>
        ${fii ? '<button class="pill-btn" id="fii-mais" aria-expanded="false" aria-controls="fii-outras">Mais ações</button><div id="fii-outras">' : ""}
        <button class="pill-btn" data-acao="alerta">Criar alerta</button>
        <button class="pill-btn" data-acao="favorito" aria-pressed="${!!d.favorito}">${d.favorito ? "Favorito" : "Favoritar"}</button>
        <span class="at-acoes-sep" aria-hidden="true"></span>
        <button class="pill-btn" data-acao="grafico">Gráfico técnico</button>
        <button class="pill-btn" id="at-pregao">Pregão ao vivo</button>
        ${fii ? "</div>" : ""}
      </div>`;
    el.querySelectorAll("[data-acao]").forEach(b => b.onclick = () => {
      if (b.dataset.acao === "carteira" && fii && d.posicao_fii?.cotas > 0) {
        irAba("resumo");
        $("fii-posicao")?.focus();
      } else if (b.dataset.acao === "carteira" && fii) {
        const form = $("form-add");
        if (form.ticker.value.toUpperCase() !== S.tk && (form.quantidade.value || form.preco_medio.value || form.desde.value || form.nome.value)) {
          window.toast?.("Há um cadastro em andamento. Conclua ou limpe os campos antes de trocar de ativo.", "info");
        } else {
          form.ticker.value = S.tk;
          form.classe.value = "fii";
          form.classe.dispatchEvent(new Event("change", { bubbles: true }));
        }
        window.abrirCadastroAtivo();
      } else acaoRapidaAtivo(b.dataset.acao, S.tk);
    });
    if (fii) {
      atualizarMetricas();
      const mais = $("fii-mais");
      mais.onclick = () => mais.setAttribute("aria-expanded", mais.getAttribute("aria-expanded") !== "true");
    }
    pintarAbas();
    $("at-pregao").onclick = () => {
      localStorage.setItem("pg_ticker", S.tk);
      window._pregaoPedido = S.tk;
      irParaAba("pregao");
    };
  }

  // Preço do cabeçalho: valor, moeda, fonte, horário EFETIVO do dado, atraso da fonte e estado do mercado.
  // A situação vem do servidor pela idade real do dado: cache velho aparece como "desatualizado", nunca como ao vivo.
  const SIT_CLASSE = { "ao vivo": "pos", "fechamento do último pregão": "", "fechamento oficial": "", desatualizado: "neg" };
  function precoHtml(cot) {
    if (cot.preco == null) return `<div class="at-px num">—</div><div class="at-px-fonte muted">Sem cotação em nenhuma fonte agora.</div>`;
    const moeda = cot.moeda && cot.moeda !== "BRL" ? e(cot.moeda) + " " : deCota() ? "R$ " : "";
    const q = cot.preco_quando ? cot.preco_quando.slice(8, 10) + "/" + cot.preco_quando.slice(5, 7) + " " + cot.preco_quando.slice(11, 16) : "";
    const sit = cot.status_preco || "";
    const sitCls = sit.startsWith("atrasado") ? "" : (SIT_CLASSE[sit] ?? "");
    return `
      <div class="at-px num">${moeda}${n(cot.preco, cot.preco >= 1000 ? 0 : 2)}</div>
      <div class="at-perf num ${cls(cot.variacao_pct)}">${cot.variacao_pct != null ? pct(cot.variacao_pct, 2) + " no dia" : ""}</div>
      <div class="at-px-fonte muted" title="Horário do dado, não da consulta">
        ${sit ? `<b class="${sitCls}">${e(sit)}</b> · ` : ""}${cot.estado_mercado ? "mercado " + e(cot.estado_mercado) + " · " : ""}${q ? "dado de " + q + " · " : ""}${e(cot.preco_fonte || "")}
      </div>`;
  }

  // Atualiza só o preço do ativo aberto, só com a aba visível; para ao sair da tela ou esconder a janela.
  let relogioPreco = null;
  function vigiarPreco() {
    clearTimeout(relogioPreco);
    const tela = $("tab-ativo");
    if (!S.tk || !tela || !tela.classList.contains("active") || document.hidden) { relogioPreco = null; return; }
    const cot = (S.raiox && S.raiox.cotacao_atual) || {};
    const passo = cot.tipo === "cripto" ? 10000 : /^(aberto|leilão|after|pós)/.test(cot.estado_mercado || "") ? 30000 : 300000;
    relogioPreco = setTimeout(async () => {
      const tk = S.tk;
      if (!$("tab-ativo").classList.contains("active") || document.hidden) { relogioPreco = null; return; }
      try {
        const d = await json(`/api/precos?t=${encodeURIComponent(tk)}`);
        const p = d[tk];
        if (p && tk === S.tk && S.raiox) {
          Object.assign(S.raiox.cotacao_atual = S.raiox.cotacao_atual || {}, {
            preco: p.preco, variacao_pct: p.variacao_pct, preco_quando: p.quando, preco_fonte: p.fonte, moeda: p.moeda,
            atraso_min: p.atraso_min, estado_mercado: p.estado_mercado, status_preco: p.status_preco, ao_vivo: p.ao_vivo, tipo: p.tipo });
          const el = $("at-preco");
          if (el) el.innerHTML = precoHtml(S.raiox.cotacao_atual);
          if (deCota()) atualizarMetricas();
        }
      } catch (_) { /* servidor fora: tenta de novo no próximo passo */ }
      vigiarPreco();
    }, passo);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) vigiarPreco(); });
  window.addEventListener("carteirada:aba", vigiarPreco);

  function lenteFundo() {
    return S.raiox?.lente_dos_lobos?.cruzamento_detalhado?.metodologias?.fundo || {};
  }

  function atualizarMetricas() {
    const box = $("fii-metricas");
    if (!box) return;
    const fundo = lenteFundo(), ind = S.raiox.indicadores_atuais;
    const preco = S.raiox.cotacao_atual.preco;
    if (preco > 0 && fundo.vp_cota && !fundo.parado_desde) ind.pvp = preco / fundo.vp_cota;
    if (preco > 0 && fundo.rendimentos_12m != null) ind.dy_pct = 100 * fundo.rendimentos_12m / preco;
    const dy = $("fr-dy");
    if (dy) dy.textContent = ind.dy_pct == null ? "—" : n(ind.dy_pct) + "%";
    const hoje = new Date().toLocaleDateString("sv-SE");
    const ultimo = S.hist?.proventos?.find(p => !p.a_receber && p.tipo !== "amortizacao" && p.data_ex <= hoje);
    box.innerHTML = kpi("P/VP", ind.pvp == null ? "—" : n(ind.pvp) + "×", fundo.parado_desde ? `Sem negócio desde ${dataBR(fundo.parado_desde)}` : fundo.vp_cota ? `VP ${brl(fundo.vp_cota)}${fundo.informe?.data ? ` de ${fundo.informe.data.slice(5, 7)}/${fundo.informe.data.slice(0, 4)}` : ""}` : "Sem VP oficial") +
      kpi("DY de mercado · 12 meses", ind.dy_pct == null ? "—" : n(ind.dy_pct) + "%", fundo.rendimentos_12m == null ? "Sem base anual" : `${brl(fundo.rendimentos_12m)} por cota`) +
      kpi("Último rendimento", brl(ultimo?.valor), ultimo ? `${ultimo.pagamento ? "Pago" : "Ex"} em ${e(dataBR(ultimo.pagamento || ultimo.data_ex))}` : S.hist ? "Sem valor registrado" : "Consultando histórico");
  }

  function renderFii(c) {
    const f = lenteFundo(), info = f.informe || {}, pos = S.raiox.posicao_fii, cl = f.classificacao || {};
    if (S.aba === "resumo") {
      const vg = S.raiox.visao_geral, preco = S.raiox.cotacao_atual?.preco;
      const endereco = (info.administrador_site || "").trim(), site = /^https?:\/\//i.test(endereco) ? endereco : /^www\.[\w.-]+\.[a-z]{2,}(\/|$)/i.test(endereco) ? "https://" + endereco : "";
      const cnpj = (v) => String(v || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
      const agro = classe() === "fiagro", infra = classe() === "fi_infra";
      const publico = info.publico_alvo && info.publico_alvo.charAt(0) + info.publico_alvo.slice(1).toLowerCase(), inicio = info.inicio && dataBR(info.inicio);
      const classificacao = agro ? [["Categoria na CVM", "Fiagro (cadeias produtivas do agronegócio)"], ["Tipo de carteira", cl.terras_pct == null ? null : cl.tipo], ["Anexo da Resolução CVM 175", cl.subtipo],
          ["Sobre o patrimônio", cl.terras_pct == null ? null : `${n(cl.credito_pct, 0)}% em crédito, ${n(cl.terras_pct, 0)}% em terras, ${n(cl.fundos_pct, 0)}% em cotas de fundos e ${n(cl.empresas_pct, 0)}% em empresas`],
          ["Gestor", info.gestor], ["Público-alvo", publico], ["Registro do fundo", inicio], ["Fim do exercício", info.exercicio],
          ["Imposto para pessoa física", "Rendimento isento, se o fundo cumprir as condições da lei. Ganho na venda paga 20%"]]
        : infra ? [["Categoria", "Fundo incentivado de infraestrutura (Lei 12.431)"], ["Classe ANBIMA", info.classe_anbima], ["Situação", info.situacao], ["Gestor", info.gestor],
          ["Custodiante", info.custodiante], ["Auditor", info.auditor], ["Imposto para pessoa física", "Rendimento e ganho na venda isentos"]]
        : [["Categoria na CVM", "Fundo de Investimento Imobiliário"], ["Tipo, pela regra da ANBIMA", [cl.tipo, cl.subtipo].filter(Boolean).join(" · ")],
          ["Segmento declarado", cl.tipo === "Papel" ? "Não se aplica a fundo de papel" : f.segmento_declarado],
          ["Sobre o patrimônio", cl.tipo && `${n(cl.imoveis_pct, 0)}% em imóveis, ${n(cl.fundos_pct, 0)}% em outros FIIs e ${n(cl.credito_pct, 0)}% em títulos`], ["Gestão", info.gestao], ["Público-alvo", publico],
          ["Início do fundo", inicio], ["Prazo", info.prazo], ["Fim do exercício", info.exercicio]];
      const comoLer = agro ? `<p>O tipo de carteira é uma conta do app: mais de dois terços do patrimônio em um grupo dá o nome. Quem soma crédito e cotas de fundos acima disso, com mais crédito, também é Crédito.</p>
        <p>“Fundos” é quem tem mais de dois terços em cotas de outros fundos. O informe não diz o que esses fundos têm por dentro.</p><p>A soma pode passar de 100% quando o fundo tem dívida.</p>`
        : infra ? `<p>O valor patrimonial vem do informe diário da CVM. Ele muda com os juros: quando a taxa das debêntures sobe, a cota patrimonial cai, mesmo sem calote.</p>
        <p>As cotas emitidas são a divisão do patrimônio pelo valor da cota. Alguns administradores declaram um cotista só, que é a central depositária da bolsa; nesse caso o número fica de fora.</p>`
        : `<p>O tipo segue a regra da ANBIMA: mais de dois terços do patrimônio em imóveis é tijolo; em títulos, papel; sem concentração, multiestratégia. A ANBIMA olha o objetivo do regulamento; aqui a conta usa a carteira do último informe da CVM, então pode haver diferença.</p>
        <p>“Fundos” é quem tem mais de dois terços em cotas de outros FIIs: o informe não diz se esses FIIs têm imóveis ou títulos. A soma pode passar de 100% quando o fundo tem dívida.</p>
        <p>O segmento é declarado pelo administrador à CVM. “Multicategoria” é o fundo com imóveis de mais de um segmento.</p>`;
      const grupos = [
        ["Identificação", [["Nome", f.nome_cvm || vg.nome_comercial], ["Ticker", S.tk], ["ISIN", info.isin], ["CNPJ", cnpj(info.cnpj)],
          ["Bolsa", "B3 (BVMF)"], ["Moeda", "Real (BRL)"], ["País", "Brasil"], ...(agro || infra ? [] : [["Índice do setor", "IFIX"]])]],
        ["Classificação", classificacao],
        ["Tamanho", [["Valor de mercado", info.cotas && preco ? "R$ " + compacto(info.cotas * preco) : null],
          ["Patrimônio líquido", info.patrimonio == null ? null : "R$ " + compacto(info.patrimonio)], ["Cotas emitidas", n(info.cotas, 0)], ["Cotistas", n(f.cotistas, 0)],
          ["VP da cota em 12 meses", f.variacao_vp_12m_pct == null ? null : pct(f.variacao_vp_12m_pct, 2)]]],
        ["Administrador", [["Nome", info.administrador], ["CNPJ", cnpj(info.administrador_cnpj)], ["E-mail", info.administrador_email], ["Site", site]]],
      ];
      const item = ([k, v]) => `<div><dt>${k}</dt><dd>${k === "Site" && v ? `<a href="${e(v)}" target="_blank" rel="noopener noreferrer">${e(v.replace(/^https?:\/\/|\/$/g, ""))}</a>` : e(v && v !== "—" ? v : "Não informado")}</dd></div>`;
      c.innerHTML = `${pos?.cotas > 0 ? `<section class="card" id="fii-posicao" tabindex="-1"><h3>Sua posição</h3>
        <p class="num">${n(pos.cotas, 0)} cotas · Preço médio ${brl(pos.custo / pos.cotas)} · Custo ${brl(pos.custo)}</p>
        <button class="link-btn" id="fii-carteira">Abrir carteira</button></section>` : ""}
        ${cardPreco()}
        <section class="card"><div class="card-head-row"><h3>Dados do fundo</h3><span class="muted">CVM · ${info.data ? e(dataBR(info.data)) : "Informe indisponível"}</span></div>
        ${f.motivo ? `<p>${e(f.motivo)}</p>` : ""}
        ${grupos.map(([t, itens]) => `<h4 class="fii-cad-tit">${t}</h4><dl class="fii-cadastro">${itens.map(item).join("")}</dl>`).join("")}
        <details><summary>Como interpretar estes números</summary>
        <p>O P/VP divide o preço de mercado pelo valor patrimonial da cota no último informe. A avaliação patrimonial pode estar defasada.</p>
        <p>O DY divide os rendimentos por cota de 12 meses pelo preço de mercado. Na aba Rendimentos, compare com o retorno sobre o patrimônio.</p>
        ${comoLer}
        ${(f.sinais || []).map(s => `<p>${e(s)}</p>`).join("")}</details></section><div class="fii-conteudo sem-escolha" id="fii-quem-tem"></div>`;
      window.Acao.quemTem($("fii-quem-tem"), S.tk);
      if ($("fii-carteira")) $("fii-carteira").onclick = () => irParaAba("carteira");
      return;
    }
    if (S.aba === "bola") {
      if (!S.hist) { c.innerHTML = carregandoHtml("o período de simulação"); return; }
      const base = S.hist.precos?.total_desde;
      if (!base) { c.innerHTML = erroHtml({erro: "Faltam valores de rendimentos para simular o reinvestimento."}); return; }
      c.innerHTML = `<h2>Simulação</h2><p class="muted">Dados de reinvestimento desde ${dataBR(base)}. Simulação histórica, não uma projeção.</p><div id="bn-root"></div>`;
      window.BolaDeNeve.montar($("bn-root"), S.tk, base);
      return;
    }
    if (S.aba === "crises") { c.innerHTML = `<div class="fii-conteudo sem-escolha">${abaCrises()}</div>`; carregarCrises(); return; }
    c.innerHTML = '<div class="fii-conteudo sem-escolha"></div>';
    const el = c.firstElementChild;
    if (S.aba === "pares") window.FiiPares.montar(el, S.tk);
    if (S.aba === "composicao") classe() === "fii" ? window.FiiComposicao.montar(el, S.tk) : window.Etf.carteira(el, S.tk);
    if (S.aba === "dividendos") window.FiiRendimentos.montar(el, S.tk, S.raiox, S.hist);
    if (S.aba === "analise") window.FiiAnalise.montar(el, S.tk);
  }

  function renderEtf(c) {
    if (S.aba === "resumo") {
      c.innerHTML = `${cardPreco()}<div class="fii-conteudo sem-escolha" id="etf-ficha"></div>`;
      window.Etf.ficha($("etf-ficha"), S.tk);
      return;
    }
    if (S.aba === "bola") {
      if (!S.hist) { c.innerHTML = carregandoHtml("o período de simulação"); return; }
      const base = S.hist.precos?.total_desde || S.hist.precos?.t[0];
      if (!base) { c.innerHTML = erroHtml({ erro: "Sem histórico de preço para simular." }); return; }
      c.innerHTML = `<h2>Simulação</h2><p class="muted">Dados desde ${dataBR(base)}. Simulação histórica, não uma projeção.</p><div id="bn-root"></div>`;
      window.BolaDeNeve.montar($("bn-root"), S.tk, base);
      return;
    }
    c.innerHTML = '<div class="fii-conteudo sem-escolha"></div>';
    const el = c.firstElementChild;
    if (S.aba === "crises") { el.innerHTML = abaCrises(); carregarCrises(); }
    if (S.aba === "dividendos") el.innerHTML = abaDividendos();
    if (S.aba === "analise") window.FiiAnalise.montar(el, S.tk);
    if (S.aba === "composicao") window.Etf.carteira(el, S.tk);
    if (S.aba === "pares") window.Etf.similares(el, S.tk);
  }

  function renderAba() {
    const c = $("at-corpo");
    if (!c) return;
    queueMicrotask(() => { montarRentabilidade(); montarGraficos(); }); // a aba é texto; o gráfico interativo entra depois que ela existe
    c.setAttribute("aria-labelledby", "at-tab-" + S.aba);
    if (!S.raiox) { c.innerHTML = carregandoHtml("o ativo"); return; }
    if (!S.raiox.ok) { c.innerHTML = erroHtml(S.raiox); return; }
    if (["pendente", "fip"].includes(classe())) {
      c.innerHTML = `<p class="card">${classe() === "fip" ? "Fundo de Investimento em Participações, confirmado pela B3. O app ainda não tem ficha própria para este tipo."
        : "A B3 identifica uma cota, mas o tipo de fundo ainda não está confirmado. Atualize a base da bolsa para conferir o cadastro."}</p>${cardPreco()}`;
      return;
    }
    if (deCota()) { renderFii(c); return; }
    if (classe() === "etf") { renderEtf(c); return; }
    const f = {
      resumo: abaResumo, indicadores: abaIndicadores, resultados: abaResultados, dividendos: abaDividendos,
      estrategias: abaEstrategias, lobos: abaLobos, crises: abaCrises, concorrentes: abaConcorrentes,
      bola: () => '<h2>Simulação</h2><p class="muted">Simulação histórica, não uma projeção.</p><div id="bn-root"></div>', balancos: () => '<div class="fii-conteudo sem-escolha"></div>', analise: () => '<div class="fii-conteudo sem-escolha"></div>',
    }[S.aba];
    c.innerHTML = f ? f() : "";
    if (S.aba === "balancos") window.Acao.balancos(c.firstElementChild, S.tk);
    if (S.aba === "analise") window.FiiAnalise.montar(c.firstElementChild, S.tk);
    if ($("ac-empresa")) window[classe() === "bdr" ? "Bdr" : "Acao"].empresa($("ac-empresa"), S.tk);
    if ($("ac-quem-tem")) window.Acao.quemTem($("ac-quem-tem"), S.tk);
    if (S.aba === "bola" && classe() === "bdr") {
      const p = S.hist?.precos;
      if (!S.hist) c.innerHTML = carregandoHtml("o período de simulação");
      else if (!p || p.total_desde === null) c.innerHTML = erroHtml({ erro: "Faltam valores de proventos para simular o reinvestimento." });
      else window.BolaDeNeve.montar($("bn-root"), S.tk, p.total_desde || p.t[0], "BDRs");
    } else if (S.aba === "bola" && window.BolaDeNeve) window.BolaDeNeve.montar($("bn-root"), S.tk);
  }

  // esqueleto no formato da tela final, em vez de "Carregando…"
  const carregandoHtml = (o) => `
    <div class="esq-wrap" aria-busy="true" aria-label="Carregando ${o}">
      <div class="at-kpis">${'<div class="at-kpi"><i class="esq esq-s"></i><i class="esq esq-l"></i></div>'.repeat(5)}</div>
      <div class="card"><i class="esq esq-t"></i>${'<i class="esq esq-linha"></i>'.repeat(5)}<p class="muted esq-legenda">Carregando ${o}…</p></div>
    </div>`;
  const erroHtml = (d) => `<div class="card"><p class="neg">${e(d.erro || "Não encontrado.")}</p></div>`;
  const kpi = (rot, v, sub, c = "") => `<div class="at-kpi"><span>${rot}</span><strong class="num ${c}">${v}</strong>${sub ? `<small>${sub}</small>` : ""}</div>`;

  // ------------------------------------------------------------ gráficos: a aba deixa o lugar marcado e montarGraficos desenha
  const GRAFICOS = {};
  function montarGraficos() {
    document.querySelectorAll("#at-corpo [data-at-graf]").forEach((el) => window.Grafico.montar(el, GRAFICOS[el.dataset.atGraf]));
  }
  const lugarGraf = (id, o, c = "") => { GRAFICOS[id] = o; return `<div class="${c}" data-at-graf="${id}"></div>`; };

  function grafPreco(datas, vals) {
    const em = new Map(datas.map((d, i) => [d, vals[i]]));
    const longo = (new Date(datas.at(-1)) - new Date(datas[0])) / 864e5 > 400;
    return lugarGraf("preco", { x: datas, titulo: dataBR, eixoX: (s) => (longo ? s.slice(5, 7) + "/" + s.slice(0, 4) : s.slice(8, 10) + "/" + s.slice(5, 7)),
      altura: 260, fmt: (v) => n(v), aria: `Cotação de ${S.tk}`, nota: (d) => `${pct((em.get(d) / vals[0] - 1) * 100)} no período`,
      series: [{ id: "cotacao", nome: "Cotação", cor: vals.at(-1) >= vals[0] ? "var(--up)" : "var(--down)", v: vals, area: true }] });
  }

  // barras: rotulos[], series [{nome, vals[], cor}]; `sub` aparece embaixo de cada rótulo e no balão
  function grafBarras(id, rotulos, series, { altura = 220, fmt = compacto, sub = null, subNome = "" } = {}) {
    if (!rotulos.length) return '<p class="muted">Sem dados.</p>';
    const em = new Map(rotulos.map((r, i) => [r, sub?.[i]]));
    return lugarGraf(id, { x: rotulos, barras: true, altura, fmt, fmtEixo: (v) => fmt(v).replace("R$ ", "").replace(/,0+(?!\d)/, ""),
      aria: series.map((s) => s.nome).join(" e "), parciais: new Set(rotulos.filter((r) => r.endsWith("*"))),
      ...(sub ? { eixoX: (r) => `${r}\n${em.get(r) || ""}`, nota: (r) => (em.get(r) ? `${subNome}: ${em.get(r)}` : "") } : {}),
      series: series.map((s) => ({ id: s.nome, nome: s.nome, cor: s.cor, v: s.vals })) }, sub ? "gr-com-sub" : "");
  }

  function sparkline(vals) {
    const v = vals.filter((x) => x != null);
    if (v.length < 2) return '<svg class="spark"></svg>';
    const lo = Math.min(...v), hi = Math.max(...v), amp = hi - lo || 1;
    const pts = vals.map((x, i) => (x == null ? null : `${((i / (vals.length - 1)) * 76 + 2).toFixed(1)},${(20 - ((x - lo) / amp) * 16).toFixed(1)}`)).filter(Boolean).join(" ");
    const cor = v[v.length - 1] >= v[0] ? "var(--up)" : "var(--down)";
    return `<svg class="spark" viewBox="0 0 80 22"><polyline points="${pts}" style="stroke:${cor}"/></svg>`;
  }

  // ------------------------------------------------------------ preço (período + simulação)
  const PERIODOS = [["1M", 1], ["6M", 6], ["1A", 12], ["3A", 36], ["5A", 60], ["10A", 120], ["MÁX", 0]];
  // mesma data de partida da Rentabilidade: o último fechamento até o dia de N meses atrás
  const inicioPeriodo = (t, meses) => Math.max(0, window.Rentabilidade.inicio(t, meses));
  function valorEm(serieT, serieV, data) { // último valor até a data
    let lo = 0, hi = serieT.length - 1, r = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (serieT[m] <= data) { r = m; lo = m + 1; } else hi = m - 1; }
    return r >= 0 ? serieV[r] : null;
  }

  function montarRentabilidade() {
    const el = $("at-rent"), p = S.hist?.precos;
    if (!el || !p) return;
    window.Rentabilidade.montar(el, { ticker: S.tk, t: p.t, a: p.a, desde: p.total_desde || p.t[0],
      meses: PERIODOS.find((x) => x[0] === S.periodo)[1], risco: deCota() || ["etf", "acao_br", "bdr"].includes(classe()),
      padrao: ["CDI", classe() === "fii" ? "IFIX" : classe() === "fiagro" ? "IPCA" : classe() === "fi_infra" || S.raiox?.visao_geral?.setor === "Renda fixa" ? "IMAB" : "IBOV"] });
  }

  function cardPreco() {
    const h = S.hist;
    if (!h) return `<div class="card at-preco-card"><i class="esq esq-t"></i><div class="esq" style="height:260px"></div></div>`;
    const p = h.precos;
    if (!p || new Set(p.t).size < 3) return `<div class="card at-preco-card"><div class="card-head-row"><h3>Cotação</h3></div><div class="vazio-bloco"><b>Ainda sem histórico de preço de ${e(S.tk)}</b><p>A memória da bolsa não tem a série deste ativo. O gráfico e a comparação com o Ibovespa aparecem quando o histórico for baixado.</p></div></div>`;
    const meses_ = (PERIODOS.find((x) => x[0] === S.periodo) || PERIODOS[2])[1];
    const i0 = inicioPeriodo(p.t, meses_);
    const t = p.t.slice(i0), c = p.c.slice(i0);
    const base = p.total_desde ? t.findIndex(d => d >= p.total_desde) : 0;
    const coberto = base >= 0 && base < t.length - 1 && p.total_desde !== null &&
      (!deCota() || p.total_desde) && p.a?.[i0 + base] > 0 && p.a.at(-1) > 0;
    const inicio = coberto ? base : 0;
    const comProv = coberto ? 1000 * p.a.at(-1) / p.a[i0 + inicio] : null;
    const soPreco = 1000 * c.at(-1) / c[inicio];
    let ibov = null;
    if (IBOV && IBOV.ok) {
      const v0 = valorEm(IBOV.t, IBOV.c, t[inicio]), v1 = valorEm(IBOV.t, IBOV.c, t.at(-1));
      if (v0 && v1) ibov = 1000 * (v1 / v0);
    }
    // rentabilidade exige proventos conhecidos; sem eles só a cotação faz sentido
    const temTotal = p.a?.length === p.t.length && p.total_desde !== null && (!deCota() || !!p.total_desde);
    const rent = temTotal && S.modoPreco === "rentabilidade";
    const semTotal = temTotal ? "" : p.total_desde === null
      ? "Rentabilidade indisponível: a B3 marcou proventos que as fontes do app não têm com valor. A cotação, sozinha, mostra menos do que o investidor recebeu."
      : deCota() ? "Rentabilidade indisponível: nenhuma fonte local tem os rendimentos deste fundo." : "";
    const desde = dataBR(t[inicio]);
    const sim = (rotulo, v, sub, destaque) => `<div class="sim-item ${destaque ? "on" : ""}"><span>${rotulo}</span><strong class="num ${cls(v - 1000)}">${brl(v)}</strong><small class="num ${cls(v - 1000)}">${pct((v / 1000 - 1) * 100)}</small>${sub ? `<em>${sub}</em>` : ""}</div>`;
    return `
      <div class="card at-preco-card">
        <div class="card-head-row">
          <h3>${rent ? "Rentabilidade" : "Cotação"}</h3>
          <div class="at-preco-ctl">
            ${temTotal ? `<div class="seg" role="group" aria-label="Tipo de gráfico">${[["cotacao", "Cotação"], ["rentabilidade", "Rentabilidade"]].map(([k, r]) => `<button class="seg-btn ${rent === (k === "rentabilidade") ? "on" : ""}" aria-pressed="${rent === (k === "rentabilidade")}" data-modo-preco="${k}">${r}</button>`).join("")}</div>` : ""}
            <div class="seg" role="group" aria-label="Período">${PERIODOS.map(([k]) => `<button class="seg-btn ${k === S.periodo ? "on" : ""}" aria-pressed="${k === S.periodo}" data-per="${k}">${k}</button>`).join("")}</div>
          </div>
        </div>
        ${rent ? '<div id="at-rent" class="sem-escolha"></div>' : grafPreco(t, c)}
        <div class="sim">
          <div class="sim-tit">R$ 1.000 de ${desde} a ${dataBR(t.at(-1))}</div>
          ${coberto ? sim("Reinvestindo proventos", comProv, "", true) : ""}
          ${sim("Só pela cotação", soPreco, "sem proventos")}
          ${ibov != null ? sim("No Ibovespa", ibov, "mesmo período") : IBOV && IBOV.carregando ? '<div class="sim-item"><span>No Ibovespa</span><strong class="muted">…</strong></div>' : ""}
        </div>
        ${p.provento_pendente ? `<p class="at-fonte">O rendimento com data ex em ${dataBR(p.provento_pendente)} ainda não tem valor publicado. Ele entra na conta quando sair.</p>` : ""}
        ${semTotal ? `<p class="at-fonte">${semTotal}</p>` : !coberto ? '<p class="at-fonte">Sem cobertura suficiente para calcular o reinvestimento.</p>' : inicio ? `<p class="at-fonte">O gráfico mostra preços desde ${dataBR(t[0])}. A comparação começa em ${desde} porque faltam valores de proventos anteriores.</p>` : ""}
        <p class="muted at-fonte">Preço ajustado por desdobramentos. Fonte: ${e((h.fontes || {}).precos || "")}.${classe() === "etf" ? (h.avisos || []).map((x) => " " + e(x)).join("") : ""}</p>
      </div>`;
  }

  // "Atenção" sem nenhuma evidência a favor e só falta de histórico é ausência de dado, não um alerta
  const semBaseTrap = (t) => !!t && t.nivel_risco === "ATENCAO" && (classe() === "bdr" || !(t.evidencias_favoraveis || []).length) &&
    (t.evidencias_risco || []).length > 0 && (t.evidencias_risco || []).every((x) => /insuficiente/i.test(x));

  // ------------------------------------------------------------ resumo
  function abaResumo() {
    const d = S.raiox;
    if (!d) return carregandoHtml("o resumo");
    if (!d.ok) return erroHtml(d);
    const ind = d.indicadores_atuais || {}, val = d.valuation || {};
    const cs = (d.comparacao_setorial_e_concorrentes || {}).comparativo_setorial || {};
    const sl = (d.lente_dos_lobos || {}).selos_mercado || {};
    const trap = (d.dividendos || {}).dividend_trap || {};
    const med = (k, suf = "") => (cs[k] && cs[k].mediana_setor ? `setor: ${n(cs[k].mediana_setor, k === "pvp" ? 2 : 1)}${suf}` : "");
    const lobos = [["Graham", sl.graham], ["Buffett", sl.buffett], ["Greenblatt", sl.greenblatt], ["Lynch", sl.lynch], ["Bazin", sl.bazin], ["Barsi", sl.barsi]];
    const cr = S.crises && S.crises.ok ? S.crises.resumo : null;
    const m = d.manchete || {};
    const manchete = m.ok ? `
      <div class="at-manchete tom-${e(m.tom)}">
        <div class="mc-txt">
          <span class="mc-kicker">O que chama atenção em ${e(S.tk)}</span>
          <h2>${e(m.titulo)}</h2>
          <p>${e(m.texto)}</p>
          ${(m.tambem || []).length ? `<p class="mc-tambem">Também: ${m.tambem.map(e).join(" · ")}</p>` : ""}
        </div>
        <div class="mc-nums">${(m.metricas || []).map((x) => `<div><span>${e(x.rotulo)}</span><strong class="num">${e(x.valor)}</strong></div>`).join("")}</div>
        <p class="mc-aviso">${e(m.aviso)}</p>
      </div>` : "";
    const es = S.estr && S.estr.ok ? S.estr : null;
    const aprovadas = es ? es.estrategias.filter((x) => x.veredito === "aprova") : [];
    const h = S.hist && S.hist.ok ? S.hist : null;
    const dyAnos = h ? h.dy_anos.slice(-10) : [];
    const mesesPaga = h ? h.meses_pagamento.map((v, i) => (v ? MESES[i] : null)).filter(Boolean) : [];
    const kpis = [
      ind.pl != null && kpi("P/L", n(ind.pl, 1), med("pl")),
      ind.pvp != null && kpi("P/VP", n(ind.pvp, 2), med("pvp")),
      ind.dy_pct != null && kpi("Dividend yield 12m", n(ind.dy_pct, 2) + "%", med("dy_pct", "%")),
      ind.roe != null && kpi("ROE", n(ind.roe, 1) + "%"),
      ind.margem_liquida != null && kpi("Margem líquida", n(ind.margem_liquida, 1) + "%"),
      val.graham_vi != null && kpi("Preço justo Graham", brl(val.graham_vi), val.graham_margem_pct != null ? `margem ${pct(val.graham_margem_pct, 0)}` : ""),
      val.preco_teto_bazin != null && kpi("Preço-teto Bazin", brl(val.preco_teto_bazin), val.margem_bazin_pct != null ? `margem ${pct(val.margem_bazin_pct, 0)}` : ""),
      h && h.cagr.lucro_5a != null && kpi("Lucro 5 anos", pct(h.cagr.lucro_5a) + " a.a.", "crescimento médio por ano", cls(h.cagr.lucro_5a)),
    ].filter(Boolean);
    const comBalanco = !semBalanco() && !bdrDeEtf();
    return manchete + cardPreco() + `
      ${kpis.length ? `<div class="at-kpis" style="--n:${kpis.length > 4 ? Math.ceil(kpis.length / 2) : kpis.length}">${kpis.join("")}</div>` : ""}
      ${comBalanco ? `<div class="at-grid2">
        <div class="card">
          <div class="card-head-row"><h3>Estratégias</h3><button class="link-btn" data-ir="estrategias">Ver todas →</button></div>
          ${es ? `<div class="at-placar"><strong class="num">${es.aprovam}</strong><span>de ${es.avaliaveis} ${es.avaliaveis === 1 ? "estratégia de escolher ação aprova" : "estratégias de escolher ação aprovam"} ${e(S.tk)} hoje</span></div>
            ${aprovadas.length ? `<div class="at-chips">${aprovadas.map((x) => `<span class="tag tag-ok">✓ ${e(x.nome)}</span>`).join("")}</div>` : '<p class="muted">Nenhuma aprova no preço e nos números atuais.</p>'}`
            : '<p class="muted">Rodando as 24 estratégias com esta ação…</p>'}
        </div>
        <div class="card">
          <div class="card-head-row"><h3>Lobos</h3><button class="link-btn" data-ir="lobos">Ver análise →</button></div>
          <div class="at-selos">${lobos.map(([nm, ok]) => `<div class="at-selo ${ok ? "ok" : ""}" title="${ok == null ? "Sem o dado necessário ou método que não se aplica a esta classe" : ok ? "Aprova no preço atual" : "Não aprova no preço atual"}"><span>${ok == null ? "n/d" : ok ? "✓" : "✗"}</span>${nm}</div>`).join("")}</div>
          <p class="muted">${lobos.some(([, v]) => v != null) ? `${lobos.filter(([, v]) => v).length} de ${lobos.filter(([, v]) => v != null).length} metodologias aprovam o preço atual.` : "Sem dados de mercado para aplicar os selos aqui (não é reprovação). A análise completa usa as demonstrações disponíveis: Ver análise →"}</p>
        </div>
      </div>` : ""}
      <div class="at-grid2">
        <div class="card">
          <div class="card-head-row"><h3>Dividendos</h3><button class="link-btn" data-ir="dividendos">Ver proventos →</button></div>
          ${dyAnos.length ? grafBarras("res-dy", dyAnos.map((x) => String(x.ano) + (x.parcial ? "*" : "")), [{ nome: "Dividend yield", vals: dyAnos.map((x) => x.dy), cor: "var(--amber)" }], { altura: 120, fmt: (v) => n(v, 1) + "%" }) : ""}
          <p>${bdrDeEtf() ? "" : h && !h.proventos?.length ? '<span class="muted">Sem proventos registrados.</span>' : `Risco de armadilha: ${semBaseTrap(trap) ? '<span class="tag">Dados insuficientes</span>' : `<span class="tag ${trap.nivel_risco === "BAIXO_RISCO_OBSERVADO" ? "tag-ok" : trap.nivel_risco === "ALTO_RISCO" ? "tag-crit" : "tag-hot"}">${e(risco(trap.nivel_risco))}</span>`}`}
          <span class="muted">${mesesPaga.length ? `${bdrDeEtf() ? "Costuma" : " · costuma"} ter data-ex em ${mesesPaga.join(", ")}` : ""}</span></p>
        </div>
        <div class="card">
          <div class="card-head-row"><h3>Nas crises</h3><button class="link-btn" data-ir="crises">Ver todas →</button></div>
          ${cr && !cr.crises_analisadas ? `<div class="vazio-bloco"><b>${e(S.tk)} ainda não passou por nenhuma crise medida</b><p>Falta histórico longo de preço para comparar com as crises da bolsa.</p></div>` : cr ? `<div class="at-mini">
              <div><span>Crises analisadas</span><strong class="num">${cr.crises_analisadas}</strong></div>
              <div><span>Queda média</span><strong class="num neg">${pct(cr.queda_media_pct)}</strong></div>
              <div><span>Melhor que o Ibov</span><strong class="num">${cr.comparaveis_ibov ? cr.vezes_melhor_que_ibov + " de " + cr.comparaveis_ibov : "—"}</strong></div>
              <div><span>Recuperação</span><strong class="num">${cr.meses_medios_recuperacao != null ? n(cr.meses_medios_recuperacao, 0) + " meses" : "—"}</strong></div>
            </div>${cr.pior_crise ? `<p class="muted">Pior momento: ${e(cr.pior_crise)} (${pct(cr.pior_queda_pct)}).</p>` : ""}`
            : `<p class="muted">${S.crises && !S.crises.ok ? e(S.crises.erro) : "Buscando o histórico longo…"}</p>`}
        </div>
      </div>
      ${["acao_br", "bdr"].includes(classe()) ? '<div class="fii-conteudo sem-escolha" id="ac-empresa"></div><div class="fii-conteudo sem-escolha" id="ac-quem-tem"></div>' : ""}
      ${(d.descobertas_recentes || []).length ? `<div class="card"><h3>O radar notou</h3>${d.descobertas_recentes.filter((s, i, a) => a.findIndex((x) => x.titulo === s.titulo) === i).map((s) => `<div class="alert-item"><strong>${e(s.titulo)}</strong> — ${e((s.contexto || {}).o_que_aconteceu || "")}</div>`).join("")}</div>` : ""}
    `;
  }

  // ------------------------------------------------------------ indicadores
  // chave -> [rótulo, formato, explicação]
  const MET = {
    pl: ["P/L no fim do ano", "x", "Preço de fechamento do ano ÷ lucro por ação do ano"],
    dy: ["Dividend yield", "pct", "Proventos com data-ex no ano ÷ preço no fim do ano"],
    payout: ["Payout", "pct", "Quanto do lucro virou dividendo"],
    margem_liquida: ["Margem líquida", "pct", "Lucro ÷ receita"],
    margem_bruta: ["Margem bruta", "pct", "Lucro bruto ÷ receita"],
    margem_ebitda: ["Margem EBITDA", "pct", "EBITDA ÷ receita"],
    roa: ["ROA", "pct", "Lucro ÷ ativo total"],
    div_ebitda: ["Dívida bruta / EBITDA", "x", "Quantos anos de EBITDA pagam a dívida"],
    lpa: ["Lucro por ação", "brl", ""],
    dpa: ["Dividendo por ação", "brl", ""],
    cresc_receita: ["Crescimento da receita", "pct", "Contra o ano anterior"],
    cresc_lucro: ["Crescimento do lucro", "pct", "Contra o ano anterior"],
    receita: ["Receita", "mon", ""],
    lucro: ["Lucro líquido", "mon", ""],
    ebitda: ["EBITDA", "mon", ""],
    fcl: ["Caixa livre", "mon", "Caixa das operações menos o gasto com imobilizado, intangível e concessões"],
    divida_bruta: ["Dívida bruta", "mon", ""],
  };
  const fmtMet = (v, t) => (v == null ? "—" : t === "x" ? n(v, 2) : t === "pct" ? n(v, 1) + "%" : t === "brl" ? n(v, 2) : compacto(v));

  function abaIndicadores() {
    const d = S.raiox, h = S.hist;
    if (!d || !h) return carregandoHtml("os indicadores");
    if (!d.ok) return erroHtml(d);
    const ind = d.indicadores_atuais || {}, val = d.valuation || {};
    const cs = (d.comparacao_setorial_e_concorrentes || {}).comparativo_setorial || {};
    const anos = h.ok ? h.anos : [];
    const ult = anos[anos.length - 1] || {};
    const cg = (h.ok && h.cagr) || {};
    const setor = (k, dd = 1, suf = "") => (cs[k] && cs[k].mediana_setor ? `mediana do setor: ${n(cs[k].mediana_setor, dd)}${suf}` : "");
    // [rótulo, valor, sub, chave do histórico (clicável)]
    const tile = (rot, v, sub, hk, c = "") => `<button class="ind-tile ${hk ? "tem-hist" : ""} ${hk && hk === S.indSel ? "on" : ""}" ${hk ? `data-ind="${hk}"` : "disabled"}>
        <span>${rot}</span><strong class="num ${c}">${v}</strong><small>${sub || "&nbsp;"}</small>${hk ? '<em>ver histórico</em>' : ""}</button>`;
    const grupo = (tit, tiles) => (tiles.some(Boolean) ? `<div class="ind-grupo"><h4>${tit}</h4><div class="ind-tiles">${tiles.filter(Boolean).join("")}</div></div>` : "");
    const financeiro = (d.indicadores_sem_sentido || []).length > 0; // banco e seguradora não têm margem, dívida nem capital de giro como a indústria
    const p = (v, dd = 1) => (v != null ? n(v, dd) + "%" : "—");
    const anoRef = ult.ano ? `em ${ult.ano}` : "";
    const grupos = [
      grupo("Valuation", [
        tile("P/L", n(ind.pl, 2), setor("pl"), "pl"),
        tile("P/VP", n(ind.pvp, 2), setor("pvp", 2)),
        tile("Dividend yield 12m", p(ind.dy_pct, 2), setor("dy_pct", 1, "%"), "dy"),
        !financeiro && tile("Earnings yield", p(ind.ebit_ev), "EBIT ÷ valor da firma"),
        tile("Preço justo Graham", brl(val.graham_vi), val.graham_margem_pct != null ? `margem de segurança ${pct(val.graham_margem_pct, 0)}` : "", null, cls(val.graham_margem_pct)),
        tile("Preço-teto Bazin", brl(val.preco_teto_bazin), val.margem_bazin_pct != null ? `margem ${pct(val.margem_bazin_pct, 0)}` : "", null, cls(val.margem_bazin_pct)),
      ]),
      grupo("Rentabilidade", [
        tile("ROE", p(ind.roe), "lucro ÷ patrimônio"),
        !financeiro && tile("ROIC", p(ind.roic), "retorno sobre capital investido"),
        !financeiro && tile("Margem líquida", p(ind.margem_liquida), setor("margem_liquida", 1, "%"), "margem_liquida"),
        !financeiro && tile("Margem bruta", p(ult.margem_bruta), anoRef, "margem_bruta"),
        !financeiro && tile("Margem EBITDA", p(ult.margem_ebitda), anoRef, "margem_ebitda"),
        tile("ROA", p(ult.roa), anoRef, "roa"),
      ]),
      grupo("Endividamento", financeiro ? [] : [
        tile("Dívida / patrimônio", n(ind.div_pl, 2), ""),
        tile("Dívida bruta / EBITDA", n(ult.div_ebitda, 2), anoRef, "div_ebitda"),
        tile("Liquidez corrente", n(ind.liquidez_corrente, 2), "ativo ÷ passivo de curto prazo"),
        tile("Dívida bruta", ult.divida_bruta == null ? "—" : cifrao() + compacto(ult.divida_bruta), anoRef, "divida_bruta"),
      ]),
      grupo("Crescimento", [
        tile("Receita · 5 anos", cg.receita_5a != null ? pct(cg.receita_5a) : "—", "média por ano", "receita", cls(cg.receita_5a)),
        tile("Lucro · 5 anos", cg.lucro_5a != null ? pct(cg.lucro_5a) : "—", "média por ano", "lucro", cls(cg.lucro_5a)),
        tile("Receita · 10 anos", cg.receita_10a != null ? pct(cg.receita_10a) : "—", "média por ano", "cresc_receita", cls(cg.receita_10a)),
        tile("Lucro · 10 anos", cg.lucro_10a != null ? pct(cg.lucro_10a) : "—", "média por ano", "cresc_lucro", cls(cg.lucro_10a)),
        tile("Lucro por ação", naMoeda(ult.lpa), anoRef, "lpa"),
      ]),
      grupo("Dividendos", [
        tile("Payout", p(ult.payout, 0), anoRef, "payout"),
        tile("Dividendo por ação", naMoeda(ult.dpa), anoRef, "dpa"),
      ]),
    ].join("");

    const notaFin = financeiro ? '<p class="muted at-fonte">Banco e seguradora usam outro plano de contas. Margens, ROIC, dívida sobre patrimônio e liquidez corrente não se aplicam e ficam de fora.</p>' : "";
    if (!h.ok || !anos.length) return `<div class="ind-grupos">${grupos}</div>${notaFin}<div class="card"><p class="muted">${e(h.erro || "Sem demonstrações anuais para esta empresa.")}</p></div>`;

    const janela = anos.slice(-12);
    const temDado = (k) => janela.some((a) => a[k] != null);
    const sel = MET[S.indSel] && temDado(S.indSel) ? S.indSel : Object.keys(MET).find(temDado) || "pl";
    const [selRot, selFmt, selExp] = MET[sel];
    const serieSel = janela.map((a) => a[sel]);
    const corSel = ["cresc_receita", "cresc_lucro", "lucro", "fcl"].includes(sel) ? (v) => (v >= 0 ? "var(--up)" : "var(--down)") : "var(--amber)";
    const linhas = Object.keys(MET).map((k) => {
      const [rot, f] = MET[k];
      const vs = janela.map((a) => a[k]);
      if (vs.every((v) => v == null)) return "";
      return `<tr class="ind-linha ${k === sel ? "on" : ""}" data-ind="${k}">
        <th>${rot}</th><td class="ind-spark">${sparkline(vs)}</td>
        ${vs.map((v) => `<td class="num ${f === "pct" && (k.startsWith("cresc")) ? cls(v) : ""}">${fmtMet(v, f)}</td>`).join("")}</tr>`;
    }).join("");
    return `
      <div class="ind-grupos">${grupos}</div>${notaFin}
      <div class="card">
        <div class="card-head-row"><h3>${selRot} por ano</h3><span class="muted">${e(selExp)}</span></div>
        ${grafBarras("ind-sel", janela.map((a) => String(a.ano)), [{ nome: selRot, vals: serieSel, cor: corSel }], { altura: 200, fmt: (v) => fmtMet(v, selFmt) })}
      </div>
      <div class="card">
        <div class="card-head-row"><h3>Histórico por ano</h3><span class="muted">Clique numa linha para ver no gráfico</span></div>
        <div class="table-wrap"><table class="ind-tab">
          <thead><tr><th></th><th></th>${janela.map((a) => `<th class="num">${a.ano}</th>`).join("")}</tr></thead>
          <tbody>${linhas}</tbody>
        </table></div>
        <p class="muted at-fonte">Demonstrações: ${e(h.fontes.demonstracoes)}. Preço de fim de ano: ${e(h.fontes.precos)}. ${h.moeda === "USD" ? "Balanço, lucro e dividendo por ação em dólar, por ação da empresa lá fora. O P/L usa o preço em dólar; o dividend yield usa o preço e os proventos do BDR, em reais." : "Valores em R$."}</p>
      </div>`;
  }

  // ------------------------------------------------------------ resultados
  const RES_MET = [["rl", "Receita e lucro"], ["ebitda", "EBITDA"], ["fcl", "Caixa livre"], ["divida_bruta", "Dívida bruta"], ["margem_liquida", "Margem líquida"]];
  function abaResultados() {
    const h = S.hist;
    if (!h) return carregandoHtml("os resultados");
    if (!h.ok) return erroHtml(h);
    const tri = S.resModo === "tri";
    let base = tri ? h.trimestres.slice(-16) : h.anos.slice(-15);
    if (tri) base = base.map((x) => ({ ...x, margem_liquida: x.receita && !h.financeiro ? (x.lucro / x.receita) * 100 : null }));
    if (!base.length) return `<div class="card"><p class="muted">Sem demonstrações ${tri ? "trimestrais" : "anuais"} para ${e(S.tk)}.</p></div>`;
    const rot = base.map((x) => (tri ? x.rotulo : String(x.ano)));
    const verdeVermelho = (v) => (v >= 0 ? "var(--up)" : "var(--down)");
    let series;
    if (S.resMet === "rl") series = [{ nome: "Receita", vals: base.map((x) => x.receita), cor: "var(--line-strong)" }, { nome: "Lucro líquido", vals: base.map((x) => x.lucro), cor: verdeVermelho }];
    else if (S.resMet === "margem_liquida") series = [{ nome: "Margem líquida", vals: base.map((x) => x.margem_liquida), cor: verdeVermelho }];
    else series = [{ nome: (RES_MET.find((r) => r[0] === S.resMet) || [])[1], vals: base.map((x) => x[S.resMet]), cor: S.resMet === "divida_bruta" ? "var(--amber)" : verdeVermelho }];
    const fmt = S.resMet === "margem_liquida" ? (v) => n(v, 1) + "%" : (v) => cifrao() + compacto(v);
    const ult = base[base.length - 1], ant = tri ? base[base.length - 5] : base[base.length - 2];
    const varia = (k) => (ult && ant && ant[k] ? ((ult[k] - ant[k]) / Math.abs(ant[k])) * 100 : null);
    const comp = tri ? `vs. ${ant ? ant.rotulo : "—"}` : `vs. ${ant ? ant.ano : "—"}`;
    const colunas = ["receita", "lucro", "margem_liquida", "ebitda", "fcl", "divida_bruta"].filter((k) => base.some((x) => x[k] != null));
    const nomes = { receita: "Receita", lucro: "Lucro líquido", margem_liquida: "Margem líquida", ebitda: "EBITDA", fcl: "Caixa livre", divida_bruta: "Dívida bruta" };
    // no anual, o número de hoje é o dos últimos 12 meses oficiais (soma dos 4 trimestres da CVM), não o do ano fechado
    const of = h.oficial || {}, t12 = !tri && of.ttm ? of.ttm : null;
    const v12 = (k12, kAno) => (t12 && ult && ult[kAno] ? ((t12[k12] - ult[kAno]) / Math.abs(ult[kAno])) * 100 : null);
    const conf = of.conferencia || [], bate = conf.filter((c) => c.bate).length;
    const confTxt = conf.length ? ` Conferido com o ITR/DFP oficial da CVM: ${bate} de ${conf.length} trimestres batem (receita ±1%, lucro ±2%).${conf.filter((c) => !c.bate).map((c) => ` ${c.rotulo}: receita ${pct(c.div_receita_pct, 2)}, lucro ${c.div_lucro_pct == null ? "—" : pct(c.div_lucro_pct, 2)}.`).join("")}` : "";
    return `
      <div class="at-kpis">
        ${(t12 || ult).receita == null ? "" : t12 ? kpi(`Receita 12 meses · até ${t12.ate}`, "R$ " + compacto(t12.receita), v12("receita", "receita") != null ? `${pct(v12("receita", "receita"))} vs. ${ult.ano}` : "") :
          kpi(`Receita ${tri ? ult.rotulo : ult.ano}`, cifrao() + compacto(ult.receita), varia("receita") != null ? `${pct(varia("receita"))} ${comp}` : "")}
        ${t12 ? kpi(`Lucro 12 meses · até ${t12.ate}`, "R$ " + compacto(t12.lucro), v12("lucro", "lucro") != null ? `${pct(v12("lucro", "lucro"))} vs. ${ult.ano}` : "", cls(t12.lucro)) :
          kpi(`Lucro ${tri ? ult.rotulo : ult.ano}`, cifrao() + compacto(ult.lucro), varia("lucro") != null ? `${pct(varia("lucro"))} ${comp}` : "", cls(ult.lucro))}
        ${h.financeiro ? "" : t12 ? kpi("Margem líquida · 12 meses", t12.receita ? n((t12.lucro / t12.receita) * 100, 1) + "%" : "—") : kpi("Margem líquida", ult.receita ? n((ult.lucro / ult.receita) * 100, 1) + "%" : "—")}
        ${kpi("Receita · 5 anos", h.cagr.receita_5a != null ? pct(h.cagr.receita_5a) + " a.a." : "—", "crescimento médio", cls(h.cagr.receita_5a))}
        ${kpi("Lucro · 5 anos", h.cagr.lucro_5a != null ? pct(h.cagr.lucro_5a) + " a.a." : "—", "crescimento médio", cls(h.cagr.lucro_5a))}
      </div>
      <div class="card">
        <div class="card-head-row">
          <div class="seg">${RES_MET.map(([k, t]) => `<button class="seg-btn ${k === S.resMet ? "on" : ""}" data-res-met="${k}">${t}</button>`).join("")}</div>
          <div class="seg">${[["anual", "Anual"], ["tri", "Trimestral"]].map(([k, t]) => `<button class="seg-btn ${k === S.resModo ? "on" : ""}" data-res-modo="${k}">${t}</button>`).join("")}</div>
        </div>
        ${grafBarras("res", rot, series, { altura: 260, fmt })}
      </div>
      <div class="card">
        <div class="table-wrap"><table class="ind-tab">
          <thead><tr><th></th>${rot.map((r) => `<th class="num">${e(r)}</th>`).join("")}</tr></thead>
          <tbody>${colunas.map((k) => `<tr><th>${nomes[k]}</th>${base.map((x) => `<td class="num ${k === "lucro" || k === "fcl" ? cls(x[k]) : ""}">${k === "margem_liquida" ? (x[k] == null ? "—" : n(x[k], 1) + "%") : compacto(x[k])}</td>`).join("")}</tr>`).join("")}</tbody>
        </table></div>
        <p class="muted at-fonte">Fonte: ${e(h.fontes.demonstracoes)}. Valores em ${h.moeda === "USD" ? "dólar" : "R$"}.${tri ? ` Trimestre mais recente: ${e(h.trimestre_atual || "—")}.` : ""}${t12 ? ` 12 meses: ${e(t12.fonte)}.` : ""}${e(confTxt)}</p>
      </div>`;
  }

  // ------------------------------------------------------------ dividendos
  function dyEtf() {
    const preco = S.raiox?.cotacao_atual?.preco, de = new Date();
    de.setFullYear(de.getFullYear() - 1);
    const soma = S.hist.proventos.filter((p) => p.data_ex > de.toLocaleDateString("sv-SE") && p.data_ex <= new Date().toLocaleDateString("sv-SE")).reduce((t, p) => t + p.valor, 0);
    return preco > 0 && S.hist.precos?.total_desde !== null ? n((soma / preco) * 100) + "%" : "—";
  }

  function abaDividendos() {
    const etf = classe() === "etf" || bdrDeEtf(), bdr = classe() === "bdr", un = bdr ? "BDR" : etf ? "cota" : "ação";
    const d = etf ? { ok: false } : S.trap, h = S.hist, rx = S.raiox; // risco de armadilha é medida de empresa
    if (!d || !h) return carregandoHtml("os dividendos");
    if (bdr && !h.proventos?.length) return `<div class="card"><h3>Sem proventos registrados</h3><p>Nenhuma fonte do app tem proventos pagos por ${e(S.tk)}.</p></div>`;
    if (etf && !h.proventos?.length) return `<div class="card"><h3>Valores não encontrados</h3><p>A B3 marcou proventos deste ETF, mas nenhuma fonte do app tem os valores pagos. Consulte o site do gestor.</p></div>`;
    const ind = (rx && rx.indicadores_atuais) || {};
    const anoCorr = new Date().getFullYear();
    const dyAnos = h.ok ? h.dy_anos.slice(-15) : [];
    // no ano em que o ETF estreou o rendimento é de poucos meses
    const completos = dyAnos.filter((x) => !x.parcial && x.dy != null && !(etf && x.ano <= Number(h.precos?.t?.[0]?.slice(0, 4)))).slice(-5);
    const dyMedio = completos.length ? completos.reduce((s, x) => s + x.dy, 0) / completos.length : null;
    const ult = h.ok && h.anos.length ? h.anos[h.anos.length - 1] : {};
    const mp = h.ok ? h.meses_pagamento : [];
    const maxM = Math.max(1, ...mp);
    const provs = h.ok ? h.proventos : [];
    const umAno = new Date(); umAno.setFullYear(umAno.getFullYear() - 1);
    const hojeIso = new Date().toLocaleDateString("sv-SE"), umAnoIso = umAno.toLocaleDateString("sv-SE");
    const pago12 = provs.reduce((s, p) => s + (p.pagamento > umAnoIso && p.pagamento <= hojeIso ? p.valor : 0), 0);
    const aPagar = provs.filter((p) => p.pagamento > hojeIso).sort((a, b) => a.pagamento.localeCompare(b.pagamento));
    const mostra = S.provTodos ? provs : provs.slice(0, 15);
    const nivel = d.ok ? d.nivel_risco : null;
    const lista = (arr, c) => (arr || []).map((x) => `<li class="${c}">${txt(typeof x === "string" ? x : x.descricao || JSON.stringify(x))}</li>`).join("");
    const temCom = provs.some((p) => p.data_com), temPag = provs.some((p) => p.pagamento);
    const TIPO = { dividendo: "Dividendo", jcp: "JCP", juros_sobre_capital: "JCP", rendimento: "Rendimento", amortizacao: "Amortização", bonificacao: "Bonificação" };
    return `
      <div class="at-kpis"${etf ? ' style="--n:3"' : ""}>
        ${etf ? kpi("Dividend yield 12m", dyEtf(), "proventos de 12 meses ÷ preço atual") : kpi("Dividend yield 12m", ind.dy_pct != null ? n(ind.dy_pct, 2) + "%" : "—", pago12 ? `pela data ex; caíram na conta ${brl(pago12)}` : "pela data ex")}
        ${kpi("DY médio 5 anos", dyMedio != null ? n(dyMedio, 2) + "%" : "—", completos.length ? `${completos[0].ano}–${completos[completos.length - 1].ano}` : "")}
        ${etf ? "" : kpi("Payout", ult.payout != null ? n(ult.payout, 0) + "%" : "—", ult.ano ? `em ${ult.ano}` : "")}
        ${etf ? kpi("Último provento", brl(provs[0].valor), `ex em ${dataBR(provs[0].data_ex)}`) : kpi(`Dividendo por ${un}`, brl((bdr ? null : ult.dpa) ?? dyAnos.find((x) => x.ano === ult.ano)?.valor), ult.ano ? `em ${ult.ano}` : "")}
        ${etf ? "" : kpi("Risco de armadilha", semBaseTrap(d) ? "Dados insuficientes" : e(risco(nivel)), d.ok && d.dy_recorrente_estimado != null ? `DY recorrente ${n(d.dy_recorrente_estimado, 1)}%` : "", nivel === "BAIXO_RISCO_OBSERVADO" ? "pos" : nivel === "ALTO_RISCO" ? "neg" : "")}
      </div>
      <div class="at-grid2 at-grid-dv">
        <div class="card">
          <div class="card-head-row"><h3>Proventos por ano</h3><span class="muted">R$ por ${un} · ${anoCorr}* parcial</span></div>
          ${grafBarras("dv-anos", dyAnos.map((x) => String(x.ano) + (x.parcial ? "*" : "")), [
            { nome: `Por ${un}`, vals: dyAnos.map((x) => x.valor), cor: "var(--amber)" },
          ], { altura: 200, fmt: (v) => "R$ " + n(v, 2), sub: dyAnos.map((x) => (x.dy != null ? n(x.dy, 1) + "%" : "")), subNome: "Dividend yield" })}
          <p class="muted at-fonte">Embaixo de cada ano: dividend yield (proventos do ano ÷ preço de fechamento do ano).</p>
        </div>
        <div class="card">
          <div class="card-head-row"><h3>Meses com data-ex</h3><span class="muted">últimos 5 anos</span></div>
          <div class="dv-meses">${MESES.map((m, i) => `<div class="dv-mes" style="--f:${mp[i] / maxM}"><span>${m}</span><strong class="num">${mp[i] || ""}</strong></div>`).join("")}</div>
          <p class="muted">${mp.some(Boolean) ? `Mais comum: ${MESES.filter((_, i) => mp[i] === maxM).join(", ")}. Número = quantas vezes teve data-ex naquele mês.` : "Sem proventos nos últimos 5 anos."}</p>
        </div>
      </div>
      ${aPagar.length ? `<div class="card"><div class="card-head-row"><h3>Próximos pagamentos</h3><span class="muted">já anunciados</span></div>
        <div class="table-wrap"><table><thead><tr><th>Tipo</th><th class="num">Data com</th><th class="num">Pagamento</th><th class="num">Valor por ${un}</th></tr></thead>
        <tbody>${aPagar.map((p) => `<tr><td>${e(TIPO[(p.tipo || "").toLowerCase()] || p.tipo || "Provento")}</td><td class="num">${dataBR(p.data_com)}</td><td class="num">${dataBR(p.pagamento)}</td><td class="num">${brl(p.valor)}</td></tr>`).join("")}</tbody></table></div>
        <p class="muted at-fonte">Recebe quem tinha o papel no fim da data com.</p></div>` : ""}
      <div class="card">
        <div class="card-head-row"><h3>Histórico de proventos</h3><span class="muted">${provs.length} pagamentos · ${e(h.proventos_fonte || "")}</span></div>
        ${bdr ? '<p class="muted">Valores em reais que chegam ao dono do BDR, já sem o imposto retido no país de origem e a tarifa do banco depositário. No Brasil, dividendo de BDR é rendimento do exterior e não é isento.</p>' : ""}
        <div class="table-wrap"><table>
          <thead><tr><th>Tipo</th>${temCom ? '<th class="num">Data com</th>' : ""}<th class="num">Data ex</th>${temPag ? '<th class="num">Pagamento</th>' : ""}<th class="num">Valor por ${un}</th></tr></thead>
          <tbody>${mostra.map((p) => `<tr><td>${e(TIPO[(p.tipo || "").toLowerCase()] || p.tipo || "Provento")}</td>${temCom ? `<td class="num">${dataBR(p.data_com)}</td>` : ""}<td class="num">${dataBR(p.data_ex)}</td>${temPag ? `<td class="num">${dataBR(p.pagamento)}</td>` : ""}<td class="num" title="Valor exato: R$ ${n(p.valor, 8)}">R$ ${Number(p.valor).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}${p.a_receber ? ' <span class="tag-receber">a receber</span>' : ""}${p.fonte === "Yahoo" ? ' <span class="tag-fonte" title="Fonte reserva: a B3 e o Fundamentus não têm este provento">Yahoo</span>' : ""}</td></tr>`).join("") || '<tr><td colspan="5" class="muted">Nenhum provento encontrado.</td></tr>'}</tbody>
        </table></div>
        ${provs.length > 15 ? `<button class="link-btn dv-todos" data-prov-todos>${S.provTodos ? "Mostrar menos" : `Ver todos os ${provs.length}`}</button>` : ""}
      </div>
      ${d.ok ? `<div class="at-grid2">
        <div class="card"><h3>A favor</h3><ul class="dv-lista">${lista(d.evidencias_favoraveis, "pos") || '<li class="muted">Nada encontrado.</li>'}</ul></div>
        <div class="card"><h3>Riscos</h3><ul class="dv-lista">${lista(d.evidencias_risco, "neg") || '<li class="muted">Nenhum risco detectado.</li>'}</ul></div>
      </div>` : ""}`;
  }

  // ------------------------------------------------------------ estratégias
  function abaEstrategias() {
    const d = S.estr;
    if (!d) return carregandoHtml("as estratégias");
    if (!d.ok) return erroHtml(d);
    const por = (v) => d.estrategias.filter((x) => x.veredito === v);
    const card = (x, c) => `<div class="es-card ${c}">
        <div class="es-top"><strong>${e(x.nome)}</strong><span class="muted">${e(x.autor || "")}</span></div>
        <p>${txt(x.motivo)}</p>
        ${x.criterios.length ? `<div class="es-crit">${x.criterios.slice(0, 5).map((k) => `<span>${e(k)}</span>`).join("")}</div>` : ""}
      </div>`;
    const secao = (tit, arr, c, sub = "") => (arr.length ? `<div class="es-secao"><h3>${tit} <span class="muted">${arr.length}</span></h3>${sub ? `<p class="muted">${sub}</p>` : ""}<div class="es-grid">${arr.map((x) => card(x, c)).join("")}</div></div>` : "");
    const aloc = por("alocacao");
    return `
      <div class="at-placar grande"><strong class="num">${d.aprovam}</strong><span>de ${d.avaliaveis} estratégias que escolhem ação aprovam ${e(S.tk)} com os números de hoje</span></div>
      ${secao("Aprovam", por("aprova"), "ok")}
      ${secao("Reprovam", por("reprova"), "nao", "O motivo é o primeiro critério que a ação não cumpre.")}
      ${secao("Faltam dados", por("sem_dados"), "sem")}
      ${secao("Comparam com o mercado inteiro", por("ranking"), "sem", "Estas escolhem as melhores do ranking. Uma ação sozinha não tem nota.")}
      ${aloc.length ? `<div class="card es-aloc"><h3>Estratégias de montar carteira</h3><p class="muted">Dividem o dinheiro entre classes de ativo; não escolhem ação por ação.</p><div class="at-chips">${aloc.map((x) => `<span class="tag">${e(x.nome)}</span>`).join("")}</div></div>` : ""}
      <p class="muted at-fonte">Cada estratégia foi rodada só com ${e(S.tk)}, com os mesmos critérios da aba Estratégias. <button class="link-btn" onclick="irParaAba('estrategias')">Abrir a aba Estratégias →</button></p>`;
  }

  // ------------------------------------------------------------ crises
  function abaCrises() {
    const d = S.crises;
    if (!d) return carregandoHtml("o histórico de crises (primeira vez baixa ~25 anos de preços)");
    if (!d.ok) return erroHtml(d);
    const r = d.resumo || {};
    if (!r.crises_analisadas) return `<div class="card"><h3>${e(S.tk)} ainda não passou por nenhuma crise medida</h3><p class="muted">O histórico com preço e proventos conferidos começa em ${dataBR(d.inicio_historico)}, depois da última crise da lista ou perto demais do começo dela.</p></div>`;
    const maxQ = Math.max(10, ...d.crises.flatMap((c) => [Math.abs(c.ativo.queda_max_pct), Math.abs((c.ibov || {}).queda_max_pct || 0)]));
    const barra = (v, tipo) => `<div class="cr-bar"><i class="${tipo}" style="width:${(Math.abs(v || 0) / maxQ) * 100}%"></i></div>`;
    return `
      <div class="at-kpis cr-kpis">
        <div class="at-kpi"><span>Crises com dados</span><strong class="num">${r.crises_analisadas}</strong><small>desde ${dataBR(d.inicio_historico)}</small></div>
        <div class="at-kpi"><span>Queda média</span><strong class="num neg">${pct(r.queda_media_pct)}</strong></div>
        <div class="at-kpi"><span>Pior queda</span><strong class="num neg">${pct(r.pior_queda_pct)}</strong><small>${e(r.pior_crise)}</small></div>
        <div class="at-kpi"><span>Caiu menos que o Ibov</span><strong class="num">${r.vezes_melhor_que_ibov} de ${r.comparaveis_ibov}</strong></div>
        <div class="at-kpi"><span>Tempo médio p/ recuperar</span><strong class="num">${r.meses_medios_recuperacao != null ? n(r.meses_medios_recuperacao, 0) + " meses" : "—"}</strong></div>
      </div>
      <div class="card">
        <div class="table-wrap"><table class="cr-tab">
          <thead><tr><th>Crise</th><th>Queda: ${e(S.tk)} <span class="cr-leg a"></span> × Ibov <span class="cr-leg b"></span></th><th class="num">Fundo</th><th class="num">Recuperou em</th><th class="num" title="Do preço de antes da crise até hoje, com proventos reinvestidos">De lá até hoje*</th></tr></thead>
          <tbody>${d.crises.map((c) => `
            <tr>
              <td class="cr-nome"><span class="cr-ano">${e(c.ano)}</span><strong>${e(c.titulo)}</strong><small>${e(c.leitura)}</small></td>
              <td class="cr-q">
                <div class="cr-linha"><span class="num neg">${pct(c.ativo.queda_max_pct)}</span>${barra(c.ativo.queda_max_pct, "a")}</div>
                <div class="cr-linha"><span class="num muted">${c.ibov ? pct(c.ibov.queda_max_pct) : "—"}</span>${barra(c.ibov && c.ibov.queda_max_pct, "b")}</div>
              </td>
              <td class="num">${dataBR(c.ativo.data_fundo)}</td>
              <td class="num">${c.ativo.queda_max_pct === 0 ? "não caiu" : c.ativo.recuperou ? meses(c.ativo.meses_ate_recuperar) : '<span class="neg">ainda não</span>'}</td>
              <td class="num ${cls(c.ativo.desde_inicio_ate_hoje_pct)}">${pct(c.ativo.desde_inicio_ate_hoje_pct)}</td>
            </tr>`).join("")}</tbody>
        </table></div>
        <p class="muted at-metodo">* Retorno total com proventos reinvestidos (preço ajustado). ${e(d.metodo)} Fonte: ${e(d.fonte)}.</p>
      </div>`;
  }

  // ------------------------------------------------------------ lobos
  const ROT = {
    valor_intrinseco: ["Valor intrínseco", "brl"], margem_seguranca_pct: ["Margem de segurança", "pct"], preco_teto: ["Preço-teto", "brl"],
    roic_pct: ["ROIC", "pct0"], roe_pct: ["ROE", "pct0"], margem_operacional_pct: ["Margem operacional", "pct0"], margem_liquida_pct: ["Margem líquida", "pct0"],
    div_pl: ["Dívida/PL", "n2"], conversao_lucro_caixa: ["Lucro → caixa", "n2"], pl: ["P/L", "n2"], pvp: ["P/VP", "n2"], peg: ["PEG", "n2"],
    crescimento_lpa_pct: ["Crescimento do LPA", "pct0"], earnings_yield_pct: ["Earnings yield", "pct0"], f_score: ["F-Score", "n0"], z_score: ["Z-Score", "n2"],
    dy_pct: ["Dividend yield", "pct0"], liquidez_corrente: ["Liquidez corrente", "n2"],
    p_vp: ["P/VP", "n2"], vp_cota: ["Patrimônio por cota", "brl"], preco: ["Preço", "brl"], preco_teto_12m: ["Teto pelos últimos 12 meses", "brl"],
    dividend_yield_pct: ["DY na régua do teto", "pct0"], dy_12m_pct: ["DY 12 meses", "pct0"], dy_medio_5a_pct: ["DY médio 5 anos", "pct0"],
    variacao_vp_12m_pct: ["Patrimônio da cota em 12m", "pct0"], anos_pagando_seguidos: ["Anos seguidos pagando", "n0"],
    pagamentos_ultimo_ano: ["Pagamentos no último ano", "n0"], cotistas: ["Cotistas", "n0"], owner_earnings: ["Caixa do dono, 12 meses", "mon"],
  };
  const ROT_ORIGEM = { lpa: "LPA", vpa: "VPA", pl: "P/L", pvp: "P/VP", roe: "ROE", roa: "ROA", roic: "ROIC", ebit: "EBIT", ev: "Valor da firma",
    market_cap: "Valor de mercado", margem_liquida: "Margem líquida", margem_bruta: "Margem bruta", margem_operacional: "Margem operacional",
    liquidez_corrente: "Liquidez corrente", div_pl: "Dívida/PL", fcf: "Fluxo de caixa livre", eps_growth_yoy: "Crescimento do LPA",
    lucros_retidos: "Lucros retidos", acoes_emitidas: "Quantidade de ações", close: "Preço" };
  const fmt = (v, t) => (v == null ? null : t === "brl" ? brl(v) : t === "pct" ? pct(v) : t === "pct0" ? n(v, 1) + "%" : t === "n0" ? n(v, 0) : t === "mon" ? "R$ " + compacto(v) : n(v, 2));

  function origemHtml(o) {
    if (!o) return "";
    const calc = Object.entries(o.calculados_aqui || {});
    return `<details class="card lb-origem"><summary>De onde vieram os números</summary>
      <p class="muted">Fontes: ${e((o.fontes || []).join(" · "))}</p>
      ${calc.length ? `<p class="muted">Calculados aqui a partir do balanço oficial, porque a fonte de mercado não mandou:</p>
        <ul class="lb-evid">${calc.map(([k, v]) => `<li><b>${e(ROT_ORIGEM[k] || k)}</b>: ${e(v)}</li>`).join("")}</ul>` : ""}
    </details>`;
  }

  function abaLobos() {
    const d = S.lentes;
    if (!d) return carregandoHtml("as lentes dos lobos");
    if (!d.ok) return erroHtml(d);
    const todas = Object.values(d.metodologias || {});
    const ms = todas.filter((m) => m.status !== "NAO_APLICAVEL");
    const naoSe = todas.filter((m) => m.status === "NAO_APLICAVEL");
    const st = (s) => (s === "CALCULADO" ? "tag-ok" : s === "PARCIAL" ? "tag-hot" : "");
    return `
      <p class="muted at-aviso">${e(d.aviso || "")}</p>
      <div class="lobos-grid">${ms.map((m) => {
        const nums = Object.entries(ROT).map(([k, [rot, t]]) => [rot, fmt(m[k], t)]).filter(([, v]) => v != null).slice(0, 8);
        const evid = (m.evidencias || m.criterios_defensivo || []).slice(0, 4).map((x) => typeof x === "string" ? x : `${x.criterio || ""}${x.passou != null ? (x.passou ? " ✓" : " ✗") : ""}${x.valor != null ? ` (${n(x.valor)})` : ""}`);
        return `<div class="lobo-card">
          <div class="card-head-row"><h4>${e(m.metodologia)}</h4><span class="tag ${st(m.status)}">${e((m.status || "").toLowerCase())}</span></div>
          ${m.resumo || m.zona ? `<p>${txt(m.resumo || m.zona)}</p>` : ""}
          ${nums.length ? `<div class="lb-nums">${nums.map(([r, v]) => `<div><span>${r}</span><strong class="num">${v}</strong></div>`).join("")}</div>` : ""}
          ${m.motivo ? `<p class="muted">${txt(m.motivo)}</p>` : ""}
          ${evid.length ? `<ul class="lb-evid">${evid.map((x) => `<li>${txt(x)}</li>`).join("")}</ul>` : ""}
          ${(m.sinais || []).length ? `<ul class="lb-evid lb-sinais">${m.sinais.map((x) => `<li>${e(x)}</li>`).join("")}</ul>` : ""}
          ${m.como_calculamos && m.como_calculamos.formula ? `<code>${e(m.como_calculamos.formula)}</code>` : ""}
          ${m.como_calculamos && m.como_calculamos.substituicao ? `<code class="lb-conta">${txt(m.como_calculamos.substituicao)}</code>` : ""}
          ${m.como_calculamos && m.como_calculamos.limitacoes ? `<p class="muted lb-lim">${e(m.como_calculamos.limitacoes)}</p>` : ""}
          <p class="muted lb-ref">${e(m.fonte || m.referencia || "")}</p>
        </div>`;
      }).join("")}</div>
      ${naoSe.length ? `<div class="card lb-nao"><h4>Não se aplicam a este papel</h4><ul class="lb-evid">${naoSe.map((m) => `<li><b>${e(m.metodologia)}</b>: ${e(m.motivo || "")}</li>`).join("")}</ul></div>` : ""}
      ${origemHtml(d.origem_dados)}
      ${(d.divergencias || []).length ? `<div class="card"><h3>Onde os lobos discordam</h3>${d.divergencias.map((x) => `<div class="alert-item">${txt(typeof x === "string" ? x : x.descricao || JSON.stringify(x))}</div>`).join("")}</div>` : ""}`;
  }

  // ------------------------------------------------------------ concorrentes
  function abaConcorrentes() {
    const d = S.raiox;
    if (!d) return carregandoHtml("os concorrentes");
    if (!d.ok) return erroHtml(d);
    const comp = d.comparacao_setorial_e_concorrentes || {};
    const cs = comp.comparativo_setorial || {};
    const lin = (comp.concorrentes || []).map((c) => `<tr class="radar-row-click" data-abrir="${e(c.ticker)}">
        <td><strong>${e(c.ticker)}</strong> <span class="muted">${e((c.nome || "").slice(0, 32))}</span></td>
        <td class="num">${brl(c.preco)}</td><td class="num">${n(c.pl, 1)}</td><td class="num">${n(c.pvp, 2)}</td>
        <td class="num">${c.dy_pct != null ? n(c.dy_pct, 1) + "%" : "—"}</td><td class="num">${c.roe != null ? n(c.roe, 1) + "%" : "—"}</td><td class="num">${c.roic != null ? n(c.roic, 1) + "%" : "—"}</td></tr>`).join("");
    return `<div class="card">
      <div class="card-head-row"><h3>${e(comp.setor_canonico || "Setor")}</h3><span class="muted">${comp.tamanho_amostra || 0} empresas comparáveis · P/L: ${cs.pl && cs.pl.posicao_ranking ? cs.pl.posicao_ranking + "º mais barato" : "—"}</span></div>
      <div class="table-wrap"><table><thead><tr><th>Empresa</th><th class="num">Preço</th><th class="num">P/L</th><th class="num">P/VP</th><th class="num">DY</th><th class="num">ROE</th><th class="num">ROIC</th></tr></thead>
      <tbody>${lin || '<tr><td colspan="7" class="muted">Sem concorrentes comparáveis na memória local. Sincronize a B3 em Mercado.</td></tr>'}</tbody></table></div>
      <p class="muted">Clique numa empresa para abrir a página dela.${classe() === "bdr" ? " Compara só BDRs; os índices são os da empresa lá fora, em dólar." : ""}</p></div>`;
  }

  // ------------------------------------------------------------ eventos
  document.addEventListener("click", (ev) => {
    const alvo = ev.target.closest("#tab-ativo [data-ir], #tab-ativo [data-abrir], #tab-ativo [data-per], #tab-ativo [data-modo-preco], #tab-ativo [data-res-met], #tab-ativo [data-res-modo], #tab-ativo [data-ind], #tab-ativo [data-prov-todos]");
    if (!alvo) return;
    const ds = alvo.dataset;
    if (ds.ir) return irAba(ds.ir);
    if (ds.abrir) return abrir(ds.abrir);
    if (ds.per) { S.periodo = ds.per; renderAba(); return document.querySelector(`#tab-ativo [data-per="${ds.per}"]`)?.focus({ preventScroll: true }); }
    if (ds.modoPreco) { S.modoPreco = ds.modoPreco; renderAba(); return document.querySelector(`#tab-ativo [data-modo-preco="${ds.modoPreco}"]`)?.focus({ preventScroll: true }); }
    if (ds.resMet) { S.resMet = ds.resMet; return renderAba(); }
    if (ds.resModo) { S.resModo = ds.resModo; return renderAba(); }
    if (ds.ind) { S.indSel = ds.ind; return renderAba(); }
    if ("provTodos" in ds) { S.provTodos = !S.provTodos; return renderAba(); }
  });

  window.addEventListener("carteirada:posicao", ev => {
    if (ev.detail !== S.tk || !deCota()) return;
    S.raiox = null;
    carregarRaioX();
  });
  function favorito(v) { if (S.raiox) { S.raiox.favorito = v; renderCabecalho(); } }
  function proxAba(delta) {
    const abas = abasDoAtivo();
    const i = abas.findIndex(([k]) => k === S.aba);
    irAba(abas[(i + delta + abas.length) % abas.length][0]);
  }
  window.AtivoPagina = { abrir, atual: () => S.tk, favorito, proxAba };
})();
