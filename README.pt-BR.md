English: [README.md](README.md)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/jarbas-escuro.png">
    <img src="docs/assets/jarbas-claro.png" alt="Jarbas" width="420">
  </picture>
</p>

<p align="center"><b>Suas sessões do Claude Code não param esperando você.</b></p>

<p align="center">
  <img src="docs/assets/demo.gif" alt="Demonstração do Jarbas: sessões paradas, ele responde o que é seguro e avisa no iPhone o que precisa de você" width="800">
  <br><sub><a href="docs/assets/jarbas-showreel.mp4">Ver em vídeo, com som (30 s)</a></sub>
</p>

# Jarbas

Orquestrador pessoal das sessões do Claude Code no Mac. Ele lê as sessões abertas e mostra num app (Mac e iPhone) o que está parado esperando você. Nas sessões que você liberar, responde sozinho o que é seguro.

Interface em português (Brasil) e em inglês (Ajustes → Idioma).

- **`jarbasd/`**: servidor em Python, com a biblioteca padrão e `cryptography` (o servidor importa a biblioteca ao subir).
- **`app/`**: o app em Vue 3. É um PWA: no iPhone, instala pela tela de início.
- **`extension/`**: extensão do Chrome. É o navegador do Jarbas, usado para o login automático e pelas sessões, via MCP.

**Para usar o Jarbas, leia o [guia](docs/guia.pt-BR.md).** Ele cobre níveis por sessão, de perto, instruções, servidores, ajustes, avisos no iPhone, login automático, navegador das sessões e artefatos (publicar pasta, `canvas.json`, comentários, link público).

## Requisitos

- macOS ou Linux, com sessões do Claude Code rodando no Rex ou no tmux. É por elas que o Jarbas lê e responde. No Windows, use o WSL 2 com tmux ([guia](docs/guia.pt-BR.md#11-windows-wsl-2)).
- `claude` (Claude Code) no PATH. O Jarbas usa `claude -p --model haiku` para ler cada pendência.
- Python 3 com `cryptography` e Node (testado com Python 3.13 e Node 22).
- Opcionais:
  - Tailscale, para abrir no iPhone;
  - Google Chrome, para a extensão.

## Instalar como plugin do Claude Code

```bash
claude plugin marketplace add fabianohx/jarbas
claude plugin install jarbas@jarbas
```

Ao abrir uma sessão, o plugin sobe o servidor em segundo plano, em http://127.0.0.1:4790. Na primeira vez de cada versão ele compila o app (precisa de Node). A extensão do Chrome, o iPhone e o resto: [docs/guia.pt-BR.md](docs/guia.pt-BR.md#2-instalar).

## Rodar sem o plugin

```bash
pip3 install cryptography   # o servidor importa ao subir
bin/jarbas up               # compila o app na primeira vez e sobe em http://127.0.0.1:4790
```

Sem o `srv`, rode `PORT=4790 python3 -m jarbasd serve` e abra http://127.0.0.1:4790. O MCP e a extensão procuram `http://jarbas.localhost` e, depois, `http://127.0.0.1:4790`. Com outra porta, defina `JARBAS_PORT` para o MCP e ajuste `ADDRS` em `extension/background.js`; com outro endereço, defina `JARBAS_URL` para o MCP.

Para desenvolver o app, rode `cd app && npm run watch`. Ele recompila a cada mudança; depois é só recarregar a página.

Sem o plugin, registre os MCPs à mão, uma vez, na pasta do repositório. Com o plugin instalado, não registre: as entradas manuais escondem os MCPs do plugin.

```bash
claude mcp add jarbas-browser -s user -e PYTHONPATH="$PWD" -- python3 -m jarbasd.browser_mcp
claude mcp add jarbas-artifacts -s user -e PYTHONPATH="$PWD" -- python3 -m jarbasd.artifacts_mcp
```

A extensão carrega pela pasta `extension/` (`chrome://extensions` → Modo do desenvolvedor → Carregar sem compactação).

## Testes

```bash
python3 -m pytest -q tests
```

## Comandos úteis

```bash
python3 -m jarbasd state    # o estado que o app mostra, em JSON
python3 -m jarbasd sombra   # o que ele teria feito nas sessões em Avisa
```

Os dados ficam em `~/.jarbas/`. A lista de arquivos está no [guia](docs/guia.pt-BR.md#8-onde-ficam-os-dados-e-comandos-úteis).
