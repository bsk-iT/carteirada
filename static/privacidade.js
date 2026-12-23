/* Modo privacidade: troca os valores em reais das telas da carteira por "R$ •••••".
   Cotações e telas de mercado ficam como estão. Fica ligado de uma abertura para a outra.
   As telas se redesenham sozinhas o tempo todo; um observador mascara o que aparece de novo. */
(function () {
  const CHAVE = "carteirada_privado";
  const RAIZES = "#tab-overview, #tab-agora, #tab-carteira, #tab-lancamentos, #tab-historico, #tab-dividendos, #tab-imposto, #tab-metas, #tab-orcamento, dialog.gaveta, .toasts";
  const DINHEIRO = /R\$\s?[-+]?\d[\d.]*(,\d+)?(\s?(mil|mi|bi|tri)\b|[kM](?![a-zA-Z]))?/g, TEM = /R\$\s?[-+]?\d/;
  const MASCARA = "R$ •••••";
  const originais = new Map();   // nó de texto → texto de verdade, para devolver quando desliga
  const titulos = new Map();     // elemento → title de verdade (a dica do mouse também mostra valores)
  let teto = 4000;
  const raiz = document.documentElement;
  const ligado = () => raiz.classList.contains("privado");
  window.textoReal = (no) => originais.get(no);   // a ordenação das tabelas precisa do valor, mesmo escondido na tela

  function mascarar(no) {
    if (no.nodeType !== 3 || !TEM.test(no.data)) return;
    if (!no.parentElement?.closest(RAIZES) || no.parentElement.closest("input, textarea, script, style")) return;
    if (originais.size > teto) {   // telas redesenhadas soltam os nós antigos; o teto sobe para não varrer o mapa a cada nó
      originais.forEach((_, n) => { if (!n.isConnected) originais.delete(n); });
      teto = originais.size * 2 + 4000;
    }
    originais.set(no, no.data);   // texto com valor real é sempre o mais novo: o mascarado não passa no TEM
    no.data = no.data.replace(DINHEIRO, MASCARA);
  }

  function mascararTitulo(el) {
    const t = el.getAttribute("title");
    if (!t || !TEM.test(t) || !el.closest(RAIZES)) return;
    titulos.set(el, t);
    el.setAttribute("title", t.replace(DINHEIRO, MASCARA));
  }

  function varrer(el) {
    if (el.nodeType === 3) return mascarar(el);
    if (el.nodeType !== 1) return;
    const andar = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = andar.nextNode(); n; n = andar.nextNode()) mascarar(n);
    if (el.hasAttribute("title")) mascararTitulo(el);
    el.querySelectorAll("[title]").forEach(mascararTitulo);
  }

  const obs = new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === "characterData") mascarar(m.target);
      else if (m.type === "attributes") mascararTitulo(m.target);
      else m.addedNodes.forEach(varrer);
    }
  });

  function aplicar(on) {
    raiz.classList.toggle("privado", on);
    const b = document.getElementById("btn-privacidade");
    if (b) {
      b.setAttribute("aria-pressed", String(on));
      b.title = on ? "Mostrar valores" : "Esconder valores";
      b.setAttribute("aria-label", b.title);
    }
    if (on) {
      document.querySelectorAll(RAIZES).forEach(varrer);
      obs.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["title"] });
    } else {
      obs.disconnect();
      originais.forEach((txt, no) => { if (no.isConnected) no.data = txt; });
      titulos.forEach((t, el) => { if (el.isConnected) el.setAttribute("title", t); });
      originais.clear(); titulos.clear();
    }
  }

  document.getElementById("btn-privacidade")?.addEventListener("click", () => {
    const on = !ligado();
    try { localStorage.setItem(CHAVE, on ? "1" : ""); } catch (_) {}
    aplicar(on);
  });
  aplicar(ligado());
})();
