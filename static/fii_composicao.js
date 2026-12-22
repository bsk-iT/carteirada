/* Composição trimestral do FII (informe trimestral da CVM): KPIs, carteira
   financeira, imóveis e setores. Renderiza só no elemento passado; se a
   página trocar de aba no meio do fetch, o resultado é descartado. */
(function () {
  "use strict";

  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const brl = (v, d = 2) =>
    v == null || Number.isNaN(Number(v)) ? "—" : "R$ " + Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (v, d = 2) =>
    v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d }) + "%";
  const num = (v, d = 0) =>
    v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
  const compacto = (v) => (v == null ? "—" : "R$ " + Number(v).toLocaleString("pt-BR", { notation: "compact", maximumFractionDigits: 2 }));
  const PAG = 10;
  const COL_POS = [["ordem", "#", "num"], ["papel", "Papel", ""], ["tipo", "Tipo", ""], ["vencimento", "Vencimento", "num"], ["quantidade", "Quantidade", "num"],
    ["valor", "Valor", "num"], ["peso_financeiro_pct", "Peso financeiro", "num"], ["peso_pl_pct", "% do PL", "num"]];
  const COL_IM = [["nome", "Imóvel", ""], ["classe", "Classe", ""], ["area", "Área", "num"], ["unidades", "Unidades", "num"],
    ["vacancia_pct", "Vacância", "num"], ["inadimplencia_pct", "Inadimplência", "num"], ["receita_pct", "% receitas", "num"]];

  function montar(el, ticker) {
    if (!el || !ticker) return;
    const tk = String(ticker).trim().toUpperCase();
    let pedido = 0;
    let dados = null;
    let triAtual = "";
    let modoSerie = "valor"; // "valor" (R$) ou "pct" (%)
    let buscaPos = "";
    let tipoPos = "todos";
    let pagPos = 1;
    let pagIm = 1;
    const ordPos = { k: null, dir: 1 }, ordIm = { k: null, dir: 1 };
    const ocultas = new Set(); // tipos desligados na legenda da evolução
    // a mesma cor para o mesmo tipo na rosca e na evolução
    const cor = (t) => Grafico.CORES[Math.max(0, dados.serie.tipos_ordem.indexOf(t)) % Grafico.CORES.length];

    el.innerHTML = `<div class="card fc-card"><p class="muted" role="status">Carregando composição de ${esc(tk)}…</p></div>`;

    async function carregar(tri) {
      const id = ++pedido;
      triAtual = tri || "";
      try {
        const q = new URLSearchParams({ ticker: tk, trimestre: triAtual });
        const r = await (await fetch("/api/fii/composicao?" + q)).json();
        if (id !== pedido || !document.contains(el)) return;
        if (!r.ok) return pintarErro(r.erro || "A CVM não publicou a composição deste fundo.");
        dados = r;
        pagPos = 1;
        pagIm = 1;
        pintar();
      } catch (e) {
        if (id !== pedido || !document.contains(el)) return;
        pintarErro("Não consegui carregar a composição agora. Verifique a conexão e tente de novo.");
      }
    }

    function pintarErro(msg) {
      el.innerHTML = `
        <div class="card fc-card" role="alert">
          <h3 class="fc-titulo">Composição de ${esc(tk)}</h3>
          <p class="muted">${esc(msg)}</p>
          <button type="button" class="fc-btn" data-fc-retry>Tentar novamente</button>
        </div>`;
      el.querySelector("[data-fc-retry]").onclick = () => {
        el.innerHTML = `<div class="card fc-card"><p class="muted" role="status">Carregando composição de ${esc(tk)}…</p></div>`;
        carregar(triAtual);
      };
    }

    function fmtKpi(k) {
      if (k.valor == null) return "—";
      if (k.formato === "brl") return brl(k.valor, 0);
      if (k.formato === "pct") return pct(k.valor, 1);
      if (k.formato === "int") return num(k.valor);
      return esc(k.valor);
    }

    function donut(tipos, total) {
      const r = 70, circ = 2 * Math.PI * r;
      let acc = 0;
      const segs = tipos.map((t, i) => {
        const frac = total > 0 ? t.valor / total : 0;
        const dash = `${Math.max(0, frac * circ - 1.5)} ${circ}`;
        const off = -acc * circ;
        acc += frac;
        return `<circle data-fc-fatia="${i}" cx="90" cy="90" r="${r}" fill="none" stroke="${cor(t.tipo)}" stroke-width="20"
          stroke-dasharray="${dash}" stroke-dashoffset="${off}" transform="rotate(-90 90 90)"></circle>`;
      }).join("");
      return `<svg class="fc-donut-svg" viewBox="0 0 180 180" role="img" aria-label="Distribuição da carteira financeira por tipo">
        ${segs}
        <text x="90" y="86" class="fc-donut-meio-num" data-fc-meio="num">${esc(compacto(total))}</text>
        <text x="90" y="104" class="fc-donut-meio-rot" data-fc-meio="rot">carteira financeira</text>
      </svg>`;
    }

    // passar o mouse, focar ou tocar numa fatia ou linha destaca o tipo e escreve o peso dele no centro
    function ligarDonut() {
      const box = el.querySelector(".fc-donut"), num = box.querySelector('[data-fc-meio="num"]'), rot = box.querySelector('[data-fc-meio="rot"]');
      const destacar = (i) => {
        const t = dados.financeiro.tipos[i];
        box.classList.toggle("com-foco", !!t);
        box.querySelectorAll("[data-fc-fatia]").forEach((x) => x.classList.toggle("on", !!t && x.dataset.fcFatia === String(i)));
        num.textContent = t ? pct(t.peso_financeiro_pct) : compacto(dados.financeiro.total);
        rot.textContent = t ? t.tipo : "carteira financeira";
      };
      const alvo = (ev) => destacar(ev.target.closest("[data-fc-fatia]")?.dataset.fcFatia ?? -1);
      box.onpointerover = alvo;
      box.onclick = alvo;
      box.onfocusin = alvo;
      box.onpointerleave = () => destacar(-1);
      box.onfocusout = () => destacar(-1);
    }

    function pintarSerie() {
      const pontos = dados.serie.pontos, ehPct = modoSerie === "pct";
      // só entram tipos com valor em algum trimestre: tipo zerado viraria legenda sem área
      const tipos = dados.serie.tipos_ordem.filter((t) => pontos.some((p) => p.tipos.some((x) => x.tipo === t && x.valor > 0)));
      Grafico.montar(el.querySelector("[data-fc-serie]"), {
        x: pontos.map((p) => p.rotulo), empilhar: true, maximo: ehPct ? 100 : null, altura: 320, ocultas, marcar: dados.rotulo,
        series: tipos.map((t) => ({ id: t, nome: t, cor: cor(t), v: pontos.map((p) => { const x = p.tipos.find((y) => y.tipo === t); return x ? (ehPct ? x.peso_financeiro_pct : x.valor) : 0; }) })),
        fmt: ehPct ? (v) => pct(v) : compacto, fmtEixo: ehPct ? (v) => pct(v, 0) : compacto,
        aria: `Evolução da carteira financeira por tipo, em ${ehPct ? "porcentagem" : "reais"}`,
      });
    }

    function posFiltradas() {
      const q = buscaPos.trim().toLowerCase();
      return dados.financeiro.posicoes.filter((p) =>
        (tipoPos === "todos" || p.tipo === tipoPos) &&
        (!q || `${p.papel} ${p.tipo} ${p.emissor || ""} ${p.codigo_acao || ""}`.toLowerCase().includes(q)));
    }

    function tabelaPosicoes() {
      const lista = Ordem.aplicar(posFiltradas(), ordPos);
      const paginas = Math.max(1, Math.ceil(lista.length / PAG));
      if (pagPos > paginas) pagPos = paginas;
      const fatia = lista.slice((pagPos - 1) * PAG, pagPos * PAG);
      const linhas = fatia.length ? fatia.map((p) => `
        <tr>
          <td class="fc-num">${p.ordem}</td>
          <td>${esc(p.papel)}</td>
          <td>${esc(p.tipo)}</td>
          <td class="fc-num">${esc(p.vencimento || "—")}</td>
          <td class="fc-num">${num(p.quantidade, Number.isInteger(p.quantidade) ? 0 : 2)}</td>
          <td class="fc-num">${brl(p.valor)}</td>
          <td class="fc-num">${pct(p.peso_financeiro_pct)}</td>
          <td class="fc-num">${pct(p.peso_pl_pct)}</td>
        </tr>`).join("") : `<tr><td colspan="8" class="muted">Nenhuma posição com esse filtro.</td></tr>`;
      return `
        <div class="fc-twrap" tabindex="0"><table class="fc-tab">
          <caption class="muted fc-cap">Posições da carteira financeira (peso = fração do total financeiro, não do PL)</caption>
          <thead>${Ordem.cabecalho(COL_POS, ordPos)}</thead>
          <tbody>${linhas}</tbody>
        </table></div>
        <div class="fc-pager">
          <button type="button" class="fc-btn" data-fc-ppos="-1" ${pagPos <= 1 ? "disabled" : ""} aria-label="Página anterior de posições">Anterior</button>
          <span class="muted" role="status">Página ${pagPos} de ${paginas} · ${lista.length} posição(ões)</span>
          <button type="button" class="fc-btn" data-fc-ppos="1" ${pagPos >= paginas ? "disabled" : ""} aria-label="Próxima página de posições">Próxima</button>
        </div>`;
    }

    function tabelaImoveis() {
      const lista = Ordem.aplicar(dados.imoveis.lista, ordIm);
      const paginas = Math.max(1, Math.ceil(lista.length / PAG));
      if (pagIm > paginas) pagIm = paginas;
      const fatia = lista.slice((pagIm - 1) * PAG, pagIm * PAG);
      const linhas = fatia.length ? fatia.map((i) => `
        <tr>
          <td>${esc(i.nome)}${i.endereco ? `<small class="fc-sub">${esc(i.endereco)}</small>` : ""}</td>
          <td>${esc(i.classe || "—")}</td>
          <td class="fc-num">${i.area == null ? "—" : num(i.area) + " m²"}</td>
          <td class="fc-num">${num(i.unidades)}</td>
          <td class="fc-num">${pct(i.vacancia_pct)}</td>
          <td class="fc-num">${pct(i.inadimplencia_pct)}</td>
          <td class="fc-num">${pct(i.receita_pct)}</td>
        </tr>`).join("") : `<tr><td colspan="7" class="muted">Sem imóveis declarados neste trimestre.</td></tr>`;
      return `
        <div class="fc-twrap" tabindex="0"><table class="fc-tab">
          <caption class="muted fc-cap">Imóveis um a um; “—” é campo não declarado, não zero</caption>
          <thead>${Ordem.cabecalho(COL_IM, ordIm)}</thead>
          <tbody>${linhas}</tbody>
        </table></div>
        <div class="fc-pager">
          <button type="button" class="fc-btn" data-fc-pim="-1" ${pagIm <= 1 ? "disabled" : ""} aria-label="Página anterior de imóveis">Anterior</button>
          <span class="muted" role="status">Página ${pagIm} de ${paginas} · ${lista.length} imóvel(is)</span>
          <button type="button" class="fc-btn" data-fc-pim="1" ${pagIm >= paginas ? "disabled" : ""} aria-label="Próxima página de imóveis">Próxima</button>
        </div>`;
    }

    function pintar() {
      const d = dados;
      const idx = d.trimestres_disponiveis.indexOf(d.trimestre);
      const rotuloTri = (t) => `${Math.floor((Number(t.slice(5, 7)) - 1) / 3) + 1}T${t.slice(0, 4)}`;
      const opts = d.trimestres_disponiveis.map((t) =>
        `<option value="${esc(t)}" ${t === d.trimestre ? "selected" : ""}>${esc(rotuloTri(t))}</option>`).join("");
      const kpis = d.kpis.map((k) => `
        <div class="fc-kpi">
          <dt>${esc(k.rotulo)}</dt>
          <dd class="fc-kpi-v">${fmtKpi(k)}</dd>
          <dd class="fc-kpi-d">${esc(k.detalhe || "")}</dd>
        </div>`).join("");
      const tiposOpts = [`<option value="todos">Todos os tipos</option>`].concat(
        d.financeiro.tipos.map((t) => `<option value="${esc(t.tipo)}" ${tipoPos === t.tipo ? "selected" : ""}>${esc(t.tipo)}</option>`)).join("");
      const legendaTipos = d.financeiro.tipos.map((t, i) => `
        <li data-fc-fatia="${i}" tabindex="0"><i class="fc-leg-cor" style="background:${cor(t.tipo)}" aria-hidden="true"></i>
          <span class="fc-leg-nome">${esc(t.tipo)}</span>
          <span class="fc-leg-qtd">${t.posicoes} ${t.posicoes === 1 ? "papel" : "papéis"}</span>
          <span class="fc-num" title="${brl(t.valor)}">${compacto(t.valor)}</span>
          <b class="fc-num">${pct(t.peso_financeiro_pct)}</b>
          <span class="fc-leg-trilha" aria-hidden="true"><i style="width:${t.peso_financeiro_pct}%;background:${cor(t.tipo)}"></i></span>
        </li>`).join("");
      const maxSetor = Math.max(0.01, ...d.setores.map((s) => s.receita_pct));
      const setores = d.setores.length ? d.setores.map((s) => `
        <div class="fc-setor">
          <span class="fc-setor-nome">${esc(s.setor)} <small class="muted">· ${num(s.contratos)} contrato(s)</small></span>
          <span class="fc-setor-trilha"><i style="width:${((s.receita_pct / maxSetor) * 100).toFixed(1)}%"></i></span>
          <b class="fc-num">${pct(s.receita_pct)}</b>
        </div>`).join("") : `<p class="muted">Sem setores de inquilinos declarados neste trimestre.</p>`;
      const im = d.imoveis;

      el.innerHTML = `
      <div class="fc-wrap">
        <section class="card fc-card" aria-label="Identificação e trimestre">
          <div class="fc-head">
            <div class="fc-id">
              <h3 class="fc-titulo">${esc(d.nome || tk)}</h3>
              <p class="muted">
                ${d.cnpj ? `CNPJ ${esc(d.cnpj)} · ` : ""}${d.isin ? `ISIN ${esc(d.isin)} · ` : ""}${esc(d.segmento || "")}
              </p>
              <p class="muted">Fonte: ${esc(d.fonte)}${d.data_entrega ? ` · entregue em ${esc(d.data_entrega)}` : ""}</p>
            </div>
            <div class="fc-nav" role="group" aria-label="Escolha do trimestre">
              <button type="button" class="fc-btn" data-fc-tri="-1" ${idx <= 0 ? "disabled" : ""} aria-label="Trimestre anterior">‹</button>
              <label class="fc-sr" for="fc-tri-sel">Trimestre</label>
              <select id="fc-tri-sel" class="fc-sel" data-fc-tri-sel>${opts}</select>
              <button type="button" class="fc-btn" data-fc-tri="1" ${idx >= d.trimestres_disponiveis.length - 1 ? "disabled" : ""} aria-label="Trimestre seguinte">›</button>
            </div>
          </div>
          <p class="fc-nota">Os pesos desta aba usam a <b>carteira financeira</b> como denominador. O patrimônio líquido (PL) aparece separado nos indicadores — não confunda os dois.</p>
          ${(d.avisos || []).map((a) => `<p class="fc-aviso">${esc(a)}</p>`).join("")}
          <dl class="fc-kpis">${kpis}</dl>
        </section>

        <section class="card fc-card" aria-label="Carteira financeira por tipo">
          <h4 class="fc-h">Carteira financeira por tipo</h4>
          <div class="fc-donut">
            ${donut(d.financeiro.tipos, d.financeiro.total)}
            <ul class="fc-legenda">${legendaTipos}</ul>
          </div>
        </section>

        <section class="card fc-card" aria-label="Evolução da carteira financeira">
          <div class="fc-head">
            <h4 class="fc-h">Evolução desde ${esc(d.serie.pontos[0].rotulo)}</h4>
            <div class="seg" role="group" aria-label="Unidade da evolução">
              <button type="button" class="seg-btn ${modoSerie === "valor" ? "on" : ""}" data-fc-modo="valor" aria-pressed="${modoSerie === "valor"}">R$</button>
              <button type="button" class="seg-btn ${modoSerie === "pct" ? "on" : ""}" data-fc-modo="pct" aria-pressed="${modoSerie === "pct"}">% da carteira</button>
            </div>
          </div>
          <div data-fc-serie></div>
        </section>

        <section class="card fc-card" aria-label="Posições da carteira financeira">
          <h4 class="fc-h">Posições</h4>
          <div class="fc-filtros">
            <label class="fc-sr" for="fc-busca">Buscar papel</label>
            <input id="fc-busca" class="fc-inp" type="search" data-fc-busca placeholder="Buscar por papel, emissor ou código" value="${esc(buscaPos)}">
            <label class="fc-sr" for="fc-tipo">Tipo</label>
            <select id="fc-tipo" class="fc-sel" data-fc-tipo>${tiposOpts}</select>
          </div>
          <div data-fc-pos>${tabelaPosicoes()}</div>
        </section>

        <section class="card fc-card" aria-label="Imóveis">
          <h4 class="fc-h">Imóveis</h4>
          ${im.total ? `<p class="muted">
            ${num(im.total)} imóveis · ${num(im.area_total_m2)} m² · ${num(im.unidades)} unidade(s) ·
            vacância ponderada por área: <b>${pct(im.vacancia_ponderada_area_pct)}</b> (simples ${pct(im.vacancia_simples_pct)}, máx. ${pct(im.vacancia_maxima_pct)}) ·
            inadimplência ponderada: <b>${pct(im.inadimplencia_ponderada_area_pct)}</b> (simples ${pct(im.inadimplencia_simples_pct)}, máx. ${pct(im.inadimplencia_maxima_pct)}) ·
            ${num(im.com_vacancia)} de ${num(im.total)} com vacância declarada
          </p>` : `<p class="muted">Nenhum imóvel declarado neste trimestre.</p>`}
          <div data-fc-im>${tabelaImoveis()}</div>
        </section>

        <section class="card fc-card" aria-label="Setores dos inquilinos">
          <h4 class="fc-h">Setores dos inquilinos</h4>
          ${setores}
          <p class="muted">A barra é proporcional ao maior setor, não à receita total do fundo.</p>
        </section>
      </div>`;

      const selTri = el.querySelector("[data-fc-tri-sel]");
      selTri.onchange = () => carregar(selTri.value);
      el.querySelectorAll("[data-fc-tri]").forEach((b) => (b.onclick = () => {
        const prox = d.trimestres_disponiveis[idx + Number(b.dataset.fcTri)];
        if (prox) carregar(prox);
      }));
      el.querySelectorAll("[data-fc-modo]").forEach((b) => (b.onclick = () => {
        modoSerie = b.dataset.fcModo;
        el.querySelectorAll("[data-fc-modo]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
        pintarSerie();
      }));
      pintarSerie();
      ligarDonut();
      const ordenavel = (sel, est, redesenhar) => (el.querySelector(sel).onclick = (ev) => {
        if (!Ordem.clicar(ev, est)) return;
        const k = ev.target.closest("th").dataset.ord;
        redesenhar();
        el.querySelector(`${sel} th[data-ord="${k}"] button`).focus({ preventScroll: true });
      });
      ordenavel("[data-fc-pos]", ordPos, () => { pagPos = 1; el.querySelector("[data-fc-pos]").innerHTML = tabelaPosicoes(); ligarPagerPos(); });
      ordenavel("[data-fc-im]", ordIm, () => { pagIm = 1; el.querySelector("[data-fc-im]").innerHTML = tabelaImoveis(); ligarPagerIm(); });
      const inp = el.querySelector("[data-fc-busca]");
      inp.oninput = () => {
        buscaPos = inp.value;
        pagPos = 1;
        const antigo = el.querySelector("[data-fc-pos]");
        if (antigo) antigo.innerHTML = tabelaPosicoes();
        ligarPagerPos();
      };
      el.querySelector("[data-fc-tipo]").onchange = (e) => {
        tipoPos = e.target.value;
        pagPos = 1;
        el.querySelector("[data-fc-pos]").innerHTML = tabelaPosicoes();
        ligarPagerPos();
      };
      function ligarPagerPos() {
        el.querySelectorAll("[data-fc-ppos]").forEach((b) => (b.onclick = () => {
          pagPos += Number(b.dataset.fcPpos);
          el.querySelector("[data-fc-pos]").innerHTML = tabelaPosicoes();
          ligarPagerPos();
        }));
      }
      function ligarPagerIm() {
        el.querySelectorAll("[data-fc-pim]").forEach((bb) => (bb.onclick = () => {
          pagIm += Number(bb.dataset.fcPim);
          el.querySelector("[data-fc-im]").innerHTML = tabelaImoveis();
          ligarPagerIm();
        }));
      }
      ligarPagerPos();
      ligarPagerIm();
    }

    carregar("");
  }

  window.FiiComposicao = { montar };
})();
