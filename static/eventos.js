/* Eventos corporativos lançados à mão: incorporação ou troca de ticker, amortização, resgate de fundo e anotação.
   Abre na gaveta lateral, a partir de Compras e vendas ("O que aconteceu") ou da gaveta do ativo. */
(function () {
  const e = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const brl = (v) => Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  const num = (v) => { const t = String(v ?? "").trim().replace(/^R\$\s?/, ""); return Number(t.includes(",") || /^\d{1,3}(\.\d{3})+$/.test(t) ? t.replace(/\./g, "").replace(",", ".") : t) || 0; };   // "6.500" é seis mil e quinhentos, como no servidor
  const hojeISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
  const TIPOS = [["incorporacao", "Incorporação"], ["amortizacao", "Amortização"], ["resgate", "Resgate"], ["anotacao", "Anotação"]];
  const AJUDA = {
    incorporacao: "Um papel virou outro (fusão, incorporação, troca de código). O custo passa inteiro para o papel novo: não é venda e não paga imposto. Se o administrador informou outro custo para as cotas novas, preencha o campo.",
    amortizacao: "O fundo devolveu parte do capital. O custo das cotas cai por esse valor; a quantidade continua igual. Use a data ex do informe do fundo.",
    resgate: "O fundo foi liquidado e pagou as cotas. Entra como venda pelo valor recebido por cota, e o resultado vai para o imposto.",
    anotacao: "Só um registro na linha do tempo do ativo, como troca de gestora ou de nome. Não muda posição, preço médio nem imposto.",
  };
  window.TIPOS_EVENTO = TIPOS.map(([v]) => v);

  window.abrirEvento = function ({ tipo = "incorporacao", ticker = "", data = "", aoSalvar } = {}) {
    let t = TIPOS.some(([v]) => v === tipo) ? tipo : "incorporacao";
    const hoje = hojeISO();
    const campos = `<input type="hidden" name="tipo" value="${t}">
      <div class="lc-tipo" role="group" aria-label="Tipo de evento">${TIPOS.map(([v, n]) => `<button type="button" data-ev="${v}" class="${v === t ? "active" : ""}" aria-pressed="${v === t}">${n}</button>`).join("")}</div>
      <p class="ev-ajuda" id="ev-ajuda"></p>
      <label class="fld"><span data-ev-rot="ticker">Código</span><input name="ticker" value="${e(ticker)}" placeholder="IRDM11" autocomplete="off" autocapitalize="characters" required></label>
      <label class="fld"><span data-ev-rot="data">Data</span><input name="data" type="date" max="${hoje}" value="${e(data || hoje)}" required></label>
      <label class="fld" data-ev-so="incorporacao resgate"><span data-ev-rot="quantidade">Quantidade</span><input name="quantidade" inputmode="decimal" autocomplete="off" placeholder="100"></label>
      <label class="fld" data-ev-so="incorporacao"><span>Código novo</span><input name="ticker_novo" placeholder="IRIM11" autocomplete="off" autocapitalize="characters"></label>
      <label class="fld" data-ev-so="incorporacao"><span>Quantidade recebida</span><input name="quantidade_nova" inputmode="decimal" autocomplete="off" placeholder="100"></label>
      <label class="fld fld-wide" data-ev-so="incorporacao"><span>Custo total das cotas novas, em R$ (opcional)</span><input name="custo" inputmode="decimal" autocomplete="off" placeholder="vazio: passa o custo inteiro"></label>
      <label class="fld" data-ev-so="amortizacao resgate"><span data-ev-rot="valor">Valor por cota, em R$</span><input name="valor" inputmode="decimal" autocomplete="off" placeholder="2,50"></label>
      <label class="fld fld-wide"><span data-ev-rot="observacao">Observação (opcional)</span><textarea name="observacao" rows="2" maxlength="500"></textarea></label>
      <div class="lc-conta ev-conta" id="ev-conta"></div>`;

    return window.abrirGaveta({
      titulo: "Evento corporativo",
      ajuda: "O que o extrato da B3 não trouxe. Fica no histórico do ativo e, quando muda a posição, vale para preço médio, proventos e imposto.",
      campos, enviar: "Lançar evento",
      aoAbrir: (dlg, form) => {
        const pinta = () => {
          form.tipo.value = t;
          dlg.querySelectorAll("[data-ev]").forEach((b) => { const on = b.dataset.ev === t; b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on)); });
          dlg.querySelectorAll("[data-ev-so]").forEach((x) => { x.hidden = !x.dataset.evSo.split(" ").includes(t); });
          dlg.querySelector("#ev-ajuda").textContent = AJUDA[t];
          const rot = (k, txt) => { dlg.querySelector(`[data-ev-rot="${k}"]`).textContent = txt; };
          rot("ticker", t === "incorporacao" ? "Código antigo" : "Código");
          rot("data", t === "amortizacao" ? "Data ex" : "Data");
          rot("quantidade", t === "incorporacao" ? "Quantidade que saiu" : "Cotas resgatadas");
          rot("valor", t === "resgate" ? "Valor recebido por cota, em R$" : "Valor por cota, em R$");
          rot("observacao", t === "anotacao" ? "O que aconteceu" : "Observação (opcional)");
          const q = num(form.quantidade.value), v = num(form.valor.value), conta = dlg.querySelector("#ev-conta");
          const a = form.ticker.value.trim().toUpperCase() || "—", b = form.ticker_novo.value.trim().toUpperCase() || "—";
          conta.hidden = t === "anotacao";
          conta.innerHTML = t === "incorporacao"
            ? `<div><small>Sai</small><b class="num">${q ? q.toLocaleString("pt-BR") : "—"}</b><span>${e(a)}</span></div><i aria-hidden="true">→</i>
               <div><small>Entra</small><b class="num">${num(form.quantidade_nova.value) ? num(form.quantidade_nova.value).toLocaleString("pt-BR") : "—"}</b><span>${e(b)}, ${num(form.custo.value) ? "por " + brl(num(form.custo.value)) : "com o custo de " + e(a)}</span></div>`
            : t === "amortizacao" ? `<p class="lc-res"><span>Abate do custo, por cota</span><b class="num">${v ? brl(v) : "—"}</b></p>`
            : `<p class="lc-res"><span>Total recebido</span><b class="num">${q && v ? brl(q * v) : "—"}</b></p>`;
          form.querySelector('button[type="submit"]').textContent = t === "anotacao" ? "Salvar anotação" : "Lançar evento";
        };
        dlg.addEventListener("click", (ev) => { const b = ev.target.closest("[data-ev]"); if (b) { t = b.dataset.ev; pinta(); } });
        form.addEventListener("input", pinta);
        pinta();
      },
      aoEnviar: async (v, dlg) => {
        let r;
        try { r = await (await fetch("/api/eventos", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(v) })).json(); }
        catch (_) { r = { ok: false, erro: "O Carteirada não respondeu. Ele está aberto?" }; }
        if (!r.ok) { dlg.erro(r.erro || "Não deu para lançar o evento."); const f = dlg.querySelector("form"); f.scrollTop = f.scrollHeight; return false; }
        window.toast?.(r.tipo === "incorporacao" ? `${r.antigo} virou ${r.novo}, a preço médio de ${brl(r.posicao_novo?.preco_medio)}.`
          : r.tipo === "amortizacao" ? `Amortização de ${r.ticker} lançada: o preço médio caiu para ${brl(r.posicao?.preco_medio)}.`
          : r.tipo === "resgate" ? `Resgate de ${r.ticker} lançado como venda. Resultado: ${(r.resultado > 0 ? "+" : "") + brl(r.resultado)}.`
          : `Anotação salva no histórico de ${r.ticker}.`, "ok");
        window.carregarMovimentacoesUI?.(); window.carregarHistorico?.(); window.carregarEstado?.();
        aoSalvar?.(r);
      },
    });
  };

  // "O que aconteceu" em Compras e vendas: os eventos abrem a gaveta, levando o código e a data já digitados
  const sel = document.querySelector('#form-mov-nova select[name="tipo"]');
  sel?.addEventListener("change", () => {
    if (!window.TIPOS_EVENTO.includes(sel.value)) return;
    const f = sel.form, tipo = sel.value;
    sel.value = "compra";
    window.abrirEvento({ tipo, ticker: f.ticker.value, data: f.data.value });
  });
})();
