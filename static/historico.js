/* Carteira › Histórico: a linha do tempo dos investimentos (compras, vendas, eventos e anotações), por mês.
   Proventos › Um por um: a lista que forma os totais, em grupos que abrem. */
(function () {
  const $ = (id) => document.getElementById(id);
  const MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"];
  const nomeMes = (ym) => ym ? `${MESES[Number(ym.slice(5, 7)) - 1]} de ${ym.slice(0, 4)}` : "Sem data";
  const qtd = (v) => Number(v || 0).toLocaleString("pt-BR", { maximumFractionDigits: 6 });
  const plural = (n, um, varios) => `${n.toLocaleString("pt-BR")} ${n === 1 ? um : varios}`;
  const marcar = (grupo, attr, valor) => grupo.querySelectorAll(".f-pill").forEach((b) => {
    const on = b.dataset[attr] === valor; b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on));
  });
  // apagar pede um segundo clique no mesmo botão, como em Compras e vendas
  const confirmou = (b, pergunta) => {
    if (b.dataset.confirma) return true;
    const antes = b.textContent, nome = b.getAttribute("aria-label");
    b.dataset.confirma = "1"; b.textContent = pergunta; b.classList.add("perigo"); b.setAttribute("aria-label", `${nome}: ${pergunta}`);
    setTimeout(() => { if (b.isConnected) { delete b.dataset.confirma; b.textContent = antes; b.classList.remove("perigo"); b.setAttribute("aria-label", nome); } }, 4000);
    return false;
  };
  const apagar = async (url, feito) => {
    let r;
    try { r = await (await fetch(url, { method: "DELETE" })).json(); } catch (_) { r = { ok: false, erro: "O Carteirada não respondeu. Ele está aberto?" }; }
    window.toast?.(r.ok ? feito : r.erro, r.ok ? "ok" : "erro");
    return r.ok;
  };

  /* ---------------------------------------------------------------- histórico */
  const PASSO = 40;
  const TIPOS = [["", "Tudo"], ["negocio", "Compras e vendas"], ["evento", "Eventos"], ["anotacao", "Anotações"]];
  const H = { linhas: null, tipo: "", limite: PASSO };

  function detalhe(m) {
    const un = `${qtd(m.quantidade)} × ${fmtBRL(m.preco_unitario)}`;
    switch (m.tipo) {
      case "compra": case "venda": return un + (m.custos ? `, ${m.tipo === "venda" ? "menos" : "mais"} ${fmtBRL(m.custos)} de custos` : "");
      case "desdobramento": return `Cada 1 virou ${qtd(m.quantidade)}`;
      case "grupamento": return `Cada ${qtd(m.quantidade)} viraram 1`;
      case "bonificacao": return `Entraram ${qtd(m.quantidade)}` + (m.preco_unitario ? ` a ${fmtBRL(m.preco_unitario)}` : "");
      case "amortizacao": return `${fmtBRL(m.preco_unitario)} devolvidos por cota`;
      case "cotas": return `${qtd(m.quantidade)} cotas conferidas no extrato`;
      default: return "";
    }
  }

  // as pontas da incorporação do dia (sai um papel, entra outro) viram uma linha só
  function montar(movs, notas) {
    const linhas = [], trocas = new Map();
    for (const m of movs) {
      if (/^incorporacao_/.test(m.tipo)) {
        if (!trocas.has(m.data)) trocas.set(m.data, { sai: [], entra: [] });
        trocas.get(m.data)[m.tipo === "incorporacao_saida" ? "sai" : "entra"].push(m);
        continue;
      }
      const deFundo = m.tipo === "venda" && /^resgate(:|$)/.test(m.observacao || "");   // resgate lançado à mão é gravado como venda
      const negocio = !deFundo && /^(compra|venda|aporte|resgate)$/.test(m.tipo);
      const custos = m.tipo === "venda" ? -(m.custos || 0) : m.custos || 0;
      linhas.push({
        id: m.id, data: m.data, grupo: negocio ? "negocio" : "evento", tipo: deFundo ? "resgate" : m.tipo, papel: m.ticker, papeis: m.ticker, texto: detalhe(m),
        obs: /^B3 /.test(m.observacao || "") ? "" : (m.observacao || "").replace(deFundo ? /^resgate:?\s*/ : "", ""),
        valor: negocio || deFundo ? m.quantidade * m.preco_unitario + custos : null,
        apagar: negocio ? "" : "/api/movimentacoes/" + m.id,
      });
    }
    trocas.forEach(({ sai, entra }, data) => {
      const nomes = (l) => [...new Set(l.map((m) => m.ticker))].join(", "), soma = (l) => l.reduce((s, m) => s + m.quantidade, 0);
      const papel = `${nomes(sai)} → ${nomes(entra)}`, um = sai[0] || entra[0], custo = entra.reduce((s, m) => s + (m.valor_total || 0), 0);
      linhas.push({
        id: um.id, data, grupo: "evento", tipo: "incorporacao", papel, papeis: papel,
        texto: `${qtd(soma(sai))} viraram ${qtd(soma(entra))}, ${custo ? `com custo informado de ${fmtBRL(custo)}` : "com o mesmo custo total"}`,
        obs: um.observacao === papel || /^B3 /.test(um.observacao || "") ? "" : um.observacao || "", valor: null, apagar: "/api/movimentacoes/" + um.id,
      });
    });
    for (const a of notas) linhas.push({ id: a.id, data: a.data, grupo: "anotacao", tipo: "anotacao", papel: a.ticker, papeis: a.ticker, texto: a.texto, obs: "", valor: null, apagar: "/api/anotacoes/" + a.id });
    return linhas.sort((x, y) => (y.data || "").localeCompare(x.data || "") || y.id - x.id);
  }

  const ROTULO = { ...window.ROTULO_MOV, incorporacao: "troca", anotacao: "anotação", aporte: "aplicação" };
  const linhaHtml = (l) => `<li class="hist-linha">
      <time datetime="${esc(l.data)}" class="num">${esc(l.data.slice(8, 10))}/${esc(l.data.slice(5, 7))}</time>
      <span class="mov-tipo ${l.tipo === "compra" || l.tipo === "venda" ? l.tipo : ""}">${esc(ROTULO[l.tipo] || l.tipo.replace(/_/g, " "))}</span>
      <div class="hist-texto"><strong>${esc(l.papel)}</strong> <span>${esc(l.texto)}</span>${l.obs ? `<p>${esc(l.obs)}</p>` : ""}</div>
      <span class="num hist-valor">${l.valor != null ? fmtBRL(l.valor) : ""}</span>
      ${l.apagar ? `<button type="button" class="link-btn mov-apagar" data-hist-apagar="${l.apagar}" data-tipo="${l.tipo}" aria-label="Apagar ${esc(ROTULO[l.tipo] || l.tipo)} de ${esc(l.papel)}">apagar</button>` : "<span></span>"}
    </li>`;

  function pintar() {
    const caixa = $("hist-lista"), busca = $("hist-busca").value.trim().toUpperCase(), ano = $("hist-ano").value;
    const base = H.linhas.filter((l) => (!busca || l.papeis.toUpperCase().includes(busca)) && (!ano || l.data.startsWith(ano)));
    $("hist-tipos").innerHTML = TIPOS.map(([v, n]) => `<button type="button" class="f-pill ${v === H.tipo ? "active" : ""}" data-tipo="${v}" aria-pressed="${v === H.tipo}">${n} <span class="num">${base.filter((l) => !v || l.grupo === v).length}</span></button>`).join("");
    const lista = base.filter((l) => !H.tipo || l.grupo === H.tipo);
    if (!lista.length) {
      caixa.innerHTML = H.linhas.length
        ? `<div class="hist-vazio"><p>Nada com esses filtros.</p><button type="button" class="pill-btn" data-hist-limpar>Limpar filtros</button></div>`
        : `<div class="hist-vazio"><p>As compras, vendas e eventos da sua carteira aparecem aqui.</p><button type="button" class="pill-btn" data-hist-compras>Lançar a primeira compra</button></div>`;
      return;
    }
    const meses = new Map();
    lista.slice(0, H.limite).forEach((l) => { const m = l.data.slice(0, 7); if (!meses.has(m)) meses.set(m, []); meses.get(m).push(l); });
    caixa.innerHTML = [...meses].map(([m, ls]) => `<section class="hist-mes"><h4>${nomeMes(m)}</h4><ul>${ls.map(linhaHtml).join("")}</ul></section>`).join("")
      + (lista.length > H.limite ? `<div class="hist-mais"><button type="button" class="pill-btn" data-hist-mais>Mostrar mais ${Math.min(PASSO, lista.length - H.limite)}</button><span class="muted">${H.limite} de ${lista.length}</span></div>` : "");
  }

  window.carregarHistorico = async function () {
    let d;
    try { d = await (await fetch("/api/movimentacoes")).json(); } catch (_) { d = { ok: false }; }
    if (!d.ok) {
      H.linhas = null;
      $("hist-lista").innerHTML = `<div class="hist-vazio" role="alert"><p>Não consegui ler o histórico. Confira se o Carteirada está aberto.</p><button type="button" class="pill-btn" data-hist-recarregar>Tentar de novo</button></div>`;
      return;
    }
    H.linhas = montar(d.movimentacoes || [], d.anotacoes || []);
    const sel = $("hist-ano"), anos = [...new Set(H.linhas.map((l) => l.data.slice(0, 4)))].sort().reverse();
    if (anos.join() !== [...sel.options].slice(1).map((o) => o.value).join()) {
      const antes = sel.value;
      sel.innerHTML = `<option value="">Todos os anos</option>` + anos.map((a) => `<option value="${a}">${a}</option>`).join("");
      sel.value = anos.includes(antes) ? antes : "";
    }
    pintar();
  };
  ganchoAba("historico", window.carregarHistorico);

  const refiltrar = () => { if (!H.linhas) return; H.limite = PASSO; pintar(); };
  $("hist-busca").addEventListener("input", refiltrar);
  $("hist-ano").addEventListener("change", refiltrar);
  $("tab-historico").addEventListener("click", async (ev) => {
    const alvo = (s) => ev.target.closest(s);
    const tipo = alvo("#hist-tipos .f-pill");
    if (tipo) { H.tipo = tipo.dataset.tipo; refiltrar(); $("hist-tipos").querySelector(".active").focus(); return; }
    if (alvo("[data-hist-novo]")) return void window.abrirEvento();
    if (alvo("[data-hist-compras]")) return irParaAba("lancamentos");
    if (alvo("[data-hist-recarregar]")) return window.carregarHistorico();
    if (alvo("[data-hist-mais]")) {
      const vistos = H.limite;
      H.limite += PASSO; pintar();
      const nova = $("hist-lista").querySelectorAll(".hist-linha")[vistos];
      if (nova) { nova.tabIndex = -1; nova.focus({ preventScroll: true }); }
      return;
    }
    if (alvo("[data-hist-limpar]")) { H.tipo = ""; $("hist-busca").value = ""; $("hist-ano").value = ""; return refiltrar(); }
    const b = alvo("[data-hist-apagar]");
    if (!b || !confirmou(b, "apagar mesmo?")) return;
    if (await apagar(b.dataset.histApagar, b.dataset.tipo === "anotacao" ? "Anotação apagada." : "Evento apagado. A posição foi refeita.")) { await window.carregarHistorico(); carregarEstado(); }
  });

  /* ---------------------------------------------------------------- proventos, um por um */
  const P = { linhas: [], sit: "pago", abertos: new Set(), limite: PASSO, ord: { k: null, dir: 1 } };
  const COLUNAS = [["pagamento", "Pagamento", ""], ["ticker", "Ativo", ""], ["tipo", "Tipo", ""], ["data_com", "Data-com", "num"], ["quantidade", "Quantidade", "num"], ["por_cota", "Por cota", "num"], ["liquido", "Líquido", "num"]];
  const TIPO_PROV = { dividendo: "Dividendo", jcp: "JCP", rendimento_fii: "Rendimento", rendimento_fiagro: "Rendimento", amortizacao: "Amortização", dividendo_internacional: "Dividendo do exterior",
    distribuicao_extraordinaria: "Extraordinário", restituicao_capital: "Restituição de capital", bonificacao: "Bonificação" };

  function periodo() {
    const hoje = new Date(), iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const a = hoje.getFullYear(), m = hoje.getMonth();
    return { mes: [iso(new Date(a, m, 1)), "9"], mes_ant: [iso(new Date(a, m - 1, 1)), iso(new Date(a, m, 0))], "12m": [iso(new Date(a, m, hoje.getDate() - 365)), "9"],   // o mesmo corte do painel
      ano: [`${a}-01-01`, "9"], ano_ant: [`${a - 1}-01-01`, `${a - 1}-12-31`], tudo: ["", "9"] }[$("pl-periodo").value];
  }
  // só renda entra na soma: capital devolvido e o que não conta aparecem na linha, fora do total
  const somar = (ls) => ls.reduce((s, l) => s + (l.situacao === "pago" || l.situacao === "a_receber" ? l.liquido : 0), 0);
  const AVISO = { capital: "fora do total", nao_conta: "não conta", a_receber: "a receber" };

  const porCota = (l) => `${l.moeda === "BRL" ? "R$" : esc(l.moeda)} ${Number(l.por_cota || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 6 })}`;
  const provHtml = (l) => `<tr>
      <td class="num pl-data">${esc(fmtDataBR(l.pagamento))}</td><td><strong>${esc(l.ticker)}</strong></td><td class="pl-tipo">${esc(TIPO_PROV[l.tipo] || l.tipo.replace(/_/g, " "))}<small class="mov-nota pl-estreita">${qtd(l.quantidade)} × ${porCota(l)}</small>${l.motivo ? `<small class="mov-nota">${esc(l.motivo)}</small>` : ""}</td>
      <td class="num pl-larga">${esc(fmtDataBR(l.data_com))}</td><td class="num pl-larga">${qtd(l.quantidade)}</td>
      <td class="num pl-larga">${porCota(l)}</td>
      <td class="num pl-valor">${fmtBRL(l.liquido)}${l.bruto - l.liquido > 0.004 ? `<small class="mov-nota">${fmtBRL(l.bruto)} antes do imposto</small>` : ""}${AVISO[l.situacao] && P.sit !== l.situacao ? `<small class="mov-nota">${AVISO[l.situacao]}</small>` : ""}</td>
      <td class="num pl-acao">${l.manual ? `<button type="button" class="link-btn mov-apagar" data-pl-apagar="${l.id}" aria-label="Apagar provento de ${esc(l.ticker)} de ${esc(fmtDataBR(l.pagamento))}">apagar</button>` : ""}</td></tr>`;

  function pintarProventos() {
    const caixa = $("pl-lista"), busca = $("pl-busca").value.trim().toUpperCase(), grupo = $("pl-grupo").value, [de, ate] = periodo();
    $("pl-periodo-caixa").hidden = P.sit !== "pago";
    const lista = P.linhas.filter((l) => (!busca || l.ticker.includes(busca)) && (P.sit === "manual" ? l.manual
      : l.situacao !== "nao_conta" && l.pago === (P.sit === "pago") && (!l.pago || (l.pagamento >= de && l.pagamento <= ate))))
      .sort((a, b) => (P.sit === "a_receber" ? 1 : -1) * a.pagamento.localeCompare(b.pagamento) || a.ticker.localeCompare(b.ticker));
    if (!lista.length) {
      caixa.innerHTML = `<div class="hist-vazio"><p>${busca ? `Nenhum provento de ${esc(busca)} aqui.` : P.sit === "manual" ? "Você ainda não digitou nenhum provento."
        : P.sit === "a_receber" ? "Nenhum pagamento anunciado para os seus papéis." : "Nenhum provento recebido nesse período."}</p></div>`;
      return;
    }
    const cab = `<thead>${Ordem.cabecalho(COLUNAS, P.ord).replace("</tr>", '<th scope="col"><span class="so-leitor">Ações</span></th></tr>')}</thead>`;
    const valor = (l, k) => (k === "tipo" ? TIPO_PROV[l.tipo] || l.tipo : l[k]);
    let corpo, total;
    if (grupo) {
      const gs = new Map();
      lista.forEach((l) => { const k = grupo === "mes" ? l.pagamento.slice(0, 7) : l[grupo] || "Fora da carteira"; if (!gs.has(k)) gs.set(k, []); gs.get(k).push(l); });
      // com uma coluna escolhida, as linhas de cada grupo e os próprios grupos seguem a ordem dela (o valor do grupo é a soma)
      gs.forEach((ls, k) => gs.set(k, Ordem.aplicar(ls, P.ord, valor)));
      const ord = Ordem.aplicar(grupo === "mes" ? [...gs] : [...gs].sort((a, b) => somar(b[1]) - somar(a[1])), P.ord, ([, ls], k) => (k === "liquido" ? somar(ls) : valor(ls[0], k)));
      total = ord.length;
      corpo = ord.slice(0, P.limite).map(([k, ls]) => {
        const aberto = P.abertos.has(k);
        return `<tbody><tr class="pl-grupo"><th scope="rowgroup" colspan="6"><button type="button" data-pl-grupo="${esc(k)}" aria-expanded="${aberto}"><svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 3 5 5-5 5"/></svg>${esc(grupo === "mes" ? nomeMes(k) : k)} <span class="muted">${plural(ls.length, "provento", "proventos")}</span></button></th><td class="num"><b>${fmtBRL(somar(ls))}</b></td><td></td></tr>${aberto ? ls.map(provHtml).join("") : ""}</tbody>`;
      }).join("");
    } else {
      total = lista.length;
      corpo = `<tbody>${Ordem.aplicar(lista, P.ord, valor).slice(0, P.limite).map(provHtml).join("")}</tbody>`;
    }
    caixa.innerHTML = `<p class="pl-total"><b class="num">${fmtBRL(somar(lista))}</b> <span class="muted">em ${plural(lista.length, "provento", "proventos")}, já sem o imposto</span></p>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Proventos um por um"><table class="pl-tab">${cab}${corpo}</table></div>`
      + (total > P.limite ? `<div class="hist-mais"><button type="button" class="pill-btn" data-pl-mais>Mostrar mais ${Math.min(PASSO, total - P.limite)}</button><span class="muted">${P.limite} de ${total}</span></div>` : "");
  }
  window.pintarProventosLista = (linhas) => { P.linhas = linhas; pintarProventos(); };

  const refazer = () => { P.limite = PASSO; pintarProventos(); };
  $("pl-busca").addEventListener("input", refazer);
  $("pl-periodo").addEventListener("change", refazer);
  $("pl-grupo").addEventListener("change", () => { P.abertos.clear(); refazer(); });
  // no celular a tabela não mostra os títulos das colunas: a mesma ordem fica nesta lista
  $("pl-ordem").addEventListener("change", (ev) => { P.ord.k = ev.target.value || null; P.ord.dir = P.ord.k === "liquido" ? -1 : 1; refazer(); });
  document.querySelector(".pl-card").addEventListener("click", async (ev) => {
    const sit = ev.target.closest("#pl-situacao .f-pill");
    if (sit) { P.sit = sit.dataset.sit; marcar($("pl-situacao"), "sit", P.sit); return refazer(); }
    const g = ev.target.closest("[data-pl-grupo]");
    if (g) {
      const k = g.dataset.plGrupo;
      if (!P.abertos.delete(k)) P.abertos.add(k);
      pintarProventos();
      return [...document.querySelectorAll("[data-pl-grupo]")].find((b) => b.dataset.plGrupo === k)?.focus({ preventScroll: true });
    }
    if (Ordem.clicar(ev, P.ord)) {
      const k = ev.target.closest("th").dataset.ord;
      pintarProventos();
      return document.querySelector(`.pl-tab th[data-ord="${k}"] button`)?.focus({ preventScroll: true });
    }
    if (ev.target.closest("[data-pl-mais]")) { P.limite += PASSO; return pintarProventos(); }
    const b = ev.target.closest("[data-pl-apagar]");
    if (!b || !confirmou(b, "apagar mesmo?")) return;
    const id = Number(b.dataset.plApagar);
    if (!await apagar("/api/dividendos/proventos/" + id, "Provento apagado.")) return;
    P.linhas = P.linhas.filter((l) => l.id !== id);   // sai da lista já: os totais da tela levam alguns segundos para refazer
    pintarProventos();
    carregarDividendos();
  });
})();
