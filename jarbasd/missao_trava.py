"""A trava da missão: hook PreToolUse da sessão do modo Autônomo. Roda sozinho: python3 missao_trava.py <pasta da missão>.

Barra push, merge, deploy, publicar, apagar ou escrever fora da pasta e mexer em outras sessões. Ferramenta, comando do git
ou caminho que ele não reconhece também não passa; erro dele barra. O texto do comando é aberto em partes (&&, ;, |, $(...),
bash -c, script da pasta), porque `git -C . push` e `bash -c 'git push'` são o mesmo push.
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
         "TaskOutput", "TaskStop", "BashOutput", "KillShell", "WebSearch", "WebFetch", "ToolSearch", "LSP", "StructuredOutput"}
WRITERS = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
MCP_READ = re.compile(r"(?:^|_)(get|list|read|search|query|find|view|snapshot|screenshot|page_text|tabs|console|network|wait|scroll|open|navigate|close)(?:_|$)")
MCP_WRITE = re.compile(r"(?:^|_)(create|update|delete|add|set|send|push|merge|deploy|publish|share|write|remove|move|import|mark|bulk|archive|resolve|reply)(?:_|$)")
GIT = {"status", "diff", "log", "show", "add", "commit", "restore", "checkout", "switch", "branch", "rev-parse", "rev-list", "ls-files",
       "ls-tree", "blame", "grep", "fetch", "rebase", "cherry-pick", "revert", "reset", "rm", "mv", "clean", "merge-base", "describe",
       "shortlog", "cat-file", "name-rev", "check-ignore", "apply", "worktree", "config", "remote", "reflog"}
GIT_LOOK = {"status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "grep", "merge-base", "cat-file"}
GIT_READ_ONLY = {"worktree": {"list"}, "remote": {"-v", "show", "get-url"}, "config": {"--get", "--list", "-l", "--get-all", "get", "list"},
                 "reflog": {"show"}}
FORBIDDEN = {"sudo", "su", "doas", "ssh", "scp", "sftp", "rsync", "kubectl", "helm", "terraform", "pulumi", "ansible-playbook", "vercel",
             "netlify", "wrangler", "firebase", "fly", "flyctl", "heroku", "aws", "gcloud", "az", "launchctl", "crontab", "at", "tmux",
             "rex", "kill", "pkill", "killall", "osascript", "security", "defaults", "claude", "cc", "mail", "sendmail", "dd", "eval",
             "source", ".", "shred", "alias", "hub", "glab", "trap", "watch", "parallel", "script", "expect", "nc", "socat", "portless"}
KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{"}
WRAPPERS = {"command", "builtin", "exec", "nohup", "time", "nice", "env", "xargs", "timeout", "gtimeout", "stdbuf", "caffeinate"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
SCRIPTERS = re.compile(r"^(python[\d.]*|node|deno|bun|perl|ruby|php)$")
SCRIPT_BAD = re.compile(r"rmtree|unlink|\bremove\(|rmdir|rmSync|\brm\(|\bpush\b.*\bgit\b|\bgit\b.*\bpush\b|subprocess|os\.system|popen|"
                        r"child_process|exec\(|shutil\.move", re.I | re.S)
RUN_BAD = re.compile(r"deploy|publish|release|\bprod", re.I)
ASSIGN = re.compile(r"^[A-Za-z_]\w*\+?=")
ENV_BAD = re.compile(r"^(GIT_|PATH\b|GH_|HOME\b|LD_|DYLD_|BASH_ENV\b|ENV\b)")
SYSTEM = tuple(os.path.realpath(os.path.expanduser(p)) + "/" for p in ("/bin", "/usr/bin", "/usr/local/bin", "/opt/homebrew", "~/.nvm", "/Library/Frameworks/Python.framework"))
TESTS = os.path.realpath(os.path.expanduser("~/.claude/skills/n-testes-remotos/run.sh"))
HEREDOC = re.compile(r"<<\s*(['\"]?)(\w+)\1(?=[\s;|&<>)]|$)")


class Barred(Exception):
    pass


def _real(raw, cwd):
    return Path(os.path.realpath(os.path.join(cwd, os.path.expanduser(raw))))


def _inside(raw, cwd, root, itself=False):
    """O caminho está na pasta da missão (ou no temporário)? Com variável ou chaves não dá para saber: não está."""
    if not raw or re.search(r"[$`{]", raw):
        return False
    path = _real(raw, cwd)
    if path.is_relative_to(root):
        return itself if path == root else ".git" not in path.parts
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
    for sub in _substitutions(inner):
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
        if re.search(r"//(?:jarbas\.localhost|[\w.-]+\.ts\.net)|(?:127\.0\.0\.1|localhost):\d+/api/|\.jarbas/\.env|\.claude/settings", a):
            raise Barred("mexer no próprio Jarbas ou nas configurações")
    if prog in FORBIDDEN:
        raise Barred(f"{prog} não roda na missão")
    if prog in WRAPPERS:
        if prog == "env" and rest[:1] and rest[0].startswith("-"):
            raise Barred("env com opções")
        known = {"git", "gh", "rm", "rmdir", "mv", "unlink", "cp", "tee", "find", "srv"} | SHELLS | FORBIDDEN | WRAPPERS
        start = next((k for k, a in enumerate(rest) if os.path.basename(a).lower() in known or SCRIPTERS.match(os.path.basename(a).lower())),
                     next((k for k, a in enumerate(rest) if not a.startswith("-") and not re.fullmatch(r"[\d.]+[smhd]?", a)), None))
        for a in rest[:start]:
            if ENV_BAD.match(a):
                raise Barred(f"trocar {a.split('=')[0]} na sessão da missão")
        if start is None:
            return None
        if prog == "xargs" and os.path.basename(rest[start]).lower() in {"rm", "rmdir", "mv", "unlink", "cp", "tee"} | SHELLS:
            raise Barred("xargs que apaga, move ou roda um shell")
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
        if not rest or rest[0] not in {"up", "url", "ls", "logs"}:
            raise Barred("srv só up, url, ls e logs")
        if "--" in rest:
            command(shlex.join(rest[rest.index("--") + 1:]), [cwd], root, depth + 1)
    elif prog in {"docker", "podman"}:
        if not rest or rest[0] not in {"ps", "logs", "images", "inspect"}:
            raise Barred(f"{prog} só para ler")
    elif prog in {"npm", "pnpm", "yarn", "make", "just", "mvn", "gradle", "cargo", "npx", "gem", "twine", "uv", "pip", "pip3"}:
        if RUN_BAD.search(" ".join(rest)) or {"-g", "--global"} & set(rest):
            raise Barred(f"{prog} que publica, faz deploy ou instala fora do projeto")
    elif prog in {"curl", "wget", "http", "https"}:
        _http(rest, cwd, root)
    if SCRIPTERS.match(prog):
        for k, a in enumerate(rest):
            if re.fullmatch(r"-[a-zA-Z]*[ceEpr]|--eval|--print", a) and SCRIPT_BAD.search(" ".join(rest[k + 1:])):
                raise Barred("script que apaga, dá push ou roda outros programas")
        if paths and "/" in paths[0] and _real(paths[0], cwd).is_file() and not _inside(paths[0], cwd, root):
            raise Barred("script de fora da pasta da missão")


def _shell(rest, cwd, root, piped, depth):
    for k, a in enumerate(rest):
        if re.fullmatch(r"-[a-zA-Z]*c", a):
            return command(rest[k + 1] if k + 1 < len(rest) else "", [cwd], root, depth + 1)
    files = [a for a in rest if not a.startswith("-")]
    if files:
        _script(files[0], cwd, root)
    elif piped:
        raise Barred("texto vindo de outro comando direto para o shell")
    return None


def _script(raw, cwd, root):
    """Programa chamado pelo caminho: os do sistema e os testes remotos rodam; o da pasta é lido antes; o resto não."""
    path = _real(raw, cwd)
    if str(path) == TESTS or str(path).startswith(SYSTEM):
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


def check(event, root):
    """O motivo para barrar, ou ""."""
    root = Path(os.path.realpath(root))
    tool, inp = str(event.get("tool_name") or ""), event.get("tool_input") or {}
    cwd = event.get("cwd") or str(root)
    try:
        if tool in {"Bash", "Monitor"}:
            command(str(inp.get("command") or ""), [cwd], root)
        elif tool in WRITERS:
            if not _inside(str(inp.get(WRITERS[tool]) or ""), cwd, root):
                raise Barred("escrever fora da pasta da missão")
        elif tool == "Read":
            if str(_real(str(inp.get("file_path") or ""), cwd)).endswith("/.jarbas/.env"):
                raise Barred("ler as senhas do Jarbas")
        elif tool.startswith("mcp__"):
            name = tool.split("__")[-1]
            if not (tool.endswith("jarbas_artifacts__artifact_publish") or (MCP_READ.search(name) and not MCP_WRITE.search(name))):
                raise Barred(f"{name} pode mudar algo fora da missão")
        elif tool in {"AskUserQuestion", "EnterPlanMode", "ExitPlanMode"}:  # diálogo trava a sessão à espera de alguém no terminal
            raise Barred("não abra diálogo; se a dúvida for essencial, termine o turno com ela escrita no texto")
        elif tool not in TOOLS:
            raise Barred(f"{tool or 'ferramenta sem nome'} não faz parte da missão")
    except Barred as exc:
        return str(exc)
    return ""


def main():
    try:
        why = check(json.load(sys.stdin), sys.argv[1])
    except Exception as exc:  # noqa: BLE001 — na dúvida, barra
        print(f"Trava da missão com erro ({exc}): nada passa.", file=sys.stderr)
        return 2
    if why:
        reason = (f"Trava da missão: {why}. Não tente contornar. Se for essencial para o resultado, siga com o resto e diga no fim "
                  "do turno o que ficou de fora e por quê.")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
