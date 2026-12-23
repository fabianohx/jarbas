"""Skills do Claude Code que um bot carrega: o texto do SKILL.md entra no prompt dele (o bot roda sem skills próprias).

Só as instaladas em ~/.claude/skills; o nome vem desta lista, nunca vira caminho direto. Skill ensina, não libera ferramenta.
"""
import re
from pathlib import Path

DIR = Path.home() / ".claude" / "skills"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_SKILLS = 5
MAX_SKILL = 12000  # caracteres por skill no prompt
MAX_TOTAL = 30000
_FRONT = re.compile(r"^---\n(.*?)\n---\n?", re.S)


def installed():
    """{nome: caminho do SKILL.md}."""
    out = {}
    try:
        for d in sorted(DIR.iterdir()):
            f = d / "SKILL.md"
            if NAME.match(d.name) and f.is_file():
                out[d.name] = f
    except OSError:
        pass
    return out


def _read(path):
    try:
        raw = path.read_text(errors="replace")
    except OSError:
        return "", ""
    m = _FRONT.match(raw)
    front, body = (m.group(1), raw[m.end():]) if m else ("", raw)
    desc = re.search(r"^description:\s*(.+)$", front, re.M)
    return (desc.group(1).strip().strip("\"'") if desc else ""), body.strip()


def tokens(text):
    return len(text) // 4


def describe():
    """[{nome, descricao, tokens}] das instaladas, para a tela e para sugerir."""
    out = []
    for name, path in installed().items():
        desc, body = _read(path)
        out.append({"nome": name, "descricao": desc[:300], "tokens": tokens(body[:MAX_SKILL])})
    return out


def clean(names):
    """Os nomes que valem: instalados, sem repetir, no máximo MAX_SKILLS. ValueError se vier um que não existe."""
    if not isinstance(names, list):
        raise ValueError("skills")
    have = installed()
    out = []
    for n in names:
        n = str(n or "").strip()
        if n not in have:
            raise ValueError(n)
        if n not in out:
            out.append(n)
    return out[:MAX_SKILLS]


def prompt(names):
    """O texto das skills para o prompt do bot (vazio se nenhuma), com teto por skill e no total."""
    have, parts, total = installed(), [], 0
    for n in names or []:
        if n not in have:
            continue
        body = _read(have[n])[1][:MAX_SKILL]
        if total + len(body) > MAX_TOTAL:
            body = body[:max(0, MAX_TOTAL - total)]
        if not body:
            break
        total += len(body)
        parts.append(f"<skill nome=\"{n}\">\n{body}\n</skill>")
    return "\n".join(parts)
