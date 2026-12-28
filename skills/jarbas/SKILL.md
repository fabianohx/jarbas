---
name: jarbas
description: Use quando precisar do navegador do Jarbas (abrir, ler, clicar e digitar em abas do Chrome do usuário, no grupo "Jarbas"), ao publicar um mockup HTML para o usuário ver e comentar no Mac e no iPhone, ou quando o Jarbas estiver fora do ar ("O Jarbas não está no ar").
---

# Jarbas

O Jarbas é um servidor local que acompanha as sessões do Claude Code. Ele dá a esta sessão duas ferramentas: o navegador (`browser_*`) e os artefatos (`artifact_publish`).

## Fora do ar

Se uma ferramenta responder que o Jarbas não está no ar:

1. Rode `jarbas status`.
2. Se estiver fora, rode `jarbas up`. É idempotente e devolve o endereço.
3. Se não subir, rode `jarbas logs -n 80` e diga ao usuário o erro, em uma frase.

## Navegador

- Fluxo: `browser_open` → `browser_snapshot` (elementos com `ref`) → `browser_click` / `browser_type` pelo `ref` → `browser_snapshot` de novo.
- Subagentes em paralelo: dê a cada um um nome e peça `browser_open` com `aba: "<nome>"` (ex.: `qa-login`); o mesmo nome volta para a mesma aba. Não use `new: true`, que abre mais uma aba a cada vez.
- A aba de outra sessão é só para ler. As abas da sua sessão fecham sozinhas pouco depois que ela termina, quando um ciclo de validação fecha limpo ou depois de 30 min sem uso (no máximo 5 por sessão). Terminou o teste? Feche a sua com `browser_close`. Se uma fechou e você ainda precisa dela, abra de novo com `browser_open` e tire um snapshot novo.
- O navegador age só nas abas do grupo "Jarbas", em segundo plano, sem mexer no mouse do usuário.
- Ele nunca digita em campo de senha.
- Se o usuário ainda não tiver a extensão, peça que ele rode `jarbas extensao` e carregue a pasta indicada em `chrome://extensions` (Modo do desenvolvedor → Carregar sem compactação).

## Artefatos

- Publique com `artifact_publish` e mande o link ao usuário. `path` é um `.html` ou uma pasta.
- Vários quadros (propostas A/B/C, telas, mobile): uma pasta com um `.html` comum por quadro (nunca `.dc.html`) e um `canvas.json` como o do Claude Design, com `boards` (`x`, `y`, `w`, `h`, `title`, `is_interactive`), `order` e `notes` do tipo `title1` para os títulos dos grupos. Deixe 80 px entre quadros na mesma linha e 120 px entre linhas. Mobile é um quadro próprio de 390x844.
- Cada quadro é uma tela só, sem texto explicativo em volta: a explicação vai na sua resposta. `<a href="B.html">` leva ao outro quadro no play.
- Imagens, fontes, CSS e JS da pasta entram no quadro na hora de servir, porque o quadro roda sem rede.
- Publicar a mesma origem de novo cria a próxima versão no mesmo link.
- Se a resposta disser DESLIGADO, publique no Claude Artifacts.
