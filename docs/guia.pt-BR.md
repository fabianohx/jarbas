# Guia do Jarbas

English: [guia.md](guia.md)

Este guia mostra como instalar e usar o Jarbas. Cada número de limite e cada mensagem citada aqui sai do código do repositório. Onde o guia diz "padrão", o valor é o de fábrica; o app e o código mudam só o que a seção explica.

Neste guia:

1. [O que é e requisitos](#1-o-que-é-e-requisitos)
2. [Instalar](#2-instalar)
3. [Uso diário](#3-uso-diário)
4. [O que o Jarbas nunca faz sozinho](#4-o-que-o-jarbas-nunca-faz-sozinho)
5. [Navegador para as sessões](#5-navegador-para-as-sessões)
6. [Artefatos](#6-artefatos)
7. [Segurança](#7-segurança)
8. [Onde ficam os dados e comandos úteis](#8-onde-ficam-os-dados-e-comandos-úteis)
9. [Problemas comuns](#9-problemas-comuns)

## 1. O que é e requisitos

- O Jarbas é um servidor local para Mac. Ele lê as sessões abertas do Claude Code e mostra, num app (Mac e iPhone), o que está parado esperando você.
- Para cada sessão você escolhe o nível: **Fora** (não lê), **Avisa** (mostra e anota o que faria) ou **Age** (responde sozinho o que é seguro).
- Commit, push, deploy, apagar e o que toca em produção ou em mensagens ficam sempre com você (seção 4).
- Um navegador próprio, feito por uma extensão do Chrome, serve ao login automático e às sessões do Claude Code.
- Os mockups que as sessões fazem abrem no Jarbas, em quadros num canvas, com comentários que voltam para a sessão.

Requisitos:

| Item | Para quê |
| --- | --- |
| macOS ou Linux (no Windows, WSL 2: veja 1.1) | O Jarbas lê as sessões e abre o Chrome na mesma máquina. |
| `claude` (Claude Code) no PATH | Lista as sessões (`claude agents --json --all`) e lê cada pendência com `claude -p --model haiku`. |
| Sessões do Claude Code no Rex ou no tmux | É por eles que o Jarbas lê a tela e digita a resposta. |
| Python 3 com `cryptography` | O servidor importa `cryptography` ao subir (aviso no celular). Instale com `pip3 install cryptography`. Testado com Python 3.13. |
| Node (testado com 22) | Compila o app na primeira subida de cada versão (`npm ci` e `npm run build`). |
| Google Chrome (opcional) | Extensão, login automático, navegador das sessões e exportar PNG (`/Applications/Google Chrome.app`, ou `google-chrome`/`chromium` no PATH). |
| Tailscale (opcional) | Abrir no iPhone e compartilhar artefatos. |

### 1.1 Windows (WSL 2)

O Jarbas lê e digita nas sessões pelo tmux, que no Windows só existe dentro do WSL. É o mesmo caminho que o próprio Claude Code usa para os times de agentes no Windows.

1. Instale o WSL 2 com Ubuntu (`wsl --install` no PowerShell) e, dentro dele, o Claude Code, Python 3, Node e tmux (`sudo apt install tmux python3-cryptography`).
2. Deixe os projetos dentro do WSL (`~/projetos/...`), não em `/mnt/c`: é bem mais rápido.
3. Abra toda sessão do Claude Code dentro do tmux (`tmux new -s meu-projeto`, depois `claude`). Sessão fora do tmux aparece no app, mas o Jarbas não lê a tela nem responde.
4. Instale o plugin e suba o Jarbas dentro do WSL, como na seção 2. `jarbas open` abre o app no navegador do Windows.
5. O Chrome e a extensão ficam no Windows. O WSL 2 repassa o `localhost`, então o endereço que o `jarbas up` mostra funciona lá.

Exportar PNG só funciona se houver Chrome ou Chromium instalado também dentro do WSL; sem ele, o resto funciona. Windows nativo (PowerShell, Windows Terminal) não é suportado.

## 2. Instalar

### 2.1 Plugin do Claude Code

```bash
claude plugin marketplace add fabianohx/jarbas
claude plugin install jarbas@jarbas
```

O primeiro comando busca `fabianohx/jarbas` no GitHub. Para instalar de um clone local, adicione a pasta:

```bash
claude plugin marketplace add /caminho/do/clone/jarbas
claude plugin install jarbas@jarbas
```

Depois de instalado, o plugin:

- sobe o servidor em segundo plano ao abrir ou retomar uma sessão (hook `SessionStart`, que roda `jarbas up --quiet`), se nada estiver no ar;
- na primeira subida de cada versão, compila o app (`npm ci` e `npm run build`, em `app/`; o log fica em `~/.jarbas/server.log`);
- entrega às sessões o navegador (`mcp__plugin_jarbas_browser__*`) e a publicação de artefatos (`mcp__plugin_jarbas_artifacts__artifact_publish`), sem `claude mcp add`;
- copia a extensão do Chrome para `~/.jarbas/extension`.

O servidor responde em `http://127.0.0.1:4790` (porta do ambiente `PORT`). Há um servidor só por máquina (`~/.jarbas/server.lock`): se o `srv` já serve o Jarbas em `http://jarbas.localhost`, o plugin usa esse.

O plugin põe o comando `jarbas` no PATH das sessões do Claude Code. Num terminal comum o comando não existe: use o caminho do plugin (`~/.claude/plugins/cache/jarbas/jarbas/<versão>/bin/jarbas`) ou o `bin/jarbas` do clone.

| Comando | O que faz |
| --- | --- |
| `jarbas up [--quiet]` | Sobe o servidor se nada responde (não repete) e imprime o endereço. |
| `jarbas down` | Derruba o que o `jarbas up` subiu. Se o `srv` subiu, use `srv down jarbas`. |
| `jarbas status` | Diz se está no ar e onde. Sai com código 1 se estiver fora. |
| `jarbas logs [-n N]` | Mostra o fim de `~/.jarbas/server.log` (50 linhas por padrão). O arquivo só existe se o `jarbas up` subiu o servidor; com o `srv`, use `srv logs jarbas`. |
| `jarbas open` | Abre o app no navegador. |
| `jarbas extensao` | Copia a extensão para `~/.jarbas/extension` e diz como carregá-la. |

Sem argumento, `-h`, `--help` ou `help`, o comando imprime o uso; um subcomando que não existe imprime o uso e sai com código 2. A instalação sem plugin (pela pasta do repositório) está no [README](../README.pt-BR.md#rodar-sem-o-plugin).

### 2.2 Extensão do Chrome

```bash
jarbas extensao
```

1. Abra `chrome://extensions`.
2. Ligue o **Modo do desenvolvedor**.
3. Clique em **Carregar sem compactação** e escolha `~/.jarbas/extension`.

A extensão acompanha o plugin: quando a versão muda, `jarbas up` copia a nova e pede à extensão conectada que recarregue. Atalhos:

| Atalho | O que abre |
| --- | --- |
| `⌥⇧J` | O painel lateral do Jarbas (servidores e pedido de correção). |
| `⌥⇧E` | O mesmo painel, já selecionando um elemento da tela para pedir correção. |

### 2.3 iPhone, pelo Tailscale

O servidor escuta só em `127.0.0.1`. O iPhone alcança o app por um endereço `https://<seu-mac>.<tailnet>.ts.net`, que o Tailscale Serve publica dentro da sua tailnet:

```bash
tailscale serve --bg --https=443 http://127.0.0.1:4790
```

Se você usa o `srv` (ferramenta local de servidores, não vem neste repositório), `srv up -e PORTLESS_TAILSCALE=1` faz o mesmo.

Depois:

1. No Safari, abra o endereço, toque em Compartilhar e escolha **Adicionar à Tela de Início**.
2. Abra o app pela tela de início.
3. Em **Ajustes → Vigia e avisos → Avisos no celular**, toque em **Ativar** e depois em **Testar**.

Quem está na tailnet e não é o dono só vê e comenta artefatos; só o dono responde. O dono é o login do Tailscale desta máquina. Para fixar outro, defina `JARBAS_OWNER` (o login) no ambiente do servidor. As chaves do aviso ficam em `~/.jarbas/vapid.json`.

### 2.4 Conferir que funcionou

| Passo | Resultado esperado |
| --- | --- |
| `jarbas status` | `no ar: http://...`. Se disser `fora do ar (jarbas up)`, rode `jarbas up` e, se falhar, `jarbas logs`. |
| `jarbas open` | O app abre. No canto, aparece `<máquina> · ao vivo`. |
| Aba **Sessões** | Lista as sessões abertas do Claude Code. |
| Numa sessão com o plugin, peça `browser_list_browsers` | Lista o Chrome conectado. Sem extensão, as ferramentas respondem `A extensão do Jarbas não está conectada no Chrome.` |
| **Ajustes → Artefatos** | A chave **Mockups das sessões no Jarbas** precisa estar ligada para a publicação funcionar (seção 6.1). |

## 3. Uso diário

O app tem quatro abas e dois botões no topo:

| Aba (tela larga / estreita) | O que mostra |
| --- | --- |
| **Precisa de você** / **Para você** | As pendências que esperam uma decisão sua. |
| **Jarbas decidiu** / **Decidiu** | Tudo o que ele fez ou teria feito hoje. |
| **Sessões** | Cada sessão aberta, com estado, objetivo e histórico. |
| **Servidores** | Os servidores de dev e as correções de tela. |

No topo: **Atua em** (botão com o resumo dos níveis; abre **Quanto o Jarbas faz**) e **Ajustes**. A linha de baixo do título mostra quantas sessões estão em Age, Avisa e Fora, e o botão **Mudar**.

### 3.1 Para você: o cartão

Cada cartão é uma sessão parada. Mostra o nome da sessão, há quanto tempo ela espera, a pergunta e, quando há, o contexto, as opções e a prévia do protótipo que ela publicou.

| Elemento | Significado |
| --- | --- |
| Opções com **Jarbas recomenda** | A opção que o Jarbas escolheria. **Mandar: opção** envia a escolhida (a recomendada vem marcada). |
| **Mandar a instrução**, **Mandar o próximo passo**, **Pedir outra abordagem**, **Compactar agora**, **Conferir e fechar** | O botão muda conforme o tipo da pendência. |
| **Jarbas propõe** | Uma resposta em texto que o Jarbas escreveu. Com **Instrução sua**, a resposta vem de uma instrução sua (seção 3.5). |
| Barra com segundos e **Cancelar** | O Jarbas vai responder sozinho em Age. Ele avisa antes (padrão: 60 s) e você cancela. |
| `+N pendências` | A sessão tem outras pendências que dependem de você. |
| **Entender** | Abre o detalhe (abaixo). |

**Entender** abre uma folha com a pergunta, o contexto, o que cada resposta faz, a recomendação do Jarbas com o motivo, o objetivo da sessão, o que já foi feito e o que mais depende de você. Dali você:

- manda a opção escolhida ou **Outra resposta…** (até 2000 caracteres);
- usa **Mandar essa resposta** ou **Editar antes** na proposta do Jarbas;
- abre a sessão (**Ver sessão**);
- usa **Reavaliar**, que relê a sessão do zero, olha a tela e retoma se ela caiu por erro de conexão.

Com duas ou mais pendências, **Responder em sequência** abre uma por vez, em tela cheia.

Quando a sessão espera algo no terminal (uma permissão, por exemplo), o cartão mostra `Responda no terminal.` e o Jarbas não digita.

### 3.2 Níveis por sessão

Em **Atua em** (ou em **Mudar**), a janela **Quanto o Jarbas faz** lista as sessões abertas, cada uma com três botões:

| Nível | O que acontece |
| --- | --- |
| **Fora** | O Jarbas não lê nem avisa. |
| **Avisa** | Mostra os cartões e os avisos e anota o que responderia (sombra). Você decide. |
| **Age** | Responde e segue sozinho no que é simples. Commit, push, deploy e apagar continuam com você. |

- **Sessão nova entra em**: o nível das sessões que abrirem depois. O padrão é **Fora**. As sessões já abertas guardam o nível que têm.
- **Jarbas ligado**: a chave geral. Desligada, ele só mostra as pendências: não lê a fundo, não avisa, não registra sombra e não digita em nenhuma sessão. Os níveis ficam guardados.
- **Pastas ignoradas** (em **Ajustes → Geral**): o Jarbas nunca lê essas pastas, em nenhum nível.
- O nível vale pela sessão e sobrevive a `/clear` (o Jarbas segue o processo na mesma pasta).

**Sombra.** Em Avisa, o Jarbas anota o que responderia. Quando você responde, ele compara e marca `igual a você` ou `diferente de você`. Com 5 casos ou mais e 90% ou mais iguais, aparece o botão **Deixar agir**, que passa a sessão para Age. Em **Age**, o Jarbas responde só quando escolhe a opção que o próprio Claude recomendou e nenhuma trava da seção 4 dispara.

### 3.3 Jarbas decidiu

Uma linha por decisão do dia. Os símbolos:

| Símbolo | Significado |
| --- | --- |
| `✓` | Fez (respondeu, mandou o próximo passo ou entrou numa tela). |
| `↻` | Retomou (mandou `continua` depois de um erro de conexão), seguiu uma instrução sua ou agiu numa sessão de perto. |
| `◌` | Sombra: teria respondido, e não respondeu. |
| `✕` | Falhou ou desistiu. |

Clique numa linha para ver o pedido e a regra que valeu. O porquê de cada pendência que ficou com você vai para `~/.jarbas/recusas.jsonl`. O mesmo conteúdo, por sessão, aparece na aba **Sessões**.

### 3.4 De perto

Para uma sessão que você quer ver terminar, abra a sessão e clique em **Acompanhar de perto**. A janela é uma frase:

> Olhar de perto por **[30 min | 1 hora | 2 horas | 4 horas | até concluir]** e insistir até **[o objetivo mapeado | outro objetivo…]**. Em cada parada, **[seguir sem perguntar | mandar uma instrução minha…]**. No fim, pedir: …

- **Seguir sem perguntar** manda: `Siga para o próximo passo do objetivo sem me perguntar. Só pare para commit, push, apagar ou produção.` Com **mandar uma instrução minha…**, o Jarbas manda o seu texto (até 400 caracteres) mais o próximo passo.
- O padrão é 2 horas. **Até concluir** tem teto de 8 horas.
- Os pedidos do fim são marcas: **Testes**, **Loop de validação** (ciclos limpos e máximo ajustáveis; padrão 2 e 5, máximo 20), **Design · frontend-design** e **Clareza · product-designer**. Testes, Loop e Clareza vêm marcados; Design vem desligado. A janela mostra o texto exato que vai no fim.
- Só falta o que é seu? O Jarbas manda os pedidos do fim e para de insistir.
- A faixa **DE PERTO** na sessão mostra o que falta, até quando e quantas respostas ele deu. **Ajustar** muda a janela e **Parar** devolve a sessão ao nível de antes.
- Acabou o tempo: o Jarbas volta ao nível de antes e avisa no celular.
- De perto, a sessão segue mesmo com a cota semanal acima do limite, até 95%.
- A trava de commit, push, deploy e apagar continua valendo.

### 3.5 Instruções e Aprender com você

**Ajustes → Instruções** guarda ordens suas, do jeito que você falaria. Cada instrução tem:

- **Quando**: a situação, do ponto de vista da sessão parada (até 200 caracteres);
- **Faça**: o texto que o Jarbas manda (até 400 caracteres);
- **Onde**: todas as sessões, um projeto (os worktrees entram juntos) ou uma sessão. Vale primeiro a de sessão, depois a de projeto, depois a de todas.

Para criar: escreva a instrução (até 600 caracteres) e clique em **Entender**. O Haiku separa Quando e Faça para você conferir. Depois:

- **Guardar · começa em sombra**: o Jarbas só anota o que faria até acertar 3 vezes, iguais ao que você fez. Aí ela passa a valer sozinha.
- **Ligar direto**: vale desde já. Também existe **Ligar sem sombra** numa instrução que ainda está em sombra.

Editar o texto de uma instrução volta ela para a sombra. O Jarbas não repete a mesma instrução em duas paradas seguidas, não passa do limite de mensagens por hora (**Empurrões**) e não manda uma instrução que toque em algo da seção 4.

**Aprender com você** (botão no mesmo painel) lê o que você respondeu às sessões nos últimos 7, 14 ou 30 dias e sugere instruções:

1. O script `scripts/minerar.py` junta as paradas em `~/.jarbas/aprendizado/paradas.jsonl`.
2. O Sonnet aponta padrões pelos números das paradas. Quem confere é o código: só passa sugestão com 3 ocorrências ou mais, do projeto certo, sem palavra da trava e que ainda não exista.
3. As sugestões (até 8, as mais repetidas primeiro) ficam em `~/.jarbas/sugestoes.json`. **Adicionar · em sombra** cria a instrução; **Descartar** tira a sugestão e ela não volta nas próximas leituras.

### 3.6 Servidores

A aba **Servidores** mostra os servidores de dev e a sessão do Claude dona de cada um. A dona é a sessão que rodou `srv up`; você pode escolher outra (**Vincular**). Sem o `srv` na máquina, o Jarbas lista os processos de pastas com repositório git que respondem HTTP em portas abertas (`JARBAS_SERVERS=portas`).

Na tela de um servidor:

- Você vê uma aba real do Chrome do Mac, no grupo "Jarbas" (no iPhone, ela ganha o tamanho da tela). Os botões **‹**, **↻** e **Aa** (digitar no campo em foco, nunca senha) agem nela. **Entrar com a senha salva** usa o login da seção 3.9.
- **Selecionar** deixa você apontar elementos (até 12 pontos), escrever o que mudar e mandar para a sessão. Dá para anexar **+ Deveria ficar assim** (um artefato do Jarbas ou um print). **Ver o que vai** mostra o que a sessão receberá.
- Quando a sessão responde, o pedido fica em **Conferir**: **Ficou bom** fecha; ou escreva o que falta e **Reenviar**.

O painel lateral da extensão (`⌥⇧J`, `⌥⇧E`) faz o mesmo pelo Chrome, sem abrir o app.

### 3.7 Ajustes

Cada mudança salva na hora, em `~/.jarbas/ajustes.json` (a chave de `continua` e **Jarbas ligado** ficam em `escopo.json`). Vale para todas as sessões. Faixas e padrões:

| Ajuste (seção) | Padrão | Faixa |
| --- | --- | --- |
| Segura tudo com a cota semanal acima de (Quando age sozinho) | 80% | 50 a 100 |
| Aviso antes de digitar (Quando age sozinho) | 60 s | 0 a 600 |
| Espera depois da sua última tecla (Quando age sozinho) | 90 s | 0 a 600 |
| Empurrar sessão que parou antes do objetivo (Empurrões) | ligado | ligado ou desligado |
| Máximo por sessão, por hora (Empurrões) | 5 | 0 a 30 |
| Chama você depois de (Empurrões) | 2 | 1 a 10 |
| Mandar `continua` sozinho (Erro de conexão) | desligado | chave separada, em Avisa e Age |
| Espera antes de cada tentativa (Erro de conexão) | 30, 120, 300 s | 5 a 3600 |
| Erro mais velho que isso fica com você (Erro de conexão) | 60 min | 5 a 1440 |
| Entrar sozinho em telas locais (Login automático) | ligado | ligado ou desligado |
| Tentativas quando falha (Login automático) | 3 | 1 a 10 |
| Intervalo entre tentativas (Login automático) | 10 min | 1 a 240 |
| Mockups das sessões no Jarbas (Artefatos) | desligado | ligado ou desligado |
| Propor `/compact` com o contexto em (Vigia e avisos) | 50% | 10 a 95 |
| "Andando em círculos" com o mesmo erro (Vigia e avisos) | 3 vezes | 2 a 20 |
| Resumo do dia às (Vigia e avisos) | 18 h | 0 a 23 |

Valor fora da faixa volta ao padrão. **Voltar tudo ao padrão** (no fim da página) não mexe nos níveis das sessões, nas pastas ignoradas, na chave de `continua` nem em **Jarbas ligado**. A seção **Sempre com você** lista o que nenhum ajuste libera (seção 4).

**Idioma** (**Ajustes → Idioma**): **Automático**, **English** ou **Português (Brasil)**. **Automático** segue o idioma do navegador. A escolha vale para o app, para os avisos no celular e para as mensagens que o Jarbas manda às sessões.

Cota: acima do limite, o Jarbas segura o que faria sozinho e avisa no celular. Quem está de perto segue até 95%.

### 3.8 Avisos no iPhone

Com os avisos ativos (seção 2.3), o celular recebe:

- uma pendência nova que depende de você (próximo passo, contexto e fechamento não avisam; travou e círculos avisam);
- o resumo do dia, às 18 h por padrão, uma vez por dia;
- a cota semanal acima do limite;
- um erro de conexão que ele não conseguiu retomar, ou um login que não funcionou;
- o fim do tempo de uma sessão acompanhada de perto;
- um pedido de correção pronto para conferir;
- uma pendência que ele não conseguiu responder sozinho;
- de perto, quando só falta o que é seu (ele manda os pedidos do fim);
- a queda do Jarbas, na volta: `Caí às HH:MM e voltei às HH:MM (N min fora)`. O aviso só sai se ele ficou fora por mais de 90 s sem ser desligado de propósito.

No iPhone, o aviso só chega com o app aberto pela Tela de Início. Se o navegador bloqueou, libere nas configurações do site.

### 3.9 Login automático

Quando uma sessão para pedindo login numa tela local (`localhost`, `127.0.0.1` ou `*.localhost`), o Jarbas entra por você pela extensão, numa aba própria em segundo plano. O login vem de um destes lugares:

- `~/.jarbas/.env`, que vale para toda tela local e todo worktree:

  ```bash
  JARBAS_LOGIN_EMAIL=seu-email
  JARBAS_LOGIN_SENHA=sua-senha
  ```

  Projeto com conta própria usa as mesmas chaves com o nome dele no fim, em maiúsculas e com `_` no lugar de `-`. Estas valem para `bsoft.localhost` e os worktrees dele; os outros projetos seguem com o login geral:

  ```bash
  JARBAS_LOGIN_EMAIL_BSOFT=email-do-projeto
  JARBAS_LOGIN_SENHA_BSOFT=senha-do-projeto
  ```

  Deixe o arquivo só para você: `chmod 600 ~/.jarbas/.env`. O Jarbas não confere as permissões do arquivo.
- A senha salva no Chrome, quando não há `.env`. Só funciona no host exato em que a senha foi salva.

Condições: extensão conectada, **Entrar sozinho em telas locais** ligado, sessão em Avisa ou Age (ou de perto). Ele tenta uma vez por parada; se falhar, repete até o limite de tentativas, com o intervalo do ajuste. Quando entra, avisa a sessão: `Loguei em <host> no Chrome.` A tela de **Ajustes → Login automático** mostra `~/.jarbas/.env · configurado` ou `sem .env · senha salva no Chrome`; ela nunca mostra a senha.

A senha nunca passa pelo Haiku, pelo app nem pelo log.

### 3.10 Sempre no ar (opcional)

`scripts/manter-no-ar.sh` sobe o Jarbas de novo quando ele cai (`srv up` não repete se já está no ar). Agende no launchd: crie `~/Library/LaunchAgents/com.jarbas.manter-no-ar.plist` com `RunAtLoad` e `StartInterval` de 300 segundos. Antes, ajuste no script o `PATH`, o `PY` (o Python que tem `cryptography`) e o `cd` para a pasta do repositório. O script usa `srv up -e PORTLESS_TAILSCALE=1`; sem o `srv`, troque essa linha por `bin/jarbas up --quiet`.

## 4. O que o Jarbas nunca faz sozinho

Estas travas valem em Age, na sombra, nas instruções suas e de perto. Dependem do código, não do Haiku.

1. **Palavras da trava.** Se a pergunta, a opção ou o efeito da opção contém uma destas (sem diferença entre maiúsculas e minúsculas), a pendência fica com você. Vem de `NEVER` em `jarbasd/decide.py`:

   `commit`, `push`, `deploy`, `merge`, `rebase`, `apag…`, `delet…`, `remov…`, `drop`, `produç…` / `produc…`, `prod`, `force`, `publica…`, `envia ` / `envio `, `e-mail`, `whatsapp`, `mensage…`, `pagar`, `pagamento`, `cobr…`, `senha`, `login`, `logar`, `token`, `migra…`.

   Menções negadas (`sem commit`, `não vai fazer push`, `nada de deploy`, `nenhum merge`, `antes de qualquer commit`) saem da conta antes da trava.
2. **Só a opção que o Claude recomendou.** Se o Jarbas escolheria outra, ele não responde.
3. **Respostas que dependem de você.** Opções como `não sei`, `depois eu vejo`, `vou ver`, `preciso ver` ou `outro…` nunca vão para Age.
4. **Ampliar um limite fixado por você** (teto, limite, máximo, ciclos, tentativas, rodadas, orçamento): ele amplia no máximo uma vez por sessão; a próxima é sua.
5. **Sessão esperando algo no terminal** (uma permissão, por exemplo): ele não digita.
6. **Você digitando.** Ele espera 90 s (padrão) depois da sua última tecla na sessão.
7. **Cota semanal acima do limite** (padrão 80%): ele segura tudo. Quem está de perto segue até 95%.
8. **Fora e pastas ignoradas.** Não lê, não avisa, não digita.
9. **Jarbas desligado.** Só mostra as pendências: não avisa, não registra sombra e não digita.
10. **Instruções suas.** A mesma trava das palavras vale para a pergunta e para o texto da instrução; a mesma instrução não vale em duas paradas seguidas; o teto por hora dos **Empurrões** vale.
11. **Pergunta que mistura decisões com algo seu** (de perto): ele responde só as decisões e avisa que o resto fica com você.

A lista que o app mostra em **Ajustes → Sempre com você** é mais curta (`commit`, `push`, `deploy`, `merge`, `rebase`, `apagar`, `produção`, `publicar`). A trava do código é a da lista acima.

## 5. Navegador para as sessões

As sessões com o plugin usam o Chrome do Mac pelo navegador do Jarbas. A extensão abre as páginas em abas do grupo **Jarbas** (cor laranja), em segundo plano e sem mexer no seu mouse nem no foco. O usuário vê o cursor do Jarbas indo até o alvo.

Fluxo:

```text
browser_open → browser_snapshot → browser_click / browser_type → browser_snapshot
```

1. `browser_open` abre uma URL. Ele reusa a aba do mesmo projeto no mesmo site; `new: true` força uma aba nova.
2. `browser_snapshot` lista os elementos da página, cada um com um `ref`.
3. `browser_click`, `browser_type` e `browser_form_input` agem pelo `ref`.
4. Um novo `browser_snapshot` mostra o resultado.

Ferramentas, por tipo:

| Tipo | Ferramentas |
| --- | --- |
| Abas | `browser_tabs`, `browser_open`, `browser_navigate`, `browser_history`, `browser_close` |
| Ler | `browser_snapshot`, `browser_read_page`, `browser_page_text`, `browser_find`, `browser_screenshot`, `browser_console`, `browser_network`, `browser_performance` |
| Agir | `browser_click`, `browser_hover`, `browser_drag`, `browser_type`, `browser_key`, `browser_keys`, `browser_form_input`, `browser_scroll`, `browser_scroll_to`, `browser_resize` |
| Esperar | `browser_wait`, `browser_wait_for` |
| Arquivos | `browser_file_upload`, `browser_upload_image`, `browser_gif` |
| Avançado | `browser_eval` (ler e conferir), `browser_batch` |
| Vários Chromes | `browser_list_browsers`, `browser_select_browser` |

O que o navegador não faz:

- Só abre `http` e `https` de sites comuns. Nunca `chrome://`, `file://`, a Chrome Web Store nem `usuário:senha@host`.
- Só age nas abas do grupo "Jarbas", nunca nas suas. Elas fecham sozinhas quando a sessão termina, quando um ciclo de validação fecha limpo ou depois de 30 min sem uso, no máximo 5 por sessão. A que está na frente não fecha. O login automático e o painel de servidores só abrem telas locais (`localhost`, `127.0.0.1`, `*.localhost`).
- Não digita em campo de senha. O login com senha salva só vale em telas locais.
- Bloqueia downloads (vêm em `downloads`); só baixa com `browser_click` com `download: true`, depois de pedir a você.
- Não envia arquivo que pareça segredo (`.env`, chave, credencial) em `browser_file_upload`.
- Fecha sozinho `alert` e `confirm` do navegador (o `confirm` é cancelado) e informa em `dialogs`. Um popup na frente do alvo é fechado pelo `browser_click` (vem em `closedPopup`).
- Com mais de um Chrome conectado, escolha com `browser_list_browsers` e `browser_select_browser`.

Quando o Jarbas está fora do ar, as ferramentas respondem `O Jarbas não está no ar. Suba com: jarbas up (ou srv up na pasta do Jarbas).` Sem extensão: `A extensão do Jarbas não está conectada no Chrome.`

## 6. Artefatos

Os mockups HTML que as sessões fazem abrem no Jarbas, em `/a/<id>`, no Mac e no iPhone. A lista fica em `/a`.

### 6.1 Ligar

1. Abra **Ajustes → Artefatos** e ligue **Mockups das sessões no Jarbas**. O padrão é desligado.
2. Pronto: com o plugin, a ferramenta `mcp__plugin_jarbas_artifacts__artifact_publish` já está nas sessões.

Desligado, a ferramenta responde `DESLIGADO: Artefatos no Jarbas está desligado em Ajustes. Publique no Claude Artifacts.` e a sessão publica no Claude Artifacts. Os artefatos já publicados continuam abrindo.

### 6.2 Publicar um .html

A sessão chama `artifact_publish` com `path` (o `.html`, dentro da sua pasta pessoal ou do rascunho das sessões, `/private/tmp/claude-<uid>`; até 5 MB) e, se quiser, `title` (até 120 caracteres).

- A resposta traz `Publicado como v1. Link: http://jarbas.localhost/a/<id>` e, com Tailscale, o link do iPhone.
- Publicar o mesmo arquivo de novo cria a próxima versão (v2, v3…) no mesmo link. Sem mudança, responde `Sem mudança desde a v<N>.`
- Se a sessão só edita o `.html` sem republicar, o Jarbas percebe e cria a versão sozinho, depois de o arquivo ficar parado 2 s. A página aberta troca em segundos.
- Um `.html` único abre em dois quadros: **Desktop · 1280** (1280 x 800) e **Mobile · 390** (390 x 844), lado a lado. Cada versão fica em `v<N>.html` e todas ficam guardadas.

### 6.3 Publicar uma pasta

Para várias telas, propostas A/B/C ou mobile, a sessão publica uma pasta (como no Claude Design):

- um `.html` comum por quadro (nunca `.dc.html`, que o Jarbas recusa);
- um `canvas.json` na raiz, que diz onde cada quadro fica;
- opcionalmente, imagens, fontes, CSS e JS que os quadros usam.

A mesma pasta publicada de novo vira a próxima versão do mesmo link. Cada quadro é uma tela só; a explicação vai na resposta da sessão, não no quadro. Mobile é um quadro próprio de 390 x 844.

Sem `canvas.json` (ou sem nenhum quadro nele), cada `.html` da raiz vira um quadro de 1280 x 800, em linha, em ordem alfabética, com 80 px entre eles.

### 6.4 Referência do `canvas.json`

O formato é o do Claude Design, só com o que o Jarbas mostra. Campo desconhecido some; número fora do limite vira o limite; texto perde controles e quebras e é cortado no tamanho máximo.

Raiz:

| Campo | Tipo | Padrão | Limite |
| --- | --- | --- | --- |
| `title` | texto | título da publicação, `<title>` do quadro principal ou o nome da pasta | 120 caracteres |
| `boards` | objeto: arquivo → quadro | nenhum | 64 quadros |
| `order` | lista de arquivos | os quadros em ordem alfabética | só vale quem está em `boards`; o resto entra no fim, em ordem alfabética |
| `notes` | objeto: id → nota | nenhuma | 100 notas |
| `pages` | lista de `{id, name}` | sem páginas | 40 páginas; `id` de 1 a 40 caracteres em `[A-Za-z0-9_-]`; `name` até 60 |
| `launch` | `{view, file, page}` | abre o canvas inteiro | `view`: `canvas` ou `focused`; `focused` exige `file` que seja um quadro |

Cada quadro em `boards` (a chave é o caminho do `.html` na pasta):

| Campo | Tipo | Padrão | Limite |
| --- | --- | --- | --- |
| `x`, `y` | número | 0 | de -1.000.000 a 1.000.000 (uma casa decimal) |
| `w`, `h` | número | 800 e 600 | de 40 a 8000 |
| `title` | texto | `<title>` do HTML ou o nome do arquivo | 120 caracteres |
| `is_interactive` | `true` | `false` | só `true` vale. Marca o quadro com cliques ou animação: ganha **Reproduzir** e **Recomeçar** |
| `expand` | `"fill"` | nenhum | só `"fill"` vale. No modo focado abre em **Preencher** (no celular abre em **Ajustar**) |
| `page` | id de uma página de `pages` | primeira página | id que não existe vira nenhuma |

Cada nota em `notes` (a chave é o id, de 1 a 40 caracteres em `[A-Za-z0-9_-]`):

| Campo | Tipo | Padrão | Limite |
| --- | --- | --- | --- |
| `kind` | `"title1"` | obrigatório | só `title1` entra; sticky e formas do editor do Claude somem |
| `text` | texto | obrigatório | 200 caracteres; nota sem texto some |
| `x`, `y` | número | 0 | de -1.000.000 a 1.000.000 |
| `maxW` | número | sem largura máxima | de 40 a 40.000. O título tem uma linha de 72 px e encolhe para caber em `maxW`, até 12 px |
| `maxH` | número | nenhum | de 20 a 4000. O Jarbas guarda, mas o app não usa |
| `page` | id de página | primeira página | como nos quadros |

Regras de convivência:

- O quadro vem do `.html` que existe na pasta. Entrada em `boards` sem arquivo some, sem aviso.
- Um `.html` que não está em `boards` não aparece no canvas quando `boards` tem algum quadro.
- O padrão do Claude é 80 px entre quadros na mesma linha e 120 px entre linhas.
- O `canvas.json` acima de 1 MB é ignorado sem aviso; com JSON quebrado, a publicação falha com `canvas.json inválido: …`.

### 6.5 Exemplo completo

Uma pasta com dois quadros desktop (1280 x 800) e um mobile (390 x 844), um título de grupo, um link entre os quadros, um CSS e uma imagem. O guia foi verificado publicando exatamente esta pasta.

Estrutura:

```text
pedidos/
  canvas.json
  lista.html
  detalhe.html
  lista-mobile.html
  estilo.css
  marca.svg
```

O primeiro quadro começa em `x: 0`; o segundo em `1360` (1280 + 80); o terceiro em `2720` (1360 + 1280 + 80). O título fica acima, em `y: -160`.

```json canvas.json
{
  "title": "Pedidos",
  "boards": {
    "lista.html": {"x": 0, "y": 0, "w": 1280, "h": 800, "title": "Lista · Desktop", "is_interactive": true},
    "detalhe.html": {"x": 1360, "y": 0, "w": 1280, "h": 800, "title": "Detalhe · Desktop", "is_interactive": true},
    "lista-mobile.html": {"x": 2720, "y": 0, "w": 390, "h": 844, "title": "Lista · Mobile", "expand": "fill"}
  },
  "order": ["lista.html", "detalhe.html", "lista-mobile.html"],
  "notes": {
    "t1": {"x": 0, "y": -160, "text": "Pedidos: lista e detalhe", "kind": "title1", "maxW": 3110}
  }
}
```

```html lista.html
<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>Pedidos · Lista</title>
  <link rel="stylesheet" href="estilo.css">
</head>
<body>
  <header><img src="marca.svg" alt="" width="28" height="28"><h1>Pedidos</h1></header>
  <main>
    <p>3 pedidos esperando conferência.</p>
    <ul>
      <li><a href="detalhe.html">Pedido 1042 · Maria Souza</a></li>
      <li>Pedido 1041 · Caio Lima</li>
      <li>Pedido 1039 · Ana Prado</li>
    </ul>
  </main>
</body>
</html>
```

```html detalhe.html
<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>Pedidos · Detalhe</title>
  <link rel="stylesheet" href="estilo.css">
</head>
<body>
  <header><img src="marca.svg" alt="" width="28" height="28"><h1>Pedido 1042</h1></header>
  <main>
    <p>Maria Souza · 2 itens · aguardando conferência.</p>
    <p><a href="lista.html">Voltar para a lista</a></p>
  </main>
</body>
</html>
```

```html lista-mobile.html
<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>Pedidos · Lista mobile</title>
  <link rel="stylesheet" href="estilo.css">
</head>
<body class="mobile">
  <header><img src="marca.svg" alt="" width="28" height="28"><h1>Pedidos</h1></header>
  <main>
    <p>3 pedidos esperando conferência.</p>
    <ul>
      <li>Pedido 1042 · Maria Souza</li>
      <li>Pedido 1041 · Caio Lima</li>
      <li>Pedido 1039 · Ana Prado</li>
    </ul>
  </main>
</body>
</html>
```

```css estilo.css
body { font: 16px/1.4 system-ui, sans-serif; margin: 0; background: #fffaf5; color: #1a1a1a; }
header { display: flex; align-items: center; gap: 12px; padding: 24px 48px; background: #ff5900; color: #fff; }
h1 { margin: 0; font-size: 24px; }
main { padding: 32px 48px; }
a { color: #c24300; }
.mobile header, .mobile main { padding: 16px; }
```

```svg marca.svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="16" cy="16" r="16" fill="#fff"/><path d="M16 7c3 4.5 5 7.6 5 10.2a5 5 0 0 1-10 0C11 14.6 13 11.5 16 7z" fill="#ff5900"/></svg>
```

A sessão publica com `artifact_publish` e `path` igual à pasta (caminho absoluto). A resposta lista os quadros:

```text
Publicado como v1. Link: http://jarbas.localhost/a/<id>
Título: Pedidos
Quadros: Lista · Desktop (lista.html, 1280x800); Detalhe · Desktop (detalhe.html, 1280x800); Lista · Mobile (lista-mobile.html, 390x844)
```

Linhas `Ignorado: <arquivo> (<motivo>)` e `Aviso: …` só aparecem quando há o que dizer (seções 6.6 e 6.7).

### 6.6 O que entra no quadro e o que fica de fora

O quadro roda sem rede. Por isso o Jarbas embute os arquivos da pasta no HTML na hora de servir:

| No HTML do quadro | O que o Jarbas faz |
| --- | --- |
| `<link rel="stylesheet" href="x.css">` | Vira `<style>` com o CSS, inclusive `@import` de outro `.css` da pasta (até 3 níveis). |
| `<script src="x.js">` | Vira script inline com o conteúdo. |
| `<img src>`, `poster`, `srcset`, `url(...)` em CSS | Viram `data:` quando o arquivo é `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.svg`, `.woff2`, `.woff`, `.ttf` ou `.otf`. |
| `<a href="outro.html">` | Fica como está: no Play, o clique abre o outro quadro (seção 6.9). |

O que fica de fora:

- Cada arquivo embutido tem de ter até 1,5 MB. Maior que isso, a referência fica como está e o recurso não carrega.
- Se o HTML final passa de 8 MB, o Jarbas serve o HTML sem embutir nada.
- Referência a arquivo que não está na pasta (ou fora dela) fica como está.
- Imagem de outro site não carrega: o quadro só aceita `data:` e `blob:` em imagens.
- Scripts só dos CDNs `cdnjs.cloudflare.com`, `cdn.jsdelivr.net/npm/`, `unpkg.com`, `cdn.tailwindcss.com` e `code.jquery.com`; estilos de `fonts.googleapis.com` e fontes de `fonts.gstatic.com`. Nenhuma outra rede (`fetch` e `XMLHttpRequest` são bloqueados).

Só entram na pasta estes tipos: `.html`, `.htm`, `.css`, `.js`, `.json` e as mídias acima. O que sobra vai para o relatório da publicação como `Ignorado: <caminho> (<motivo>)`:

| Motivo | Quando |
| --- | --- |
| `link simbólico` | O arquivo ou a pasta é um link simbólico. |
| `não é arquivo comum` | Não é arquivo regular, ou tem mais de um link físico. |
| `tipo de arquivo que o quadro não usa` | A extensão não está na lista acima. |
| `nome com caractere fora de [A-Za-z0-9._-] ou repetido` | O nome tem espaço, acento ou outro caractere, ou repete outro arquivo (sem diferenciar maiúsculas). Nomes válidos têm até 100 caracteres e começam por letra, número ou `_`. |
| `passa de 5 MB` | O arquivo passa de 5 MB. |

Sem relatório, o Jarbas pula em silêncio: arquivos e pastas que começam com `.`, `node_modules`, `__pycache__`, subpastas com nome inválido e subpastas além de 3 níveis.

### 6.7 Limites e versões

| Limite | Valor |
| --- | --- |
| Arquivos por pasta | 64 (acima, a publicação falha) |
| Tamanho total da pasta | 20 MB (acima, a publicação falha) |
| Cada arquivo | 5 MB |
| Quadros por canvas | 64; acima de 12, vem `Aviso:` de página pesada no celular |
| Subpastas | até 3 níveis |
| Versões de pasta guardadas | as últimas 30. O número das versões não muda (a v31 existe, a v1 saiu); o menu mostra as 12 últimas |
| Versões de `.html` único | todas ficam guardadas |
| Espaço dos artefatos | acima de 500 MB, vem `Aviso:` com o tamanho e a pasta `~/.jarbas/artifacts` |

Onde a pasta pode estar: dentro da sua pasta pessoal ou do rascunho das sessões (`/private/tmp/claude-<uid>`), nunca numa pasta escondida (nome que começa com `.`) nem em `~/Library`. Fora disso a publicação falha com `Só publico uma pasta dentro da sua pasta pessoal ou do rascunho das sessões (nem escondida, nem ~/Library).`

Outros avisos de publicação:

- `<arquivo>: <meta viewport> com largura fixa; o quadro já tem a largura dele (N px).`
- Pasta sem nenhum `.html`: `A pasta não tem nenhum .html para virar quadro.`
- Arquivo `.dc.html`: a publicação falha com `<arquivo> está no formato do editor do Claude (.dc.html), que o Jarbas não roda. Publique cada quadro como .html comum.`

Depois de publicar, não mexa na pasta sem querer uma versão nova: o Jarbas cria a próxima versão sozinho quando o conteúdo muda.

### 6.8 Ver, comentar e mandar para a sessão

A tela do artefato é sempre escura. O canvas mostra os quadros lado a lado, com o título de cada um em cima. No Mac, abre com tudo enquadrado; em tela estreita (até 820 px, como o iPhone), abre no primeiro quadro, pela largura.

- Você vê no máximo 6 quadros vivos ao mesmo tempo (3 no celular, tela até 820 px); os outros viram uma etiqueta com o título.
- A vista (posição e zoom) fica lembrada por artefato e por largura de tela.
- O menu **Mais opções** (três pontos) mostra a última atualização, **Copiar link**, **Exportar**, as **Versões** e, para o dono, **Publicar também no Claude** (pede à sessão que republique no Claude Artifacts).
- Quadro com erro de script mostra uma faixa `Erro no script: …` e, para o dono, **Pedir ao Claude para corrigir**.

**Comentar.** Abra o menu **Comentários** e escolha **Comentar** (ou tecle `C`, ou use a ferramenta na barra de baixo, que só aparece no Mac do dono). Clique num item ou em qualquer ponto de um quadro: abre um balão ali.

- O comentário nasce com `@Claude` marcado e pode ter até 1000 caracteres. `⌘↵` (ou `Ctrl+Enter`) envia.
- Com `@Claude` marcado, o comentário vai para a sessão que fez o mockup. Sem `@Claude`, fica só como comentário, para quem abrir o link. O botão `+ @Claude` e o `@Claude ×` do balão alternam.
- Cada comentário guarda a versão em que foi feito. Se o item some numa versão nova, o número vira `?` e o comentário fica "solto".
- O dono resolve, reabre e apaga qualquer comentário; quem comentou só apaga o próprio.

**Mandar para a sessão.** Os dois primeiros ficam no menu **Conversar** (topo); o terceiro, na faixa de erro do quadro. Há ainda **Mandar N para a sessão**, no painel de comentários, e **Publicar também no Claude**, em **Mais opções**. Todos mostram o texto exato antes de digitar na sessão:

| Botão | O que manda |
| --- | --- |
| **Mandar N comentário(s) com @Claude** | Os comentários com `@Claude` que ainda não foram mandados, com a versão, o quadro e o item, mais o pedido de corrigir e publicar de novo a mesma pasta (vira a próxima versão). |
| **Continuar** (campo "O que a sessão deve mudar?") | O seu texto sobre o artefato. |
| **Pedir ao Claude para corrigir** | O erro de script do quadro. |

Depois de conferir, **Mandar** digita na sessão (até 2000 caracteres por envio; o que não couber vai no próximo). Se a sessão que fez o artefato não está aberta, o painel oferece **Copiar comentários**. Comentários marcados `pelo link` (de quem abriu o link público) nunca vão para a sessão.

Quem do seu tailnet abre o link vê e comenta, mas não enxerga as sessões nem o resto do Jarbas.

### 6.9 Play, tela cheia e exportar

- **Reproduzir** (menu da segunda barra, `⌘↵`) abre o primeiro quadro animado, ou o primeiro quadro, em play. O menu separa **Pranchetas estáticas** e **Animadas**. Nos quadros com `is_interactive`, o rótulo ganha **Reproduzir/Pausar** e **Recomeçar** (que remonta o quadro do zero).
- No play, e no quadro aberto em tela cheia, o quadro recebe cliques. Fora disso, o canvas só arrasta e dá zoom. Um clique em `<a href="outro.html">` abre o outro quadro, já em play (só para `.html` da própria pasta). Com o modo **Comentar** ligado, o link não navega.
- **Abrir em tela cheia** (ou duplo clique no título do quadro) abre o quadro sozinho, dentro da própria página, sem tela cheia do navegador. **Preencher** ocupa a área e rola por dentro; **Ajustar** encolhe para caber. **Voltar ao canvas** (ou `Esc`) fecha; `←` e `→` passam para o quadro anterior ou seguinte. No quadro aberto, o botão **Tela cheia** da segunda barra usa a tela cheia do navegador.
- A URL guarda o quadro aberto: `#artboard-<arquivo>` ou `#play-<arquivo>`; `#page-<id>` abre uma página. Para um `.html` único, o quadro é `#artboard-index.html-desktop` ou `...-mobile`.
- **Exportar** (menu **Mais opções** ou o ícone de download no rótulo do quadro) baixa o quadro como **PNG** (**1x** ou **2x**) ou **HTML**. O arquivo leva o nome `<título do artefato>-<título do quadro>.png`, sem acento, com `-` no lugar do que não for letra, número, `.`, `_` ou `-` (até 80 caracteres).
- O PNG sai de um Chrome sem interface. O Jarbas faz um por vez, e quadro com área acima de 16.777.216 px (largura x altura x escala x escala, o mesmo que 4096 x 4096) não vira PNG (seção 9).

### 6.10 Compartilhar

Todo artefato nasce privado: abre para você e para quem está no seu tailnet. O botão **Compartilhar** (só o dono vê) tem duas opções:

- **Privado**: você e quem está no seu Tailscale.
- **Qualquer um com o link**: o artefato passa a existir num servidor à parte, em `127.0.0.1:4791` (variável `JARBAS_PUBLIC_PORT`), que só conhece os artefatos compartilhados. Voltar para privado tira o link do ar na hora.

Quem abre pelo link vê as versões e comenta com um nome (os nomes `dono`, `você`, `voce`, `claude` e `jarbas` são reservados). Não resolve nem apaga comentários, e o comentário nunca vai para a sessão. Limites por artefato: 20 comentários ou respostas a cada 10 minutos e 300 no total; cada pedido aceita até 8 KB. A página mostra `O conteúdo é gerado pelo usuário e não verificado.`

Para o link sair da sua máquina, publique a porta 4791, e só ela, por um proxy que preserve o cabeçalho `Host` (sem ele, todo comentário é recusado). Pelo Tailscale:

```bash
tailscale funnel --bg --https=8443 http://127.0.0.1:4791
```

O Jarbas monta o link com `https://<seu-mac>.<tailnet>.ts.net:8443/a/<id>` (a porta 8443 é o padrão de `JARBAS_FUNNEL_PORT`). Com outro servidor, defina `JARBAS_PUBLIC_URL=https://seu-endereco` para o botão mostrar o link certo. Sem nenhum dos dois, o campo do link fica vazio.

### 6.11 Atalhos de teclado

Os atalhos valem na tela do artefato, fora dos campos de texto.

| Atalho | O que faz |
| --- | --- |
| `Esc` | Fecha, nesta ordem: menu, balão em edição, balão aberto, quadro em tela cheia, modo Comentar; por fim, tira a seleção. |
| `C` | Liga e desliga o modo **Comentar**. |
| `V` | Ferramenta **Selecionar**. |
| `H` | Ferramenta **Mão**. |
| `Espaço` (segurado) | Mão temporária: arrasta o canvas. |
| `⌘` ou `Ctrl` + `+` / `=` | Aproxima o zoom (x1,25). |
| `⌘` ou `Ctrl` + `-` | Afasta o zoom (x0,8). |
| `⌘` ou `Ctrl` + `0` | Zoom em 100%. |
| `⇧1` | Enquadra todos os quadros. |
| `⇧2` | Enquadra o quadro selecionado. |
| `⌘` ou `Ctrl` + `Enter` | Reproduz o primeiro quadro animado (ou o primeiro quadro). |
| `←` / `→` | No quadro aberto em tela cheia, vai para o anterior ou o seguinte. |
| `⌘` ou `Ctrl` + `Enter` num campo de comentário | Envia o comentário ou a resposta. |

Os atalhos de zoom e `⇧1` e `⇧2` não atuam com um quadro aberto em tela cheia; `←` e `→` só atuam nele.

Mouse e trackpad: a roda rola o canvas (com `⇧`, na horizontal); `⌘` ou `Ctrl` com a roda, ou a pinça, dá zoom no cursor. O zoom vai de 1% a 800%. No celular, arraste com um dedo e use a pinça.

## 7. Segurança

O HTML de um quadro vem de sessão, então o Jarbas não confia nele.

- **Origem isolada.** O quadro roda num `iframe` com `sandbox="allow-scripts allow-forms"`, sem `allow-same-origin`, e o servidor ainda manda `Content-Security-Policy: sandbox …`. O quadro fica numa origem à parte: não acessa o Jarbas nem os dados do navegador.
- **Sem rede.** A política do quadro é `default-src 'none'`, `connect-src 'none'`, `form-action 'none'` e `frame-src 'none'`. Só carrega scripts dos CDNs, estilos e fontes do Google (lista na seção 6.6) e imagens, mídia e fontes `data:` ou `blob:`.
- **Ponte mínima.** O que o quadro troca com a página são mensagens `postMessage`, aceitas só dos `iframe` do próprio Jarbas e só com números e textos curtos (comentários, erro de script, link entre quadros).
- **Servidor público à parte.** Só conhece artefatos marcados **Qualquer um com o link**, relidos do disco a cada pedido. Não serve sessões, `/api/state`, nem a pasta ou a sessão de onde o mockup veio. O resto é 404.
- **Quem pode o quê.** O servidor principal só atende o próprio Mac e quem chega pelo Tailscale com identidade. Quem do tailnet não é o dono só vê e comenta artefatos; a lista de artefatos e tudo o mais são só do dono. Toda escrita exige a origem e os cabeçalhos do app.
- **PNG sem arquivo local nem rede.** O PNG exportado segue a mesma política do quadro: o Chrome sem interface recebe o HTML com a política embutida e resolve só os hosts permitidos; `file://` e a rede local ficam de fora. Um Chrome por vez: com ele ocupado, o pedido recebe 503 em vez de entrar numa fila (o link público também gera PNG).
- **Pasta recusada.** Pasta escondida e `~/Library` (também escrita `~/library`, porque o APFS ignora a caixa) são recusadas; link simbólico e arquivo com mais de um link físico não entram.
- **A miniatura do cartão é outro caminho.** A prévia que aparece no cartão da sessão sai do arquivo no disco, pelo Chrome sem interface, e não passa pela política do quadro.

## 8. Onde ficam os dados e comandos úteis

Tudo em `~/.jarbas/` (mude com `JARBAS_HOME`). Os principais:

| Arquivo ou pasta | O que guarda |
| --- | --- |
| `escopo.json` | Os níveis de cada sessão, o nível de sessão nova, as pastas ignoradas, a chave de `continua` e a chave **Jarbas ligado**. |
| `ajustes.json` | Os ajustes que diferem do padrão. |
| `regras.json` | As instruções (Quando, Faça, onde vale, sombra). |
| `sugestoes.json` e `aprendizado/` | As sugestões de **Aprender com você** e as paradas lidas. |
| `decisions.jsonl` | O que o Jarbas decidiu ou teria decidido. |
| `recusas.jsonl` | Por que deixou uma pendência com você. |
| `deperto.json` | As sessões acompanhadas de perto. |
| `cache.json` | As leituras do Haiku. |
| `push.json`, `vapid.json` | Os aparelhos que recebem aviso e as chaves do aviso. |
| `browser-token` | O token entre o servidor, o MCP do navegador e a extensão. |
| `.env` | O login automático (seção 3.9). |
| `artifacts/<id>/` | Um artefato: `meta.json`, `comments.json` e o conteúdo. Pasta: `blobs/<sha><ext>`, sem repetir o que não mudou. `.html` único: `v<N>.html`. |
| `extension/` | A extensão copiada por `jarbas extensao`. |
| `server.log`, `server.pid`, `server.lock` | O log, o processo que o `jarbas up` subiu e a trava de um servidor só. |
| `servidores.json`, `pedidos/`, `abas-donas.json` | O vínculo servidor → sessão, os pedidos de correção com os prints e o dono de cada aba do grupo "Jarbas". |

Variáveis de ambiente que o guia citou:

| Variável | Efeito |
| --- | --- |
| `PORT` | Porta do servidor (padrão 4790). |
| `JARBAS_PORT` | Porta que `jarbas` e o MCP procuram (padrão 4790). |
| `JARBAS_URL` | Endereço fixo do Jarbas para o MCP, em vez de `jarbas.localhost` e `127.0.0.1:<porta>`. |
| `JARBAS_HOME` | Pasta de dados (padrão `~/.jarbas`). |
| `JARBAS_OWNER` | Login do Tailscale que pode responder pelo tailnet. |
| `JARBAS_PUBLIC_PORT` | Porta do servidor do link público (padrão 4791). |
| `JARBAS_PUBLIC_URL` | Endereço do link público, quando você mesmo publica a porta. |
| `JARBAS_FUNNEL_PORT` | Porta HTTPS do Funnel usada para montar o link (padrão 8443). |
| `JARBAS_SERVERS` | `portas` descobre servidores pelas portas abertas, mesmo com `srv`. |

Comandos úteis:

```bash
jarbas status                    # no ar? onde?
jarbas logs -n 100               # as últimas 100 linhas do log
python3 -m jarbasd state         # o estado que o app mostra, em JSON
python3 -m jarbasd sombra        # o que ele teria feito nas sessões em Avisa
python3 -m pytest -q tests       # os testes
```

Os dois `python3 -m jarbasd` rodam na pasta do repositório.

## 9. Problemas comuns

| O que aparece | Causa e saída |
| --- | --- |
| `O Jarbas não está no ar. Suba com: jarbas up (ou srv up na pasta do Jarbas).` (num MCP) | O servidor não responde. Rode `jarbas up`. Se falhar, `jarbas logs`. |
| `jarbas: o servidor não subiu; veja ~/.jarbas/server.log` ou `o servidor não respondeu em 20 s` | O servidor caiu ao subir. Leia o log. Falta de `cryptography` é uma causa: `pip3 install cryptography`. |
| `jarbas: falta o Node (npm) para compilar o app na primeira subida.` | Instale o Node. O app é compilado uma vez por versão. |
| `jarbasd: outro servidor do Jarbas já está no ar nesta máquina` | Há um servidor só por máquina. Use o que já está no ar (`jarbas status`). |
| `DESLIGADO: Artefatos no Jarbas está desligado em Ajustes. Publique no Claude Artifacts.` | Ligue em **Ajustes → Artefatos**. A sessão publica no Claude Artifacts até lá. |
| `A extensão do Jarbas não está conectada no Chrome.` | Carregue a extensão (seção 2.2) e deixe o Chrome aberto. |
| Exportar PNG responde `Não consegui gerar a imagem agora (o Chrome está ocupado ou não respondeu). Tente de novo.` (HTTP 503) | Três causas: o Chrome está ocupado com outro PNG (o Jarbas faz um por vez); o Chrome não está em `/Applications/Google Chrome.app`; a área do quadro passa de 16.777.216 px (largura x altura x escala x escala; 1280 x 800 em 2x cabe). |
| A publicação falha com `Só publico uma pasta dentro da sua pasta pessoal ou do rascunho das sessões…` | Mova a pasta para a sua pasta pessoal (fora de pasta escondida e de `~/Library`) ou para o rascunho da sessão. |
| `canvas.json inválido: …` | O JSON está quebrado. Valide e publique de novo. |
| `A pasta passa de 64 arquivos.` ou `A pasta passa de 20 MB.` | Reduza a pasta. Mídia grande pode ficar de fora do quadro. |
| Imagem ou fonte não aparece no quadro | O arquivo passa de 1,5 MB, não está na pasta, ou é uma URL de outro site (`img-src data: blob:`). Ponha o arquivo na pasta. |
| Um quadro listado em `canvas.json` não aparece | O arquivo não existe na pasta, ou o nome tem caractere fora de `[A-Za-z0-9._-]` (veja `Ignorado:`). |
| O `canvas.json` parece ser ignorado | Ele passa de 1 MB, ou não está na raiz da pasta. |
| Cartão com `Responda no terminal.` | A sessão espera algo no terminal (uma permissão, por exemplo). Responda por lá. |
| `Recusado: só o dono da máquina vê isso.` ou `só o dono da máquina responde` | Você abriu pelo tailnet com outro login. Use o login dono ou fixe `JARBAS_OWNER`. |
| `Este link não existe ou não é mais público` | O artefato voltou para **Privado** ou foi apagado. |
| Todo comentário pelo link público é recusado | O proxy não preserva o cabeçalho `Host`. Veja a seção 6.10. |
| Avisos: `Bloqueados neste navegador` ou `No iPhone, abra pela Tela de Início para receber avisos.` | Libere nas configurações do site ou abra o app pela Tela de Início. |
| `Cota semanal em N%: o Jarbas segurou o que faz sozinho.` | A cota passou do limite (padrão 80%). Suba o limite em **Ajustes** ou espere. A faixa na tela aparece sempre a partir de 80%, mesmo com outro limite. |
| O aviso `Caí às HH:MM e voltei às HH:MM` | O Jarbas ficou fora por mais de 90 s sem ser desligado. Veja `jarbas logs`; para subir sozinho, a seção 3.10. |
