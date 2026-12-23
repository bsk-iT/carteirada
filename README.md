<p align="center">
  <a href="https://github.com/bsk-iT"><img src=".github/readme/logo.svg" alt="BSK" width="130"></a>
</p>

<h1 align="center">Carteirada</h1>

<p align="center"><strong>Sua carteira e a bolsa inteira, no seu computador.</strong></p>

<p align="center"><strong>Português</strong> · <a href="README.en.md">English</a></p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-MIT-3b82f6?labelColor=24292f" alt="Licença MIT"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?labelColor=24292f&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="#tecnologias"><img src="https://img.shields.io/badge/JavaScript-puro-f7df1e?labelColor=24292f&logo=javascript" alt="JavaScript puro"></a>
  <a href="#dados-e-segurança"><img src="https://img.shields.io/badge/SQLite-local-0f80cc?labelColor=24292f&logo=sqlite&logoColor=white" alt="SQLite local"></a>
  <a href="#requisitos"><img src="https://img.shields.io/badge/depend%C3%AAncias-nenhuma-22c55e?labelColor=24292f" alt="Nenhuma dependência"></a>
  <a href="#de-onde-vêm-os-dados"><img src="https://img.shields.io/badge/B3-desde%201986-f59e0b?labelColor=24292f" alt="B3 desde 1986"></a>
  <a href="https://github.com/bsk-iT/carteirada"><img src="https://img.shields.io/badge/open%20source-GitHub-8b5cf6?labelColor=24292f&logo=github" alt="Open source"></a>
</p>

<p align="center">Feito por <a href="https://github.com/bsk-iT">bsk-iT</a> · Fork do <a href="https://github.com/matheusmongarde/carteirada">Carteirada</a>, de <a href="https://github.com/matheusmongarde">Matheus Mongarde</a></p>

---

> [!IMPORTANT]
> **Não é recomendação de investimento.** O Carteirada organiza, calcula e mostra números para você estudar. Ele não diz o que comprar nem o que vender, e "compra" e "venda" dentro do app são anotações na sua carteira, não ordens em corretora. Leia os [Termos de uso](TERMOS.md) e a [Política de privacidade](PRIVACIDADE.md).

> [!NOTE]
> **Não é sistema de trader.** O app é para quem investe e acompanha a própria carteira: a cotação do dia chega com cerca de 15 minutos de atraso e nada aqui manda ordem para corretora. A área Trader serve para estudar o pregão.

## Sobre

O Carteirada junta num programa só o que o investidor costuma abrir em cinco abas: a carteira, os proventos, o imposto, o mercado com dados oficiais, os métodos dos grandes investidores e os alertas. Ele roda no seu computador, guarda tudo num banco SQLite na pasta `data/` e busca cotações e balanços direto nas fontes públicas.

- **Grátis:** nenhuma função é paga nem fica escondida atrás de plano.
- **Privado:** sem servidor do projeto, cadastro, telemetria ou anúncio.
- **Sem instalação:** só o Python, sem `pip` nem `npm`.

## Recursos

| Área | Conteúdo |
| --- | --- |
| **Início** | Patrimônio com gráfico, camadas da carteira, maiores posições, o que pode afetar a sua carteira agora e as notícias do dia |
| **Carteira** | Posições por classe, compras e vendas, proventos recebidos e a receber, imposto e metas. O extrato da B3 entra por planilha |
| **Oportunidades** | Descobertas do dia e radar de dividendos |
| **Mercado** | Bolsa (ações, FIIs, Fiagro, FI-Infra, ETFs e BDRs), fundos de investimento, Tesouro Direto, debêntures, CRI e CRA e criptoativos. Cada ativo tem página própria, com cotação, rentabilidade e indicadores, e a Análise quando há histórico suficiente |
| **Trader** | Pregão negócio a negócio com o atraso da B3, gráfico técnico, opções, backtest e replay, para estudo |
| **Estratégias** | 24 métodos comparados com a sua carteira regra por regra, criador de regras e carteiras de teste |
| **Orçamento** | Entradas e gastos do mês, com importação do extrato do banco |
| **Alertas** | Avisos no app, por e-mail e no WhatsApp |
| **Conexões** | IA com a sua chave, memória da bolsa, primeiros passos e termos |

## Requisitos

- Python 3.10 ou superior.
- Cerca de 1 GB livre em disco para a memória da bolsa.
- Internet na primeira abertura, para baixar a história dos pregões.
- Node.js 20 ou superior, só se for usar o WhatsApp.

Fundos de investimento e CRI/CRA têm base própria, baixada só quando você pede na tela: cerca de 1,1 GB de download para fundos (400 MB em disco) e 350 MB para CRI/CRA (50 MB em disco).

## Instalação

**Windows (PowerShell):**

```powershell
git clone https://github.com/bsk-iT/carteirada.git
cd carteirada
python iniciar.py
```

**Mac ou Linux:**

```bash
git clone https://github.com/bsk-iT/carteirada.git
cd carteirada
python3 iniciar.py
```

O navegador abre em <http://127.0.0.1:8765>. Para fechar, `Ctrl+C` no terminal. Prefere clicar? Abra `Abrir Carteirada.bat` no Windows ou `Abrir Carteirada.command` no Mac (na primeira vez: botão direito › Abrir).

### Outra porta ou outra pasta de dados

```bash
PORT=9000 CARTEIRADA_DB_PATH=/caminho/carteirada.db python3 iniciar.py
```

No PowerShell, defina antes com `$env:PORT = "9000"` e `$env:CARTEIRADA_DB_PATH = "C:\caminho\carteirada.db"`.

### Como atualizar

Dentro da pasta do Carteirada, com ele parado:

```bash
cp -r data data-backup   # no PowerShell: Copy-Item data data-backup -Recurse
git pull
python3 iniciar.py
```

### Abrir pelo celular na mesma rede

```bash
CARTEIRADA_REDE=192.168.0.10 python3 iniciar.py   # troque pelo IP deste computador na sua rede
```

Depois abra `http://192.168.0.10:8765` no celular.

> [!WARNING]
> **O Carteirada não tem senha.** Com a rede aberta, quem estiver no mesmo Wi-Fi vê e altera tudo. Use só em rede de casa e nunca exponha o app na internet.

## Primeiro acesso

1. **Apresentação**, com os Termos e a Privacidade a um clique.
2. **O que ele faz:** exemplos das principais funções.
3. **Como começar:** olhar com a carteira de exemplo, trazer o extrato da B3 ou cadastrar os ativos à mão.
4. **Memória da bolsa:** o download dos pregões desde 1986. Dá para entrar enquanto baixa.

Os preços chegam em cerca de 4 minutos e a sincronização completa, com proventos e conferências, leva por volta de 10.

Para usar a sua carteira de verdade, vá em **Carteira › Compras e vendas › Importar extrato da B3**, com a planilha de Negociação ou Movimentação baixada na Área do Investidor. Depois, em **Carteira › Posições**, clique em **Usar meu extrato da B3**.

## De onde vêm os dados

| Dado | Fonte | Situação mostrada na tela |
| --- | --- | --- |
| Pregões da B3 desde 1986 | Arquivo oficial de cotações históricas da B3 | fechamento oficial |
| Cotação do dia na B3 | B3 e TradingView (atraso de cerca de 15 min) | ao vivo / atrasado / fechamento / sem negócio hoje |
| Proventos | B3 (12 meses de qualquer papel e histórico das ações); o que ela não tem vem do Fundamentus e, por último, do Yahoo | fonte de cada provento |
| Desdobramentos, grupamentos e bonificações | Yahoo Finance, conferidos com o arquivo da B3 | data do dado |
| Patrimônio, cota e carteira de Fiagro e FI-Infra | CVM Dados Abertos; emissor e índice das debêntures pelo Sistema Nacional de Debêntures | data do informe |
| Cota, cotistas, custo e proventos de ETF | Informe diário, balancete e aviso aos cotistas no FNET (B3/CVM) | data do informe |
| Debêntures | Sistema Nacional de Debêntures (cadastro, PU, pagamentos e negócios); ANBIMA (taxa de referência); CVM (quem tem) | dia do dado |
| Tesouro Direto (taxas, preços e rentabilidade) | Site do Tesouro Direto (agora); Tesouro Transparente (histórico); juros pela regra de cada título, com IPCA e IGP-M do Banco Central | agora ou dia do dado |
| CRI e CRA | B3 (negócios de balcão); CVM (informe mensal das securitizadoras) | dia do negócio ou mês do informe |
| Fundos de investimento fora da bolsa | CVM Dados Abertos: registro, informe diário, extrato e composição da carteira | data do informe |
| Balanços do Brasil | CVM Dados Abertos (anual e trimestral) | trimestre e versão entregue |
| Ações e ETFs dos EUA | TradingView | atrasado N min / fechamento |
| Programa, balanço e índices de BDR | B3 e TradingView (papel de origem, em dólar) | papel de origem e fonte |
| Cripto (carteira e pregão) | Binance | ao vivo |
| Cripto (lista e ficha) | CoinGecko (preço e valor de mercado); Binance e Bitstamp (histórico em dólar), com PTAX do Banco Central; Mercado Bitcoin (preço em real); CVM (ETFs) | hora da leitura |
| Juros, inflação e câmbio | Banco Central, FRED e AwesomeAPI | data do dado |
| Notícias | Portais de notícia públicos | hora da matéria |

Sem internet o app continua abrindo com o último valor gravado, marcado como desatualizado, e volta sozinho quando a fonte responde. Dado de terceiro pode chegar atrasado ou errado: confira na fonte oficial antes de decidir qualquer coisa.

## IA, WhatsApp e robôs

Tudo aqui é opcional e fica desligado até você ligar.

| Recurso | Como funciona | Onde ligar |
| --- | --- | --- |
| **IA com a sua chave** | Ollama e LM Studio (rodam no seu computador), ChatGPT, Claude, Gemini, Grok, DeepSeek, Groq, OpenRouter ou qualquer serviço compatível. A chave fica no cofre do sistema, fora do banco. | Conexões |
| **WhatsApp** | Os avisos chegam numa conversa que você escolhe, e o que você escrever lá ("comprei 10 PETR4 a 40,50") entra na carteira. Precisa do Node 20+ e de `npm install --prefix whatsapp`. | Alertas ou Conexões |
| **E-mail** | Os mesmos avisos pela caixa de entrada, com o SMTP do seu provedor. | Alertas ou Conexões |
| **Robôs de fora** | Ligue o seu ChatGPT, Grok, Claude ou um script por API (`/api/bot/acao`) ou MCP (`/mcp`). Ele consulta a carteira e anota compra e venda, ou fica só em consulta. | Alertas › Robôs de fora |

> **A biblioteca do WhatsApp não é oficial.** Ela conecta o seu número como um aparelho a mais, igual ao WhatsApp Web, sem aval da Meta: uso agressivo pode bloquear o número. O Carteirada só fala na conversa que você escolheu e, por padrão, só obedece às suas próprias mensagens.

> **A IA analisa junto com você, nunca recomenda compra ou venda.** Quando a IA está ligada, a pergunta e os números da carteira vão para o provedor que você escolheu.

Para apps de IA que só falam MCP por linha de comando, cadastre no app de IA a ponte que vem no projeto, com a chave gerada em **Robôs de fora** na variável `CARTEIRADA_CHAVE`:

```bash
python3 /caminho/para/carteirada/ferramentas/mcp_carteirada.py
```

## Tecnologias

- **Servidor:** Python, só com a biblioteca padrão.
- **Interface:** HTML, CSS e JavaScript puros, sem etapa de build.
- **Persistência:** SQLite local, em `data/carteirada.db` (a sua carteira) e `data/bolsa.db` (a memória da bolsa).
- **Opcional:** Node.js e Baileys, só para a ponte do WhatsApp.

## Comandos

| Comando | Uso |
| --- | --- |
| `python3 iniciar.py` | Abre o Carteirada e o navegador |
| `python3 app.py` | Só o servidor, sem abrir o navegador |
| `python3 -m unittest discover -s tests` | Roda os testes em Python |
| `node tests/ficha_js_test.mjs` | Roda os testes das fichas em JavaScript |
| `npm install --prefix whatsapp` | Instala a biblioteca do WhatsApp (opcional) |

No Windows, use `python` no lugar de `python3`.

## Estrutura do projeto

```text
app.py          Servidor e rotas
iniciar.py      Abre o app e o navegador
src/            Regras de negócio, coleta de dados e contas
static/         Interface (HTML, CSS e JavaScript)
tests/          Testes automáticos
whatsapp/       Ponte local do WhatsApp (Node, opcional)
ferramentas/    Ponte MCP para apps de IA
data/           Seus dados, fora do git
```

## Dados e segurança

- Seus dados ficam na pasta `data/`. O projeto não recebe nada seu.
- Chaves de IA e senha de e-mail ficam no cofre do sistema ou só na memória da sessão, nunca no banco.
- A chave dos robôs é guardada só como resumo (hash). Trate-a como senha.
- O servidor só responde para o próprio computador, a menos que você ligue a rede local.
- **Não publique `data/`, bancos SQLite ou a sessão do WhatsApp** em commits, pacotes ou capturas de tela. A pasta já está no `.gitignore`.
- Os cálculos de imposto são apoio para conferência: a responsabilidade pela declaração é sua.

## Contribuindo

Se você tem interesse em contribuir com o Carteirada, leia o [guia de contribuição](CONTRIBUTING.md) antes de enviar um pull request.

## Licença

[MIT](LICENSE).

O uso do app segue os [Termos de uso](TERMOS.md) e a [Política de privacidade](PRIVACIDADE.md).
