/* Aba Rendimentos de FII: VP e DY patrimonial (CVM) separados de DY de mercado (raio-X),
   pagamentos locais e agenda. Renderiza só no elemento passado; se ele sair da tela, não renderiza. */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const n = (v, d = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const brl = (v, d = 2) => (v == null ? "—" : "R$ " + n(v, d));
  const pct = (v, d = 2) => (v == null ? "—" : n(v, d) + "%");
  const dataBR = (s) => (s ? String(s).slice(0, 10).split("-").reverse().join("/") : "—");
  const compBR = (s) => (!s ? "—" : `${String(s).slice(5, 7)}/${String(s).slice(0, 4)}`);
  const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
  const TIPO = { dividendo: "Dividendo", jcp: "JCP", rendimento: "Rendimento", amortizacao: "Amortização" };
  const tipo = (t) => TIPO[(t || "").toLowerCase()] || t || "Provento";

  function kpi(rotulo, valor, sub, destaque) {
    return `<div class="fr-kpi${destaque ? " fr-kpi-destaque" : ""}"><span class="fr-kpi-rotulo">${e(rotulo)}</span><strong class="num">${valor}</strong>${sub ? `<span class="fr-kpi-sub">${sub}</span>` : ""}</div>`;
  }

  // o valor por cota pode ter mais casas que centavos: a tela mostra o real padrão e o valor exato fica na dica
  const porCota = (v) => (v == null ? "—" : `<span title="Valor exato: R$ ${v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 8 })}">${brl(v)}</span>`);

  function linhaEvento(p) {
    return `<tr><td>${e(tipo(p.tipo))}</td><td class="num">${dataBR(p.data_com)}</td><td class="num">${dataBR(p.data_ex)}</td>` +
      `<td class="num">${dataBR(p.pagamento)}</td>` +
      `<td class="num">${porCota(p.valor_nominal)}</td><td class="num">${porCota(p.valor_ajustado)}` +
      `${p.a_receber ? ' <span class="fr-tag fr-tag-cream">a receber</span>' : ""}</td><td>${e(p.fonte || "—")}</td></tr>`;
  }

  function renderizar(el, d, ticker, raiox) {
    const ind = (raiox && raiox.indicadores_atuais) || {};
    const dyMercado = ind.dy_pct != null ? ind.dy_pct : null;
    const classe = d.classe || {};
    const classeTxt = classe.identificada ? e(classe.subtipo || classe.classe) : "classe não identificada";
    const cvm = d.cvm || {};
    const meses = Array.isArray(cvm.meses) ? cvm.meses : [];
    const mesesOrd = meses.slice().reverse();
    const ult12 = mesesOrd.slice(0, 12);
    const vp = d.vp_atual || null;
    const ult = d.ultimo_rendimento || null;
    const prox = d.proximo_pagamento || null;
    const agenda = Array.isArray(d.agenda) ? d.agenda : [];
    const anos = Array.isArray(d.anos) ? d.anos.slice().reverse() : [];
    const eventos = Array.isArray(d.eventos) ? d.eventos : [];
    const splits = Array.isArray(d.splits) ? d.splits : [];
    const freq = d.frequencia || {};
    const mesesEx = Array.isArray(freq.meses_ex_5a) ? freq.meses_ex_5a : [];
    const maxM = Math.max(1, ...mesesEx);
    const j12 = d.janela_12m || {};
    const conferidos = meses.filter((m) => m.conferido === true).length;
    const divergentes = meses.filter((m) => m.conferido === false).length;

    const linhaMes = (m) => {
      const conf = m.conferido == null ? '<span class="fr-tag">sem conferência</span>'
        : m.conferido ? '<span class="fr-tag fr-tag-ok">conferido</span>' : '<span class="fr-tag fr-tag-alerta">diverge</span>';
      return `<tr><td class="num">${compBR(m.competencia)}</td><td class="num">${brl(m.vp_cota)}</td>` +
        `<td class="num">${pct(m.dy_declarado_pct)}</td><td class="num">${pct(m.dy_calculado_pct)}</td>` +
        `<td class="num"><strong>${pct(m.recomendado_pct)}</strong> <span class="fr-tag">${e(m.origem || "—")}</span></td>` +
        `<td>${conf}</td></tr>`;
    };

    el.innerHTML = `
      <div class="fr-raiz">
        <div class="fr-topo">
          <div>
            <h3 class="fr-titulo">Rendimentos · ${e(ticker)}</h3>
            <p class="muted fr-sub">${classeTxt}${classe.nome ? ` · ${e(classe.nome)}` : ""}${d.isin ? ` · ISIN ${e(d.isin)}` : ""}` +
              `${classe.fonte ? ` · classe por ${e(classe.fonte)}` : ""}</p>
          </div>
          <span class="fr-chip">${e(d.classe_eventos?.nota || "Eventos da classe negociada neste ticker.")}</span>
        </div>

        <div class="fr-kpis" role="group" aria-label="Indicadores de rendimento">
          ${kpi("VP por cota", brl(vp?.valor), vp ? `competência ${compBR(vp.competencia)} · CVM` : "sem informe CVM ligado", true)}
          ${kpi("DY mercado · 12m", `<span id="fr-dy">${pct(dyMercado)}</span>`, "Rendimentos por cota ÷ cotação do topo")}
          ${kpi("DY patrimonial · 12m", pct(d.cvm?.disponivel ? d.dy_patrimonial_12m_pct : null),
            cvm.disponivel ? `${d.meses_apurados_12m ?? 0} de 12 meses apurados na CVM (sobre o VP)` : "indisponível")}
          ${kpi("DY patrimonial no ano", pct(d.dy_patrimonial_ano_pct),
            d.ano_referencia_patrimonial ? `${d.ano_referencia_patrimonial}${d.ano_patrimonial_parcial ? " (parcial)" : ""} · ${d.meses_apurados_ano ?? 0} meses` : "indisponível")}
          ${kpi("Último rendimento", porCota(ult?.valor_ajustado),
            ult ? `com ${dataBR(ult.data_com)} · pagou ${dataBR(ult.pagamento)}` : "nenhum na memória local")}
          ${kpi("Próximo pagamento", porCota(prox?.valor_ajustado),
            prox ? `pagamento ${dataBR(prox.pagamento)} · ex ${dataBR(prox.data_ex)}` : "Sem anúncio na base local")}
          ${kpi("Valor em 12 meses", porCota(d.valor_12m_ajustado),
            j12.de ? `${dataBR(j12.de)} a ${dataBR(j12.ate)} (data-ex, base de hoje)` : "")}
        </div>

        <details><summary>Por que os DYs são diferentes?</summary>
          <p>O DY de mercado usa a cotação do topo. O patrimonial soma os percentuais mensais sobre o valor patrimonial da cota, até o último informe disponível.</p>
          ${d.fechamento?.preco ? `<p>Na série histórica local, a cota fechou a ${brl(d.fechamento.preco)} em ${dataBR(d.fechamento.data)}. Com esse preço, o DY de 12 meses é ${pct(d.dy_preco_12m_pct)}.</p>` : ""}
        </details>
        ${agenda.length ? `<div class="card fr-card"><h4>Agenda</h4><ul class="fr-lista">${agenda.map((p) =>
          `<li>${e(tipo(p.tipo))} · ${porCota(p.valor_ajustado)} · ex ${dataBR(p.data_ex)} · pagamento ${dataBR(p.pagamento)}</li>`).join("")}</ul></div>` : ""}

        <div class="card fr-card">
          <div class="fr-cab"><h4>DY patrimonial mensal · CVM</h4>
            <span class="muted">${cvm.disponivel ? `${e(cvm.cobertura?.meses ?? meses.length)} meses (${compBR(cvm.cobertura?.de)}–${compBR(cvm.cobertura?.ate)}) · ${conferidos} conferidos · ${divergentes} divergentes` : "indisponível sem ISIN na CVM"}</span></div>
          ${meses.length ? `<div class="table-wrap" tabindex="0"><table>
            <thead><tr><th scope="col">Competência</th><th scope="col" class="num">VP/cota</th><th scope="col" class="num">DY declarado</th><th scope="col" class="num">DY calculado</th><th scope="col" class="num">Recomendado</th><th scope="col">Conferência</th></tr></thead>
            <tbody>${ult12.map(linhaMes).join("")}</tbody><tbody data-fr-meses-extra hidden>${mesesOrd.slice(12).map(linhaMes).join("")}</tbody></table></div>
            ${mesesOrd.length > 12 ? `<button type="button" class="fr-btn" data-fr-alvo="meses" aria-expanded="false">Ver todos os ${mesesOrd.length} meses</button>` : ""}
            <p class="muted fr-nota">Calculado = proventos nominais da competência (data-com) ÷ VP do mês anterior, na mesma base. O Carteirada usa o calculado se a diferença superar tanto 0,05 ponto percentual quanto 15% do declarado. Sem VP anterior ou provento, não há conferência.</p>`
          : `<p class="muted">Sem informe mensal ligado a este ISIN. Nada é inventado: os pagamentos locais continuam abaixo.</p>`}
        </div>

        <div class="fr-grade2">
          <div class="card fr-card">
            <div class="fr-cab"><h4>Renda por ano</h4><span class="muted">data-ex · base de hoje</span></div>
            ${anos.length ? `<div class="table-wrap" tabindex="0"><table>
              <thead><tr><th scope="col">Ano</th><th scope="col" class="num">Valor/cota</th><th scope="col" class="num">Pagamentos</th><th scope="col" class="num">DY s/ preço</th></tr></thead>
              <tbody>${anos.map((a) => `<tr><td class="num">${e(a.ano)}${a.parcial ? " *" : ""}</td><td class="num">${porCota(a.valor_ajustado)}</td><td class="num">${e(a.pagamentos)}</td><td class="num">${pct(a.dy_preco_pct)}</td></tr>`).join("")}</tbody></table></div>
              <p class="muted fr-nota">* ano parcial pelo data-ex. Amortizações ficam fora desta soma (ver Rendimentos distribuídos).</p>`
            : `<p class="muted">Nenhum pagamento registrado por ano.</p>`}
          </div>
          <div class="card fr-card">
            <div class="fr-cab"><h4>Meses com data-ex</h4><span class="muted">últimos 5 anos · ${e(freq.pagamentos_12m ?? 0)} em 12m</span></div>
            ${mesesEx.some(Boolean) ? `<div class="dv-meses fr-meses">${MESES.map((m, i) =>
              `<div class="dv-mes" style="--f:${mesesEx[i] / maxM}"><span>${m}</span><strong class="num">${mesesEx[i] || ""}</strong></div>`).join("")}</div>
              <p class="muted fr-nota">Frequência dos últimos 5 anos completos. Número = vezes com data-ex naquele mês.</p>`
            : `<p class="muted">Sem proventos nos últimos 5 anos.</p>`}
          </div>
        </div>

        <div class="card fr-card">
          <div class="fr-cab"><h4>Rendimentos distribuídos</h4><span class="muted">${eventos.length} eventos · classe negociada · B3/Fundamentus/Yahoo (memória local)</span></div>
          ${eventos.length ? `<div class="table-wrap" tabindex="0"><table>
            <thead><tr><th scope="col">Tipo</th><th scope="col" class="num">Data com</th><th scope="col" class="num">Data ex</th><th scope="col" class="num">Pagamento</th><th scope="col" class="num">Nominal</th><th scope="col" class="num">Ajustado por cota</th><th scope="col">Fonte</th></tr></thead>
            <tbody>${eventos.slice(0, 15).map(linhaEvento).join("")}</tbody><tbody data-fr-eventos-extra hidden>${eventos.slice(15).map(linhaEvento).join("")}</tbody></table></div>
            ${eventos.length > 15 ? `<button type="button" class="fr-btn" data-fr-alvo="eventos" aria-expanded="false">Ver todos os ${eventos.length}</button>` : ""}
            <p class="muted fr-nota">Nominal é o valor da época. O ajustado considera desdobramentos posteriores para comparar períodos na mesma base.</p>`
          : `<p class="muted">Nenhum provento encontrado na memória local. Ausência de anúncio não significa suspensão.</p>`}
        </div>

        ${splits.length ? `<div class="card fr-card"><h4>Eventos estruturais</h4><ul class="fr-lista">${splits.map((s) =>
          `<li>${e(s.tipo)} em ${dataBR(s.data_ex)} · fator ${e(n(s.fator, 4))}${s.proporcao ? ` (${e(s.proporcao)})` : ""} · ${e(s.fonte || "")} — altera a quantidade de cotas, não paga renda.</li>`).join("")}</ul></div>` : ""}

        ${(d.avisos || []).length ? `<div class="card fr-card"><h4>Avisos de cobertura</h4><ul class="fr-lista">${d.avisos.map((a) => `<li>${e(a)}</li>`).join("")}</ul></div>` : ""}
        <p class="muted fr-fonte">Fontes: ${e(cvm.fonte || "Informe mensal CVM")} ${cvm.disponivel ? `(${compBR(cvm.cobertura?.de)}–${compBR(cvm.cobertura?.ate)})` : ""} · memória local B3/Fundamentus/Yahoo ` +
          `${e(Object.entries(d.cobertura?.fontes || {}).filter(([, v]) => v?.atualizado_em).map(([k, v]) => `${k} ${v.atualizado_em}`).join(" · ") || "")}</p>
      </div>`;
  }

  async function montar(el, ticker, raiox, hist) {
    if (!el) return;
    const tk = String(ticker || "").trim().toUpperCase();
    el.innerHTML = `<div class="fr-raiz"><p class="muted" role="status">Carregando os rendimentos de ${e(tk)}…</p></div>`;
    let d;
    try {
      const resp = await fetch(`/api/fii/rendimentos?ticker=${encodeURIComponent(tk)}`);
      d = await resp.json();
    } catch (_) {
      d = { ok: false, erro: "Servidor local não respondeu." };
    }
    if (!el.isConnected) return; // navegou embora: elemento descartado
    if (!d || !d.ok) {
      el.innerHTML = `<div class="fr-raiz"><div class="card fr-card"><p class="muted" role="alert">${e(d?.erro || "Não consegui montar os rendimentos.")}</p>` +
        `<button type="button" class="fr-btn" data-fr-alvo="retry">Tentar de novo</button></div></div>`;
      el.querySelector?.("[data-fr-alvo='retry']")?.addEventListener?.("click", () => montar(el, tk, raiox, hist));
      return;
    }
    renderizar(el, d, tk, raiox || (hist && hist.raiox) || null);
    el.addEventListener?.("click", (ev) => {
      const btn = ev.target?.closest?.("[data-fr-alvo]");
      if (!btn || btn.dataset.frAlvo === "retry") return;
      const extra = el.querySelector(`[data-fr-${btn.dataset.frAlvo}-extra]`);
      if (!extra) return;
      if (!btn.dataset.frTexto) btn.dataset.frTexto = btn.textContent;
      const aberto = extra.hidden === false;
      extra.hidden = aberto;
      btn.setAttribute("aria-expanded", String(!aberto));
      btn.textContent = aberto ? btn.dataset.frTexto : "Mostrar menos";
    });
  }

  window.FiiRendimentos = { montar };
})();
