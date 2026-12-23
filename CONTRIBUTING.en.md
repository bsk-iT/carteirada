# Contributing to Carteirada

<p align="center"><a href="CONTRIBUTING.md">Português</a> · <strong>English</strong></p>

Fixes, improvements and new data sources are welcome.

## Before you start

- Small change, such as a bug or text fix: send the pull request directly.
- Large change, such as a new screen or data source: open a draft pull request explaining the idea first, before writing everything.

## Setting up

1. Fork the project and clone your repository.
2. Create a branch for the change: `git switch -c my-change`.
3. Open the app with `python iniciar.py`. There are no dependencies to install.

To test without touching your portfolio, point to another database with the `CARTEIRADA_DB_PATH` variable.

## Project rules

- **Python:** standard library only, compatible with 3.10.
- **Interface:** plain HTML, CSS and JavaScript, with no framework and no build step.
- **Asset pages:** use the pieces in `static/ficha.js`. Every class has the same header, tabs, price card and indicators.
- **Data:** prefer the official source and show the source and date on screen. Missing data appears as "—", never as zero or an invented value.
- **Screen text:** Brazilian Portuguese, short sentences, "rentabilidade" instead of "retorno".
- **No advice:** no text or calculation may suggest buying or selling.

## Tests

Run the tests related to what you changed. For example:

```bash
python -m unittest tests.test_fundos
node tests/ficha_js_test.mjs
```

New or corrected calculations need a test. Screen changes must be checked on desktop and mobile.

## Submitting the pull request

1. One subject per pull request.
2. Commit message in the `type: subject` format, such as `fix: monthly dividend total`.
3. In the description, say what changes, why, and how you tested it.
4. Check the `git diff`: nothing from the `data/` folder, SQLite databases, keys, passwords or personal data may be included.

By contributing, you agree that your code will be distributed under the [MIT license](LICENSE).
