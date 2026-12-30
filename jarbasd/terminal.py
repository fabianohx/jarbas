"""O terminal de cada sessão: achar (Rex pelo PID em primeiro plano, tmux pelo tty), ler a tela e digitar."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[()][A-Za-z0-9]|\x1b[=>]")
DIM = re.compile(r"\x1b\[2m.*?(\x1b\[0m|\x1b\[22m|$)")

# o Rex só entra no PATH de quem abre um terminal dele: subido pelo launchd, o Jarbas não achava nenhuma sessão do Rex
REX_DIR = Path.home() / "Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS"


def rex_on_path():
    if not shutil.which("rex") and (REX_DIR / "rex").exists():
        os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + str(REX_DIR)


rex_on_path()


def _run(args, timeout=10):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def find(pid):
    """("rex", bloco) ou ("tmux", pane) do terminal cujo programa em primeiro plano é esse PID; None se não achar."""
    try:
        blocks = json.loads(_run(["rex", "block", "ls", "--json"]).stdout or "{}").get("blocks", [])
    except (ValueError, OSError, subprocess.SubprocessError):
        blocks = []
    for b in blocks:
        try:
            proc = json.loads(_run(["rex", "block", "call", "process", "--block", b["block_id"]]).stdout or "{}")
        except (ValueError, subprocess.SubprocessError):
            continue
        if (proc.get("foreground") or {}).get("pid") == pid:
            return ("rex", b["block_id"])
    tty = _run(["ps", "-o", "tty=", "-p", str(pid)]).stdout.strip()
    if tty and tty != "??":
        # painel morto guarda o tty antigo, e o macOS reusa o número: casaria com a sessão errada
        panes = _run(["tmux", "list-panes", "-a", "-F", "#{pane_id} #{pane_dead} #{pane_tty}"]).stdout.splitlines()
        for line in panes:
            pane_id, dead, pane_tty = (line.split(" ", 2) + ["", ""])[:3]
            if dead == "0" and pane_tty == f"/dev/{tty}":
                return ("tmux", pane_id)
    return None


def foreground_pid(target):
    kind, ref = target
    if kind == "rex":
        proc = json.loads(_run(["rex", "block", "call", "process", "--block", ref]).stdout or "{}")
        return (proc.get("foreground") or {}).get("pid")
    dead, _, tty = _run(["tmux", "display-message", "-p", "-t", ref, "#{pane_dead} #{pane_tty}"]).stdout.strip().partition(" ")
    if dead != "0":  # morto ou sumiu: o tty pode ser de outra sessão agora
        return None
    # o processo em primeiro plano do tty: o grupo que controla o terminal
    out = _run(["ps", "-t", tty.replace("/dev/", ""), "-o", "pid=,stat=,comm="]).stdout.splitlines()
    fg = [l.split() for l in out if "+" in (l.split()[1:2] or [""])[0]]
    claude = [int(p[0]) for p in fg if p and p[-1].endswith("claude")]
    return claude[0] if claude else (int(fg[-1][0]) if fg else None)


def screen(target):
    """A tela com as sequências de estilo (precisamos do cinza para separar o texto de exemplo de um rascunho)."""
    kind, ref = target
    if kind == "rex":
        return _run(["rex", "capture", "-b", ref, "--format=vt"]).stdout
    return _run(["tmux", "capture-pane", "-p", "-e", "-t", ref]).stdout


CUF = re.compile(r"\x1b\[(\d*)C")  # cursor para a frente: o Rex escreve espaços assim


def plain(line):
    line = CUF.sub(lambda m: " " * int(m.group(1) or 1), line)
    return ANSI.sub("", line).replace("\xa0", " ").rstrip("\r")


ROLOU = re.compile(r"─+ ↑ \d+ more ")  # na borda de cima: a caixa só cresce até onde cabe na tela, e o começo do texto sai por cima


def input_box(vt):
    """O conteúdo da caixa de digitação do Claude Code: "" se vazia, o texto se houver rascunho, None se não houver caixa.
    Texto maior que a caixa: só o fim dele está na tela, e vem com "…" na frente."""
    lines = vt.split("\n")
    start, rolou = None, None
    for i in range(len(lines) - 1, 0, -1):
        borda = plain(lines[i - 1]).strip()
        rolou = ROLOU.match(borda)
        if rolou or borda.startswith("─") and plain(lines[i]).startswith("❯"):
            start = i
            break
    if start is None:
        return None
    content = []
    for line in lines[start:]:
        p = plain(line)
        if p.strip().startswith("─"):
            break
        content.append(plain(DIM.sub("", line)))
    if content:
        content[0] = "…" + content[0].lstrip() if rolou else content[0].lstrip()[1:]  # tira o ❯
    return "\n".join(content).strip()


def type_text(target, text):
    kind, ref = target
    if kind == "rex":
        _run(["rex", "send", "-b", ref, "--", text])
    else:
        _run(["tmux", "send-keys", "-t", ref, "-l", "--", text])


KEYS = {"enter": ("enter", "Enter"), "down": ("down", "Down"), "up": ("up", "Up"), "esc": ("escape", "Escape"),
        "left": ("left", "Left"), "right": ("right", "Right"), "tab": ("tab", "Tab"), "btab": ("shift+tab", "BTab"),
        "backspace": ("backspace", "BSpace"), "ctrl-c": ("ctrl+c", "C-c")}


def press(target, key):
    kind, ref = target
    rex_key, tmux_key = KEYS[key]
    if kind == "rex":
        _run(["rex", "send-key", "-b", ref, rex_key])
    else:
        _run(["tmux", "send-keys", "-t", ref, tmux_key])


API_WAIT = re.compile(r"Waiting for API response[^\n]*?will retry in ([0-9hms ]+?)\s*(?:·|$)", re.M)


def api_wait(vt):
    """O Claude Code está esperando a API e vai tentar de novo sozinho: devolve "2m 7s"; senão None."""
    m = API_WAIT.search("\n".join(plain(l) for l in (vt or "").split("\n")))
    return m.group(1).strip() if m else None
