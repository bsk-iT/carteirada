/* Orçamento do mês: renda, categorias com porcentagem e despesas. Ações abrem na gaveta lateral. */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const e = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const brl = (v) => Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  const pct = (v) => Number(v || 0).toLocaleString("pt-BR", { maximumFractionDigits: 2 }) + "%";
  const num = (v) => { const t = String(v ?? "").trim().replace(/^R\$\s?/, ""); return Number(t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : /^\d{1,3}(\.\d{3})+$/.test(t) ? t.replace(/\./g, "") : t) || 0; };
  const dataBR = (d) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;
  const hojeISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
  const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
  const nomeMes = (m) => `${MESES[+m.slice(5, 7) - 1]} de ${m.slice(0, 4)}`;
  const somaMes = (m, n) => { const d = new Date(+m.slice(0, 4), +m.slice(5, 7) - 1 + n, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };
  const manda = async (url, corpo, metodo = "POST") => {
    try { return await (await fetch(url, { method: metodo, headers: { "Content-Type": "application/json" }, body: corpo ? JSON.stringify(corpo) : undefined })).json(); }
    catch (_) { return { ok: false, erro: "O Carteirada não respondeu. Ele está aberto?" }; }
  };
  let MES = hojeISO().slice(0, 7), D = null, VISAO = "mes", ANO = MES.slice(0, 4), A = null;
  let F = {}, B = null, VOLTA = "mes", LISTAS = { categorias: [], tags: [], filtros: [] }, FILTROS_ABERTOS = false;
  const gs = document.getElementById("global-search");
  const tagsHtml = (ts) => (ts || []).map((t) => `<span class="orc-tag">#${e(t)}</span>`).join("");
  const naAba = () => !!$("#tab-orcamento")?.classList.contains("active");

  // O placeholder ("Buscar ativo ou despesa") não cabe na caixa estreita do topo: vira um trilho que corre como a fita
  // de cotações, só quando não cabe. O input guarda o aria-label; o trilho é só visual.
  const gsPh = (() => {
    if (!gs) return () => {};
    const caixa = gs.closest(".search-box"), texto = gs.placeholder;
    gs.placeholder = "";
    const ph = document.createElement("span");
    ph.className = "gs-ph";
    ph.setAttribute("aria-hidden", "true");
    ph.innerHTML = `<span class="gs-ph-trilho"><span>${e(texto)}</span><span>${e(texto)}</span></span>`;
    caixa.appendChild(ph);
    const medir = () => {
      const cs = getComputedStyle(gs);
      ph.style.left = gs.offsetLeft + "px";
      ph.style.width = gs.offsetWidth + "px";
      ph.style.font = cs.font;
      ph.style.color = getComputedStyle(gs, "::placeholder").color;
      const largura = ph.querySelector(".gs-ph-trilho > span").offsetWidth;
      ph.classList.toggle("rola", gs.offsetWidth > 0 && largura - 40 > gs.offsetWidth);
      ph.style.setProperty("--gs-dur", Math.max(6, largura / 28).toFixed(1) + "s");   // ~28 px/s, perto da fita
    };
    const sync = () => caixa.classList.toggle("com-texto", !!gs.value);
    new ResizeObserver(medir).observe(gs);
    gs.addEventListener("input", sync);
    medir(); sync();
    document.fonts?.ready.then(medir);   // a fonte da caixa chega depois e muda a largura do texto
    return sync;
  })();

  async function carregar() {
    if (VISAO === "busca") {
      try { B = await (await fetch("/api/orcamento/busca?" + new URLSearchParams(F), { cache: "no-store" })).json(); } catch (_) { B = { ok: false }; }
      if (B.ok) LISTAS = { categorias: B.categorias, tags: B.tags, filtros: B.filtros };
      return pintarBusca();
    }
    if (VISAO === "ano") {
      try { A = await (await fetch("/api/orcamento/ano?ano=" + ANO, { cache: "no-store" })).json(); } catch (_) { A = { ok: false }; }
      return pintarAno();
    }
    try { D = await (await fetch("/api/orcamento?mes=" + MES, { cache: "no-store" })).json(); } catch (_) { D = { ok: false }; }
    pintar();
  }

  const visaoHtml = () => `<div class="seg" role="group" aria-label="Ver o orçamento por">${[["mes", "Mês"], ["ano", "Ano"], ["busca", "Busca"]].map(([v, r]) =>
    `<button type="button" class="seg-btn ${VISAO === v ? "on" : ""}" data-orc-visao="${v}" aria-pressed="${VISAO === v}">${r}</button>`).join("")}</div>`;
  const sinal = (v) => v < -0.004 ? "neg" : v > 0.004 ? "pos" : "";

  function pintarBusca() {
    const root = $("#orc-root");
    if (!root) return;
    const ativos = Object.keys(F).filter((k) => k !== "q").length;
    const sel = (nome, vazio, ops) => `<select name="${nome}"><option value="">${vazio}</option>${ops.map(([v, r]) =>
      `<option value="${e(v)}" ${String(F[nome] ?? "") === String(v) ? "selected" : ""}>${e(r)}</option>`).join("")}</select>`;
    const lista = !B?.ok ? `<div class="card"><p class="neg">${e(B?.erro || "Não consegui buscar.")}</p></div>` : `
      ${UI.faixa([
        { rot: "Encontrados", val: String(B.total), sub: B.total > B.mostrando ? `mostrando os ${B.mostrando} mais recentes` : "em todos os meses" },
        { rot: "Despesas", val: UI.dinheiro(B.despesas), sub: "soma do que foi encontrado" },
        { rot: "Entradas", val: UI.dinheiro(B.entradas), cls: B.entradas > 0.004 ? "pos" : "", sub: "renda extra; a renda base não entra" },
      ])}
      ${B.itens.length ? `<p class="muted orc-busca-dica">Clique na data para abrir o mês do lançamento.</p>` : ""}
      ${B.por_tag.length ? `<div class="card"><div class="card-head-row"><div><h3>Por tag</h3><p class="muted">Soma das despesas encontradas em cada tag. Clique para filtrar.</p></div></div>
        <div class="orc-tags-soma">${B.por_tag.map((t) => `<button type="button" class="pill-btn" data-orc-tag="${e(t.tag)}">#${e(t.tag)} <b class="num">${brl(t.total)}</b> <small>${t.n}</small></button>`).join("")}</div></div>` : ""}
      <div class="card">
        ${B.itens.length ? `<div class="table-wrap"><table><thead><tr><th>Data</th><th>Descrição</th><th class="so-largo">Categoria</th><th class="num">Valor</th><th></th></tr></thead>
          <tbody>${B.itens.map((x) => `<tr><td class="num mov-data"><button type="button" class="link-btn num" data-orc-ir="${x.mes}" title="Abrir ${nomeMes(x.mes)}">${dataBR(x.data)}/${x.data.slice(2, 4)}</button></td><td>${e(x.descricao)}${tagsHtml(x.tags)}</td>
            <td class="so-largo">${x.tipo === "entrada" ? `<span class="orc-selo">entrada</span>` : e(x.categoria || "—")}</td>
            <td class="num ${x.tipo === "entrada" ? "pos" : ""}">${x.tipo === "entrada" ? "+" : ""}${brl(x.valor)}</td>
            <td class="num orc-linha-acoes"><button type="button" class="link-btn" data-orc-editar="${x.tipo}/${x.id}" aria-label="Editar ${e(x.descricao)}">editar</button></td></tr>`).join("")}</tbody></table></div>`
          : `<p class="muted orc-vazio">Nada encontrado com esses filtros.</p>`}
      </div>`;
    root.innerHTML = `
      <div class="orc-topo"><div class="orc-nav">${visaoHtml()}</div>
        <div class="card-acoes"><button type="button" class="pill-btn" data-orc-salvar-filtro>Salvar filtro</button></div></div>
      ${LISTAS.filtros.length ? `<div class="orc-filtros" role="group" aria-label="Filtros salvos">${LISTAS.filtros.map((x) => `<span class="orc-filtro">
        <button type="button" class="pill-btn" data-orc-filtro="${x.id}">${e(x.nome)}</button><button type="button" class="link-btn mov-apagar" data-orc-filtro-apagar="${x.id}" aria-label="Apagar o filtro ${e(x.nome)}">×</button></span>`).join("")}</div>` : ""}
      <div class="card orc-busca-form" id="orc-busca-form">
        <div class="orc-busca-linha">
          ${F.q ? `<p class="orc-busca-q">Texto da busca do topo: <b>“${e(F.q)}”</b> <button type="button" class="link-btn" data-orc-limpar-q>limpar</button></p>`
            : `<p class="muted orc-busca-q">Digite na busca do topo para procurar pela descrição. Use #tag para procurar por tag.</p>`}
          <div class="card-acoes">${ativos ? `<button type="button" class="link-btn" data-orc-limpar>Limpar filtros</button>` : ""}
            <button type="button" class="pill-btn" data-orc-filtros aria-expanded="${FILTROS_ABERTOS}">Filtros${ativos ? ` · ${ativos}` : ""}</button></div>
        </div>
        ${FILTROS_ABERTOS ? `<div class="orc-busca-campos">
          <label class="fld"><span>De</span><input type="month" name="de" value="${e(F.de || "")}"></label>
          <label class="fld"><span>Até</span><input type="month" name="ate" value="${e(F.ate || "")}"></label>
          <label class="fld"><span>Valor mínimo, em R$</span><input name="min" inputmode="decimal" autocomplete="off" value="${e(F.min || "")}"></label>
          <label class="fld"><span>Valor máximo, em R$</span><input name="max" inputmode="decimal" autocomplete="off" value="${e(F.max || "")}"></label>
          <label class="fld fld-wide"><span>Categoria</span>${sel("categoria", "Todas", LISTAS.categorias.map((c) => [c.id, c.nome]))}</label>
          <label class="fld fld-wide"><span>Tag</span>${sel("tag", "Todas", LISTAS.tags.map((t) => [t, "#" + t]))}</label>
          <label class="fld fld-wide"><span>Tipo</span>${sel("tipo", "Despesas e entradas", [["despesas", "Só despesas"], ["entradas", "Só entradas"]])}</label>
        </div>` : ""}
      </div>
      ${lista}`;
  }

  function abrirSalvarFiltro() {
    if (!Object.keys(F).length) { window.toast?.("Escreva algo na busca do topo ou escolha um filtro antes de salvar.", "erro"); return; }
    window.abrirGaveta({
      titulo: "Salvar filtro",
      ajuda: "O texto da busca e os filtros de agora viram um botão no alto da Busca.",
      campos: `<label class="fld fld-wide"><span>Nome</span><input name="nome" maxlength="40" placeholder="Mercado do ano" required></label>`,
      enviar: "Salvar",
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/filtro", { nome: v.nome, filtro: F });
        if (!r.ok) { dlg.erro(r.erro); return false; }
        window.toast?.("Filtro salvo.", "ok");
        carregar();
      },
    });
  }

  // a busca do topo, dentro do Orçamento, procura em todos os meses; apagar o texto volta para onde estava
  let gsTimer = null;
  gs?.addEventListener("input", () => {
    if (!naAba()) return;
    clearTimeout(gsTimer);
    gsTimer = setTimeout(() => {
      const q = gs.value.trim();
      if (q) { if (VISAO !== "busca") { VOLTA = VISAO; VISAO = "busca"; } F.q = q; }
      else { delete F.q; if (VISAO === "busca" && !Object.keys(F).length) VISAO = VOLTA; }
      carregar();
    }, 200);
  });
  // fora do Orçamento, a lista de ativos do topo ganha um atalho para a busca no orçamento
  window.aoBuscarGlobal = async (q, dd) => {
    if (naAba()) return;
    const r = await fetch("/api/orcamento/busca?" + new URLSearchParams({ q })).then((x) => x.json()).catch(() => null);
    if (!r?.ok || !r.total || gs.value.trim() !== q) return;
    dd.querySelector(".gs-orc")?.remove();
    dd.insertAdjacentHTML("beforeend", `<button type="button" class="gs-orc" data-gs-orc="${e(q)}">Buscar “${e(q)}” no orçamento <span class="muted">${r.total} ${r.total === 1 ? "lançamento" : "lançamentos"}</span></button>`);
  };
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-gs-orc]");
    if (!b) return;
    b.closest(".global-search-dd")?.classList.add("hidden");
    F = { q: b.dataset.gsOrc }; VOLTA = "mes"; VISAO = "busca";
    irParaAba("orcamento");
    carregar();
  });
  // div e não form: todo <form> do app vira ficha fechada atrás de um botão
  document.addEventListener("change", (ev) => {
    const f = ev.target.closest("#orc-busca-form");
    if (!f) return;
    const n = { ...(F.q ? { q: F.q } : {}) };   // com os campos fechados, change não chega aqui: os filtros de F ficam
    f.querySelectorAll("input[name], select[name]").forEach((c) => { if (c.value.trim()) n[c.name] = c.value.trim(); });
    F = n; carregar();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.matches?.("#orc-busca-form input")) { ev.preventDefault(); ev.target.dispatchEvent(new Event("change", { bubbles: true })); }
  });

  function pintarAno() {
    const root = $("#orc-root");
    if (!root) return;
    if (!A?.ok) { root.innerHTML = `<div class="card"><p class="neg">${e(A?.erro || "Não consegui abrir o ano.")}</p></div>`; return; }
    const ate = A.ate ? MESES[+A.ate.slice(5, 7) - 1] : null;
    const dif = (c) => {
      const d = c.diferenca, q = c.pct_usado == null ? 0 : Math.abs(100 - c.pct_usado);
      const p = q >= 0.05 ? ` · ${pct(q)} ${d < 0 ? "acima" : "abaixo"}` : "";   // 1 centavo além do orçado arredonda para 0%
      return `<b class="${sinal(d)}">${brl(Math.abs(d))}</b><small>${d < -0.004 ? "passou" : "sobrou"}${p}</small>`;
    };
    root.innerHTML = `
      <div class="orc-topo"><div class="orc-nav">${visaoHtml()}
        <div class="orc-mes" role="group" aria-label="Ano do orçamento">
          <button type="button" class="icon-btn" data-orc-ano="-1" aria-label="Ano anterior">‹</button>
          <h3>${e(A.ano)}</h3>
          <button type="button" class="icon-btn" data-orc-ano="1" aria-label="Próximo ano">›</button>
        </div></div></div>
      ${UI.faixa([
        { rot: "Renda do ano", val: UI.dinheiro(A.renda), sub: ate ? (ate === "janeiro" ? "só janeiro" : `janeiro a ${ate}`) : "o ano ainda não começou" },
        { rot: "Gasto", val: UI.dinheiro(A.gasto), sub: A.metas > 0.004 ? `${brl(A.metas)} dele foi para metas` : "todas as despesas" },
        { rot: "Economia", val: UI.dinheiro(A.economia), cls: sinal(A.economia), sub: A.pct_economia != null ? `${pct(A.pct_economia)} da renda` : "sobra mais o que foi para metas" },
        ...(A.aporte ? [{ rot: "Aportado na carteira", val: UI.dinheiro(A.aporte.feito), sub: `de ${brl(A.aporte.planejado)} planejados em ${e(A.aporte.categoria)}` }] : []),
      ])}
      <div class="card">
        <div class="card-head-row"><div><h3>Mês a mês</h3>
          <p class="muted">Economia é o que sobrou mais o que foi para metas. Clique no mês para abrir.</p></div></div>
        <div class="table-wrap"><table class="orc-ano"><thead><tr><th>Mês</th><th class="num so-largo">Renda</th><th class="num">Gasto</th><th class="num">Economia</th>${A.aporte ? `<th class="num so-largo">Aportado</th>` : ""}</tr></thead>
          <tbody>${A.meses.map((x) => `<tr class="${x.futuro ? "futuro" : ""}">
            <td><button type="button" class="link-btn" data-orc-ir="${x.mes}">${MESES[+x.mes.slice(5, 7) - 1]}</button>${x.futuro && !x.vazio ? ` <span class="orc-selo">previsto</span>` : ""}</td>
            ${x.vazio ? `<td class="num so-largo">—</td><td class="num">—</td><td class="num">—</td>`
              : `<td class="num so-largo">${brl(x.renda)}</td><td class="num">${brl(x.gasto)}</td><td class="num ${x.futuro ? "" : sinal(x.economia)}">${brl(x.economia)}</td>`}${A.aporte ? `<td class="num so-largo">${x.aportado ? brl(x.aportado) : "—"}</td>` : ""}</tr>`).join("")}</tbody>
          <tfoot><tr><th>${ate && ate !== "dezembro" ? `Até ${ate}` : "Total"}</th><th class="num so-largo">${brl(A.renda)}</th><th class="num">${brl(A.gasto)}</th><th class="num ${sinal(A.economia)}">${brl(A.economia)}</th>${A.aporte ? `<th class="num so-largo">${brl(A.aporte.feito)}</th>` : ""}</tr></tfoot>
        </table></div>
      </div>
      <div class="card">
        <div class="card-head-row"><div><h3>Orçado × real</h3>
          <p class="muted">Orçado é a fatia da renda de cada mês, somada no ano${ate && ate !== "dezembro" ? ` até ${ate}` : ""}.</p></div></div>
        ${A.categorias.length ? `<div class="table-wrap"><table class="orc-ano"><thead><tr><th>Categoria</th><th class="num">Orçado</th><th class="num so-largo">Real</th><th class="num">Diferença</th></tr></thead>
          <tbody>${A.categorias.map((c) => `<tr><td>${e(c.nome)}</td><td class="num">${brl(c.orcado)}</td><td class="num so-largo">${brl(c.real)}</td><td class="num orc-dif">${dif(c)}</td></tr>`).join("")}</tbody></table></div>`
          : `<p class="muted orc-vazio">Nenhum mês deste ano tem orçamento. Volte para <b>Mês</b> e informe a renda.</p>`}
      </div>`;
  }

  function pintar() {
    const root = $("#orc-root");
    if (!root) return;
    if (!D?.ok) { root.innerHTML = `<div class="card"><p class="neg">${e(D?.erro || "Não consegui abrir o orçamento.")}</p></div>`; return; }
    const livre = Math.max(0, 100 - D.pct_total);
    root.innerHTML = `
      <div class="orc-topo">
        <div class="orc-nav">${visaoHtml()}
        <div class="orc-mes" role="group" aria-label="Mês do orçamento">
          <button type="button" class="icon-btn" data-orc-mes="-1" aria-label="Mês anterior">‹</button>
          <h3>${nomeMes(D.mes)}</h3>
          <button type="button" class="icon-btn" data-orc-mes="1" aria-label="Próximo mês">›</button>
        </div></div>
        <div class="card-acoes"><button type="button" class="pill-btn" data-orc="renda">Renda do mês</button>
          <button type="button" class="pill-btn" data-orc="categorias">Categorias</button>
          <button type="button" class="pill-btn" data-orc="regras">Regras</button>
          <label class="pill-btn orc-arquivo">Importar extrato<input type="file" id="orc-extrato" accept=".csv,.xlsx,.ofx,.qif,.sta,.mt940,.txt" hidden></label>
          <button type="button" class="pill-btn pill-orange" data-orc="despesa">Lançar despesa</button></div>
      </div>
      ${UI.faixa([
        { rot: "Renda do mês", val: UI.dinheiro(D.renda), sub: D.rendas.length ? `base ${brl(D.renda_base)} + ${D.rendas.length} ${D.rendas.length === 1 ? "extra" : "extras"}` : D.renda ? "renda base" : "informe a renda em Renda do mês" },
        { rot: "Gasto", val: UI.dinheiro(D.gasto), sub: `${D.despesas.length} ${D.despesas.length === 1 ? "despesa" : "despesas"}` },
        { rot: "Sobra", val: UI.dinheiro(D.sobra), cls: D.sobra < 0 ? "neg" : D.sobra > 0 ? "pos" : "", sub: D.sobra < 0 ? "gastou mais do que entrou" : "renda menos o gasto" },
      ])}
      <div class="card orc-cats">
        <div class="card-head-row"><div><h3>Para onde vai a renda</h3>
          <p class="muted">Cada categoria tem uma fatia da renda do mês.${livre > 0.004 ? ` ${pct(livre)} da renda ainda não tem categoria.` : ""}</p></div></div>
        <ul class="orc-lista">${D.categorias.map((c) => {
          const uso = c.limite > 0 ? c.gasto / c.limite : c.gasto > 0 ? 2 : 0;
          return `<li class="${c.saldo < -0.004 ? "estourou" : ""}">
            <div class="orc-cat-nome"><b>${e(c.nome)}</b><small>${pct(c.pct)} da renda</small></div>
            <div class="orc-barra" role="img" aria-label="${e(c.nome)}: ${brl(c.gasto)} gastos de ${brl(c.limite)}"><i style="width:${Math.min(100, uso * 100).toFixed(1)}%"></i></div>
            <div class="orc-cat-num num"><b>${brl(c.gasto)}</b><small>de ${brl(c.limite)}</small></div>
            <div class="orc-cat-saldo num"><b>${c.saldo < -0.004 ? "passou " + brl(-c.saldo) : brl(c.saldo)}</b><small>${c.saldo < -0.004 ? "acima do limite" : "disponível"}</small></div>
          </li>`; }).join("")}</ul>
      </div>
      ${aporteHtml()}
      ${metasHtml()}
      ${assinaturasHtml()}
      <div class="card">
        <div class="card-head-row"><div><h3>Despesas de ${MESES[+D.mes.slice(5, 7) - 1]}</h3></div></div>
        ${D.despesas.length ? `<div class="table-wrap"><table><thead><tr><th>Data</th><th>Descrição</th><th class="so-largo">Categoria</th><th class="num">Valor</th><th></th></tr></thead>
          <tbody>${D.despesas.map((x) => `<tr><td class="num mov-data">${dataBR(x.data)}</td><td>${e(x.descricao)}${x.assinatura_id ? ` <span class="orc-selo">assinatura</span>` : ""}${x.meta_id ? ` <span class="orc-selo">meta</span>` : ""}${tagsHtml(x.tags)}</td><td class="so-largo">${e(x.categoria || "—")}</td><td class="num">${brl(x.valor)}</td>
            <td class="num orc-linha-acoes"><button type="button" class="link-btn" data-orc-editar="despesa/${x.id}" aria-label="Editar ${e(x.descricao)}">editar</button>${x.proximas ? `<span class="orc-apagar-parc"><button type="button" class="link-btn mov-apagar" data-orc-apagar="despesa/${x.id}">apagar só esta</button><button type="button" class="link-btn mov-apagar" data-orc-apagar="parcelas/${x.id}">${x.proximas === 1 ? "apagar esta e a próxima" : `apagar esta e as ${x.proximas} próximas`}</button></span>`
              : `<button type="button" class="link-btn mov-apagar" data-orc-apagar="despesa/${x.id}">apagar</button>`}</td></tr>`).join("")}</tbody></table></div>`
          : `<p class="muted orc-vazio">Nenhuma despesa lançada neste mês. Use <b>Lançar despesa</b>; ela entra na categoria e o disponível se ajusta.</p>`}
      </div>`;
  }

  function aporteHtml() {
    const a = D.aporte;
    const head = (texto, botao) => `<div class="card-head-row"><div><h3>Aporte na carteira</h3><p class="muted">${texto}</p></div>
      <div class="card-acoes">${botao}</div></div>`;
    if (!a) return `<div class="card orc-aporte">${head("Escolha a categoria que separa o dinheiro para investir. O app compara com as compras e vendas lançadas na Carteira.",
      `<button type="button" class="pill-btn" data-orc="aporte">Escolher categoria</button>`)}</div>`;
    const plan = a.planejado > 0.004, uso = plan ? Math.min(1, Math.max(0, a.feito / a.planejado)) : 0;
    const s = !plan ? { b: a.feito ? brl(a.feito) : "nada planejado", s: `${e(a.categoria)} não tem fatia da renda neste mês` }
      : a.falta > 0.004 ? { b: "faltam " + brl(a.falta), s: a.feito < 0 ? "vendeu mais do que comprou" : "para chegar no planejado" }
      : { b: a.falta < -0.004 ? "passou " + brl(-a.falta) : "no planejado", s: a.falta < -0.004 ? "acima do planejado" : "aportou o valor certo", cls: "pos" };
    return `<div class="card orc-aporte">
      ${head(`Compras menos vendas da Carteira neste mês, com os custos da nota, comparadas com a fatia de <b>${e(a.categoria)}</b>. A posição inicial não conta como aporte.`,
        `<button type="button" class="pill-btn" data-orc-carteira>Ver compras e vendas</button><button type="button" class="pill-btn" data-orc="aporte">Trocar categoria</button>`)}
      <ul class="orc-lista"><li class="${plan && a.falta <= 0.004 ? "feita" : ""}">
        <div class="orc-cat-nome"><b>Aportado</b><small>planejado em ${e(a.categoria)}</small></div>
        <div class="orc-barra" role="img" aria-label="Aportado ${brl(a.feito)} de ${brl(a.planejado)} planejados"><i style="width:${(uso * 100).toFixed(1)}%"></i></div>
        <div class="orc-cat-num num"><b>${brl(a.feito)}</b><small>de ${brl(a.planejado)}</small></div>
        <div class="orc-cat-saldo num"><b class="${s.cls || ""}">${s.b}</b><small>${s.s}</small></div>
      </li></ul>
      ${a.fora ? `<p class="muted orc-aporte-fora">${a.fora} ${a.fora === 1 ? "operação em outra moeda ficou" : "operações em outra moeda ficaram"} de fora da conta.</p>` : ""}
    </div>`;
  }

  function abrirAporte() {
    window.abrirGaveta({
      titulo: "Aporte na carteira",
      ajuda: "A fatia dessa categoria é o aporte planejado do mês. O app compara com as compras menos as vendas lançadas na Carteira. Nada é lançado sozinho nos dois lados.",
      campos: `<label class="fld fld-wide"><span>Categoria do aporte</span><select name="categoria_id">
        ${D.categorias_aporte.map((c) => `<option value="${c.id}" ${D.aporte?.categoria_id === c.id ? "selected" : ""}>${e(c.nome)}</option>`).join("")}
        <option value="0" ${D.aporte ? "" : "selected"}>Nenhuma (não comparar)</option></select></label>`,
      enviar: "Salvar",
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/aporte", v);
        if (!r.ok) { dlg.erro(r.erro); return false; }
        window.toast?.("Categoria do aporte salva.", "ok");
        carregar();
      },
    });
  }

  function metasHtml() {
    const ms = D.metas || [];
    const situacao = (m) => m.falta <= 0 ? { b: "meta atingida", s: m.guardado > m.alvo ? `${brl(m.guardado - m.alvo)} além do alvo` : "chegou no valor" }
      : m.atrasada ? { b: "faltam " + brl(m.falta), s: "o prazo passou" }
      : m.por_mes ? { b: brl(m.por_mes) + " por mês", s: `faltam ${brl(m.falta)}` }
      : { b: "faltam " + brl(m.falta), s: "sem prazo" };
    return `<div class="card orc-metas">
      <div class="card-head-row"><div><h3>Metas de economia</h3>
        <p class="muted">${ms.length ? "O depósito numa meta entra como despesa na categoria que você escolher; a retirada volta como renda extra." : "Viagem, reserva, carro: defina o valor e, se quiser, o prazo. Cada depósito sai da sobra do mês."}</p></div>
        <div class="card-acoes"><button type="button" class="pill-btn" data-orc-meta="nova">Nova meta</button></div></div>
      ${ms.length ? `<ul class="orc-metas-lista">${ms.map((m) => { const s = situacao(m), uso = Math.min(1, m.guardado / m.alvo); return `<li class="${m.falta <= 0 ? "feita" : m.atrasada ? "atrasada" : ""}">
          <div class="orc-cat-nome"><b>${e(m.nome)}</b><small>${m.prazo ? "até " + nomeMes(m.prazo) : "sem prazo"}</small></div>
          <div class="orc-barra" role="img" aria-label="${e(m.nome)}: ${brl(m.guardado)} de ${brl(m.alvo)}"><i style="width:${(uso * 100).toFixed(1)}%"></i></div>
          <div class="orc-cat-num num"><b>${brl(m.guardado)}</b><small>de ${brl(m.alvo)}</small></div>
          <div class="orc-cat-saldo num"><b>${s.b}</b><small>${s.s}</small></div>
          <div class="orc-ass-acoes"><button type="button" class="link-btn" data-orc-mov="deposito" data-meta="${m.id}">depositar</button>${m.guardado > 0 ? `<button type="button" class="link-btn" data-orc-mov="retirada" data-meta="${m.id}">retirar</button>` : ""}<button type="button" class="link-btn" data-orc-meta="${m.id}">editar</button></div>
        </li>`; }).join("")}</ul>` : ""}
    </div>`;
  }

  function abrirMeta(m) {
    window.abrirGaveta({
      titulo: m ? m.nome : "Nova meta",
      ajuda: "Com prazo, o app mostra quanto guardar por mês para chegar lá, contando o mês atual. Mudar o valor ou o prazo não mexe nos depósitos já feitos.",
      campos: `<input type="hidden" name="id" value="${m ? m.id : ""}">
        <label class="fld fld-wide"><span>Nome</span><input name="nome" value="${e(m?.nome || "")}" maxlength="80" placeholder="Viagem" required></label>
        <label class="fld"><span>Valor da meta, em R$</span><input name="alvo" inputmode="decimal" autocomplete="off" value="${m ? m.alvo.toLocaleString("pt-BR", { minimumFractionDigits: 2 }) : ""}" placeholder="10.000,00" required></label>
        <label class="fld"><span>Prazo (opcional)</span><input name="prazo" type="month" value="${m?.prazo || ""}" placeholder="AAAA-MM" pattern="\\d{4}-\\d{2}"></label>
        ${m ? `<div class="orc-extras"><strong>Depósitos e retiradas</strong>
          ${m.movimentos.length ? `<ul class="lc-linhas">${m.movimentos.map((x) => `<li><span class="num">${dataBR(x.data)}/${x.data.slice(2, 4)}</span><span>${x.valor < 0 ? "retirada" : "depósito"}</span><span class="num lc-q ${x.valor < 0 ? "neg" : ""}">${x.valor < 0 ? "−" + brl(-x.valor) : brl(x.valor)}</span>
            <button type="button" class="link-btn mov-apagar" data-orc-apagar-mov="${x.id}">apagar</button></li>`).join("")}</ul>` : `<p class="muted">Nenhum ainda.</p>`}</div>` : ""}`,
      extra: m ? `<button type="button" class="link-btn mov-apagar" data-orc-arquivar="${m.id}">Tirar da lista</button>` : "",
      enviar: m ? "Salvar meta" : "Criar meta",
      aoAbrir: (dlg) => dlg.addEventListener("click", async (ev) => {
        const b = ev.target.closest("[data-orc-apagar-mov], [data-orc-arquivar]");
        if (!b) return;
        if (!b.dataset.confirma) { b.dataset.confirma = "1"; b.textContent = b.dataset.orcArquivar ? "tirar mesmo?" : "apagar mesmo?"; b.classList.add("perigo"); return; }
        const r = b.dataset.orcArquivar ? await manda("/api/orcamento/arquivar-meta", { id: b.dataset.orcArquivar })
          : await manda("/api/orcamento/meta-movimento/" + b.dataset.orcApagarMov, null, "DELETE");
        if (!r.ok) { dlg.erro(r.erro || "Não deu para apagar."); return; }
        if (b.dataset.orcArquivar) { window.toast?.("Meta tirada da lista. Os depósitos continuam como despesas nos meses deles.", "ok"); dlg.close(); }
        else b.closest("li").remove();
        carregar();
      }),
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/meta", v);
        if (!r.ok) { dlg.erro(r.erro); return false; }
        window.toast?.(m ? "Meta salva." : "Meta criada. Use depositar para guardar dinheiro nela.", "ok");
        carregar();
      },
    });
  }

  function abrirMovimento(m, tipo) {
    const hoje = hojeISO(), dia = MES === hoje.slice(0, 7) ? hoje : MES + "-01";
    const padrao = (D.categorias.find((c) => /invest/i.test(c.nome)) || D.categorias[0])?.id;
    const dep = tipo === "deposito";
    window.abrirGaveta({
      titulo: `${dep ? "Depositar em" : "Retirar de"} ${m.nome}`,
      ajuda: dep ? "O depósito entra como despesa na categoria escolhida e sai da sobra do mês da data." : `A meta tem ${brl(m.guardado)} guardados. A retirada volta para o mês da data como renda extra.`,
      campos: `<label class="fld"><span>Valor, em R$</span><input name="valor" inputmode="decimal" autocomplete="off" placeholder="${dep && m.por_mes ? String(m.por_mes.toFixed(2)).replace(".", ",") : "500,00"}" required></label>
        <label class="fld"><span>Data</span><input name="data" type="date" value="${dia}" required></label>
        ${dep ? `<label class="fld fld-wide"><span>Categoria</span><select name="categoria_id">${D.categorias.map((c) => `<option value="${c.id}" ${c.id === padrao ? "selected" : ""}>${e(c.nome)}</option>`).join("")}</select></label>` : ""}`,
      enviar: dep ? "Depositar" : "Retirar",
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/meta-movimento", { ...v, meta_id: m.id, tipo });
        if (!r.ok) { dlg.erro(r.erro); return false; }
        window.toast?.(dep ? "Depósito feito." : "Retirada feita.", "ok");
        MES = r.mes; carregar();
      },
    });
  }

  const FREQ = { mensal: "por mês", trimestral: "a cada 3 meses", anual: "por ano" };
  function assinaturasHtml() {
    const as = D.assinaturas || [], sem = D.assinaturas_sem_categoria || [];
    return `<div class="card orc-ass">
      <div class="card-head-row"><div><h3>Assinaturas</h3>
        <p class="muted">${as.some((a) => a.ativa) ? `${brl(D.recorrente_mes)} por mês em cobranças recorrentes. Cada cobrança vira despesa sozinha no mês dela.` : "Streaming, academia, seguro: cadastre uma vez e a cobrança vira despesa todo mês sozinha."}</p>
        ${sem.length ? `<p class="orc-aviso-ass">${e(sem.join(", "))}: a categoria não faz parte deste mês, e a cobrança não entrou. Edite a assinatura e escolha outra categoria.</p>` : ""}</div>
        <div class="card-acoes"><button type="button" class="pill-btn" data-orc-ass="nova">Nova assinatura</button></div></div>
      ${as.length ? `<ul class="orc-ass-lista">${as.map((a) => `<li class="${a.fim ? "off" : ""}">
          <div class="orc-cat-nome"><b>${e(a.nome)}</b><small>${e(a.categoria || "—")} · dia ${a.dia}</small></div>
          <div class="orc-cat-num num"><b>${brl(a.valor)}</b><small>${FREQ[a.frequencia] || ""}</small></div>
          <div class="orc-cat-saldo"><small>${a.fim ? "cancelada · última cobrança em " + nomeMes(a.fim) : a.proxima ? "próxima em " + nomeMes(a.proxima) : ""}</small></div>
          <div class="orc-ass-acoes">${a.fim ? "" : `<button type="button" class="link-btn" data-orc-ass="${a.id}">editar</button><button type="button" class="link-btn mov-apagar" data-orc-cancelar="${a.id}">cancelar</button>`}</div>
        </li>`).join("")}</ul>` : ""}
    </div>`;
  }

  function abrirAssinatura(a) {
    const opcoes = D.categorias.map((c) => `<option value="${c.id}" ${a && a.categoria_id === c.id ? "selected" : ""}>${e(c.nome)}</option>`).join("");
    window.abrirGaveta({
      titulo: a ? a.nome : "Nova assinatura",
      ajuda: "A cobrança vira despesa no mês dela, a partir do início, até o mês atual. Mudar valor ou categoria vale para as próximas cobranças; as que já venceram ficam como foram. Mudar a frequência ou o início de uma assinatura que já cobra recomeça no mês que vem.",
      campos: `<input type="hidden" name="id" value="${a ? a.id : ""}">
        <label class="fld fld-wide"><span>Nome</span><input name="nome" value="${e(a?.nome || "")}" maxlength="80" placeholder="Streaming" required></label>
        <label class="fld"><span>Valor, em R$</span><input name="valor" inputmode="decimal" value="${a ? String(a.valor).replace(".", ",") : ""}" placeholder="39,90" required></label>
        <label class="fld"><span>Frequência</span><select name="frequencia">${Object.entries({ mensal: "Mensal", trimestral: "Trimestral", anual: "Anual" }).map(([v, t]) => `<option value="${v}" ${(a?.frequencia || "mensal") === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <label class="fld"><span>Dia da cobrança</span><input name="dia" type="number" min="1" max="31" value="${a?.dia || 10}" required></label>
        <label class="fld"><span>Primeira cobrança</span><input name="inicio" type="month" value="${a?.inicio || MES}" placeholder="AAAA-MM" pattern="\\d{4}-\\d{2}" required></label>
        <label class="fld fld-wide"><span>Categoria</span><select name="categoria_id">${opcoes}</select></label>`,
      enviar: a ? "Salvar assinatura" : "Criar assinatura",
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/assinatura", v);
        if (!r.ok) { dlg.erro(r.erro); return false; }
        window.toast?.(a ? "Assinatura salva." : "Assinatura criada. As cobranças até este mês já entraram como despesa.", "ok");
        carregar();
      },
    });
  }

  const campoReais = (v) => v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function abrirEditarDespesa(x) {
    const cats = VISAO === "busca" ? LISTAS.categorias : D.categorias;
    // categoria arquivada depois continua valendo nos meses de antes
    const opcoes = cats.some((c) => c.id === x.categoria_id) ? cats : [{ id: x.categoria_id, nome: x.categoria || "—" }, ...cats];
    window.abrirGaveta({
      titulo: "Editar despesa",
      ajuda: `${x.parcelas ? "A mudança vale só para esta parcela. " : x.assinatura_id ? "A mudança vale só para esta cobrança; as próximas seguem a assinatura. " : x.meta_id ? "É um depósito de meta: o valor guardado nela muda junto. " : ""}Mudar a data para outro mês leva a despesa para lá.`,
      campos: `<label class="fld"><span>Valor, em R$</span><input name="valor" inputmode="decimal" autocomplete="off" value="${campoReais(x.valor)}" required></label>
        <label class="fld"><span>Data</span><input name="data" type="date" value="${x.data}" required></label>
        <label class="fld fld-wide"><span>Descrição</span><input name="descricao" autocomplete="off" value="${e(x.descricao)}" required></label>
        <label class="fld fld-wide"><span>Categoria</span><select name="categoria_id">${opcoes.map((c) => `<option value="${c.id}" ${c.id === x.categoria_id ? "selected" : ""}>${e(c.nome)}</option>`).join("")}</select></label>
        <label class="fld fld-wide"><span>Tags, separadas por espaço</span><input name="tags" autocomplete="off" value="${e((x.tags || []).map((t) => "#" + t).join(" "))}" placeholder="#viagem #casa"></label>`,
      enviar: "Salvar despesa",
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/despesa", { ...v, id: x.id });
        if (!r.ok) { dlg.erro(r.erro || "Não deu para salvar."); return false; }
        window.toast?.(r.mes === x.data.slice(0, 7) ? "Despesa salva." : `Despesa levada para ${nomeMes(r.mes)}.`, "ok");
        carregar();
      },
    });
  }

  function abrirEditarRenda(x, aoSalvar) {
    window.abrirGaveta({
      titulo: "Editar renda extra", ajuda: "Mudar a data para outro mês leva a renda para lá.",
      campos: `<label class="fld"><span>Valor, em R$</span><input name="valor" inputmode="decimal" autocomplete="off" value="${campoReais(x.valor)}" required></label>
        <label class="fld"><span>Data</span><input name="data" type="date" value="${x.data}" required></label>
        <label class="fld fld-wide"><span>Descrição</span><input name="descricao" autocomplete="off" value="${e(x.descricao)}" required></label>`,
      enviar: "Salvar renda",
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/renda-extra", { ...v, id: x.id });
        if (!r.ok) { dlg.erro(r.erro || "Não deu para salvar."); return false; }
        window.toast?.(r.mes === x.data.slice(0, 7) ? "Renda salva." : `Renda levada para ${nomeMes(r.mes)}.`, "ok");
        aoSalvar?.(r);
        carregar();
      },
    });
  }

  function abrirDespesa() {
    const hoje = hojeISO(), dia = MES === hoje.slice(0, 7) ? hoje : MES + "-01";
    window.abrirGaveta({
      titulo: "Lançar despesa", ajuda: "O valor sai da fatia da categoria no mês da data. Compra parcelada: informe o total e o número de parcelas; cada mês recebe a sua.",
      campos: `<label class="fld"><span data-orc-rot-valor>Valor, em R$</span><input name="valor" inputmode="decimal" autocomplete="off" placeholder="120,00" required></label>
        <label class="fld"><span>Data</span><input name="data" type="date" value="${dia}" required></label>
        <label class="fld"><span>Parcelas</span><input name="parcelas" type="number" min="1" max="72" value="1" inputmode="numeric"></label>
        <p class="orc-parc-conta" id="orc-parc-conta" aria-live="polite"></p>
        <label class="fld fld-wide"><span>Descrição</span><input name="descricao" autocomplete="off" placeholder="Mercado" maxlength="120" required></label>
        <label class="fld fld-wide"><span>Categoria</span><select name="categoria_id">${D.categorias.map((c) => `<option value="${c.id}">${e(c.nome)}</option>`).join("")}</select></label>
        <label class="fld fld-wide"><span>Tags (opcional)</span><input name="tags" autocomplete="off" placeholder="#viagem #casa"></label>`,
      enviar: "Lançar despesa",
      aoAbrir: (dlg, form) => {
        // a regra que casa com a descrição escolhe a categoria, até a pessoa mudar a categoria à mão
        let mexeu = false;
        form.categoria_id.addEventListener("change", () => { mexeu = true; });   // atribuir .value por código não dispara change
        form.descricao.addEventListener("input", () => {
          const cid = mexeu ? null : regraPara(form.descricao.value);
          if (cid && D.categorias.some((c) => c.id === cid)) form.categoria_id.value = String(cid);
        });
        const conta = () => {
          const n = Math.trunc(Number(form.parcelas.value) || 1), v = num(form.valor.value);
          dlg.querySelector("[data-orc-rot-valor]").textContent = n > 1 ? "Valor total da compra, em R$" : "Valor, em R$";
          dlg.querySelector("#orc-parc-conta").textContent = n > 1 && v > 0 ? `${n} parcelas de cerca de ${brl(v / n)}, uma por mês a partir da data.` : "";
        };
        form.addEventListener("input", conta);
      },
      aoEnviar: async (v, dlg) => {
        const n = Math.trunc(Number(v.parcelas) || 1);
        const r = await manda(n > 1 ? "/api/orcamento/parcelado" : "/api/orcamento/despesa", v);
        if (!r.ok) { dlg.erro(r.erro || "Não deu para lançar."); return false; }
        window.toast?.(n > 1 ? `Compra lançada em ${r.parcelas} parcelas.` : "Despesa lançada.", "ok");
        MES = r.mes; carregar();
      },
    });
  }

  function abrirRenda() {
    const hoje = hojeISO(), dia = MES === hoje.slice(0, 7) ? hoje : MES + "-01", mes = MES, rendas = D.rendas;
    const linha = (x) => `<li data-id="${x.id}"><span class="num">${dataBR(x.data)}</span><span>${e(x.descricao)}</span><span class="num lc-q">${brl(x.valor)}</span>
            <button type="button" class="link-btn" data-orc-editar-extra aria-label="Editar ${e(x.descricao)}">editar</button><button type="button" class="link-btn mov-apagar" data-orc-apagar="renda-extra/${x.id}">apagar</button></li>`;
    const d = window.abrirGaveta({
      titulo: "Renda do mês", ajuda: `A renda base passa para os meses seguintes. Renda extra (freela, 13º, venda) vale só em ${nomeMes(MES)}.`,
      campos: `<label class="fld fld-wide"><span>Renda base, em R$</span><input name="renda_base" inputmode="decimal" autocomplete="off" value="${D.renda_base ? String(D.renda_base).replace(".", ",") : ""}" placeholder="5.000,00"></label>
        <div class="orc-extras"><strong>Renda extra</strong>
          ${rendas.length ? `<ul class="lc-linhas orc-rendas">${rendas.map(linha).join("")}</ul>` : `<p class="muted">Nenhuma neste mês.</p>`}</div>
        <label class="fld"><span>Extra: descrição</span><input name="extra_descricao" autocomplete="off" placeholder="Freela"></label>
        <label class="fld"><span>Extra: valor, em R$</span><input name="extra_valor" inputmode="decimal" autocomplete="off" placeholder="800,00"></label>
        <label class="fld"><span>Extra: data</span><input name="extra_data" type="date" value="${dia}"></label>`,
      enviar: "Salvar renda",
      aoEnviar: async (v, dlg) => {
        // o extra é o que mais recusa (descrição, data): vai primeiro, e a base só grava se ele entrou
        if (String(v.extra_valor || "").trim()) {
          const x = await manda("/api/orcamento/renda-extra", { data: v.extra_data, descricao: v.extra_descricao, valor: v.extra_valor });
          if (!x.ok) { dlg.erro(x.erro); return false; }
          // já gravado: limpa os campos para um novo envio (base corrigida) não lançar o mesmo extra duas vezes
          ["extra_descricao", "extra_valor"].forEach((k) => { dlg.querySelector(`[name="${k}"]`).value = ""; });
        }
        const r = await manda("/api/orcamento/renda", { mes: MES, renda_base: v.renda_base || "0" });
        if (!r.ok) { dlg.erro(r.erro + (String(v.extra_valor || "").trim() ? " A renda extra já foi salva." : "")); carregar(); return false; }
        window.toast?.("Renda salva.", "ok");
        carregar();
      },
    });
    d.addEventListener("click", async (ev) => {
      const li = ev.target.closest("[data-orc-editar-extra]")?.closest("li");
      if (li) {   // abre por cima: a renda base digitada e ainda não salva continua aqui
        const i = rendas.findIndex((x) => String(x.id) === li.dataset.id);
        return abrirEditarRenda(rendas[i], (r) => {
          rendas[i] = { id: r.id, data: r.data, descricao: r.descricao, valor: r.valor };
          if (r.mes === mes) li.outerHTML = linha(rendas[i]); else li.remove();
        });
      }
      const b = ev.target.closest("[data-orc-apagar]");
      if (!b) return;
      if (!b.dataset.confirma) { b.dataset.confirma = "1"; b.textContent = "apagar mesmo?"; b.classList.add("perigo"); return; }
      const r = await manda("/api/orcamento/" + b.dataset.orcApagar, null, "DELETE");
      if (!r.ok) { window.toast?.(r.erro || "Não deu para apagar.", "erro"); return; }
      b.closest("li").remove();
      carregar();
    });
  }

  function abrirCategorias() {
    let linhas = D.categorias.map((c) => ({ id: c.id, nome: c.nome, pct: c.pct }));
    const corpo = () => `${linhas.map((c, i) => `<div class="orc-cat-ed" data-i="${i}">
        <input data-k="nome" value="${e(c.nome)}" aria-label="Nome da categoria" maxlength="60">
        <input data-k="pct" value="${e(String(c.pct).replace(".", ","))}" aria-label="Porcentagem da renda" inputmode="decimal" class="num">
        <span aria-hidden="true">%</span>
        <button type="button" class="link-btn nc-tirar" data-orc-tirar="${i}" aria-label="Tirar ${e(c.nome)}">×</button></div>`).join("")}
      <button type="button" class="link-btn nc-acrescentar" data-orc-nova>+ Acrescentar categoria</button>`;
    const total = () => linhas.reduce((t, c) => t + (Number(String(c.pct).replace(",", ".")) || 0), 0);
    window.abrirGaveta({
      titulo: "Categorias", ajuda: `A divisão da renda em ${nomeMes(MES)}. A porcentagem vale deste mês em diante; os meses anteriores não mudam. O nome muda em todos os meses.`,
      campos: `<div class="orc-cats-ed" id="orc-cats-ed">${corpo()}</div><p class="orc-total" id="orc-total" aria-live="polite"></p>`,
      enviar: "Salvar categorias",
      aoAbrir: (dlg) => {
        const pinta = () => { const t = total(), el = dlg.querySelector("#orc-total"); el.textContent = t > 100.004 ? `Somam ${pct(t)}: passa de 100%.` : `Somam ${pct(t)}${t < 99.996 ? `; ${pct(100 - t)} sem categoria` : ""}.`; el.classList.toggle("neg", t > 100.004); };
        const refaz = () => { dlg.querySelector("#orc-cats-ed").innerHTML = corpo(); pinta(); };
        dlg.addEventListener("input", (ev) => { const l = ev.target.closest(".orc-cat-ed"); if (l) { linhas[+l.dataset.i][ev.target.dataset.k] = ev.target.value; pinta(); } });
        dlg.addEventListener("click", (ev) => {
          if (ev.target.closest("[data-orc-nova]")) { linhas.push({ nome: "", pct: 0 }); refaz(); dlg.querySelector(".orc-cat-ed:last-of-type input")?.focus(); return; }
          const t = ev.target.closest("[data-orc-tirar]");
          if (t) { linhas.splice(+t.dataset.orcTirar, 1); refaz(); }
        });
        pinta();
      },
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/categorias", { mes: MES, categorias: linhas });
        if (!r.ok) { dlg.erro(r.erro); return false; }
        window.toast?.("Categorias salvas.", "ok");
        carregar();
      },
    });
  }

  const sem = (t) => String(t || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  const regraPara = (desc) => { const d = sem(desc); return (D.regras || []).find((r) => sem(r.contem) && d.includes(sem(r.contem)))?.categoria_id || null; };

  function abrirRegras() {
    let linhas = (D.regras || []).map((r) => ({ contem: r.contem, categoria_id: r.categoria_id }));
    const opcoes = (sel) => D.categorias.map((c) => `<option value="${c.id}" ${c.id === +sel ? "selected" : ""}>${e(c.nome)}</option>`).join("");
    const corpo = () => (linhas.length ? linhas.map((r, i) => `<div class="orc-regra" data-i="${i}">
        <input data-k="contem" value="${e(r.contem)}" placeholder="ifood" aria-label="Texto que a descrição contém" maxlength="80">
        <span aria-hidden="true">→</span>
        <select data-k="categoria_id" aria-label="Categoria" class="sem-escolha">${opcoes(r.categoria_id)}</select>
        <button type="button" class="link-btn nc-tirar" data-orc-tirar-regra="${i}" aria-label="Tirar a regra">×</button></div>`).join("")
      : `<p class="muted">Nenhuma regra ainda.</p>`) + `<button type="button" class="link-btn nc-acrescentar" data-orc-nova-regra>+ Acrescentar regra</button>`;
    window.abrirGaveta({
      titulo: "Regras", ajuda: "Quando a descrição contém o texto (sem diferenciar maiúsculas e acentos), a despesa já vem nessa categoria: no extrato importado e ao lançar à mão. Vale a primeira que casar, de cima para baixo.",
      campos: `<div class="orc-regras" id="orc-regras">${corpo()}</div>`, enviar: "Salvar regras",
      aoAbrir: (dlg) => {
        const refaz = () => { dlg.querySelector("#orc-regras").innerHTML = corpo(); };
        dlg.addEventListener("input", (ev) => { const l = ev.target.closest(".orc-regra"); if (l) linhas[+l.dataset.i][ev.target.dataset.k] = ev.target.value; });
        dlg.addEventListener("change", (ev) => { const l = ev.target.closest(".orc-regra"); if (l) linhas[+l.dataset.i][ev.target.dataset.k] = ev.target.value; });
        dlg.addEventListener("click", (ev) => {
          if (ev.target.closest("[data-orc-nova-regra]")) { linhas.push({ contem: "", categoria_id: D.categorias[0]?.id }); refaz(); dlg.querySelector(".orc-regra:last-of-type input")?.focus(); return; }
          const t = ev.target.closest("[data-orc-tirar-regra]");
          if (t) { linhas.splice(+t.dataset.orcTirarRegra, 1); refaz(); }
        });
      },
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/regras", { regras: linhas });
        if (!r.ok) { dlg.erro(r.erro); return false; }
        window.toast?.(r.regras === 1 ? "1 regra salva." : `${r.regras} regras salvas.`, "ok");
        carregar();
      },
    });
  }

  function abrirPrevia(linhas) {
    const saidas = linhas.filter((x) => x.valor < 0);
    // entradas começam desmarcadas: o salário já está na renda base, e importá-lo contaria duas vezes
    linhas.forEach((x) => { x.marcada = !x.ja_importada && x.valor < 0; });
    const opcoes = (sel) => `<option value="">Escolha a categoria</option>` + D.categorias.map((c) => `<option value="${c.id}" ${c.id === +sel ? "selected" : ""}>${e(c.nome)}</option>`).join("");
    const linha = (x, i) => `<div class="orc-imp${x.ja_importada ? " ja" : ""}${x.marcada ? "" : " off"}" data-i="${i}">
        <input type="checkbox" data-imp-marca ${x.marcada ? "checked" : ""} ${x.ja_importada ? "disabled" : ""} aria-label="Importar ${e(x.descricao)}">
        <span class="orc-imp-desc"><b>${e(x.descricao)}</b><small>${dataBR(x.data)}/${x.data.slice(2, 4)}${x.ja_importada ? " · já importada" : ""}</small></span>
        <span class="orc-imp-valor num ${x.valor < 0 ? "" : "pos"}">${x.valor < 0 ? brl(-x.valor) : "+" + brl(x.valor)}</span>
        ${x.valor < 0 ? `<select data-imp-cat class="sem-escolha" aria-label="Categoria de ${e(x.descricao)}" ${x.ja_importada ? "disabled" : ""}>${opcoes(x.categoria_id)}</select>`
          : `<small class="orc-imp-renda">entra como renda extra</small>`}</div>`;
    window.abrirGaveta({
      titulo: "Importar extrato",
      ajuda: `${linhas.length} ${linhas.length === 1 ? "linha" : "linhas"} no arquivo: ${saidas.length} ${saidas.length === 1 ? "saída" : "saídas"}. Confira a categoria de cada saída; as regras já escolheram o que conseguiram. Entradas ficam de fora, a não ser que você marque.`,
      campos: `<div class="orc-imps">${linhas.map(linha).join("")}</div><p class="orc-total" id="orc-imp-total" aria-live="polite"></p>`,
      enviar: "Importar",
      aoAbrir: (dlg, form) => {
        const pinta = () => {
          const m = linhas.filter((x) => x.marcada), falta = m.filter((x) => x.valor < 0 && !x.categoria_id).length;
          dlg.querySelector("#orc-imp-total").textContent = `${m.length} ${m.length === 1 ? "linha marcada" : "linhas marcadas"}${falta ? ` · ${falta} sem categoria` : ""}.`;
          form.querySelector('button[type="submit"]').textContent = m.length ? `Importar ${m.length}` : "Importar";
        };
        dlg.addEventListener("change", (ev) => {
          const el = ev.target.closest(".orc-imp");
          if (!el) return;
          const x = linhas[+el.dataset.i];
          if (ev.target.matches("[data-imp-marca]")) { x.marcada = ev.target.checked; el.classList.toggle("off", !x.marcada); }
          if (ev.target.matches("[data-imp-cat]")) { x.categoria_id = ev.target.value ? +ev.target.value : null; if (x.categoria_id && !x.marcada) { x.marcada = true; el.querySelector("[data-imp-marca]").checked = true; el.classList.remove("off"); } }
          pinta();
        });
        pinta();
      },
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/importar", { linhas: linhas.filter((x) => x.marcada) });
        if (!r.ok) { dlg.erro(r.erro); const f = dlg.querySelector("form"); f.scrollTop = f.scrollHeight; return false; }
        window.toast?.(`Importado: ${r.despesas} ${r.despesas === 1 ? "despesa" : "despesas"}${r.rendas ? `, ${r.rendas} ${r.rendas === 1 ? "entrada" : "entradas"}` : ""}${r.puladas ? `; ${r.puladas} já ${r.puladas === 1 ? "estava" : "estavam"} no orçamento` : ""}.`, "ok");
        carregar();
      },
    });
  }

  document.addEventListener("change", async (ev) => {
    if (ev.target.id !== "orc-extrato") return;
    const f = ev.target.files?.[0];
    ev.target.value = "";
    if (!f) return;
    const b64 = await new Promise((ok, erro) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = erro; r.readAsDataURL(f); }).catch(() => null);
    const r = b64 ? await manda("/api/orcamento/extrato", { arquivo: b64 }) : { ok: false, erro: "Não consegui ler o arquivo." };
    if (!r.ok) { window.toast?.(r.erro || "Não consegui ler o extrato.", "erro", 9000); return; }
    abrirPrevia(r.linhas);
  });

  document.addEventListener("click", async (ev) => {
    if (!ev.target.closest("#orc-root")) return;
    const vi = ev.target.closest("[data-orc-visao]");
    if (vi) { if (VISAO !== vi.dataset.orcVisao) { VISAO = vi.dataset.orcVisao; ANO = MES.slice(0, 4); } return carregar(); }
    const an = ev.target.closest("[data-orc-ano]");
    if (an) { ANO = String(+ANO + +an.dataset.orcAno); return carregar(); }
    const ir = ev.target.closest("[data-orc-ir]");
    if (ir) { VISAO = "mes"; MES = ir.dataset.orcIr; return carregar(); }
    const ed = ev.target.closest("[data-orc-editar]");
    if (ed) {
      const [tipo, id] = ed.dataset.orcEditar.split("/");
      const x = (VISAO === "busca" ? B.itens.filter((i) => i.tipo === tipo) : D.despesas).find((i) => String(i.id) === id);
      return tipo === "despesa" ? abrirEditarDespesa(x) : abrirEditarRenda(x);
    }
    if (ev.target.closest("[data-orc-salvar-filtro]")) return abrirSalvarFiltro();
    const fs = ev.target.closest("[data-orc-filtro]");
    if (fs) { F = { ...LISTAS.filtros.find((x) => String(x.id) === fs.dataset.orcFiltro).filtro }; if (gs) gs.value = F.q || ""; gsPh(); return carregar(); }
    const fa = ev.target.closest("[data-orc-filtro-apagar]");
    if (fa) {
      if (!fa.dataset.confirma) { fa.dataset.confirma = "1"; fa.textContent = "apagar?"; fa.classList.add("perigo"); return; }
      const r = await manda("/api/orcamento/filtro/" + fa.dataset.orcFiltroApagar, null, "DELETE");
      window.toast?.(r.ok ? "Filtro apagado." : (r.erro || "Não deu para apagar."), r.ok ? "ok" : "erro");
      return carregar();
    }
    const tq = ev.target.closest("[data-orc-tag]");
    if (tq) { F.tag = tq.dataset.orcTag; return carregar(); }
    if (ev.target.closest("[data-orc-limpar-q]")) { delete F.q; if (gs) gs.value = ""; gsPh(); return carregar(); }
    if (ev.target.closest("[data-orc-limpar]")) { F = F.q ? { q: F.q } : {}; return carregar(); }
    if (ev.target.closest("[data-orc-filtros]")) { FILTROS_ABERTOS = !FILTROS_ABERTOS; return pintarBusca(); }
    const m = ev.target.closest("[data-orc-mes]");
    if (m) { MES = somaMes(MES, +m.dataset.orcMes); return carregar(); }
    const a = ev.target.closest("[data-orc]");
    if (a) return a.dataset.orc === "despesa" ? abrirDespesa() : a.dataset.orc === "renda" ? abrirRenda() : a.dataset.orc === "regras" ? abrirRegras()
      : a.dataset.orc === "aporte" ? abrirAporte() : abrirCategorias();
    if (ev.target.closest("[data-orc-carteira]")) return irParaAba("lancamentos");
    const mt = ev.target.closest("[data-orc-meta]");
    if (mt) return abrirMeta(mt.dataset.orcMeta === "nova" ? null : D.metas.find((x) => String(x.id) === mt.dataset.orcMeta));
    const mv = ev.target.closest("[data-orc-mov]");
    if (mv) return abrirMovimento(D.metas.find((x) => String(x.id) === mv.dataset.meta), mv.dataset.orcMov);
    const as = ev.target.closest("[data-orc-ass]");
    if (as) return abrirAssinatura(as.dataset.orcAss === "nova" ? null : D.assinaturas.find((x) => String(x.id) === as.dataset.orcAss));
    const ca = ev.target.closest("[data-orc-cancelar]");
    if (ca) {
      if (!ca.dataset.confirma) { ca.dataset.confirma = "1"; ca.textContent = "cancelar mesmo?"; ca.classList.add("perigo"); return; }
      const r = await manda("/api/orcamento/cancelar-assinatura", { id: ca.dataset.orcCancelar });
      window.toast?.(r.ok ? "Assinatura cancelada: a cobrança deste mês, se já entrou, fica." : (r.erro || "Não deu para cancelar."), r.ok ? "ok" : "erro");
      return carregar();
    }
    const ap = ev.target.closest("[data-orc-apagar]");
    if (ap) {
      if (!ap.dataset.confirma) { ap.dataset.confirma = "1"; ap.textContent = "apagar mesmo?"; ap.classList.add("perigo"); return; }
      const r = await manda("/api/orcamento/" + ap.dataset.orcApagar, null, "DELETE");
      window.toast?.(r.ok ? (r.apagadas ? `${r.apagadas} parcelas apagadas.` : "Despesa apagada.") : (r.erro || "Não deu para apagar."), r.ok ? "ok" : "erro");
      carregar();
    }
  });

  ganchoAba("orcamento", carregar);
})();
