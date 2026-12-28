# Privacy policy: Jarbas Chrome extension

Last updated: December 28, 2026. [Português](#português)

The Jarbas extension lets your Claude Code sessions open, read and act on web pages in their own Chrome tabs. It works together with the Jarbas program, which you install and run on your own computer.

## What the extension handles

- **Tabs in the "Jarbas" group:** address, title, text, page elements, screenshots, console messages, network request details and performance data, when a Claude Code session or the Jarbas program asks for them.
- **Pages you point at in the side panel:** the element you select, screenshots of it and of the visible page, page errors, and the text and drawings you add.
- **Sign-in on local pages only** (`localhost`, `127.0.0.1`, `*.localhost`): the login you saved in the Jarbas settings file, or the password Chrome has saved for that page. It does not type passwords on other sites.
- **A random browser ID**, kept in the extension's storage, so Jarbas can tell your Chrome profiles apart.

## Where the data goes

- The extension sends data only to the Jarbas program on the same computer (`jarbas.localhost` or `127.0.0.1`). It has no servers of ours, no analytics and no ads.
- The Jarbas program gives the content to the Claude Code session that asked for it. Claude Code sends the content of its sessions to Anthropic, under the [Anthropic privacy policy](https://www.anthropic.com/legal/privacy) and your own account settings.
- If you choose to open the Jarbas program from another device of yours, that device shows what the program shows.

We do not receive, sell or share your data, and we do not use it for advertising or credit decisions.

## Protection

On sites that are not local, the extension tries to hide values that look like keys, tokens and passwords before sending page text, addresses, console and network details. This filter does not cover screenshots and can miss a value, so do not use Jarbas tabs on pages with information you do not want a session to see.

## Storage and deletion

The extension stores only the random browser ID and, while Chrome is open, which tab opened which. Removing the extension deletes both. Screenshots and requests saved by the Jarbas program stay in the `~/.jarbas` folder on your computer until they are deleted there.

## Limited Use

The use of information received from Chrome APIs adheres to the [Chrome Web Store User Data Policy](https://developer.chrome.com/docs/webstore/program-policies/limited-use), including the Limited Use requirements.

## Contact

Open an issue at https://github.com/fabianohx/jarbas/issues. Issues are public: do not include personal data.

---

## Português

A extensão do Jarbas deixa suas sessões do Claude Code abrir, ler e agir em páginas, em abas próprias do Chrome. Ela funciona junto com o programa Jarbas, que você instala e roda no seu computador.

**O que ela trata**

- **Abas do grupo "Jarbas":** endereço, título, texto, elementos, prints, mensagens do console, detalhes de rede e desempenho, quando uma sessão do Claude Code ou o programa Jarbas pede.
- **Páginas que você aponta no painel lateral:** o elemento escolhido, prints dele e da parte visível da página, erros da página e o que você escrever ou riscar.
- **Login só em telas locais** (`localhost`, `127.0.0.1`, `*.localhost`): o login que você salvou no arquivo de configuração do Jarbas ou a senha que o Chrome guardou para aquela tela. Ela não digita senhas em outros sites.
- **Um ID aleatório do navegador**, guardado na extensão, para o Jarbas diferenciar seus perfis do Chrome.

**Para onde vai**

- Só para o programa Jarbas no mesmo computador. Não há servidores nossos, estatísticas de uso nem anúncios.
- O programa entrega o conteúdo à sessão do Claude Code que pediu. O Claude Code envia o conteúdo das sessões à Anthropic, conforme a [política de privacidade da Anthropic](https://www.anthropic.com/legal/privacy) e as configurações da sua conta.
- Se você abrir o programa Jarbas em outro aparelho seu, ele mostra lá o que o programa mostra.

Não recebemos, vendemos nem compartilhamos seus dados, e não os usamos para anúncios ou crédito.

**Proteção.** Fora das telas locais, a extensão tenta esconder valores que parecem chaves, tokens e senhas antes de enviar textos, endereços, console e rede. O filtro não cobre prints e pode falhar: não use as abas do Jarbas em páginas com informações que uma sessão não deva ver.

**Armazenamento.** A extensão guarda só o ID aleatório e, enquanto o Chrome está aberto, qual aba abriu qual. Remover a extensão apaga os dois. Os prints e pedidos salvos pelo programa ficam na pasta `~/.jarbas` do seu computador até serem apagados lá.

**Uso limitado.** O uso das informações recebidas das APIs do Chrome segue a política de dados do usuário da Chrome Web Store, incluindo os requisitos de Uso Limitado.

**Contato.** Abra uma issue em https://github.com/fabianohx/jarbas/issues. As issues são públicas: não inclua dados pessoais.
