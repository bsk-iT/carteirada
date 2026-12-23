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

  const sinal = (v, d = 2) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + n(Math.abs(v), d) + "%");
  const PERIODOS = [["MÁX", 0], ["10A", 120], ["5A", 60], ["3A", 36], ["1A", 12]];
  const seletor = (nome, rotulo, itens, atual) => `<div class="seg" role="group" aria-label="${rotulo}">${itens.map(([k]) => `<button type="button" class="seg-btn${k === atual ? " on" : ""}" aria-pressed="${k === atual}" data-fr-${nome}="${k}">${k}</button>`).join("")}</div>`;

  /* Retorno por ano (último pregão contra o do ano anterior) e médias dos anos completos.
     p: {t, c, a} já cortado onde os proventos são conhecidos; ip: nível do IPCA em cada data. */
  function valorizacao(p, ip) {
    const fim = {};
    p.t.forEach((d, i) => { fim[d.slice(0, 4)] = i; });
    const cheio = (i) => p.t[i].slice(5) >= "12-26", var_ = (v, i, j) => (v[i] == null || v[j] == null ? null : (v[j] / v[i] - 1) * 100);
    const anos = Object.keys(fim).map((ano) => {
      const j = fim[ano], i = fim[ano - 1] ?? 0;
      let k = j;
      while (k > i && ip[k] == null) k--; // o IPCA do último mês pode não ter saído
      return { ano, i, j, parcial: !cheio(j) || fim[ano - 1] == null || !cheio(i), total: var_(p.a, i, j), cota: var_(p.c, i, j), ipca: k > i ? var_(ip, i, k) : null };
    }).filter((x) => x.j > x.i);
    const cheios = anos.filter((x) => !x.parcial);
    let media = null;
    if (cheios.length) {
      // o intervalo é contínuo: um ano parcial no meio (papel sem pregão em dezembro) também conta no tempo
      const i = cheios[0].i, j = cheios.at(-1).j, qtd = cheios.at(-1).ano - cheios[0].ano + 1, aa = (r) => (r ** (1 / qtd) - 1) * 100;
      const T = p.a[j] / p.a[i], C = p.c[j] / p.c[i], I = ip[i] && ip[j] ? ip[j] / ip[i] : null;
      media = { de: cheios[0].ano, ate: cheios.at(-1).ano, n: qtd, dy: aa(T / C), cota: aa(C), ipca: I && aa(I), real: I && aa(T / I) };
    }
    return { anos, media };
  }

  function graficosDY(el, d, est) {
    const box = el.querySelector?.('[data-fr-graf="dy"]');
    if (!box) return;
    const meses = d.cvm?.meses || [], rec = { id: "rec", nome: "DY recomendado", cor: Grafico.CORES[0] }, decl = { id: "decl", nome: "DY declarado à CVM", cor: Grafico.CORES[3], tracejada: true };
    const nota = el.querySelector("[data-fr-dy-nota]");
    if (!meses.some((m) => m.recomendado_pct != null || m.dy_declarado_pct != null)) box.innerHTML = `<p class="muted">${meses.length ? "O informe da CVM não traz valor da cota nem rendimento que permitam calcular o DY sobre o patrimônio." : "Este fundo não tem informe mensal na CVM, então não há DY sobre o patrimônio."}</p>`;
    else if (est.dy === "Mensal") {
      const mes = (c) => `${MESES[Number(c.slice(5)) - 1]}/${c.slice(0, 4)}`;
      Grafico.montar(box, { x: meses.map((m) => m.competencia), titulo: mes, zero: true, fmt: pct, fmtEixo: (v) => pct(v, 1), ocultas: est.ocultas.dy, aria: "Dividend yield patrimonial por mês",
        series: [{ ...rec, area: true, v: meses.map((m) => m.recomendado_pct) }, { ...decl, v: meses.map((m) => m.dy_declarado_pct) }] });
      nota.textContent = "Rendimento do mês sobre o valor patrimonial da cota. Quando o declarado não bate com os proventos, vale o calculado.";
    } else {
      const anos = {};
      meses.forEach((m) => { const a = (anos[m.competencia.slice(0, 4)] ??= { rec: 0, decl: 0, n: 0, nd: 0 }); if (m.recomendado_pct != null) { a.rec += m.recomendado_pct; a.n++; } if (m.dy_declarado_pct != null) { a.decl += m.dy_declarado_pct; a.nd++; } });
      const x = Object.keys(anos);
      Grafico.montar(box, { x, barras: true, parciais: new Set(x.filter((a) => anos[a].n < 12)), fmt: pct, fmtEixo: (v) => pct(v, 1), ocultas: est.ocultas.dy, aria: "Dividend yield patrimonial por ano",
        nota: (a) => `${anos[a].n} de 12 meses apurados`, series: [{ ...rec, v: x.map((a) => (anos[a].n ? anos[a].rec : null)) }, { ...decl, linha: true, v: x.map((a) => (anos[a].nd ? anos[a].decl : null)) }] });
      nota.textContent = "Soma dos meses apurados, cada um sobre o patrimônio daquele mês. Barra clara é ano sem os 12 meses.";
    }
    const anos = d.anos || [], por = Object.fromEntries(anos.map((a) => [String(a.ano), a])), amort = anos.some((a) => a.amortizacao_ajustado > 0);
    // ano sem pagamento fica no eixo, vazio: pular 2018 a 2023 poria 2017 ao lado de 2024
    const eixo = anos.length ? Array.from({ length: anos.at(-1).ano - anos[0].ano + 1 }, (_, i) => String(anos[0].ano + i)) : [];
    Grafico.montar(el.querySelector('[data-fr-graf="dist"]'), { x: eixo, barras: true, empilhar: true, parciais: new Set(anos.filter((a) => a.parcial).map((a) => String(a.ano))),
      fmt: brl, ocultas: est.ocultas.dist, aria: "Rendimentos distribuídos por cota em cada ano",
      nota: (a) => !por[a] ? "Nenhum pagamento na base local" : `${por[a].pagamentos} pagamentos${por[a].dy_preco_pct == null ? "" : ` · ${pct(por[a].dy_preco_pct)} sobre o preço do fim do ano`}`,
      series: [{ id: "renda", nome: "Rendimento", cor: Grafico.CORES[0], v: eixo.map((a) => por[a]?.valor_ajustado) }, ...(amort ? [{ id: "amort", nome: "Amortização", cor: Grafico.CORES[2], v: eixo.map((a) => por[a]?.amortizacao_ajustado) }] : [])] });
  }

  async function graficosValorizacao(el, tk, est) {
    const box = el.querySelector?.('[data-fr-graf="acum"]');
    if (!box) return;
    let p, ipca;
    try { [p, ipca] = await Promise.all([fetch(`/api/ativo/precos?ticker=${encodeURIComponent(tk)}`).then((r) => r.json()), Rentabilidade.serie("IPCA")]); } catch (_) { p = null; }
    if (!el.isConnected || !el.contains(box)) return;
    const porAno = el.querySelector('[data-fr-graf="ano"]');
    if (!p?.ok || !p.total_desde || !p.a) {
      box.innerHTML = porAno.innerHTML = '<p class="muted">Faltam valores de proventos na base local para comparar a valorização.</p>';
      return;
    }
    const k0 = p.t.findIndex((d) => d >= p.total_desde), corte = { t: p.t.slice(k0), c: p.c.slice(k0), a: p.a.slice(k0) }, t = corte.t;
    const ip = ipca?.ok ? Rentabilidade.alinhar(t, ipca) : t.map(() => null);
    const { anos, media } = valorizacao(corte, ip);
    const C = Grafico.CORES, linhas = [["total", "Com dividendos", C[0], corte.a], ["cota", "Só a cota", C[2], corte.c], ["ipca", "IPCA", C[1], ip]];
    const kpiMedio = el.querySelector("[data-fr-medio]"), kpiReal = el.querySelector("[data-fr-real]");
    if (media) {
      const faixa = `${media.de}–${media.ate} · ${media.n} ${media.n === 1 ? "ano" : "anos"}`;
      kpiMedio.innerHTML = `<strong class="num">${pct(media.dy)}</strong><span class="fr-kpi-sub">${faixa} · sobre o preço</span>`;
      kpiReal.innerHTML = `<strong class="num">${pct(media.real)}</strong><span class="fr-kpi-sub">${media.ipca == null ? "sem IPCA no período" : `renda e cota acima do IPCA · IPCA ${pct(media.ipca)} · cota ${sinal(media.cota)} a.a.`}</span>`;
    }
    const pintar = () => {
      const i0 = Math.max(0, Rentabilidade.inicio(t, PERIODOS.find(([k]) => k === est.per)[1])), x = t.slice(i0);
      const ate = (v) => { let j = v.length - 1; while (j > i0 && v[j] == null) j--; return j; };
      Grafico.montar(box, { x, titulo: dataBR, eixoX: (s) => `${s.slice(5, 7)}/${s.slice(0, 4)}`, fmt: sinal, fmtEixo: (v) => `${n(v, 0)}%`, ocultas: est.ocultas.acum, aria: `Valorização acumulada de ${tk}`,
        series: linhas.map(([id, nome, cor, v]) => ({ id, nome, cor, tracejada: id === "ipca", area: id === "total", v: v.slice(i0).map((y) => (y == null || v[i0] == null ? null : (y / v[i0] - 1) * 100)) })) });
      el.querySelector("[data-fr-acum-periodo]").textContent = `${dataBR(x[0])} a ${dataBR(x.at(-1))}`;
      el.querySelector("[data-fr-acum-res]").innerHTML = linhas.map(([id, nome, cor, v]) => {
        const j = ate(v), r = v[i0] == null || j <= i0 ? null : v[j] / v[i0], dias = (Date.parse(t[j]) - Date.parse(t[i0])) / 864e5;
        return `<li><i style="background:${cor}"></i>${nome}${id === "ipca" && j < t.length - 1 ? ` (até ${dataBR(t[j]).slice(3)})` : ""}<b class="num">${r == null ? "—" : `${sinal((r - 1) * 100, 1)} · ${sinal((r ** (365.25 / dias) - 1) * 100, 1)} a.a.`}</b></li>`;
      }).join("");
    };
    const horizonte = Object.fromEntries(PERIODOS.map(([k, m]) => [k, Rentabilidade.inicio(t, m) >= 0]));
    el.querySelectorAll("[data-fr-per]").forEach((b) => { b.disabled = !horizonte[b.dataset.frPer]; if (b.disabled) b.title = "O histórico com proventos não cobre este período"; });
    est.pintarAcum = pintar;
    pintar();
    const porChave = Object.fromEntries(anos.map((a) => [a.ano, a]));
    Grafico.montar(porAno, { x: anos.map((a) => a.ano), barras: true, parciais: new Set(anos.filter((a) => a.parcial).map((a) => a.ano)), fmt: sinal, fmtEixo: (v) => `${n(v, 0)}%`, ocultas: est.ocultas.ano, aria: `Valorização de ${tk} em cada ano`,
      nota: (a) => `${dataBR(t[porChave[a].i])} a ${dataBR(t[porChave[a].j])}${porChave[a].parcial ? " · ano parcial" : ""}`, series: linhas.map(([id, nome, cor]) => ({ id, nome, cor, v: anos.map((a) => a[id]) })) });
  }

  function kpi(rotulo, valor, sub) {
    return `<div class="fr-kpi"><span class="fr-kpi-rotulo">${e(rotulo)}</span><strong class="num">${valor}</strong>${sub ? `<span class="fr-kpi-sub">${sub}</span>` : ""}</div>`;
  }

  // o valor por cota pode ter mais casas que centavos: a tela mostra até 4 e o valor exato fica na dica
  const porCota = (v) => (v == null ? "—" : `<span title="Valor exato: R$ ${v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 8 })}">R$ ${v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}</span>`);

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
          ${kpi("VP por cota", brl(vp?.valor), vp ? `competência ${compBR(vp.competencia)} · CVM` : "sem informe CVM ligado")}
          ${kpi("DY mercado · 12m", `<span id="fr-dy">${pct(dyMercado)}</span>`, "Rendimentos por cota ÷ cotação do topo")}
          ${classe.classe === "fi_infra" ? "" : kpi("DY do mês", pct(mesesOrd[0]?.recomendado_pct), mesesOrd[0] ? `${compBR(mesesOrd[0].competencia)} · ${e(mesesOrd[0].origem || "sem dado")} · sobre o VP` : "indisponível") + kpi("DY patrimonial · 12m", pct(d.cvm?.disponivel ? d.dy_patrimonial_12m_pct : null),
            cvm.disponivel ? `${d.meses_apurados_12m ?? 0} de 12 meses apurados na CVM (sobre o VP)` : "indisponível") + kpi("DY patrimonial no ano", pct(d.dy_patrimonial_ano_pct),
            d.ano_referencia_patrimonial ? `${d.ano_referencia_patrimonial}${d.ano_patrimonial_parcial ? " (parcial)" : ""} · ${d.meses_apurados_ano ?? 0} meses` : "indisponível")}
          ${kpi("Último rendimento", porCota(ult?.valor_ajustado),
            ult ? `com ${dataBR(ult.data_com)} · pagou ${dataBR(ult.pagamento)}` : "nenhum na memória local")}
          ${kpi("Próximo pagamento", porCota(prox?.valor_ajustado),
            prox ? `pagamento ${dataBR(prox.pagamento)} · ex ${dataBR(prox.data_ex)}` : "Sem anúncio na base local")}
          ${kpi("Valor em 12 meses", porCota(d.valor_12m_ajustado),
            j12.de ? `${dataBR(j12.de)} a ${dataBR(j12.ate)} (data-ex, base de hoje)` : "")}
          <div class="fr-kpi"><span class="fr-kpi-rotulo">DY anual médio</span><div data-fr-medio><strong class="num">—</strong><span class="fr-kpi-sub">sem ano completo na base</span></div></div>
          <div class="fr-kpi"><span class="fr-kpi-rotulo">Rentabilidade real ao ano</span><div data-fr-real><strong class="num">—</strong><span class="fr-kpi-sub">sem ano completo na base</span></div></div>
        </div>

        <div class="fr-grade2 fr-graficos">
          <section class="card fr-card" aria-label="Dividend yield"><div class="fr-cab"><h4>Dividend yield</h4>${seletor("dy", "Agrupar o dividend yield", [["Mensal"], ["Anual"]], "Mensal")}</div>
            <div data-fr-graf="dy"></div><p class="muted fr-nota" data-fr-dy-nota></p></section>
          <section class="card fr-card" aria-label="Distribuição por ano"><div class="fr-cab"><h4>Distribuição por ano</h4><span class="muted">R$ por cota, na base de hoje</span></div>
            <div data-fr-graf="dist"></div><p class="muted fr-nota">Ano pela data ex. Valores antigos já consideram desdobramentos, para os anos serem comparáveis. Barra clara é ano parcial.</p></section>
          <section class="card fr-card" aria-label="Valorização acumulada"><div class="fr-cab"><h4>Valorização acumulada</h4>${seletor("per", "Período", PERIODOS, "MÁX")}</div>
            <span class="muted" data-fr-acum-periodo></span><div data-fr-graf="acum"><p class="muted" role="status">Carregando preços…</p></div><ul class="fr-resumo" data-fr-acum-res></ul>
            <p class="muted fr-nota">Com dividendos reinveste cada provento na data ex. Só a cota é o preço ajustado por desdobramentos. A distância entre as duas é a renda sobre o preço de mercado. Direitos de subscrição não entram na conta.</p></section>
          <section class="card fr-card" aria-label="Valorização por ano"><div class="fr-cab"><h4>Valorização por ano</h4><span class="muted">dezembro contra dezembro</span></div>
            <div data-fr-graf="ano"><p class="muted" role="status">Carregando preços…</p></div><p class="muted fr-nota">Último pregão de cada ano contra o do ano anterior. Barra clara é ano parcial; o período aparece ao passar o mouse.</p></section>
        </div>

        <details><summary>Por que os DYs são diferentes?</summary>
          <p>O DY de mercado usa a cotação do topo. O patrimonial soma os percentuais mensais sobre o valor patrimonial da cota, até o último informe disponível.</p>
          ${d.fechamento?.preco ? `<p>Na série histórica local, a cota fechou a ${brl(d.fechamento.preco)} em ${dataBR(d.fechamento.data)}. Com esse preço, o DY de 12 meses é ${pct(d.dy_preco_12m_pct)}.</p>` : ""}
        </details>
        ${agenda.length ? `<div class="card fr-card"><h4>Agenda</h4><ul class="fr-lista">${agenda.map((p) =>
          `<li>${e(tipo(p.tipo))} · ${porCota(p.valor_ajustado)} · ex ${dataBR(p.data_ex)} · pagamento ${dataBR(p.pagamento)}</li>`).join("")}</ul></div>` : ""}

        <details class="card fr-card"><summary>Conferência mensal do DY com a CVM</summary>
          <div class="fr-cab"><h4>DY patrimonial mensal · CVM</h4>
            <span class="muted">${cvm.disponivel ? `${e(cvm.cobertura?.meses ?? meses.length)} meses (${compBR(cvm.cobertura?.de)}–${compBR(cvm.cobertura?.ate)}) · ${conferidos} conferidos · ${divergentes} divergentes` : "sem informe mensal"}</span></div>
          ${meses.length ? `<div class="table-wrap" tabindex="0"><table>
            <thead><tr><th scope="col">Competência</th><th scope="col" class="num">VP/cota</th><th scope="col" class="num">DY declarado</th><th scope="col" class="num">DY calculado</th><th scope="col" class="num">Recomendado</th><th scope="col">Conferência</th></tr></thead>
            <tbody>${ult12.map(linhaMes).join("")}</tbody><tbody data-fr-meses-extra hidden>${mesesOrd.slice(12).map(linhaMes).join("")}</tbody></table></div>
            ${mesesOrd.length > 12 ? `<button type="button" class="fr-btn" data-fr-alvo="meses" aria-expanded="false">Ver todos os ${mesesOrd.length} meses</button>` : ""}
            <p class="muted fr-nota">Calculado = proventos nominais da competência (data-com) ÷ VP do mês anterior, na mesma base. O Carteirada usa o calculado se a diferença superar tanto 0,05 ponto percentual quanto 15% do declarado. Sem VP anterior ou provento, não há conferência.</p>`
          : `<p class="muted">Sem informe mensal deste fundo na CVM. Os pagamentos continuam abaixo.</p>`}
        </details>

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
    const est = { dy: "Mensal", per: "MÁX", ocultas: { dy: new Set(), dist: new Set(), acum: new Set(), ano: new Set() } };
    graficosDY(el, d, est);
    graficosValorizacao(el, tk, est);
    el.addEventListener?.("click", (ev) => {
      const troca = ev.target?.closest?.("[data-fr-dy], [data-fr-per]");
      if (troca) {
        troca.parentElement.querySelectorAll("button").forEach((b) => { b.classList.toggle("on", b === troca); b.setAttribute("aria-pressed", b === troca); });
        if (troca.dataset.frDy) { est.dy = troca.dataset.frDy; graficosDY(el, d, est); } else { est.per = troca.dataset.frPer; est.pintarAcum?.(); }
        return;
      }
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

  window.FiiRendimentos = { montar, valorizacao };
})();
