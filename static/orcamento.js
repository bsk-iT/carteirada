/* Orçamento do mês: renda, categorias com porcentagem e despesas. Ações abrem na gaveta lateral. */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const e = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const brl = (v) => Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  const pct = (v) => Number(v || 0).toLocaleString("pt-BR", { maximumFractionDigits: 2 }) + "%";
  const dataBR = (d) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;
  const hojeISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
  const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
  const nomeMes = (m) => `${MESES[+m.slice(5, 7) - 1]} de ${m.slice(0, 4)}`;
  const somaMes = (m, n) => { const d = new Date(+m.slice(0, 4), +m.slice(5, 7) - 1 + n, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };
  const manda = async (url, corpo, metodo = "POST") => {
    try { return await (await fetch(url, { method: metodo, headers: { "Content-Type": "application/json" }, body: corpo ? JSON.stringify(corpo) : undefined })).json(); }
    catch (_) { return { ok: false, erro: "O Carteirada não respondeu. Ele está aberto?" }; }
  };
  let MES = hojeISO().slice(0, 7), D = null;

  async function carregar() {
    try { D = await (await fetch("/api/orcamento?mes=" + MES, { cache: "no-store" })).json(); } catch (_) { D = { ok: false }; }
    pintar();
  }

  function pintar() {
    const root = $("#orc-root");
    if (!root) return;
    if (!D?.ok) { root.innerHTML = `<div class="card"><p class="neg">${e(D?.erro || "Não consegui abrir o orçamento.")}</p></div>`; return; }
    const livre = Math.max(0, 100 - D.pct_total);
    root.innerHTML = `
      <div class="orc-topo">
        <div class="orc-mes" role="group" aria-label="Mês do orçamento">
          <button type="button" class="icon-btn" data-orc-mes="-1" aria-label="Mês anterior">‹</button>
          <h3>${nomeMes(D.mes)}</h3>
          <button type="button" class="icon-btn" data-orc-mes="1" aria-label="Próximo mês">›</button>
        </div>
        <div class="card-acoes"><button type="button" class="pill-btn" data-orc="renda">Renda do mês</button>
          <button type="button" class="pill-btn" data-orc="categorias">Categorias</button>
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
      <div class="card">
        <div class="card-head-row"><div><h3>Despesas de ${MESES[+D.mes.slice(5, 7) - 1]}</h3></div></div>
        ${D.despesas.length ? `<div class="table-wrap"><table><thead><tr><th>Data</th><th>Descrição</th><th>Categoria</th><th class="num">Valor</th><th></th></tr></thead>
          <tbody>${D.despesas.map((x) => `<tr><td class="num mov-data">${dataBR(x.data)}</td><td>${e(x.descricao)}</td><td>${e(x.categoria || "—")}</td><td class="num">${brl(x.valor)}</td>
            <td class="num"><button type="button" class="link-btn mov-apagar" data-orc-apagar="despesa/${x.id}">apagar</button></td></tr>`).join("")}</tbody></table></div>`
          : `<p class="muted orc-vazio">Nenhuma despesa lançada neste mês. Use <b>Lançar despesa</b>; ela entra na categoria e o disponível se ajusta.</p>`}
      </div>`;
  }

  function abrirDespesa() {
    const hoje = hojeISO(), dia = MES === hoje.slice(0, 7) ? hoje : MES + "-01";
    window.abrirGaveta({
      titulo: "Lançar despesa", ajuda: "O valor sai da fatia da categoria no mês da data.",
      campos: `<label class="fld"><span>Valor, em R$</span><input name="valor" inputmode="decimal" autocomplete="off" placeholder="120,00" required></label>
        <label class="fld"><span>Data</span><input name="data" type="date" value="${dia}" required></label>
        <label class="fld fld-wide"><span>Descrição</span><input name="descricao" autocomplete="off" placeholder="Mercado" maxlength="120" required></label>
        <label class="fld fld-wide"><span>Categoria</span><select name="categoria_id">${D.categorias.map((c) => `<option value="${c.id}">${e(c.nome)}</option>`).join("")}</select></label>`,
      enviar: "Lançar despesa",
      aoEnviar: async (v, dlg) => {
        const r = await manda("/api/orcamento/despesa", v);
        if (!r.ok) { dlg.erro(r.erro || "Não deu para lançar."); return false; }
        window.toast?.("Despesa lançada.", "ok");
        MES = r.mes; carregar();
      },
    });
  }

  function abrirRenda() {
    const hoje = hojeISO(), dia = MES === hoje.slice(0, 7) ? hoje : MES + "-01";
    const d = window.abrirGaveta({
      titulo: "Renda do mês", ajuda: `A renda base passa para os meses seguintes. Renda extra (freela, 13º, venda) vale só em ${nomeMes(MES)}.`,
      campos: `<label class="fld fld-wide"><span>Renda base, em R$</span><input name="renda_base" inputmode="decimal" autocomplete="off" value="${D.renda_base ? String(D.renda_base).replace(".", ",") : ""}" placeholder="5.000,00"></label>
        <div class="orc-extras"><strong>Renda extra</strong>
          ${D.rendas.length ? `<ul class="lc-linhas">${D.rendas.map((x) => `<li><span class="num">${dataBR(x.data)}</span><span>${e(x.descricao)}</span><span class="num lc-q">${brl(x.valor)}</span>
            <button type="button" class="link-btn mov-apagar" data-orc-apagar="renda-extra/${x.id}">apagar</button></li>`).join("")}</ul>` : `<p class="muted">Nenhuma neste mês.</p>`}</div>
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
      const b = ev.target.closest("[data-orc-apagar]");
      if (!b) return;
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

  document.addEventListener("click", async (ev) => {
    if (!ev.target.closest("#orc-root")) return;
    const m = ev.target.closest("[data-orc-mes]");
    if (m) { MES = somaMes(MES, +m.dataset.orcMes); return carregar(); }
    const a = ev.target.closest("[data-orc]");
    if (a) return a.dataset.orc === "despesa" ? abrirDespesa() : a.dataset.orc === "renda" ? abrirRenda() : abrirCategorias();
    const ap = ev.target.closest("[data-orc-apagar]");
    if (ap) {
      if (!ap.dataset.confirma) { ap.dataset.confirma = "1"; ap.textContent = "apagar mesmo?"; ap.classList.add("perigo"); return; }
      const r = await manda("/api/orcamento/" + ap.dataset.orcApagar, null, "DELETE");
      window.toast?.(r.ok ? "Despesa apagada." : (r.erro || "Não deu para apagar."), r.ok ? "ok" : "erro");
      carregar();
    }
  });

  ganchoAba("orcamento", carregar);
})();
