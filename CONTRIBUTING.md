# Contribuindo com o Carteirada

<p align="center"><strong>Português</strong> · <a href="CONTRIBUTING.en.md">English</a></p>

Correções, melhorias e fontes de dados novas são bem-vindas.

## Antes de começar

- Mudança pequena, como correção de erro ou texto: envie o pull request direto.
- Mudança grande, como tela nova ou fonte de dados nova: abra primeiro um pull request em rascunho, com a ideia explicada, antes de escrever tudo.

## Preparar o ambiente

1. Faça um fork e clone o seu repositório.
2. Crie uma branch para a mudança: `git switch -c minha-mudanca`.
3. Abra o app com `python iniciar.py`. Não há dependência para instalar.

Para testar sem mexer na sua carteira, aponte para outro banco com a variável `CARTEIRADA_DB_PATH`.

## Regras do projeto

- **Python:** só a biblioteca padrão, compatível com o 3.10.
- **Interface:** HTML, CSS e JavaScript puros, sem framework e sem etapa de build.
- **Fichas de ativo:** use as peças de `static/ficha.js`. Todas as classes têm o mesmo cabeçalho, abas, cartão de preço e indicadores.
- **Dados:** prefira a fonte oficial e mostre na tela a fonte e a data. Dado ausente aparece como "—", nunca como zero nem como valor inventado.
- **Textos da tela:** português do Brasil, frases curtas, "rentabilidade" em vez de "retorno".
- **Sem recomendação:** nenhum texto ou conta pode sugerir compra ou venda.

## Testes

Rode os testes ligados ao que você mudou. Por exemplo:

```bash
python -m unittest tests.test_fundos
node tests/ficha_js_test.mjs
```

Conta nova ou corrigida precisa de teste. Mudança de tela precisa ser conferida em computador e em celular.

## Enviar o pull request

1. Um assunto por pull request.
2. Mensagem de commit no formato `tipo: assunto`, como `fix: soma dos proventos do mês`.
3. Na descrição, conte o que muda, por que e como você testou.
4. Confira o `git diff`: nada da pasta `data/`, banco SQLite, chave, senha ou dado pessoal pode entrar.

Ao contribuir, você concorda que o seu código seja distribuído sob a [licença MIT](LICENSE).
