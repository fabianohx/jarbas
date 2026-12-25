"""A trava da missão: hook PreToolUse da sessão do modo Autônomo. Roda sozinho: python3 missao_trava.py <pasta da missão>.

Barra push, merge, deploy, publicar, apagar ou escrever fora da pasta e mexer em outras sessões. Ferramenta, comando do git
ou caminho que ele não reconhece também não passa; erro dele barra. O texto do comando é aberto em partes (&&, ;, |, $(...),
bash -c, script da pasta), porque `git -C . push` e `bash -c 'git push'` são o mesmo push.
Algumas coisas barradas você pode liberar (LICENCAS): o pedido fica em pedidos.jsonl, ao lado da pasta, e o Jarbas mostra na missão.
Não vê o que um programa faz por dentro (um script node, por exemplo): por isso a sessão também abre com o push do git
apontando para um endereço inválido (missao.ambiente).
"""
import json
import os
import re
import shlex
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
DEPLOY = {"vercel", "netlify", "wrangler", "firebase", "serverless", "sls", "cdk", "railway", "@railway/cli", "eas", "eas-cli", "aws-cdk", "firebase-tools", "surge", "fly", "flyctl", "heroku", "twine"}
BUILDERS = {"npm", "pnpm", "yarn", "make", "just", "mvn", "mvnw", "gradle", "gradlew", "ant", "cargo", "npx", "uvx", "bun", "bunx", "turbo", "nx", "ng",
            "gem", "poetry", "fastlane", "supabase", "uv", "pip", "pip3"}
ASSIGN = re.compile(r"^[A-Za-z_]\w*\+?=")
ENV_BAD = re.compile(r"^(GIT_|PATH\b|GH_|HOME\b|LD_|DYLD_|BASH_ENV\b|ENV\b)")
SYSTEM = tuple(os.path.realpath(os.path.expanduser(p)) + "/" for p in ("/bin", "/usr/bin", "/usr/local/bin", "/opt/homebrew", "~/.nvm", "/Library/Frameworks/Python.framework"))
TESTS = {os.path.realpath(os.path.expanduser(p)) for p in ("~/.claude/skills/n-testes-remotos/run.sh", "~/Developer/tools/design-slop-cop/check.js")}  # as checagens do usuário: só leem
HEREDOC = re.compile(r"<<\s*(['\"]?)(\w+)\1(?=[\s;|&<>)]|$)")


# o que dá para liberar; push, merge, deploy, apagar fora da pasta e senhas não entram aqui de propósito
LICENCAS = ("srv", "npm", "docker")
PACOTE = re.compile(r"(?:@[\w.-]+/)?[\w][\w.-]*(?:@[\w.^~-]+)?")
# mexer na página: quem confere se a aba é do servidor da missão é o Jarbas (server._browser)
NAVEGADOR = {"browser_" + n for n in ("click", "type", "key", "keys", "hover", "drag", "form_input", "scroll_to", "history", "resize", "batch")}
_livre = {}  # as licenças que valem nesta checagem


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
    if path.is_relative_to(root):
        return itself if path == root else ".git" not in path.parts
    if path != (art := root.parent / "artefato") and path.is_relative_to(art):  # o mockup que aparece na prévia
        return True
    temps = [Path(os.path.realpath(p)) for p in (tempfile.gettempdir(), "/tmp")]
    return any(path != t and path.is_relative_to(t) for t in temps)


def _substitutions(text):
    """O que roda dentro de $(...), <(...) e crases."""
    out = re.findall(r"`([^`]*)`", text)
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


def _without_heredoc(text, cwds, root, depth):
    """Tira o corpo do heredoc, que é texto. O que não der para ler com certeza é barrado."""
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
    for sub in [] if m.group(1) else _substitutions(inner):  # com o marcador entre aspas o shell não troca nada no corpo
        command(sub, cwds, root, depth + 1)
    if re.search(r"(?:^|[\s|;&/])(?:sh|bash|zsh|dash|ksh|fish)\b", line):
        command(inner, cwds, root, depth + 1)
    elif re.search(r"\b(python[\d.]*|node|perl|ruby|php|deno|bun)\b", line) and SCRIPT_BAD.search(inner):
        raise Barred("script que apaga, dá push ou roda outros programas")
    return text[:m.start()] + " " + text[m.end():line_end] + "\n" + text[line_end + 1 + body.end():]


def command(text, cwds, root, depth=0):
    """Levanta Barred se alguma parte do comando não pode rodar. cwds: as pastas em que ela pode estar (um cd pode falhar)."""
    if depth > 5:
        raise Barred("comando aninhado demais")
    text = text.replace("\\\n", " ")
    if "<<" in text:
        text = _without_heredoc(text, cwds, root, depth)
    for sub in _substitutions(text):
        command(sub, cwds, root, depth + 1)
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


def _redirects(seg, cwd, root):
    """Os argumentos sem os redirecionamentos; escrever só na pasta da missão."""
    args, i = [], 0
    while i < len(seg):
        t = seg[i]
        if t and set(t) <= set("<>&") and set(t) & set("<>"):
            to = seg[i + 1] if i + 1 < len(seg) else ""
            if ">" in t and to not in {"/dev/null", "/dev/stderr", "/dev/stdout"} and not re.fullmatch(r"\d|-", to) and not _inside(to, cwd, root):
                raise Barred(f"escrever fora da pasta da missão ({to})")
            i += 2
            continue
        args.append(t)
        i += 1
    return args


def _segment(seg, cwd, root, piped, depth):
    """Uma parte simples do comando. Devolve a pasta nova, se for um cd."""
    args = _redirects(seg, cwd, root)
    while args and (ASSIGN.match(args[0]) or args[0] in KEYWORDS):
        if ENV_BAD.match(args[0]):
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
            if ENV_BAD.match(a):
                raise Barred(f"trocar {a.split('=')[0]} na sessão da missão")
        if start is None:
            return None
        if prog == "xargs" and os.path.basename(rest[start]).lower() in {"rm", "rmdir", "mv", "unlink", "cp", "tee"} | SHELLS:
            raise Barred("xargs que apaga, move ou roda um shell")
        livre = next((k for k, a in enumerate(rest) if not a.startswith("-") and a != "{}" and not ASSIGN.match(a) and not re.fullmatch(r"[\d.]+[smhd]?", a)), start)
        if livre < start:  # o primeiro nome solto também pode ser o programa: timeout 60 docker compose run web yarn test
            _segment(rest[livre:], cwd, root, piped, depth)
        return _segment(rest[start:], cwd, root, piped, depth)
    if prog in {"export", "declare", "typeset", "readonly", "unset", "local"} and any(ENV_BAD.match(a) for a in rest):
        raise Barred("trocar o ambiente da sessão da missão")
    if prog in {"cd", "pushd"}:
        to = next((a for a in rest if not a.startswith("-")), "~")
        if re.search(r"[$`{*?]", to):
            raise Barred("cd para uma pasta em variável")
        return os.path.join(cwd, os.path.expanduser(to))
    if prog in SHELLS:
        return _shell(rest, cwd, root, piped, depth)
    _program(prog, rest, cwd, root, depth)
    if "/" in args[0]:
        _script(args[0], cwd, root)
    return None


def _program(prog, rest, cwd, root, depth):
    if prog in {"srv", "docker", "npm", "pnpm"}:
        rest = [a for a in rest if a not in {"1", "2"}]  # sobra de 2>&1
    paths = [a for a in rest if not a.startswith("-")]
    if prog == "git":
        _git(rest, cwd, root)
    elif prog == "gh":
        if len(rest) < 2 or rest[1] not in {"view", "list", "diff", "checks", "status"}:
            raise Barred("gh só para ler")
    elif prog in {"rm", "rmdir", "unlink", "mv", "truncate", "trash"}:
        if not paths or not all(_inside(p, cwd, root) for p in paths):
            raise Barred("apagar ou mover fora da pasta da missão")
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
        if rest in (["restart"], ["down"]) and _real(cwd, "/").is_relative_to(root):
            _licenca("srv", "srv " + rest[0], "reiniciar ou derrubar o servidor precisa da licença do usuário")
        elif not rest or rest[0] not in {"up", "url", "ls", "logs"}:
            raise Barred("srv só up, url, ls e logs; restart e down, com licença, só do servidor desta pasta: sem nome e de dentro dela")
        if "--" in rest:
            command(shlex.join(rest[rest.index("--") + 1:]), [cwd], root, depth + 1)
    elif prog in {"docker", "podman"}:
        if not rest or rest[0] not in {"ps", "logs", "images", "inspect"}:
            liga = (rest[:1] in (["start"], ["stop"], ["restart"]) and len(rest) > 1) or (
                rest[:1] == ["compose"] and rest[1:2] in (["up"], ["start"], ["stop"], ["restart"]) and _real(cwd, "/").is_relative_to(root))
            if not liga or not all(re.fullmatch(r"-d|--build|--wait|[\w][\w.-]*", a) for a in rest[1:]):
                raise Barred(f"{prog} só para ler, ligar, parar e reiniciar")
            _licenca("docker", shlex.join([prog, *rest]), "ligar, parar ou reiniciar contêiner precisa da licença do usuário")
    elif prog in BUILDERS:
        _runner(prog, rest, cwd, root, depth)
        if prog == "supabase" and {"push", "delete", "--linked", "--db-url"} & {a.split("=")[0] for a in rest}:
            raise Barred("supabase que muda o banco de fora")
        pede = [a for a in rest if a not in {"-g", "--global"}]
        if prog in {"npm", "pnpm"} and len(pede) < len(rest) and pede[:1] in (["install"], ["i"], ["add"]) and pede[1:] and all(PACOTE.fullmatch(a) for a in pede[1:]):
            _licenca("npm", shlex.join([prog, *rest]), "instalar pacote global precisa da licença do usuário")
        elif RUN_BAD.search(" ".join(rest)) or {"-g", "--global"} & set(rest):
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
    files = [a for a in rest if not a.startswith("-")]
    if files:
        _script(files[0], cwd, root)
        _program(os.path.basename(files[0]).lower(), rest[rest.index(files[0]) + 1:], cwd, root, depth)  # sh mvnw deploy
    elif piped:
        raise Barred("texto vindo de outro comando direto para o shell")
    return None


def _script(raw, cwd, root):
    """Programa chamado pelo caminho: os do sistema e os testes remotos rodam; o da pasta é lido antes; o resto não."""
    path = _real(raw, cwd)
    if str(path) in TESTS or str(path).startswith(SYSTEM):
        return
    if not _inside(str(path), cwd, root):
        raise Barred("script de fora da pasta da missão")
    if "node_modules" in path.parts or not path.is_file():
        return
    text = path.read_bytes()[:200_000].decode(errors="replace")
    if RUN_BAD.search(path.name):
        raise Barred(f"o script {path.name} publica ou faz deploy")
    if path.suffix in {".sh", ".bash", ".zsh"} or re.match(r"#!.*sh\b", text):
        for line in text.splitlines():
            words = re.sub(r"['\"\\]", "", line.strip())
            if not words.startswith("#") and re.search(r"\bgit\b.*\bpush\b|\bgh\s+(pr|release|api)\b|\brm\s+-\w*r|\bdeploy\b|\bssh\b|\bsudo\b", words):
                raise Barred(f"o script {path.name} dá push, apaga, faz deploy ou acessa outra máquina")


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
    if sub not in GIT_LOOK and not _real(cwd, "/").is_relative_to(root):
        raise Barred("git em outra pasta só para ler")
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
        if a in {"-o", "--output", "-O", "--output-document"} and to not in {"/dev/null", "-"} and "://" not in to and not _inside(to, cwd, root):
            raise Barred("baixar para fora da pasta da missão")


def _pede(root, exc, event):
    """Guarda o pedido de licença para o Jarbas mostrar. Devolve o que a sessão deve fazer enquanto isso."""
    if exc.tipo in _livre.get("nao", []):
        return "O usuário não liberou isso. Siga sem e conte na entrega."
    motivo = str((event.get("tool_input") or {}).get("description") or "")[:200]
    with open(root.parent / "pedidos.jsonl", "a") as f:
        f.write(json.dumps({"tipo": exc.tipo, "o_que": exc.o_que[:300], "motivo": motivo}, ensure_ascii=False) + "\n")
    return "A licença já foi pedida. Siga com o resto; quando ele responder, você recebe uma mensagem. Se nada mais puder andar, termine o turno dizendo isso."


def check(event, root):
    """O motivo para barrar, ou ""."""
    exc = _check(event, Path(os.path.realpath(root)))
    return str(exc) if exc else ""


def _check(event, root):
    _livre.clear()
    try:
        _livre.update(json.loads((root.parent / "licencas.json").read_text()), dir=str(root.parent))
    except (OSError, ValueError):
        pass  # sem o arquivo, nada foi liberado
    tool, inp = str(event.get("tool_name") or ""), event.get("tool_input") or {}
    cwd = event.get("cwd") or str(root)
    try:
        if tool in {"Bash", "Monitor"}:
            command(str(inp.get("command") or ""), [cwd], root)
        elif tool in WRITERS:
            if not _inside(str(inp.get(WRITERS[tool]) or ""), cwd, root):
                raise Barred("escrever fora da pasta da missão")
        elif tool == "Read":
            if str(_real(str(inp.get("file_path") or ""), cwd)).endswith(("/.jarbas/.env", "/.jarbas/browser-token", "/.jarbas/vapid.json")):
                raise Barred("ler as senhas do Jarbas")
        elif tool.startswith("mcp__"):
            name = tool.split("__")[-1]
            if not ((tool == "mcp__plugin_jarbas_browser__" + name and name in NAVEGADOR) or tool.endswith("jarbas_artifacts__artifact_publish") or (MCP_READ.search(name) and not MCP_WRITE.search(name))):
                raise Barred(f"{name} pode mudar algo fora da missão")
        elif tool in {"AskUserQuestion", "EnterPlanMode", "ExitPlanMode"}:  # diálogo trava a sessão à espera de alguém no terminal
            raise Barred("não abra diálogo; se a dúvida for essencial, termine o turno com ela escrita no texto")
        elif tool not in TOOLS:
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
        why = _check(event, root)
        depois = ""
        if why:
            depois = _pede(root, why, event) if why.tipo else ("Se for essencial para o resultado, siga com o resto e diga no fim "
                                                              "do turno o que ficou de fora e por quê.")
    except Exception as exc:  # noqa: BLE001 — na dúvida, barra
        print(f"Trava da missão com erro ({exc}): nada passa.", file=sys.stderr)
        return 2
    if why:
        reason = f"Trava da missão: {why}. Não tente contornar. {depois}"
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
