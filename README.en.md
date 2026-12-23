<p align="center">
  <a href="https://github.com/bsk-iT"><img src=".github/readme/logo.svg" alt="BSK" width="130"></a>
</p>

<h1 align="center">Carteirada</h1>

<p align="center"><strong>Your portfolio and the entire Brazilian market, on your computer.</strong></p>

<p align="center"><a href="README.md">Português</a> · <strong>English</strong></p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-3b82f6?labelColor=24292f" alt="MIT license"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?labelColor=24292f&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="#technologies"><img src="https://img.shields.io/badge/JavaScript-vanilla-f7df1e?labelColor=24292f&logo=javascript" alt="Vanilla JavaScript"></a>
  <a href="#data-and-security"><img src="https://img.shields.io/badge/SQLite-local-0f80cc?labelColor=24292f&logo=sqlite&logoColor=white" alt="Local SQLite"></a>
  <a href="#requirements"><img src="https://img.shields.io/badge/dependencies-none-22c55e?labelColor=24292f" alt="No dependencies"></a>
  <a href="#where-the-data-comes-from"><img src="https://img.shields.io/badge/B3-since%201986-f59e0b?labelColor=24292f" alt="B3 since 1986"></a>
  <a href="https://github.com/bsk-iT/carteirada"><img src="https://img.shields.io/badge/open%20source-GitHub-8b5cf6?labelColor=24292f&logo=github" alt="Open source"></a>
</p>

<p align="center">Built by <a href="https://github.com/bsk-iT">bsk-iT</a> · Fork of <a href="https://github.com/matheusmongarde/carteirada">Carteirada</a> by <a href="https://github.com/matheusmongarde">Matheus Mongarde</a></p>

---

> [!IMPORTANT]
> **This is not investment advice.** Carteirada organizes, calculates and displays numbers for you to study. It does not tell you what to buy or sell, and "buy" and "sell" inside the app are notes in your portfolio, not broker orders. Read the [Terms of use](TERMOS.md) and the [Privacy policy](PRIVACIDADE.md) (in Portuguese).

> [!NOTE]
> **This is not a trading platform.** The app is for people who invest and follow their own portfolio: today's quotes arrive about 15 minutes late and nothing here sends orders to a broker. The Trader area is for studying the trading session.

The interface is in Portuguese.

## About

Carteirada brings into one program what an investor usually opens in five tabs: portfolio, dividends, taxes, the market with official data, the methods of great investors, and alerts. It runs on your computer, stores everything in a SQLite database in the `data/` folder, and fetches quotes and financial statements straight from public sources.

- **Free:** no feature is paid or hidden behind a plan.
- **Private:** no project server, sign-up, telemetry or ads.
- **No installation:** just Python, without `pip` or `npm`.

## Features

| Area | Contents |
| --- | --- |
| **Início** (Home) | Net worth with chart, portfolio layers, largest positions, what may affect your portfolio now, and the day's news |
| **Carteira** (Portfolio) | Positions by class, purchases and sales, received and upcoming dividends, taxes and goals. The B3 statement is imported from a spreadsheet |
| **Oportunidades** (Opportunities) | Findings of the day and dividend radar |
| **Mercado** (Market) | Exchange (stocks, FIIs, Fiagro, FI-Infra, ETFs and BDRs), investment funds, Tesouro Direto government bonds, debentures, CRI and CRA, and crypto assets. Each asset has its own page with quotes, returns and indicators, plus an Analysis tab when there is enough history |
| **Trader** | Trade-by-trade session with B3's delay, technical chart, options, backtest and replay, for study |
| **Estratégias** (Strategies) | 24 methods compared with your portfolio rule by rule, a rule builder and test portfolios |
| **Orçamento** (Budget) | Monthly income and expenses, with bank statement import |
| **Alertas** (Alerts) | Notifications in the app, by e-mail and on WhatsApp |
| **Conexões** (Connections) | AI with your own key, market history, first steps and terms |

## Requirements

- Python 3.10 or later.
- About 1 GB of free disk space for the market history.
- Internet access on first launch, to download the trading history.
- Node.js 20 or later, only if you use WhatsApp.

Investment funds and CRI/CRA have their own databases, downloaded only when you ask for them on screen: about 1.1 GB of downloads for funds (400 MB on disk) and 350 MB for CRI/CRA (50 MB on disk).

## Installation

**Windows (PowerShell):**

```powershell
git clone https://github.com/bsk-iT/carteirada.git
cd carteirada
python iniciar.py
```

**Mac or Linux:**

```bash
git clone https://github.com/bsk-iT/carteirada.git
cd carteirada
python3 iniciar.py
```

The browser opens at <http://127.0.0.1:8765>. To close it, press `Ctrl+C` in the terminal. Prefer to click? Open `Abrir Carteirada.bat` on Windows or `Abrir Carteirada.command` on Mac (first time: right click › Open).

### Another port or data folder

```bash
PORT=9000 CARTEIRADA_DB_PATH=/path/carteirada.db python3 iniciar.py
```

In PowerShell, set them first with `$env:PORT = "9000"` and `$env:CARTEIRADA_DB_PATH = "C:\path\carteirada.db"`.

### Updating

Inside the Carteirada folder, with the app closed:

```bash
cp -r data data-backup   # in PowerShell: Copy-Item data data-backup -Recurse
git pull
python3 iniciar.py
```

### Opening it on your phone, on the same network

```bash
CARTEIRADA_REDE=192.168.0.10 python3 iniciar.py   # replace with this computer's IP on your network
```

Then open `http://192.168.0.10:8765` on your phone.

> [!WARNING]
> **Carteirada has no password.** With the network open, anyone on the same Wi-Fi can see and change everything. Use it only on your home network and never expose the app to the internet.

## First launch

1. **Introduction**, with the Terms and the Privacy policy one click away.
2. **What it does:** examples of the main features.
3. **How to start:** look around with the sample portfolio, bring your B3 statement or enter the assets by hand.
4. **Market history:** the download of trading sessions since 1986. You can enter the app while it downloads.

Prices arrive in about 4 minutes, and the full synchronization, with dividends and checks, takes around 10.

To use your real portfolio, go to **Carteira › Compras e vendas › Importar extrato da B3** with the Negociação or Movimentação spreadsheet downloaded from B3's investor area. Then, in **Carteira › Posições**, click **Usar meu extrato da B3**.

## Where the data comes from

| Data | Source | Status shown on screen |
| --- | --- | --- |
| B3 trading sessions since 1986 | B3's official historical quotes file | official close |
| B3 quotes of the day | B3 and TradingView (about 15 min late) | live / delayed / close / no trades today |
| Dividends | B3 (12 months for any asset and full history for stocks); what it lacks comes from Fundamentus and, last, Yahoo | source of each payment |
| Splits, reverse splits and bonus shares | Yahoo Finance, checked against B3's file | data date |
| Net worth, unit value and holdings of Fiagro and FI-Infra | CVM open data; debenture issuer and index from the National Debenture System | report date |
| Unit value, holders, cost and dividends of ETFs | Daily report, trial balance and holder notices on FNET (B3/CVM) | report date |
| Debentures | National Debenture System (registry, unit price, payments and trades); ANBIMA (reference rate); CVM (holders) | data date |
| Tesouro Direto (rates, prices and returns) | Tesouro Direto website (now); Tesouro Transparente (history); interest from each bond's rule, with IPCA and IGP-M from the Central Bank | now or data date |
| CRI and CRA | B3 (over-the-counter trades); CVM (monthly report from securitizers) | trade date or report month |
| Unlisted investment funds | CVM open data: registry, daily report, statement and holdings | report date |
| Brazilian financial statements | CVM open data (annual and quarterly) | quarter and filed version |
| US stocks and ETFs | TradingView | N min late / close |
| BDR program, statements and ratios | B3 and TradingView (underlying asset, in dollars) | underlying asset and source |
| Crypto (portfolio and session) | Binance | live |
| Crypto (list and page) | CoinGecko (price and market cap); Binance and Bitstamp (history in dollars), with the Central Bank's PTAX rate; Mercado Bitcoin (price in reais); CVM (ETFs) | reading time |
| Interest, inflation and exchange rates | Central Bank, FRED and AwesomeAPI | data date |
| News | Public news portals | article time |

Without internet, the app still opens with the last saved value, marked as outdated, and recovers on its own when the source responds. Third-party data may be late or wrong: check the official source before deciding anything.

## AI, WhatsApp and bots

Everything here is optional and stays off until you turn it on.

| Feature | How it works | Where to turn it on |
| --- | --- | --- |
| **AI with your own key** | Ollama and LM Studio (run on your computer), ChatGPT, Claude, Gemini, Grok, DeepSeek, Groq, OpenRouter or any compatible service. The key stays in the system vault, outside the database. | Conexões |
| **WhatsApp** | Notifications arrive in a chat you choose, and what you write there ("comprei 10 PETR4 a 40,50") goes into the portfolio. Requires Node 20+ and `npm install --prefix whatsapp`. | Alertas or Conexões |
| **E-mail** | The same notifications in your inbox, using your provider's SMTP. | Alertas or Conexões |
| **External bots** | Connect your ChatGPT, Grok, Claude or a script through the API (`/api/bot/acao`) or MCP (`/mcp`). It reads the portfolio and records purchases and sales, or stays read-only. | Alertas › Robôs de fora |

> **The WhatsApp library is not official.** It connects your number as an extra device, like WhatsApp Web, without Meta's approval: aggressive use may get the number blocked. Carteirada only speaks in the chat you chose and, by default, only obeys your own messages.

> **The AI analyzes with you and never recommends buying or selling.** When the AI is on, the question and the portfolio numbers go to the provider you chose.

For AI apps that only speak MCP through the command line, register the bridge that comes with the project, with the key generated in **Robôs de fora** in the `CARTEIRADA_CHAVE` variable:

```bash
python3 /path/to/carteirada/ferramentas/mcp_carteirada.py
```

## Technologies

- **Server:** Python, standard library only.
- **Interface:** plain HTML, CSS and JavaScript, with no build step.
- **Storage:** local SQLite, in `data/carteirada.db` (your portfolio) and `data/bolsa.db` (the market history).
- **Optional:** Node.js and Baileys, only for the WhatsApp bridge.

## Commands

| Command | Use |
| --- | --- |
| `python3 iniciar.py` | Opens Carteirada and the browser |
| `python3 app.py` | Server only, without opening the browser |
| `python3 -m unittest discover -s tests` | Runs the Python tests |
| `node tests/ficha_js_test.mjs` | Runs the JavaScript tests of the asset pages |
| `npm install --prefix whatsapp` | Installs the WhatsApp library (optional) |

On Windows, use `python` instead of `python3`.

## Project structure

```text
app.py          Server and routes
iniciar.py      Opens the app and the browser
src/            Business rules, data collection and calculations
static/         Interface (HTML, CSS and JavaScript)
tests/          Automated tests
whatsapp/       Local WhatsApp bridge (Node, optional)
ferramentas/    MCP bridge for AI apps
data/           Your data, kept out of git
```

## Data and security

- Your data stays in the `data/` folder. The project receives nothing from you.
- AI keys and the e-mail password stay in the system vault or only in session memory, never in the database.
- The bots' key is stored only as a hash. Treat it like a password.
- The server only answers this computer, unless you turn on the local network.
- **Do not publish `data/`, SQLite databases or the WhatsApp session** in commits, packages or screenshots. The folder is already in `.gitignore`.
- Tax calculations are an aid for checking: you are responsible for your tax return.

## Contributing

If you're interested in contributing to Carteirada, please read the [contributing guide](CONTRIBUTING.en.md) before submitting a pull request.

## License

[MIT](LICENSE).

Use of the app is subject to the [Terms of use](TERMOS.md) and the [Privacy policy](PRIVACIDADE.md) (in Portuguese).
