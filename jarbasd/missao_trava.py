"""A trava da missão: hook PreToolUse da sessão do modo Autônomo. Roda sozinho: python3 missao_trava.py <pasta da missão>.
Numa sessão que já estava aberta (assumida): python3 missao_trava.py <pasta> <pasta dos dados> <id da sessão>. O hook fica no
settings.local.json da pasta e só vale para essa sessão. Lá o trabalho é seu e pode estar sem commit: fazer commit pede licença,
e o que joga mudança fora (reset, clean, rebase, trocar de branch, rm -r) não passa. Aprovar o plano pode liberar dois (licencas.json):
o commit na branch dela e, enquanto o Jarbas conduz o rebase, o rebase com a raiz (fecho.py).

Barra push, merge, deploy, publicar, apagar ou escrever fora da pasta e mexer em outras sessões. Ferramenta, comando do git
ou caminho que ele não reconhece também não passa; erro dele barra. O texto do comando é aberto em partes (&&, ;, |, $(...),
bash -c, script da pasta), porque `git -C . push` e `bash -c 'git push'` são o mesmo push.
Algumas coisas barradas você pode liberar (LICENCAS): o pedido fica em pedidos.jsonl, ao lado da pasta, e o Jarbas mostra na missão.
Não vê o que um programa faz por dentro (um script node, por exemplo): por isso a sessão também abre com o push do git
apontando para um endereço inválido (missao.ambiente).
"""
import fnmatch
import json
import os
import re
import shlex
import signal
import sys
import tempfile
from pathlib import Path

TOOLS = {"Grep", "Glob", "LS", "Agent", "Task", "Skill", "TodoWrite", "TaskCreate", "TaskUpdate", "TaskGet", "TaskList",
         "TaskOutput", "TaskStop", "BashOutput", "KillShell", "WebSearch", "WebFetch", "ToolSearch", "LSP", "StructuredOutput",
         "SubagentHandback"}  # sem o Handback o subagente trabalha e o relatório dele se perde
WRITERS = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
MCP_READ = re.compile(r"(?:^|_)(get|list|read|search|query|find|view|snapshot|screenshot|page_text|tabs|console|network|wait|scroll|navigate)(?:_|$)|^browser_(?:open|close)$")
MCP_WRITE = re.compile(r"(?:^|_)(create|update|delete|add|set|send|push|merge|deploy|publish|share|write|remove|move|import|mark|bulk|archive|resolve|reply)(?:_|$)")
GIT = {"status", "diff", "log", "show", "add", "commit", "restore", "checkout", "switch", "branch", "rev-parse", "rev-list", "ls-files",
       "ls-tree", "blame", "grep", "fetch", "rebase", "cherry-pick", "revert", "reset", "rm", "mv", "clean", "merge-base", "describe",
       "shortlog", "cat-file", "name-rev", "check-ignore", "apply", "worktree", "config", "remote", "reflog"}
GIT_LOOK = {"status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "grep", "merge-base", "cat-file"}
GIT_READ_ONLY = {"worktree": {"list"}, "remote": {"-v", "show", "get-url"}, "config": {"--get", "--list", "-l", "--get-all", "get", "list"},
                 "reflog": {"show"}}
FORBIDDEN = {"sudo", "su", "doas", "ssh", "scp", "sftp", "rsync", "kubectl", "helm", "terraform", "pulumi", "ansible-playbook", "vercel",
             "netlify", "wrangler", "firebase", "fly", "flyctl", "heroku", "aws", "gcloud", "az", "launchctl", "crontab", "at", "tmux",
             "serverless", "sls", "cdk", "railway", "eas", "gsutil", "twine", "rex", "kill", "pkill", "killall", "osascript", "security", "defaults", "claude", "cc", "mail", "sendmail", "dd", "eval",
             "source", ".", "shred", "alias", "hub", "glab", "trap", "watch", "parallel", "script", "expect", "nc", "socat", "portless"}
PALAVRAS = {".", "script", "at", "watch", "mail", "expect", "source", "security", "defaults"}  # também são argumento comum: timeout 60 npx eslint .
KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{"}
WRAPPERS = {"command", "builtin", "exec", "nohup", "time", "nice", "env", "xargs", "timeout", "gtimeout", "stdbuf", "caffeinate"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
SCRIPTERS = re.compile(r"^(python[\d.]*|node|deno|bun|perl|ruby|php)$")
SCRIPT_BAD = re.compile(r"rmtree|unlink|\bremove\(|rmdir|rmSync|\brm\(|\bpush\b.*\bgit\b|\bgit\b.*\bpush\b|subprocess|os\.system|popen|"
                        r"child_process|exec\(|shutil\.move", re.I | re.S)
RUN_BAD = re.compile(r"deploy|publish|release|\bprod(?!ut|uct(?!ion))", re.I)  # produção, não a pasta produtos/products
RUNNERS = {"npx", "bunx", "uvx"}  # baixam e rodam outro programa: vale a regra dele
LOCAIS = {"wrangler dev", "wrangler types", "firebase emulators:start", "firebase-tools emulators:start", "aws-cdk synth", "aws-cdk diff", "cdk synth", "cdk diff", "sls offline", "serverless offline"}  # só na máquina, ou só leem
LOCAIS_SCRIPT = LOCAIS | {"vercel dev", "vercel build", "netlify dev", "netlify build", "heroku local", "firebase emulators:exec", "terraform validate", "terraform fmt", "helm lint", "helm template"}  # dentro de script
DEPLOY = {"vercel", "netlify", "wrangler", "firebase", "serverless", "sls", "cdk", "railway", "@railway/cli", "eas", "eas-cli", "aws-cdk", "firebase-tools", "surge", "fly", "flyctl", "heroku", "twine", "gh-pages", "np", "release-it", "semantic-release"}
FORA = DEPLOY | {"ssh", "scp", "sftp", "rsync", "kubectl", "helm", "terraform", "pulumi", "ansible-playbook", "aws", "gcloud", "az", "gsutil", "glab", "sendmail"}  # sai desta máquina: nem dentro de script
SO_COM_O_NOME = {"vercel", "surge", "np", "release-it", "semantic-release", "gh-pages"}  # publicam mesmo sem argumento
SAI = re.compile(r"(?:^|[;&|(!]|\b(?:then|do|else|if|while|exec|time|nohup|npx|bunx|dlx|sudo|yarn|pnpm|pnpx|bun|cross-env|env|env-cmd|concurrently|dotenv|run|(?:ba|z|da)?sh\s+-\w*c)\s)\s*(?:-e\s+\S+\s+|-(?!e\s)\S+\s+|\w+=\S*\s+)*[\"']?(?:[\w.~/-]*/)?(%s)(?:@[\w.^~-]+)?(?=[\s;&|)\"']|$)[ \t]*([\"'${}\w:.@/~-]*)([^;&|]*)" % "|".join(map(re.escape, sorted(FORA, key=len, reverse=True))))
PUBLICA = re.compile(r"\b(?:docker|podman)\b[^;&|]*(?:\s|--)push\b|\b(?:npm|yarn|pnpm|bun|cargo|poetry|uv)\s+(?:npm\s+)?(?:-\S+\s+(?:[^-\s]\S*\s+)?)*?publish\b|\b(?:changeset|lerna)\s+publish\b|\bgem\s+push\b|\bmvnw?\s[^;&|]*\bdeploy\b")
BUILDERS = {"npm", "pnpm", "yarn", "make", "just", "mvn", "mvnw", "gradle", "gradlew", "ant", "cargo", "npx", "uvx", "bun", "bunx", "turbo", "nx", "ng",
            "gem", "poetry", "fastlane", "supabase", "uv", "pip", "pip3"}
ASSIGN = re.compile(r"^[A-Za-z_]\w*\+?=")
ENV_BAD = re.compile(r"^(GIT_|PATH\b|GH_|HOME\b|LD_|DYLD_|BASH_ENV\b|ENV\b)")
EDITOR = re.compile(r"^(?:EDITOR|VISUAL)(?!=(?:true|:|cat)$)\+?=")  # o git roda o editor: EDITOR="git push" git commit
SYSTEM = tuple(os.path.realpath(os.path.expanduser(p)) + "/" for p in ("/bin", "/usr/bin", "/usr/local/bin", "/opt/homebrew", "~/.nvm", "/Library/Frameworks/Python.framework"))
TESTS = {os.path.realpath(os.path.expanduser(p)) for p in ("~/.claude/skills/n-testes-remotos/run.sh", "~/Developer/tools/design-slop-cop/check.js")}  # as checagens do usuário: só leem
HEREDOC = re.compile(r"<<\s*(['\"]?)(\w+)\1(?=[\s;|&<>)]|$)")
SO_TEXTO = re.compile(r"(?:[efg]?grep|sed|git|echo|cat|head|tail|cut|sort|uniq|wc|tr|ls|find|cd|xargs|for|done|fi|(?:printf|test|\[)(?!.* -v ))?(?= |$)")  # não rodam o texto que recebem


# o que dá para liberar; push, merge, deploy, apagar fora da pasta e senhas não entram aqui de propósito
LICENCAS = ("srv", "npm", "docker", "commit")
PACOTE = re.compile(r"(?:@[\w.-]+/)?[\w][\w.-]*(?:@[\w.^~-]+)?")
# mexer na página: quem confere se a aba é do servidor da missão é o Jarbas (server._browser)
NAVEGADOR = {"browser_" + n for n in ("click", "type", "key", "keys", "hover", "drag", "form_input", "scroll_to", "history", "resize", "batch")}
DOC = "\ue000heredoc"  # fica no lugar do heredoc: o texto dele é a entrada deste programa, e de nenhum outro
_livre = {}  # as licenças que valem nesta checagem, e o que o comando mostrou: quem roda, o que grava e os scripts que chama
# só na sessão assumida: o que ela já usava e que não sai da máquina
ASSUMIDA_TOOLS = {"SendMessage", "Yield", "ListAgents", "ScheduleWakeup"}
NAVEGADOR_JARBAS = re.compile(r"^mcp__(?:plugin_jarbas_browser|jarbas-browser)__browser_\w+$")
GIT_PERDE = {"clean", "reset", "rebase", "switch", "cherry-pick", "revert", "apply"}


def _dados(root):
    """A pasta dos dados da missão: ao lado da pasta dela, ou a que veio no comando (sessão assumida)."""
    return Path(_livre.get("dir") or root.parent)


def _na(path, root):
    """O caminho está na pasta da missão, ou em outra em que a sessão assumida já trabalhava (o par da mesma branch)?"""
    return any(path.is_relative_to(r) for r in (root, *map(Path, _livre.get("pares") or [])))


class Barred(Exception):
    """tipo e o_que: o que você pode liberar (LICENCAS); sem eles, não tem licença que libere."""
    def __init__(self, why, tipo="", o_que=""):
        super().__init__(why)
        self.tipo, self.o_que = tipo, o_que


def _licenca(tipo, o_que, why):
    """Passa se você liberou (sempre, nesta missão ou só desta vez); senão barra e pede."""
    if tipo in _livre.get("tipos", []):
        return
    for u in _livre.get("uma", []):
        if (u["tipo"], u["o_que"]) == (tipo, o_que) and not os.path.exists(_livre["dir"] + "/usada-" + u["id"]):
            _livre.setdefault("gastar", []).append(u["id"])
            return
    raise Barred(why, tipo, o_que)


def _real(raw, cwd):
    return Path(os.path.realpath(os.path.join(cwd, os.path.expanduser(raw))))


def _inside(raw, cwd, root, itself=False):
    """O caminho está na pasta da missão (ou no temporário)? Com variável ou chaves não dá para saber: não está."""
    if not raw or re.search(r"[$`{]", raw):
        return False
    path = _real(raw, cwd)
    if _na(path, root):
        return itself if path == root or str(path) in (_livre.get("pares") or []) else ".git" not in path.parts and not (_livre.get("assumida") and re.search(r"/\.claude(/settings[^/]*)?$", str(path)))
    if path != (art := _dados(root) / "artefato") and path.is_relative_to(art):  # o mockup que aparece na prévia
        return True
    temps = [Path(os.path.realpath(p)) for p in (tempfile.gettempdir(), "/tmp")]
    return any(path != t and path.is_relative_to(t) for t in temps)


def _substitutions(text):
    """O que roda dentro de $(...), <(...) e crases. Se todas as crases estão escapadas (\\`), são texto: _check vê se alguém no comando o rodaria."""
    out = re.findall(r"`([^`]*)`", text)
    if out and not re.search(r"(?<!\\)(?:\\\\)*`", text):
        out, _livre["crase"] = [], True
    for m in re.finditer(r"[$<>]\(", text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        out.append(text[m.end():i if depth else i - 1])
    return out


def _tokens(text):
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|<>()\n")
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    try:
        return list(lex)
    except ValueError:
        raise Barred("não consegui ler o comando (aspas abertas)") from None


def _without_heredoc(text, dentro):
    """Tira o corpo do heredoc, que é texto; o que dele roda vai para dentro. O que não der para ler com certeza é barrado."""
    marks = list(HEREDOC.finditer(text))
    if len(marks) != 1 or text.count("<<") != 1 or "<<<" in text:
        raise Barred("heredoc que não consigo ler com certeza")
    m = marks[0]
    if text[:m.start()].count("'") % 2 or text[:m.start()].count('"') % 2:
        raise Barred("heredoc que não consigo ler com certeza")
    line_end = text.find("\n", m.end())
    body = re.match(rf"(.*?\n)??{m.group(2)}(?:\n|$)", text[line_end + 1:], re.S) if line_end >= 0 else None
    if not body:
        raise Barred("heredoc que não consigo ler com certeza")
    inner, line = body.group(1) or "", text[text.rfind("\n", 0, m.start()) + 1:line_end]
    _livre["corpo"] = inner if m.group(1) or not re.search(r"[$`\\]", inner) else None  # com variável, o que vai para o arquivo não é este texto
    dentro += [] if m.group(1) else _substitutions(inner)  # com o marcador entre aspas o shell não troca nada no corpo
    if re.search(r"(?:^|[\s|;&/])(?:sh|bash|zsh|dash|ksh|fish)\b", line):
        dentro.append(inner)
    elif re.search(r"\b(python[\d.]*|node|perl|ruby|php|deno|bun)\b", line) and SCRIPT_BAD.search(inner):
        raise Barred("script que apaga, dá push ou roda outros programas")
    return f"{text[:m.start()]} < {DOC} {text[m.end():line_end]}\n{text[line_end + 1 + body.end():]}"


def command(text, cwds, root, depth=0):
    """Levanta Barred se alguma parte do comando não pode rodar. cwds: as pastas em que ela pode estar (um cd pode falhar)."""
    if depth > 5:
        raise Barred("comando aninhado demais")
    text = text.replace("\\\n", " ")
    dentro = []  # o que roda no corpo do heredoc e nos $(...): conferido no fim, também nas pastas dos cd
    if "<<" in text:
        text = _without_heredoc(text, dentro)
    dentro += _substitutions(text)
    seg, piped = [], False
    for tok in [*_tokens(text), ";"]:
        if tok and set(tok) <= set(";&|()\n"):
            if seg:
                moved = [to for c in cwds if (to := _segment(seg, c, root, piped, depth))]
                cwds = list(dict.fromkeys([*cwds, *moved]))
                if len(cwds) > 16:
                    raise Barred("cd demais num comando só")
            seg, piped = [], tok.strip("\n") in {"|", "|&"}
        else:
            seg.append(tok)
    for sub in dentro:
        command(sub, cwds, root, depth + 1)


def _redirects(seg, cwd, root):
    """Os argumentos e, à parte, os redirecionamentos; escrever só na pasta da missão."""
    args, redir, i = [], [], 0
    while i < len(seg):
        t = seg[i]
        if t and set(t) <= set("<>&|") and set(t) & set("<>"):
            to = seg[i + 1] if i + 1 < len(seg) else ""
            if ">" in t and to == "!":
                raise Barred("gravação com >!, que não consigo ler")
            if ">" in t and to not in {"/dev/null", "/dev/stderr", "/dev/stdout"} and not re.fullmatch(r"\d|-", to) and not _inside(to, cwd, root):
                raise Barred(f"escrever fora da pasta da missão ({to})")
            redir.append((t, to))
            i += 2
            continue
        args.append(t)
        i += 1
    return args, redir


def _escreve(raws, cwd, texto=None):
    """O que o comando grava, com o texto quando dá para ver (o do heredoc): se for um script que ele mesmo roda, _nascidos confere."""
    escritos = _livre.setdefault("escritos", {})
    for path in (_real(r, cwd) for r in raws):
        escritos[path] = texto if escritos.get(path, texto) == texto else None


def _so_continua(args):
    """GIT_EDITOR=true git rebase --continue: sem abrir editor, o git fica com a mensagem que já existe. Nesta forma, e só nela."""
    git = _sem_sobra(args[1:])
    while git and ASSIGN.match(git[0]) and not ENV_BAD.match(git[0]):  # HUSKY=0
        git = git[1:]
    return args[0] in {"GIT_EDITOR=true", "GIT_EDITOR=:"} and git[:1] == ["git"] and git[-2:] == ["rebase", "--continue"]


def _sem_sobra(args):
    """Sem o 1 ou o 2 que sobra no fim de "2>&1"."""
    return args[:-1] if args[-1:] in (["1"], ["2"]) else args


def _segment(seg, cwd, root, piped, depth):
    """Uma parte simples do comando. Devolve a pasta nova, se for um cd."""
    args, redir = _redirects(seg, cwd, root)
    entra = [to for t, to in redir if t == "<"]
    _escreve([to for t, to in redir if ">" in t], cwd, _livre.get("corpo") if args == ["cat"] and entra == [DOC] else None)
    _livre.setdefault("rodam", []).append(" ".join(a for a in args if a not in KEYWORDS))  # com a variável na frente: EDITOR="..." git commit roda o texto
    while args and (ASSIGN.match(args[0]) or args[0] in KEYWORDS):
        if EDITOR.match(args[0]) or ENV_BAD.match(args[0]) and not _so_continua(args):
            raise Barred(f"trocar {args[0].split('=')[0]} na sessão da missão")
        args = args[1:]
    if not args:
        return None
    prog, rest = os.path.basename(args[0]).lower(), args[1:]  # o disco do Mac não diferencia maiúscula: GIT é git
    if re.search(r"[$`{}*?]", args[0]):
        raise Barred("programa escondido numa variável ou expansão")
    for a in args:
        if re.search(r"//(?:jarbas\.localhost|[\w.-]+\.ts\.net)|(?:127\.0\.0\.1|localhost):\d+/api/|\.jarbas/(?:\.env|browser-token|vapid\.json)|\.claude/settings|"
                     r"(?:^|/)(?:\.\./|missoes/).*(?:licencas|trava|missao|ajustes)\.json|(?:^|/)(?:licencas\.json|pedidos\.jsonl|usada-\w+|navegador\.log)$", a):
            raise Barred("mexer no próprio Jarbas ou nas configurações")
    if prog in FORBIDDEN:
        raise Barred(f"{prog} não roda na missão")
    if prog in WRAPPERS:
        if prog == "env" and rest[:1] and rest[0].startswith("-"):
            raise Barred("env com opções")
        known = {"git", "gh", "rm", "rmdir", "mv", "unlink", "cp", "tee", "find", "srv"} | SHELLS | (FORBIDDEN - PALAVRAS) | WRAPPERS | BUILDERS
        start = next((k for k, a in enumerate(rest) if os.path.basename(a).lower() in known or SCRIPTERS.match(os.path.basename(a).lower())),
                     next((k for k, a in enumerate(rest) if not a.startswith("-") and not re.fullmatch(r"[\d.]+[smhd]?", a)), None))
        for a in rest[:start]:
            if ENV_BAD.match(a) or EDITOR.match(a):
                raise Barred(f"trocar {a.split('=')[0]} na sessão da missão")
        if start is None:
            return None
        if prog == "xargs" and os.path.basename(rest[start]).lower() in {"rm", "rmdir", "mv", "unlink", "cp", "tee"} | SHELLS:
            raise Barred("xargs que apaga, move ou roda um shell")
        livre = next((k for k, a in enumerate(rest) if not a.startswith("-") and a != "{}" and not ASSIGN.match(a) and not re.fullmatch(r"[\d.]+[smhd]?", a)), start)
        if livre < start:  # o primeiro nome solto também pode ser o programa: timeout 60 docker compose run web yarn test
            _segment(rest[livre:], cwd, root, piped, depth)
        mais = ["$"] if prog == "xargs" and not any(a.startswith(("-I", "-J", "--replace")) for a in rest[:start]) else []  # o que o xargs acrescenta no fim, que não dá para ver
        return _segment([*rest[start:], *mais, *(x for par in redir for x in par)], cwd, root, piped, depth)
    if prog in {"export", "declare", "typeset", "readonly", "unset", "local"} and any(ENV_BAD.match(a) or EDITOR.match(a) for a in rest):
        raise Barred("trocar o ambiente da sessão da missão")
    if prog in {"cd", "pushd"}:
        to = next((a for a in rest if not a.startswith("-")), "~")
        if re.search(r"[$`{*?]", to):
            raise Barred("cd para uma pasta em variável")
        return os.path.join(cwd, os.path.expanduser(to))
    if prog in SHELLS:
        for raw in entra:  # bash < x.sh
            if raw != DOC:  # o heredoc já foi lido
                _script(raw, cwd, root, shell=True)
        return _shell(rest, cwd, root, piped, depth)
    _program(prog, rest, cwd, root, depth)
    if "/" in args[0]:
        _script(args[0], cwd, root)
    return None


def _program(prog, rest, cwd, root, depth):
    if prog in {"srv", "docker", "npm", "pnpm"}:
        rest = [a for a in rest if a not in {"1", "2"}]  # sobra de 2>&1
    paths = [a for a in rest if not a.startswith("-")]
    if prog in {"tee", "cp", "mv", "ln", "install"} or prog in {"sed", "perl"} and any(re.match(r"-[a-zA-Z]*i|--in-place", a) for a in rest):
        _escreve(paths, cwd)
    if prog == "git":
        _git(rest, cwd, root)
    elif prog == "gh":
        if len(rest) < 2 or rest[1] not in {"view", "list", "diff", "checks", "status"}:
            raise Barred("gh só para ler")
    elif prog in {"rm", "rmdir", "unlink", "mv", "truncate", "trash"}:
        if not paths or not all(_inside(p, cwd, root) for p in paths):
            raise Barred("apagar ou mover fora da pasta da missão")
        if _livre.get("assumida") and prog in {"rm", "trash"} and any(re.match(r"-[a-zA-Z]*[rR]|--recursive", a) or prog == "trash" for a in rest) and any(_na(_real(p, cwd), root) for p in paths):
            raise Barred("apagar pasta inteira do projeto fica com o usuário")
    elif prog == "tee":
        if not all(_inside(p, cwd, root) for p in paths):
            raise Barred("escrever fora da pasta da missão")
    elif prog in {"cp", "ln", "install"}:
        if any(re.match(r"-[a-zA-Z]*t|--target", a) for a in rest) or not paths or not _inside(paths[-1], cwd, root, True):
            raise Barred("escrever fora da pasta da missão")
    elif prog in {"sed", "perl"} and any(re.match(r"-[a-zA-Z]*i|--in-place", a) for a in rest):
        if any(_real(a, cwd).exists() and not _inside(a, cwd, root) for a in paths if a):
            raise Barred("editar fora da pasta da missão")
    elif prog == "find":
        if any(a in {"-delete", "-exec", "-execdir", "-ok", "-okdir"} or a.startswith("-fprint") for a in rest):
            raise Barred("find que apaga ou roda comandos")
    elif prog in {"awk", "gawk"}:
        if re.search(r"system\s*\(|\|", " ".join(rest)):
            raise Barred("awk que roda comandos")
    elif prog == "srv":
        if rest in (["restart"], ["down"]) and _na(_real(cwd, "/"), root):
            _licenca("srv", "srv " + rest[0], "reiniciar ou derrubar o servidor precisa da licença do usuário")
        elif not rest or rest[0] not in {"up", "url", "ls", "logs"}:
            raise Barred("srv só up, url, ls e logs; restart e down, com licença, só do servidor desta pasta: sem nome e de dentro dela")
        if "--" in rest:
            command(shlex.join(rest[rest.index("--") + 1:]), [cwd], root, depth + 1)
    elif prog in {"docker", "podman"}:
        if not rest or rest[0] not in {"ps", "logs", "images", "inspect"}:
            liga = (rest[:1] in (["start"], ["stop"], ["restart"]) and len(rest) > 1) or (
                rest[:1] == ["compose"] and rest[1:2] in (["up"], ["start"], ["stop"], ["restart"]) and _na(_real(cwd, "/"), root))
            if not liga or not all(re.fullmatch(r"-d|--build|--wait|[\w][\w.-]*", a) for a in rest[1:]):
                raise Barred(f"{prog} só para ler, ligar, parar e reiniciar")
            _licenca("docker", shlex.join([prog, *rest]), "ligar, parar ou reiniciar contêiner precisa da licença do usuário")
    elif prog in BUILDERS:
        _runner(prog, rest, cwd, root, depth)
        if prog in {"npm", "pnpm", "yarn", "bun"}:
            _npm_run(rest, cwd)
        if prog == "supabase" and {"push", "delete", "--linked", "--db-url"} & {a.split("=")[0] for a in rest}:
            raise Barred("supabase que muda o banco de fora")
        pede = [a for a in rest if a not in {"-g", "--global"}]
        if prog in {"npm", "pnpm"} and len(pede) < len(rest) and pede[:1] in (["install"], ["i"], ["add"]) and pede[1:] and all(PACOTE.fullmatch(a) for a in pede[1:]):
            _licenca("npm", shlex.join([prog, *rest]), "instalar pacote global precisa da licença do usuário")
        elif RUN_BAD.search(" ".join(_sem_config(rest))) or {"-g", "--global"} & set(rest):
            raise Barred(f"{prog} que publica, faz deploy ou instala fora do projeto")
    elif prog in {"curl", "wget", "http", "https"}:
        _http(rest, cwd, root)
    if SCRIPTERS.match(prog):
        for k, a in enumerate(rest):
            if a == "-m" and prog.startswith("python") and rest[k + 1:k + 2] and rest[k + 1] in FORBIDDEN:
                raise Barred(f"{rest[k + 1]} não roda na missão")
            if re.fullmatch(r"-[a-zA-Z]*[ceEpr]|--eval|--print", a) and SCRIPT_BAD.search(" ".join(rest[k + 1:])):
                raise Barred("script que apaga, dá push ou roda outros programas")
        if paths and "/" in paths[0] and _real(paths[0], cwd).is_file() and str(_real(paths[0], cwd)) not in TESTS and not _inside(paths[0], cwd, root):
            raise Barred("script de fora da pasta da missão")


def _sem_config(rest):
    """vite build --config vite.prod.config.ts: o nome do arquivo de configuração não é o que o comando faz. O build só gera arquivos no projeto."""
    if "build" not in rest:
        return rest
    return [a for k, a in enumerate(rest) if not a.startswith("--config=") and rest[k - 1:k] != ["--config"]]


def _runner(prog, rest, cwd, root, depth):
    """npx x, bunx x, pnpm dlx x, npm exec x: o que roda é o x."""
    if prog not in RUNNERS:
        if rest and rest[0] in DEPLOY and (" ".join(rest[:2]) not in LOCAIS or any(a.startswith("--remote") for a in rest)):  # yarn vercel
            raise Barred(f"{rest[0]} não roda na missão")
        if rest[:1] not in (["dlx"], ["exec"], ["x"]) and (rest[:1] != ["run"] or prog not in {"uv", "poetry"}):
            return
        rest = rest[1:]
    k = 0
    while k < len(rest) and rest[k].startswith("-"):
        if rest[k] in {"-c", "--call"}:
            command(rest[k + 1] if k + 1 < len(rest) else "", [cwd], root, depth + 1)
            return
        k += 2 if rest[k] in {"-p", "--package"} else 1
    if k < len(rest):
        nome = re.sub(r"(?<=.)@.*", "", rest[k]).lower()
        if nome in FORBIDDEN | DEPLOY and (" ".join([nome, *rest[k + 1:k + 2]]) not in LOCAIS or any(a.startswith("--remote") for a in rest)):
            raise Barred(f"{nome} não roda na missão")
        _program(nome, rest[k + 1:], cwd, root, depth)


def _shell(rest, cwd, root, piped, depth):
    for k, a in enumerate(rest):
        if re.fullmatch(r"-[a-zA-Z]*c", a):
            return command(rest[k + 1] if k + 1 < len(rest) else "", [cwd], root, depth + 1)
    files = [a for k, a in enumerate(rest) if not a.startswith(("-", "+")) and not (k and re.fullmatch(r"[-+][a-zA-Z]*[oO]", rest[k - 1]))]  # -euo pipefail x.sh
    if files:
        _script(files[0], cwd, root, shell=True)
        _program(os.path.basename(files[0]).lower(), rest[rest.index(files[0]) + 1:], cwd, root, depth)  # sh mvnw deploy
    elif piped:
        raise Barred("texto vindo de outro comando direto para o shell")
    return None


def _script(raw, cwd, root, shell=False):
    """Programa chamado pelo caminho: os do sistema e os testes remotos rodam; o da pasta é lido antes; o resto não."""
    path = _real(raw, cwd)
    if str(path) in TESTS or str(path).startswith(SYSTEM):
        return
    if not _inside(str(path), cwd, root):
        raise Barred("script de fora da pasta da missão")
    if "node_modules" in path.parts:
        return
    _livre.setdefault("scripts", []).append((raw, path, cwd, shell))
    if path.is_file():
        _le_script(path.read_bytes()[:200_000].decode(errors="replace"), path, cwd, shell)


def _nascidos():
    """Script que o comando cria ou muda antes de rodar: vale o texto do heredoc; sem o texto à vista, tem de existir antes."""
    escritos, scripts = _livre.get("escritos", {}), _livre.get("scripts", [])
    novos = [(raw, path, cwd, shell, escritos[d]) for raw, path, cwd, shell in scripts for d in (path, *path.parents) if d in escritos]
    achados = {raw for raw, path, *_ in scripts if path.is_file()} | {raw for raw, *_ in novos}  # com cd, só existe numa das pastas possíveis
    for raw, path, *_ in scripts:
        if raw not in achados:
            raise Barred(f"não achei o script {path.name} na pasta em que o comando roda. Se ele nasce neste mesmo comando, crie num comando e rode em outro")
    for _, path, cwd, shell, texto in novos:
        if texto is None:
            raise Barred(f"não consigo ler o script {path.name} antes de rodar: ele nasce ou muda neste mesmo comando. Crie num comando e rode em outro")
        _le_script(texto, path, cwd, shell)


def _le_script(text, path, cwd, shell):
    if RUN_BAD.search(path.name):
        raise Barred(f"o script {path.name} publica ou faz deploy")
    if shell or path.suffix in {".sh", ".bash", ".zsh"} or re.match(r"#!.*sh\b", text) or not text.startswith("#!") and "\0" not in text:  # texto sem #! roda como shell
        for line in text.splitlines():
            words = re.sub(r"['\"\\]", "", line.strip())
            if not words.startswith("#") and re.search(r"\bgit\b.*\bpush\b|\bgh\s+(pr|release|api)\b|\brm\s+-\w*r|\bdeploy\b|\bssh\b|\bsudo\b", words):
                raise Barred(f"o script {path.name} dá push, apaga, faz deploy ou acessa outra máquina")
        _segue(text, f"o script {path.name}", Path(cwd), {path}, path.parent)


def _fica(prog, sub, resto):
    """Este comando, dentro de um script, não sai desta máquina."""
    if not sub:
        return prog not in SO_COM_O_NOME
    if sub in {"--version", "--help", "version"}:
        return True
    if "--remote" in resto:
        return False
    if f"{prog} {sub}" in LOCAIS_SCRIPT or (prog, sub) == ("wrangler", "pages") and resto.split()[:1] == ["dev"]:
        return True
    if prog in {"wrangler", "eas", "eas-cli"}:
        return "--local" in resto.split()
    if prog == "rsync":  # de pasta para pasta; com variável não dá para saber
        return not re.search(r"[:$`]", sub + resto)
    return prog == "aws" and bool(re.search(r"--endpoint(?:-url)?[= ]['\"]?https?://(?:localhost|127\.0\.0\.1)(?=[:/\s'\"]|$)", sub + resto))


def _segue(texto, onde, pasta, vistos, junto=None):
    """O texto de um script, e o dos outros scripts que ele chama (.sh, ou x do package.json). junto: a pasta do próprio script."""
    texto = re.sub(r"['\"\\]", "", re.sub(r"(?m)^\s*#.*$", "", texto.replace("\\\n", " ")))
    for linha in texto.splitlines():
        _por_dentro(linha, onde)
    texto = re.sub(r"[^\s;&|()]{1000,}", " ", re.sub(r"\$\([^()]*\)", "$x", texto))  # sem os blocos em base64
    pastas = dict.fromkeys(d for d in (pasta, junto or pasta))
    for entra in re.findall(r"(?:^|[\s;&|()])(?:cd|pushd)[ \t]+([^\s;&|()<>]+)", texto):  # cd web && npm run x: vale em qualquer uma das pastas citadas
        entra = re.sub(r"^\$\{?\w+\}?/", "", entra)
        pastas.update(dict.fromkeys(d / entra for d in list(pastas)[:20] if (d / entra).is_dir()))
    for chamado, solto in re.findall(r"(?:^|[\s;&|()])(?:(?:ba|z|da|k)?sh|source|\.)[ \t]+(?:[-+]\w*[oO][ \t]+\w+[ \t]+|[-+]\w+[ \t]+)*([^\s;&|()<>]+)|([^\s;&|()<>=]+\.(?:sh|bash|zsh)\b|\./[\w./-]+)", texto):
        nome = re.sub(r"^\$\{?\w+\}?/", "", chamado or solto)  # $(dirname $0)/b.sh, $DIR/b.sh
        for path in {Path(os.path.realpath(p)) for d in pastas for p in (d / nome, d / nome.lstrip("/"))}:
            if path in vistos or len(vistos) > 60 or str(path) in TESTS or str(path).startswith(SYSTEM) or "node_modules" in path.parts or not path.is_file():
                continue
            vistos.add(path)
            corpo = path.read_bytes()[:200_000].decode(errors="replace")
            if chamado or path.suffix in {".sh", ".bash", ".zsh"} or re.match(r"#!.*sh\b", corpo):
                _segue(corpo, f"o script {path.name}", pasta, vistos, path.parent)
    for args in re.findall(r"\b(?:npm|pnpm|yarn|bun|npm-run-all|run-s|run-p)[ \t]+([^;&|()\n]+)", texto):
        for d in pastas:
            _npm_run(args.split(), str(d), vistos)


def _por_dentro(texto, onde):
    """O que o script roda tem a mesma regra do comando. O git, só na sessão assumida: na outra o push já está desligado por fora (missao.ambiente)."""
    if PUBLICA.search(texto) or any(not _fica(*x) for x in SAI.findall(texto)):
        raise Barred(f"{onde} publica ou mexe fora desta máquina")
    if not _livre.get("assumida"):
        return
    if re.search(r"\bgit\b[^;&|]*\bpush\b|\bgh\s+(pr|release|api)\b|\bdeploy\b|\bnpm publish\b|\bgh-pages\b", texto):
        raise Barred(f"{onde} dá push, publica ou faz deploy")
    if re.search(rf"\bgit\s+(?:-\S+\s+)*(?:{'|'.join(sorted(GIT_PERDE))}|checkout|stash)\b", texto):
        raise Barred(f"{onde} pode jogar fora mudança sem commit do usuário")
    if re.search(r"\bgit\b[^;&|]*\bcommit\b", texto):
        _licenca("commit", "git commit", "o commit nesta pasta precisa da licença do usuário")


def _npm_run(rest, cwd, vistos=None):
    """npm run x, yarn x: lê o x no package.json, com o pre, o post e os outros scripts que ele chama. A pasta pode vir por opção
    (--prefix, -C, --cwd), e com workspace ou filtro vale o x de qualquer pacote."""
    pasta, todos, valores = _real(".", cwd), False, set()
    for k, a in enumerate(rest):
        nome, _, valor = a.partition("=")
        if not valor and nome in {"--prefix", "-C", "--cwd", "--dir", "-w", "--workspace", "--filter", "-F", "workspace"}:
            valores.add(k + 1)  # o nome da pasta ou do pacote não é o do script
        if nome in {"--prefix", "-C", "--cwd", "--dir"}:
            pasta = _real(valor or (rest[k + 1] if k + 1 < len(rest) else "."), str(pasta))
        todos = todos or nome in {"-w", "--workspace", "--workspaces", "-ws", "--filter", "-F", "-r", "--recursive", "workspace", "workspaces"}
    raiz = next((d for d in (pasta, *pasta.parents) if (d / "package.json").is_file()), None)
    if not raiz:
        return
    pastas = [raiz]
    if todos:
        pastas = [d for d in (raiz, *raiz.parents) if (d / "package.json").is_file()]
        pastas += [p.parent for g in ("*/package.json", "*/*/package.json") for p in pastas[-1].glob(g) if "node_modules" not in p.parts][:200]
    for d in dict.fromkeys(pastas):
        _scripts([a for k, a in enumerate(rest) if k not in valores], d, set() if vistos is None else vistos)


def _scripts(rest, pasta, vistos):
    try:
        scripts = json.loads((pasta / "package.json").read_text())["scripts"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    if not isinstance(scripts, dict):
        return
    faltam = [n for n in scripts if any(n == a or ("*" in a and fnmatch.fnmatch(n, a)) for a in rest)]
    while faltam:
        nome = faltam.pop()
        if (pasta, nome) in vistos:
            continue
        vistos.add((pasta, nome))
        corpo = str(scripts[nome])
        _segue(corpo, f"o script {nome} do package.json", pasta, vistos)
        faltam += [n for n in scripts if n in {"pre" + nome, "post" + nome}]


def _branch(cwd):
    """(a branch desta pasta, se ela está no meio de um rebase). Lido do disco: a trava não roda o git."""
    aqui = _real(cwd, "/")
    pasta = next((d for d in (aqui, *aqui.parents) if (d / ".git").exists()), None)
    try:
        git = pasta / ".git"
        if git.is_file():  # worktree
            git = pasta / git.read_text().removeprefix("gitdir:").strip()
        meio = next((d for d in ("rebase-merge", "rebase-apply") if (git / d).is_dir()), "")
        ref = (git / meio / "head-name" if meio else git / "HEAD").read_text().strip()
    except (OSError, TypeError):
        return "", False
    return ref.removeprefix("ref: ").removeprefix("refs/heads/") if "refs/heads/" in ref else "", bool(meio)


def _do_fechamento(sub, args, cwd):
    """O que a sua aprovação do plano liberou no git: commit na branch da missão e, no passo do rebase, só o rebase com a raiz desta pasta."""
    branch, meio = _branch(cwd)
    if not branch or branch != _livre.get("commit"):
        return False
    if sub == "commit":
        opcoes = args[:args.index("--")] if "--" in args else args
        escondida = any(re.search(r"[$`]", a) and not re.fullmatch(r"-[a-zA-Z]*[mF]|--message|--file", antes) for antes, a in zip(["", *opcoes], opcoes))  # X=--amend; git commit $X
        return not escondida and not any(a.startswith("--am") for a in args)  # --amend, também abreviado
    raiz = next((r for p, r in (_livre.get("rebase") or {}).items() if _real(cwd, "/").is_relative_to(_real(p, "/"))), "")
    if sub == "rebase" and raiz:
        return [a for a in _sem_sobra(args) if a not in {"-q", "--quiet"}] in ([raiz], ["--continue"], ["--abort"], ["--show-current-patch"])
    if sub == "checkout" and raiz and meio:  # um lado inteiro do conflito
        return args[:1] in (["--ours"], ["--theirs"]) and len(args) > 1 and not any(a.startswith("-") and a != "--" for a in args[1:])
    return False


def _git(rest, cwd, root):
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        if rest[i] == "-C" and i + 1 < len(rest) and not re.search(r"[$`{]", rest[i + 1]):
            cwd = os.path.join(cwd, os.path.expanduser(rest[i + 1]))
            i += 1
        elif rest[i] not in {"--no-pager", "-P", "--no-optional-locks", "--version"}:
            raise Barred(f"git {rest[i]} não roda na missão")
        i += 1
    sub, args = (rest[i] if i < len(rest) else "status"), rest[i + 1:]
    if sub not in GIT:
        raise Barred(f"git {sub} fica com o usuário")
    if sub not in GIT_LOOK and not _na(_real(cwd, "/"), root):
        raise Barred("git em outra pasta só para ler")
    if _livre.get("assumida") and not _do_fechamento(sub, args, cwd):
        if sub in GIT_PERDE or (sub == "restore" and (not {"--staged", "-S"} & set(args) or {"-W", "--worktree"} & set(args))) or sub == "checkout":
            raise Barred(f"git {sub} pode jogar fora mudança sem commit do usuário")
        if sub in {"rm", "mv"} and any(re.match(r"-[a-zA-Z]*[rf]|--force", a) for a in args):
            raise Barred(f"git {sub} -r ou -f fica com o usuário")
        if sub == "commit" and any(a.startswith("--am") for a in args):
            raise Barred("refazer um commit que pode ser do usuário")
        if sub == "commit":
            _licenca("commit", "git commit", "o commit nesta pasta precisa da licença do usuário")
    if sub in GIT_READ_ONLY and (args or sub == "worktree") and (args[:1] or [""])[0] not in GIT_READ_ONLY[sub]:
        raise Barred(f"git {sub} só para ler")
    if sub == "branch" and any(re.match(r"-[a-zA-Z]*[dDmMfcC]|--(delete|move|force|copy|edit)", a) for a in args):
        raise Barred("apagar ou mover branch")
    if sub in {"checkout", "switch"} and any(a in {"-B", "-C", "--force-create"} for a in args):
        raise Barred("refazer uma branch que já existe")
    if sub == "rebase" and any(a.startswith(("-x", "--exec", "--update-refs")) for a in args):
        raise Barred("rebase que roda comandos ou mexe em outra branch")
    if sub == "fetch" and any(":" in a for a in args):
        raise Barred("fetch que mexe em outra branch")
    if any(a.startswith(("--output", "--upload-pack", "--receive-pack", "--ext-diff", "--open-files-in-pager", "-O")) for a in args):
        raise Barred("git que escreve ou roda fora da missão")


def _http(rest, cwd, root):
    """Ler é livre; mandar dados, só para servidor local."""
    text = " ".join(rest)
    sends = re.search(r"(?:^| )(-[a-zA-Z]*[dFT]\S*|--data\S*|--json|--form\S*|--upload-file\S*|--post-\S+|--body\S*|"
                      r"(?:-[a-zA-Z]*X ?|--request[ =]|--method[ =])(?!GET\b|HEAD\b)\S+|-K\S*|--config\S*)", text)
    urls = [a for a in rest if re.match(r"\w+://|localhost|127\.|[\w-]+(\.[\w-]+)+(?:[:/]|$)", a)]
    if sends and not (urls and all(re.match(r"(?:https?://)?(?:(?:[\w-]+\.)*localhost|127\.0\.0\.1)(?:[:/]|$)", u) for u in urls)):
        raise Barred("mandar dados para fora")
    for k, a in enumerate(rest[:-1]):
        to = rest[k + 1]
        if re.fullmatch(r"-[a-zA-Z]*[oO]|--output(?:-document)?", a) and to not in {"/dev/null", "-"} and "://" not in to:
            if not _inside(to, cwd, root):
                raise Barred("baixar para fora da pasta da missão")
            _escreve([to], cwd)


def _pede(root, exc, event):
    """Guarda o pedido de licença para o Jarbas mostrar. Devolve o que a sessão deve fazer enquanto isso."""
    if exc.tipo in _livre.get("nao", []):
        return "O usuário não liberou isso. Siga sem e conte na entrega."
    motivo = str((event.get("tool_input") or {}).get("description") or "")[:200]
    with open(_dados(root) / "pedidos.jsonl", "a") as f:
        f.write(json.dumps({"tipo": exc.tipo, "o_que": exc.o_que[:300], "motivo": motivo}, ensure_ascii=False) + "\n")
    return "A licença já foi pedida. Siga com o resto; quando ele responder, você recebe uma mensagem. Se nada mais puder andar, termine o turno dizendo isso."


def check(event, root):
    """O motivo para barrar, ou ""."""
    exc = _check(event, Path(os.path.realpath(root)))
    return str(exc) if exc else ""


def _check(event, root, dados=None):
    _livre.clear()
    _livre.update(dir=str(dados or root.parent))
    try:
        _livre.update(json.loads((_dados(root) / "licencas.json").read_text()), dir=str(dados or root.parent))
    except (OSError, ValueError):
        pass  # sem o arquivo, nada foi liberado
    if dados:
        _livre["assumida"] = True
    tool, inp = str(event.get("tool_name") or ""), event.get("tool_input") or {}
    cwd = event.get("cwd") or str(root)
    try:
        if tool in {"Bash", "Monitor"}:
            if DOC in (cmd := str(inp.get("command") or "")):
                raise Barred("caractere que não consigo ler")
            command(cmd, [cwd], root)
            if _livre.get("crase") and (re.search(r"(?<!\\)\$\{(?!\w+\})", cmd) or not all(map(SO_TEXTO.match, _livre.get("rodam", [])))):  # ${(e)x} também roda
                raise Barred("crase junto de quem pode rodar o texto")
            _nascidos()
        elif tool in WRITERS:
            if not _inside(str(inp.get(WRITERS[tool]) or ""), cwd, root):
                raise Barred("escrever fora da pasta da missão")
        elif tool == "Read":
            if str(_real(str(inp.get("file_path") or ""), cwd)).endswith(("/.jarbas/.env", "/.jarbas/browser-token", "/.jarbas/vapid.json")):
                raise Barred("ler as senhas do Jarbas")
        elif tool.startswith("mcp__"):
            name = tool.split("__")[-1]
            if not ((_livre.get("assumida") and NAVEGADOR_JARBAS.match(tool)) or (tool == "mcp__plugin_jarbas_browser__" + name and name in NAVEGADOR) or tool.endswith("jarbas_artifacts__artifact_publish") or (MCP_READ.search(name) and not MCP_WRITE.search(name))):
                raise Barred(f"{name} pode mudar algo fora da missão")
        elif tool in {"AskUserQuestion", "EnterPlanMode", "ExitPlanMode"}:  # diálogo trava a sessão à espera de alguém no terminal
            raise Barred("não abra diálogo; se a dúvida for essencial, termine o turno com ela escrita no texto")
        elif tool not in TOOLS and not (_livre.get("assumida") and tool in ASSUMIDA_TOOLS):
            raise Barred(f"{tool or 'ferramenta sem nome'} não faz parte da missão")
        for uid in set(_livre.get("gastar", [])):  # só agora, com o comando inteiro aceito
            try:  # vale uma vez, mesmo com dois comandos ao mesmo tempo
                os.close(os.open(_livre["dir"] + "/usada-" + uid, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                raise Barred("essa licença valia só uma vez e já foi usada") from None
    except Barred as exc:
        return exc
    return None


def main():
    try:
        event, root = json.load(sys.stdin), Path(os.path.realpath(sys.argv[1]))
        dados = Path(sys.argv[2]) if len(sys.argv) > 3 else None
        if dados:
            if event.get("session_id") != sys.argv[3] or not dados.is_dir() or (dados / "solta").exists():
                return 0  # outra sessão na mesma pasta, ou a missão acabou
        why = _check(event, root, dados)
        depois = ""
        if why:
            depois = _pede(root, why, event) if why.tipo else ("Se for essencial para o resultado, siga com o resto e diga no fim "
                                                              "do turno o que ficou de fora e por quê.")
    except Exception as exc:  # noqa: BLE001 — na dúvida, barra
        print(f"Trava da missão com erro ({exc}): nada passa.", file=sys.stderr)
        return 2
    if why:
        if dados and dados.is_dir():
            (dados / "viva").touch()  # o Jarbas confere, antes de começar, que a trava barrou de verdade nesta sessão
        reason = f"Trava da missão: {why}. Não tente contornar. {depois}"
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}, ensure_ascii=False))
    return 0


def _demorou(*_):
    raise TimeoutError("demorou para ler os scripts")


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, _demorou)  # antes do tempo do hook: estourado ele, o comando rodaria sem ser lido
    signal.alarm(12)
    sys.exit(main())
