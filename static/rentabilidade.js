/* Rentabilidade do ativo (proventos reinvestidos) contra índices de referência, tudo em reais.
   As séries vêm de /api/benchmarks e ficam em memória enquanto a página está aberta. */
(function () {
  "use strict";
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pct = (v) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + "%");
  const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  const dataBR = (s) => s.split("-").reverse().join("/");
  const CHAVE = "carteirada_benchmarks";
  const HORIZONTES = [["1D", -1], ["5D", -5], ["1M", 1], ["6M", 6], ["Ano", "ano"], ["1A", 12], ["3A", 36], ["5A", 60], ["10A", 120], ["MÁX", 0]];

  const cache = {};
  let catalogo = null;
  async function pedir(url) {
    const r = await fetch(url);
    return r.json();
  }
  // falha não fica guardada: a próxima abertura tenta de novo
  const lembrar = (k, url) => (cache[k] ??= pedir(url).catch(() => ({ ok: false, erro: "Servidor local não respondeu." })).then((d) => { if (!d.ok) delete cache[k]; return d; }));
  async function listar() {
    if (!catalogo) { const d = await lembrar("catalogo", "/api/benchmarks"); if (d.ok) catalogo = d.itens; }
    return catalogo || [];
  }
  const serie = (id) => lembrar(id, "/api/benchmarks?id=" + encodeURIComponent(id));

  function escolhidos(padrao) {
    try { const v = JSON.parse(localStorage.getItem(CHAVE)); if (Array.isArray(v)) return v; } catch (_) {}
    return padrao;
  }

  // primeiro pregão dentro do horizonte. folga: máximo de dias entre a data-alvo e o último valor (fundo que parou de informar)
  function inicio(t, h, folga = Infinity) {
    if (!h) return 0;
    if (h < 0) {
      const k = Math.max(0, t.length - 1 + h);
      // papel que não negocia todo dia: cinco negócios atrás podem ser cinco meses, não "5D"
      return folga < Infinity && (Date.parse(t.at(-1)) - Date.parse(t[k])) / 864e5 > 5 - 2 * h ? -1 : k;
    }
    const fim = t.at(-1);
    let alvo;
    if (h === "ano") alvo = `${Number(fim.slice(0, 4)) - 1}-12-31`;
    else {
      const [a, m, d] = fim.split("-").map(Number), x = new Date(Date.UTC(a, m - 1 - h, 1));
      const ult = new Date(Date.UTC(x.getUTCFullYear(), x.getUTCMonth() + 1, 0)).getUTCDate();
      alvo = `${x.toISOString().slice(0, 8)}${String(Math.min(d, ult)).padStart(2, "0")}`;
    }
    // vale o último fechamento até a data-alvo; sem ele, o histórico não cobre o horizonte
    let i = -1;
    while (i + 1 < t.length && t[i + 1] <= alvo) i++;
    return i >= 0 && Date.parse(alvo) - Date.parse(t[i]) > folga * 864e5 ? -1 : i;
  }
  // nível do índice em cada data do ativo: último conhecido até o dia (feriado); fora da cobertura ou em buraco fica vazio
  function alinhar(t, b) {
    const folga = (b.id === "IPCA" ? 31 : 12) * 864e5;
    let j = -1;
    return t.map((d) => {
      while (j + 1 < b.t.length && b.t[j + 1] <= d) j++;
      return j < 0 || d > b.ate || Date.parse(d) - Date.parse(b.t[j]) > folga ? null : b.v[j];
    });
  }
  const variacao = (v, i) => { let k = v.length - 1; while (k > i && v[k] == null) k--; return i < 0 || v[i] == null || k <= i ? null : (v[k] / v[i] - 1) * 100; };

  // Só períodos de um ano ou mais: anualizar poucos meses exagera qualquer resultado.
  const ANUAIS = [["1A", 12], ["3A", 36], ["5A", 60], ["10A", 120], ["MÁX", 0]];
  /* Rentabilidade, volatilidade e Sharpe de cada período. Mesmas contas de quant.indices_risco_retorno:
     volatilidade = desvio-padrão amostral dos retornos diários × √252; Sharpe = (retorno ao ano − CDI ao ano) ÷ volatilidade. */
  function risco(t, a, cdi, folga) {
    return ANUAIS.map(([k, h]) => {
      const i = inicio(t, h, folga), n = a.length - 1 - i, dias = i < 0 ? 0 : (Date.parse(t.at(-1)) - Date.parse(t[i])) / 864e5;
      if (i < 0 || dias < 360) return { k };
      const r = [];
      for (let j = i + 1; j < a.length; j++) r.push(a[j] / a[j - 1] - 1);
      const media = r.reduce((s, x) => s + x, 0) / n, total = a.at(-1) / a[i];
      const vol = Math.sqrt(r.reduce((s, x) => s + (x - media) ** 2, 0) / (n - 1)) * Math.sqrt(252);
      let f = cdi.length - 1;
      while (f > i && cdi[f] == null) f--;
      const livre = cdi[i] == null || f <= i ? null : (cdi[f] / cdi[i]) ** (365.25 / ((Date.parse(t[f]) - Date.parse(t[i])) / 864e5)) - 1;
      return { k, ano: (total ** (365.25 / dias) - 1) * 100, vol: vol * 100, sharpe: livre == null || !vol ? null : (total ** (252 / n) - 1 - livre) / vol };
    });
  }
  const tabelaRisco = (tk, linhas) => {
    const dec = (v) => (v == null ? "—" : v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
    const linha = (nome, f) => `<tr><th scope="row">${nome}</th>${linhas.map((x) => `<td class="num">${f(x)}</td>`).join("")}</tr>`;
    return `<h4>Risco e rentabilidade por período</h4><div class="rt-tab" tabindex="0" role="region" aria-label="Risco e rentabilidade de ${e(tk)} por período"><table>
      <thead><tr><th scope="col">${e(tk)}</th>${linhas.map((x) => `<th scope="col" class="num">${x.k}</th>`).join("")}</tr></thead>
      <tbody>${linha("Rentabilidade ao ano", (x) => pct(x.ano))}${linha("Volatilidade ao ano", (x) => (x.vol == null ? "—" : dec(x.vol) + "%"))}${linha("Sharpe", (x) => dec(x.sharpe))}</tbody></table></div>
      <p class="muted at-fonte">Volatilidade mede o quanto o resultado diário oscila. Sharpe é o ganho acima do CDI para cada ponto de volatilidade: abaixo de zero, ${e(tk)} rendeu menos que o CDI.</p>`;
  };

  /* o: {ticker, t, a, desde, meses, padrao, risco, nota, pctCdi, folga}. t/a = datas e retorno total; desde = primeira data com proventos
     conhecidos; nota = explica a série no lugar da frase dos proventos; pctCdi = mostra quanto do CDI o fundo rendeu */
  async function montar(el, o) {
    const corte = Math.max(0, o.t.findIndex((d) => d >= o.desde));
    const t = o.t.slice(corte), a = o.a.slice(corte);
    let sel = escolhidos(o.padrao);
    el.innerHTML = `<div class="rt-topo"><details class="rt-menu"><summary>Comparar com índices</summary><div class="rt-lista"></div></details><span class="muted" role="status"></span></div>
      <div class="rt-graf"></div><div class="rt-tab" tabindex="0"></div><div class="rt-notas"></div>${o.risco ? '<div class="rt-risco"></div>' : ""}`;
    if (o.risco) serie("CDI").then((b) => {
      const box = el.querySelector(".rt-risco");
      if (box) box.innerHTML = tabelaRisco(o.ticker, risco(t, a, b.ok ? alinhar(t, b) : t.map(() => null), o.folga));
    });
    const menu = el.querySelector(".rt-menu"), status = el.querySelector("[role=status]");
    const lista = await listar();
    if (!el.isConnected) return;
    sel = sel.filter((id) => lista.some((b) => b.id === id));
    const cor = (id) => (id === o.ticker ? Grafico.CORES[0] : Grafico.CORES[1 + lista.findIndex((b) => b.id === id) % (Grafico.CORES.length - 1)]);
    el.querySelector(".rt-lista").innerHTML = lista.map((b) => `<label title="${e(b.fonte)}"><input type="checkbox" value="${e(b.id)}" ${sel.includes(b.id) ? "checked" : ""}><span>${e(b.rotulo)}<small>${e(b.nome)}</small></span></label>`).join("");
    menu.onkeydown = (ev) => { if (ev.key === "Escape" && menu.open) { ev.stopPropagation(); menu.open = false; menu.querySelector("summary").focus(); } };
    menu.onfocusout = (ev) => { if (ev.relatedTarget && !menu.contains(ev.relatedTarget)) menu.open = false; };

    let pedido = 0;
    async function pintar() {
      const meu = ++pedido;
      status.textContent = sel.length ? "Buscando índices…" : "";
      const dados = await Promise.all(sel.map(serie));
      if (meu !== pedido || !el.isConnected) return;
      status.textContent = "";
      const i0 = Math.max(0, inicio(t, o.meses)), x = t.slice(i0);
      const linhas = [{ id: o.ticker, nome: o.ticker, v: a }], notas = [];
      dados.forEach((b, k) => {
        const rot = lista.find((z) => z.id === sel[k]).rotulo;
        if (!b.ok) { notas.push(`${rot}: ${b.erro}`); return; }
        linhas.push({ id: b.id, nome: b.rotulo, v: alinhar(t, b) });
        if (b.nota) notas.push(`${b.rotulo}: ${b.nota}`);
        if (b.aviso) notas.push(b.aviso);
        if (b.ate < t.at(-1)) notas.push(`${b.rotulo} vai até ${dataBR(b.ate)}.`);
      });
      const series = linhas.flatMap((l) => {
        const base = l.v[i0];
        if (base == null) { notas.push(`${l.nome} não tem dados desde ${dataBR(x[0])}: escolha um período menor para ver no gráfico.`); return []; }
        return [{ id: l.id, nome: l.nome, cor: cor(l.id), v: l.v.slice(i0).map((v) => (v == null ? null : (v / base - 1) * 100)) }];
      });
      const cdi = o.pctCdi && linhas.find((l) => l.id === "CDI");
      // percentual do CDI só faz sentido com os dois ganhos positivos
      const linhaCdi = () => (!cdi ? "" : `<tr><th scope="row">% do CDI</th>${HORIZONTES.map(([, h]) => { const i = inicio(t, h, o.folga), f = variacao(a, i), c = variacao(cdi.v, i);
        return `<td class="num">${f > 0 && c > 0 ? (f / c * 100).toLocaleString("pt-BR", { maximumFractionDigits: 0 }) + "%" : "—"}</td>`; }).join("")}</tr>`);
      const longo = x.length > 280;
      Grafico.montar(el.querySelector(".rt-graf"), {
        x, series, fmt: pct, fmtEixo: (v) => v.toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "%", titulo: dataBR,
        eixoX: (d) => (longo ? d.slice(5, 7) + "/" + d.slice(0, 4) : d.slice(8, 10) + "/" + d.slice(5, 7)),
        aria: `Rentabilidade de ${o.ticker} e dos índices escolhidos de ${dataBR(x[0])} a ${dataBR(x.at(-1))}`,
      });
      el.querySelector(".rt-tab").innerHTML = `<table><thead><tr><th scope="col">Rentabilidade</th>${HORIZONTES.map(([k]) => `<th scope="col" class="num">${k}</th>`).join("")}</tr></thead>
        <tbody>${linhas.map((l) => `<tr><th scope="row">${e(l.nome)}</th>${HORIZONTES.map(([, h]) => { let v = variacao(l.v, inicio(t, h, o.folga)); if (l.id === "IPCA" && v === 0) v = null; /* o mês do início ainda é o último publicado */ return `<td class="num ${cls(v)}">${pct(v)}</td>`; }).join("")}</tr>`).join("")}${linhaCdi()}</tbody></table>`;
      el.querySelector(".rt-notas").innerHTML = `<p class="muted at-fonte">${o.nota ? e(o.nota) : `Proventos reinvestidos na data ex, desde ${dataBR(t[0])}.`} “—” é período sem cobertura, não zero.</p>` +
        [...new Set(notas)].map((x_) => `<p class="muted at-fonte">${e(x_)}</p>`).join("");
    }
    el.querySelector(".rt-lista").onchange = () => {
      sel = [...el.querySelectorAll(".rt-lista input:checked")].map((i) => i.value);
      localStorage.setItem(CHAVE, JSON.stringify(sel));
      pintar();
    };
    pintar();
  }
  document.addEventListener("pointerdown", (ev) => document.querySelectorAll(".rt-menu[open]").forEach((m) => { if (!m.contains(ev.target)) m.open = false; }));
  window.Rentabilidade = { montar, listar, serie, alinhar, inicio, risco };
})();
