/* Nota de corretagem: o total de taxas da nota dividido entre as compras e vendas do pregão.
   Abre na gaveta lateral. A conta vem sempre do servidor (simular), para a prévia e o que grava serem o mesmo número. */
(function () {
  const e = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const brl = (v) => Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  const qtd = (v) => Number(v || 0).toLocaleString("pt-BR", { maximumFractionDigits: 4 });
  const dataBR = (d) => (d ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : "");
  const hojeISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
  const json = async (url, corpo) => {
    const r = await fetch(url, corpo ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) } : { cache: "no-store" });
    return r.json();
  };

  window.abrirNotaCorretagem = function ({ aoSalvar } = {}) {
    let ops = [], novas = [], conta = null, pedido = 0, tLista = 0, tConta = 0;
    const hoje = hojeISO();
    const campos = `
      <label class="fld"><span>Data do pregão</span><input name="data" type="date" required max="${hoje}"></label>
      <label class="fld"><span>Corretora</span><input name="corretora" list="nc-corretoras" autocomplete="off" placeholder="A da nota"><datalist id="nc-corretoras"></datalist></label>
      <div class="nc-pendentes" id="nc-pendentes" hidden></div>
      <section class="nc-bloco" aria-labelledby="nc-ops-tit">
        <h4 id="nc-ops-tit">Operações da nota</h4>
        <div id="nc-ops" aria-live="polite"></div>
        <div id="nc-novas"></div>
        <button type="button" class="link-btn nc-acrescentar" data-nc-nova>+ Acrescentar operação que falta</button>
      </section>
      <label class="fld"><span>Taxas totais da nota, em R$</span><input name="taxas" type="text" inputmode="decimal" autocomplete="off" placeholder="12,47" required></label>
      <label class="fld"><span>Líquido da nota (opcional)</span><input name="liquido" type="text" inputmode="decimal" autocomplete="off" placeholder="-4.462,97"></label>
      <p class="nc-dica">Taxas totais: corretagem + emolumentos + liquidação, como no resumo da nota. O IRRF não entra.</p>
      <div class="nc-resumo" id="nc-resumo" aria-live="polite"></div>`;

    const d = window.abrirGaveta({
      titulo: "Nota de corretagem",
      ajuda: "Informe o total de taxas da nota uma vez. O app divide entre as operações do pregão, pelo valor de cada uma, e elas passam a contar no preço médio e no imposto.",
      campos, enviar: "Salvar nota",
      aoAbrir: (dlg, form) => {
        const $ = (s) => dlg.querySelector(s);
        const marcadas = () => ops.filter((o) => o.marcada).map((o) => o.id);
        const corpo = (simular) => ({ data: form.data.value, corretora: form.corretora.value, taxas: form.taxas.value, liquido: form.liquido.value,
          existentes: marcadas(), novas: novas.map(({ tipo, ticker, quantidade, preco }) => ({ tipo, ticker, quantidade, preco })), simular });

        // estrutura das linhas só muda quando a lista muda; a taxa de cada uma é atualizada no lugar, sem tirar o foco de quem digita
        const pintaOps = () => {
          const fica = form.corretora.value.trim();
          $("#nc-ops").innerHTML = !form.data.value ? `<p class="nc-vazio">Escolha a data do pregão para ver as operações lançadas nele.</p>`
            : ops.length ? ops.map((o) => `<label class="nc-op${o.marcada ? "" : " off"}">
                <input type="checkbox" data-nc-op="${o.id}" ${o.marcada ? "checked" : ""} aria-label="Incluir ${e(o.ticker)} na nota">
                <span class="mov-tipo ${o.tipo}">${o.tipo}</span>
                <span class="nc-papel"><b>${e(o.ticker)}</b><small>${qtd(o.quantidade)} × ${brl(o.preco_unitario)}${o.sem_corretora ? ` · sem corretora${fica ? ", fica " + e(fica) : ""}` : ""}</small></span>
                <span class="nc-valor num"><b>${brl(o.valor)}</b><small data-nc-custo="${o.id}"></small></span>
              </label>`).join("")
            : `<p class="nc-vazio">Nenhuma compra ou venda lançada em ${dataBR(form.data.value)}${fica ? " nesta corretora" : ""}. Acrescente as operações da nota abaixo.</p>`;
          pintaCustos();
        };

        const pintaNovas = () => {
          $("#nc-novas").innerHTML = novas.map((n, i) => `<div class="nc-nova" data-i="${i}">
              <button type="button" class="mov-tipo ${n.tipo} nc-tipo" data-nc-tipo="${i}" aria-label="${n.tipo === "compra" ? "Compra" : "Venda"}: clique para trocar">${n.tipo}</button>
              <input data-k="ticker" value="${e(n.ticker)}" placeholder="Ativo" aria-label="Código do ativo" autocapitalize="characters" autocomplete="off">
              <input data-k="quantidade" value="${e(n.quantidade)}" placeholder="Qtd" aria-label="Quantidade" inputmode="decimal" autocomplete="off">
              <input data-k="preco" value="${e(n.preco)}" placeholder="Preço" aria-label="Preço por unidade, em R$" inputmode="decimal" autocomplete="off">
              <button type="button" class="link-btn nc-tirar" data-nc-tirar="${i}" aria-label="Tirar esta linha">×</button>
              <small class="nc-nova-taxa num" data-nc-custo-nova="${i}"></small>
            </div>`).join("");
          pintaCustos();
        };

        const pintaCustos = () => {
          const custo = new Map(conta?.taxas ? conta.existentes.map((m) => [m.id, m.custo_novo]) : []);   // sem taxa digitada, mostra o que já está gravado
          ops.forEach((o) => {
            const el = $(`[data-nc-custo="${o.id}"]`);
            if (!el) return;
            const novo = o.marcada ? custo.get(o.id) : null;
            el.innerHTML = novo == null ? (o.custos ? "taxa " + brl(o.custos) : "sem taxa")
              : Math.abs(novo - o.custos) > 0.004 && o.custos ? `<s>${brl(o.custos)}</s> taxa ${brl(novo)}` : "taxa " + brl(novo);
          });
          (conta?.taxas ? conta.novas : []).forEach((n, i) => { const el = $(`[data-nc-custo-nova="${i}"]`); if (el) el.textContent = "taxa " + brl(n.custo_novo); });
        };

        const pintaResumo = (erro) => {
          const box = $("#nc-resumo");
          if (erro) { box.innerHTML = `<p class="nc-aviso">${e(erro)}</p>`; return; }
          if (!conta) { box.innerHTML = ""; return; }
          const dif = conta.diferenca_liquido;
          box.innerHTML = `<dl>
              <div><dt>Compras</dt><dd class="num">${brl(conta.compras)}</dd></div>
              <div><dt>Vendas</dt><dd class="num">${brl(conta.vendas)}</dd></div>
              <div><dt>Taxas divididas</dt><dd class="num">${brl(conta.taxas)}</dd></div>
              <div><dt>Líquido calculado</dt><dd class="num">${brl(conta.liquido_calculado)}</dd></div>
            </dl>
            ${dif == null ? "" : Math.abs(dif) < 0.005 ? `<p class="nc-confere ok">Bate com o líquido da nota.</p>`
              : `<p class="nc-confere dif">Diferença de ${brl(Math.abs(dif))} para o líquido da nota. Confira as operações e as taxas; o IRRF da nota explica diferenças de centavos.</p>`}`;
        };

        const simular = () => {
          clearTimeout(tConta);
          tConta = setTimeout(async () => {
            const meu = ++pedido;
            if (!form.data.value || (!marcadas().length && !novas.length)) { conta = null; pintaCustos(); pintaResumo(); return; }
            let r;
            try { r = await json("/api/movimentacoes/nota", corpo(true)); } catch (_) { r = { ok: false, erro: "Sem resposta do app. Ele ainda está aberto?" }; }
            if (meu !== pedido) return;
            conta = r.ok ? r : null;
            pintaCustos(); pintaResumo(r.ok ? null : r.erro);
          }, 250);
        };

        const carregarOps = () => {
          clearTimeout(tLista);
          tLista = setTimeout(async () => {
            const dia = form.data.value;
            let r = { ok: false };
            try { r = await json(`/api/movimentacoes/nota?data=${encodeURIComponent(dia || hoje)}&corretora=${encodeURIComponent(form.corretora.value)}`); } catch (_) {}
            if (!r.ok) { ops = []; pintaOps(); return; }
            $("#nc-corretoras").innerHTML = (r.corretoras || []).map((c) => `<option value="${e(c)}">`).join("");
            const pend = r.pendentes || [], box = $("#nc-pendentes");
            box.hidden = !pend.length;
            box.innerHTML = pend.length ? `<span>Pregões com operações sem taxa</span><div>${pend.map((p) => `<button type="button" class="nc-chip${p.data === dia && p.corretora === (r.corretora || "") ? " on" : ""}" data-nc-dia="${p.data}" data-nc-corretora="${e(p.corretora)}">${dataBR(p.data)}${p.corretora ? " · " + e(p.corretora) : ""} <small>${p.operacoes}</small></button>`).join("")}</div>` : "";
            ops = dia ? (r.operacoes || []).map((o) => ({ ...o, marcada: true })) : [];
            pintaOps(); simular();
          }, 200);
        };

        dlg.addEventListener("click", (ev) => {
          const chip = ev.target.closest("[data-nc-dia]");
          if (chip) { form.data.value = chip.dataset.ncDia; form.corretora.value = chip.dataset.ncCorretora; carregarOps(); return; }
          if (ev.target.closest("[data-nc-nova]")) {
            novas.push({ tipo: "compra", ticker: "", quantidade: "", preco: "" }); pintaNovas();
            $(`#nc-novas .nc-nova:last-child input[data-k="ticker"]`)?.focus(); return;
          }
          const tp = ev.target.closest("[data-nc-tipo]");
          if (tp) { const n = novas[+tp.dataset.ncTipo]; n.tipo = n.tipo === "compra" ? "venda" : "compra"; pintaNovas(); $(`[data-nc-tipo="${tp.dataset.ncTipo}"]`)?.focus(); simular(); return; }
          const tira = ev.target.closest("[data-nc-tirar]");
          if (tira) { novas.splice(+tira.dataset.ncTirar, 1); pintaNovas(); simular(); }
        });
        dlg.addEventListener("change", (ev) => {
          const c = ev.target.closest("[data-nc-op]");
          if (!c) return;
          const o = ops.find((x) => String(x.id) === c.dataset.ncOp);
          if (o) { o.marcada = c.checked; c.closest(".nc-op").classList.toggle("off", !c.checked); }
          simular();
        });
        form.addEventListener("input", (ev) => {
          const linha = ev.target.closest(".nc-nova");
          if (linha) { novas[+linha.dataset.i][ev.target.dataset.k] = ev.target.value; simular(); return; }
          if (ev.target.name === "data" || ev.target.name === "corretora") { carregarOps(); return; }
          simular();
        });

        pintaOps();
        (async () => {   // abre no pregão sem taxa mais recente: é por ele que a pessoa costuma começar
          let r = { ok: false };
          try { r = await json(`/api/movimentacoes/nota?data=${hoje}`); } catch (_) {}
          const p = (r.pendentes || [])[0];
          form.data.value = p ? p.data : hoje;
          if (p) form.corretora.value = p.corretora;
          carregarOps();
        })();
      },
      aoEnviar: async (v, dlg) => {
        const corpo = { data: v.data, corretora: v.corretora, taxas: v.taxas, liquido: v.liquido,
          existentes: ops.filter((o) => o.marcada).map((o) => o.id), novas: novas.map(({ tipo, ticker, quantidade, preco }) => ({ tipo, ticker, quantidade, preco })) };
        // o erro fica no fim de um formulário longo: leva a pessoa até ele
        const falha = (msg) => { dlg.erro(msg); const f = dlg.querySelector("form"); f.scrollTop = f.scrollHeight; return false; };
        if (!corpo.data) return falha("Informe a data do pregão.");
        if (!String(corpo.taxas || "").trim()) return falha("Informe as taxas totais da nota. Para apagar as taxas, digite 0.");
        const r = await json("/api/movimentacoes/nota", corpo);
        if (!r.ok) return falha(r.erro || "Não deu para salvar a nota.");
        const n = r.existentes.length + r.novas.length;
        window.toast?.(`Nota de ${dataBR(r.data)} salva: ${brl(r.taxas)} divididos entre ${n} ${n === 1 ? "operação" : "operações"}${r.novas.length ? `, ${r.novas.length} ${r.novas.length === 1 ? "nova" : "novas"}` : ""}. Preço médio e imposto já contam as taxas.`, "ok");
        if (r.corretora_preenchida) window.toast?.(`${r.corretora_preenchida} ${r.corretora_preenchida === 1 ? "operação ganhou" : "operações ganharam"} a corretora ${r.corretora}.`, "info");
        window.carregarMovimentacoesUI?.(); window.carregarEstado?.();
        aoSalvar?.(r);
      },
    });
    return d;
  };

  document.getElementById("mov-nota")?.addEventListener("click", () => window.abrirNotaCorretagem());
})();
