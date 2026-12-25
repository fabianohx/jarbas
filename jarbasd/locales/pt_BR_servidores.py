"""Português dos pedidos de correção, validação e artefatos (chave = inglês do código)."""

TEXTS = {
    # pedidos.py
    "Invalid screenshot.": "Print inválido.",
    "Screenshot too large.": "Print grande demais.",
    " · window {w}×{h}": " · janela {w}×{h}",
    "Element: {sel}": "Elemento: {sel}",
    "Component: {name}": "Componente: {name}",
    "Inside the iframe: {name}": "Dentro do iframe: {name}",
    "Screen screenshot: {path}": "Print da tela: {path}",
    "Page errors: {errors}": "Erros da página: {errors}",
    "Should look like this: the mockup “{title}” at {path}": "Deveria ficar assim: o mockup “{title}” em {path}",
    "Should look like this (reference screenshot): {path}": "Deveria ficar assim (print de referência): {path}",
    "Open the screenshots with Read (the orange mark shows the problem), fix it and check the screen before saying you are done.":
        "Abra os prints com Read (risco laranja marca o problema), corrija e confira na tela antes de dizer que acabou.",
    "Open the screenshots with Read (the orange mark shows the problem), fix each point and check the screen before saying you are done.":
        "Abra os prints com Read (risco laranja marca o problema), corrija cada ponto e confira na tela antes de dizer que acabou.",
    "Write what to fix.": "Escreva o que corrigir.",
    "Fix request on screen, via Jarbas: {request}": "Pedido de correção na tela, pelo Jarbas: {request}",
    "Screen: {url}": "Tela: {url}",
    "Position: {pos}": "Posição: {pos}",
    "Element screenshot: {path}": "Print do elemento: {path}",
    "Path": "Caminho",
    "Point at least one spot.": "Aponte pelo menos um ponto.",
    "At most 12 points per request.": "No máximo 12 pontos por pedido.",
    "Fix request on screen, via Jarbas: {n} points": "Pedido de correção na tela, pelo Jarbas: {n} pontos",
    "Write what to fix in point {i}.": "Escreva o que corrigir no ponto {i}.",
    "Screenshot: {path}": "Print: {path}",
    "Write what is still missing.": "Escreva o que ainda falta.",
    "Still not right, via Jarbas: {missing}": "Ainda não ficou, pelo Jarbas: {missing}",
    "Previous request: {request}": "Pedido anterior: {request}",
    "Screenshot now: {path}": "Print de agora: {path}",
    " (the element was not found; this is the whole screen)": " (o elemento não foi achado; é a tela inteira)",
    "Screen screenshot now: {path}": "Print da tela agora: {path}",
    "The session did not stop within 3 hours; the request was not sent.": "A sessão não parou em 3 horas; o pedido não foi.",
    # validate.py
    "This session has no app running via srv (run srv up in its folder).": "Essa sessão não tem app no ar pelo srv (rode srv up na pasta dela).",
    "I am already validating this session.": "Já estou validando essa sessão.",
    "the validation returned no result": "a validação não devolveu resultado",
    "Jarbas restarted in the middle. Validate again.": "O Jarbas reiniciou no meio. Valide de novo.",
    "I validated in the browser ({url}): {summary} Problems: {items}. ": "Validei no navegador ({url}): {summary} Problemas: {items}. ",
    "Fix this and tell me when it is ready to validate again.": "Corrige isso e me diz quando estiver pronto para validar de novo.",
    # artifacts.py
    "Artifact not found.": "Artefato não encontrado.",
    "Board not found.": "Quadro não encontrado.",
    "Artifacts in Jarbas is turned off in Settings.": "Artefatos no Jarbas está desligado em Ajustes.",
    "I only publish an .html, or a folder with canvas.json and one .html per board, that exists in your home folder or in the sessions scratchpad.":
        "Só publico um .html, ou uma pasta com canvas.json e um .html por quadro, que exista na sua pasta pessoal ou no rascunho das sessões.",
    "symbolic link": "link simbólico",
    "not a regular file": "não é arquivo comum",
    "file type the board does not use": "tipo de arquivo que o quadro não usa",
    "name with a character outside [A-Za-z0-9._-] or repeated": "nome com caractere fora de [A-Za-z0-9._-] ou repetido",
    "over 5 MB": "passa de 5 MB",
    "{path} is in the Claude editor format (.dc.html), which Jarbas does not run. Publish each board as a plain .html.":
        "{path} está no formato do editor do Claude (.dc.html), que o Jarbas não roda. Publique cada quadro como .html comum.",
    "Invalid canvas.json: {error}": "canvas.json inválido: {error}",
    "The folder has more than {n} files.": "A pasta passa de {n} arquivos.",
    "The folder is over 20 MB.": "A pasta passa de 20 MB.",
    "I only publish a folder inside your home folder or the sessions scratchpad (not hidden, not ~/Library).":
        "Só publico uma pasta dentro da sua pasta pessoal ou do rascunho das sessões (nem escondida, nem ~/Library).",
    "The folder has no .html to turn into a board.": "A pasta não tem nenhum .html para virar quadro.",
    "{n} boards: above 12 the page gets heavy on the phone.": "{n} quadros: acima de 12 a página fica pesada no celular.",
    "{file}: <meta viewport> with a fixed width; the board already has its own width ({w} px).":
        "{file}: <meta viewport> com largura fixa; o quadro já tem a largura dele ({w} px).",
    "Jarbas artifacts take up {mb} MB in {dir}: delete the ones you no longer use.":
        "Os artefatos do Jarbas ocupam {mb} MB em {dir}: apague os que não usa mais.",
    "Write the comment.": "Escreva o comentário.",
    "Invalid version.": "Versão inválida.",
    "Invalid board.": "Quadro inválido.",
    "Comment not found.": "Comentário não encontrado.",
    "Only the owner or the author can delete.": "Só o dono ou quem escreveu apaga.",
    "Only the owner can resolve.": "Só o dono resolve.",
    "Only the owner can send to the session.": "Só o dono manda para a sessão.",
    "Unknown operation.": "Operação desconhecida.",
    "I could not generate the image right now (Chrome is busy or did not respond). Try again.":
        "Não consegui gerar a imagem agora (o Chrome está ocupado ou não respondeu). Tente de novo.",
    "Unknown format.": "Formato desconhecido.",
}
