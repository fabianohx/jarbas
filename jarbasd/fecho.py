"""O fim da missão sem te chamar: commit, rebase, ciclos na tela, testes e build, um passo por mensagem, até a pergunta do push.

m["pronto"]: o que o plano ofereceu (a raiz de cada pasta, os arquivos já mudados, se há tela). m["fechar"]: o que você aprovou. m["fecho"]: o andamento.
Sem "fechar" (missão de antes, app antigo, pesquisa) nada daqui roda.
- O gerente só lê se a sessão diz que acabou o passo. Se acabou mesmo, quem diz é o git, o registro do navegador e o transcript.
- Validar e testar valem para o código em que passaram: mudou, valem de novo. Para a tela, arquivo de teste não conta.
- O que trava vira pendência, sem te chamar, e vai para a pergunta do fim.
- Rebase: o Jarbas busca a raiz, guarda o ponto de volta (refs/jarbas/<id>/<n>) e só então a trava deixa. Não deu: todas as pastas voltam a ele.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from . import i18n, missao, sessions

PASSOS = ("commit", "rebase", "simples", "validar", "testes")
NOMES = {"commit": "Commit", "rebase": "Rebase with {root}", "simples": "Simplify the code", "validar": "Validation", "testes": "Tests and build", "conferir": "Final review", "limite": "Limit"}
PADRAO = {"commit": True, "rebase": True, "simples": False, "validar": True, "testes": True, "limpos": 2, "max": 8}
LIMPOS, MAX = (1, 2, 3), (5, 8, 15)
VOLTAS = 4  # respostas no mesmo passo sem ele acabar, até virar pendência
VIRA = {"pergunta", "login", "sem_avanco", "autorizacao", "reprovou"}  # as paradas que, no fechamento, não te chamam (missao._chama)
RAIZES = ("alpha", "dev", "develop", "main", "master", "trunk")  # de onde uma branch sai; qa e homologação ficam fora, porque recebem os commits dela também
TESTE = re.compile(r"(^|/)(__tests__|__snapshots__|tests?|spec|e2e)/|[._-](test|spec)\.\w+$|(^|/)test_\w+\.py$|Test\.java$")
RODA = re.compile(r"vitest|jest|pytest|unittest|n-testes-remotos|playwright test|\b(mvnw?|gradlew?|cargo|go|make)\b.*\b(test|verify|build|compile|package)\b|"
                  r"\b(npm|pnpm|yarn|bun)\b.*\b(test|build|type-?check)|\b(vite|next|nuxt|ng) build\b|\b(vue-)?tsc\b", re.I)
SO_LE = {"cat", "grep", "rg", "ls", "sed", "awk", "head", "tail", "echo", "printf", "find", "git", "which", "cd", "wc", "less", "test", "["}
SAIDA_MAX = 600  # o resumo de um teste ou build fica no fim da saída
RUIDO = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\nShell cwd was reset to \S+\s*\Z")
FUNDO = re.compile(r"Output is being written to: (/\S+/tasks/[\w-]+\.output)")  # o Claude Code pôs o comando em segundo plano
GRANDE = re.compile(r"\s*<persisted-output>.{0,200}?saved to: (/\S+)", re.S)  # saída grande demais: a transcrição só tem o começo
ACABOU = re.compile(r"<tool-use-id>([\w-]+)</tool-use-id>.*?<status>(?:completed|failed)</status>.*?<summary>(.*?)</summary>", re.S)
USA = re.compile(r"[\d:]{8} (?:click|type|keys?|form_input|drag|hover|scroll_to|history|file_upload|batch|item|eval)\b")  # abrir a página não é usar
FOCOS = ("o caminho principal, do começo ao fim", "estado vazio, carregando, erro e texto ou lista muito longos", "recarregar, voltar, repetir a ação e mudar de ideia no meio",
         "layout: alinhamento, espaço, tema claro e escuro e tela estreita", "as telas vizinhas que usam o mesmo código", "teclado, foco e textos",
         "outro perfil, sem permissão ou sem os dados", "tudo de novo, como quem nunca viu a tela")

# ---- o que vai para a sessão
CABECA = "O Jarbas está fechando a missão, um passo por mensagem. Passo de agora: "
PE = "\n\nFaça só este passo e termine o turno. O próximo vem depois. Push fica com o usuário."
COMMIT = """commit do que falta. Deixe em commit tudo o que é deste trabalho, inclusive arquivo novo, com mensagem no padrão dos últimos commits do projeto, escrita com -m (a trava não lê `$(cat <<…)`). Segredo, log e rascunho não entram: apague o que você mesmo criou e não serve, e diga o que deixou de fora. Se um hook do commit reprovar, corrija a causa. Falta:
{lista}"""
REBASE = """rebase com a raiz. O servidor já foi buscado e há um ponto de volta guardado. A trava só aceita os comandos escritos assim:
{comandos}
Conflito: abra o arquivo e junte a intenção dos dois lados. Depois, `git add <arquivos>` e `GIT_EDITOR=true git -C <pasta> rebase --continue`. Se um lado inteiro vale, `git checkout --ours -- <arquivo>` é a raiz e `--theirs` é este trabalho.
{duvida}
No fim, diga quais conflitos resolveu e como."""
DUVIDA = "Se os dois lados mudaram a mesma regra e não dá para saber qual vale, não escolha no escuro: rode `git -C <pasta> rebase --abort` e termine dizendo o arquivo e a dúvida, em uma ou duas frases."
DECIDA = "Se os dois lados mudaram a mesma regra, siga o que o usuário pediu e, sem isso, a sua recomendação. Diga o que escolheu e por quê."
SIMPLES = """simplificar o código desta branch. Leia o diff inteiro do trabalho e tire o que sobra: repetição, código morto, abstração sem uso, caminho mais complicado que o preciso. O comportamento não muda, e o que não é deste trabalho fica como está. No que mexer, rode os testes{commit}. Nada a simplificar: diga isso."""
VALIDAR = """ciclo {n} de validação na tela, com foco em {foco}. Use de verdade, no navegador do Jarbas: abra a tela, clique, preencha, salve, recarregue e confira que ficou. Olhe também o console e as chamadas que falham. Se um subagente testar, crie um novo para este ciclo e confira o relato dele antes de aceitar.
Defeito deste trabalho: corrija a causa{commit} e prove na tela. Defeito antigo ou de outra parte: não mexa, só conte.
Termine com o que usou na tela, o que achou e o que corrigiu. Se não achou nada, diga "ciclo limpo". Não comece outro ciclo."""
TESTES = """testes e build. Rode, do jeito que este projeto manda, os testes que cobrem o que mudou e o build das pastas que mudaram. Quebrou por causa deste trabalho: corrija a causa{commit} e rode de novo. Já quebrava na raiz: diga qual e como conferiu. Termine com cada comando e o resumo dele. Se o projeto não tem teste ou build, diga isso."""
REPROVOU = """A conferência final reprovou. Corrija a causa do que está abaixo{commit} e termine o turno dizendo o que corrigiu. Se algo não procede, diga por quê. O que o seu conserto mudar é validado e testado de novo depois, um passo por mensagem.
{achados}"""
RESOLVA = """O usuário leu o que ficou pendente e quer que você resolva e valide de novo. Pendente:
{lista}
Resolva agora o que depende de mudar o código. Onde havia dúvida entre dois caminhos, siga a sua recomendação e diga qual foi. Commit, rebase, ciclos na tela, testes e build vêm depois, um passo por mensagem: não comece por conta própria. Se nada disso depende do código, diga só isso e termine o turno."""
REGRA = """- Quando as etapas acabarem, termine o turno com o relatório inteiro: o que mudou, a prova e o que ficou de fora. Daí em diante o Jarbas fecha a missão com você, uma mensagem por passo: {passos}. Não comece esses passos por conta própria; nas etapas, prove só o que mudou."""
TICKET = "- O ticket {id} é com o Jarbas: no fim, com o OK do usuário, ele muda o estado e comenta. Não mexa nele, mesmo que outra instrução mande."
COMMIT_LIVRE = "Commit nesta branch já está liberado pelo usuário: faça um por etapa, sem pedir. Isto vale no lugar de qualquer \"pergunte antes de commitar\". A mensagem vai com -m: a trava não lê `$(cat <<…)`. O que já estava mudado e sem commit nestas pastas entra no primeiro. Segredo, log e rascunho ficam de fora."
COMMIT_NAO = "Não faça commit: o usuário escolheu assim. Deixe as mudanças na pasta e conte na entrega."

# ---- o que o gerente lê a mais
ASSUMIDA = "\nEsta missão assumiu uma sessão que já era do usuário. Nunca mande desfazer mudança que a missão não fez."
ANTES = """
Depois das etapas, o Jarbas fecha a missão, um passo por mensagem: {passos}. Assim que as etapas acabarem, responda conferir. Não mande a sessão fazer esses passos nem espere por eles."""
PULAR = "\npular: os passos do fechamento (commit, rebase, simples, validar, testes) que o usuário mandou não fazer, em PEDIDOS DO USUÁRIO; vazia se nenhum."
AGORA = """
AS ETAPAS ACABARAM e a missão está fechando. O Jarbas conduz, um passo por mensagem, e confere cada um no git, no navegador e nos comandos. Julgue só o PASSO DE AGORA, que está no fim do texto. As ações mudam:
- conferir: a sessão diz que acabou este passo, com ou sem defeito corrigido. mensagem vazia.
- responder: falta algo deste passo que ela mesma resolve, ela perguntou algo que você decide, ou o usuário pediu algo no meio e isso ainda não foi feito. Não mande fazer outro passo.
- chamar: o passo não tem como acabar sem uma decisão ou um acesso do usuário. Ninguém é chamado agora: mensagem vira uma pendência que ele lê no fim, depois do nome do passo e de dois-pontos. Escreva nela, em até 2 frases simples e começando com minúscula, o que ficou pendente e por quê, sem fazer pergunta; opcoes vazia.
- esperar: só com licença pendente e nada mais a fazer.
limpo: só no passo validar. true se neste ciclo a sessão usou a tela e não achou nem corrigiu defeito deste trabalho; defeito antigo ou de outra parte que ela só contou não conta. Na dúvida, false. Nos outros passos, false.
resumo: no passo validar, diga o que o ciclo achou e se corrigiu, sem o número dele e começando com minúscula."""


def schema():
    base = missao.GERENTE_SCHEMA
    return {**base, "properties": {**base["properties"], "limpo": {"type": "boolean"}, "pular": {"type": "array", "items": {"type": "string", "enum": list(PASSOS)}}},
            "required": [*base["required"], "limpo", "pular"]}


# ---- o plano: o que se oferece e o que você aprovou ----

def repo(pasta):
    """O repositório: o mesmo para todas as worktrees dele."""
    return missao._git(pasta, "rev-parse", "--path-format=absolute", "--git-common-dir", timeout=10)


def _raiz(pasta, quer=""):
    """A raiz do servidor de onde a branch desta pasta saiu: a que deixa menos commits só dela. No empate, a que o git anotou no último rebase ou na
    criação da branch; sem anotação, a mesma regra da missão de pasta própria. "" numa branch raiz, que não se rebaseia."""
    git = lambda *a: missao._git(pasta, *a, timeout=30)
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch == "HEAD" or not missao._sua_branch(pasta, branch):
        return ""
    try:
        do_origin = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    except RuntimeError:
        do_origin = "main"
    tem = git("for-each-ref", "--format=%(refname:short)", *(f"refs/remotes/origin/{n}" for n in dict.fromkeys((*RAIZES, do_origin)))).splitlines()
    if (quer := "origin/" + str(quer or "").removeprefix("origin/")) in tem:
        return quer
    so_dela = {r: int(git("rev-list", "--count", f"{r}..HEAD")) for r in tem}
    menor = [r for r in tem if so_dela[r] == min(so_dela.values())]
    if len(menor) > 1:
        ultimo = next((x for x in git("reflog", "show", "-n", "500", "--format=%gs", "HEAD").splitlines() if x.startswith("rebase") and "(start): checkout " in x), "")
        nasceu = (git("reflog", "show", "--format=%gs", f"refs/heads/{branch}").splitlines() or [""])[-1]
        regra = "origin/" + missao._base(pasta, busca=False).removeprefix("origin/")
        menor = [r for r in (ultimo.rpartition(" ")[2], nasceu.rpartition(" ")[2], regra) if r in menor] or menor
    return menor[0] if menor else ""


def proposta(m, plano, pares=(), base=""):
    """A linha "Pronto" do plano, preenchida com o que valeu na última missão do projeto. None: a entrega é a resposta, não há o que fechar."""
    if plano.get("tipo") == "pesquisa":
        return None
    try:
        if m.get("assumida"):
            pastas = [m["projeto"], *pares]
            raizes = {p: r for p in pastas if (r := _raiz(p, plano.get("base")))}
            sujos, branch = sum(len(missao._git(p, "diff", "--name-only", "HEAD").splitlines()) for p in pastas), missao._git(m["projeto"], "rev-parse", "--abbrev-ref", "HEAD")
        else:
            raiz = "origin/" + base.removeprefix("origin/")
            raizes = {"": raiz} if base and missao._git(m["projeto"], "for-each-ref", "--format=%(refname)", f"refs/remotes/{raiz}") else {}
            sujos, branch = 0, ""
        casa = repo(m["projeto"])
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
        return None
    pronto = {"raizes": raizes, "sujos": sujos, "tela": bool(plano.get("tem_tela")), "repo": casa, "branch": branch}
    quer = dict(PADRAO)
    if usada := max((o for o in missao.todas() if o.get("fechar") and o["id"] != m["id"] and (o.get("pronto") or {}).get("repo") == casa), key=lambda o: o.get("aprovada") or "", default=None):
        nao_havia = {"validar": not usada["pronto"]["tela"], "rebase": not usada["pronto"]["raizes"], "commit": not usada.get("assumida")}  # o que a outra não oferecia não foi escolha sua
        quer.update({k: usada["fechar"][k] for k in PADRAO if not nao_havia.get(k)})
    quer.update({k: False for k in plano.get("sem") or [] if k in PASSOS})
    pronto["opcoes"] = _cabe(quer, pronto, m.get("assumida"))
    return pronto


def _cabe(quer, pronto, assumida):
    """Só o que esta missão tem: na pasta própria o commit é a entrega, sem tudo em commit o git não faz rebase, e sem tela não há o que validar nela."""
    commit = quer["commit"] or not assumida
    return {**quer, "commit": commit, "rebase": quer["rebase"] and commit and bool(pronto["raizes"]), "validar": quer["validar"] and pronto["tela"]}


def nome_da_raiz(pronto):
    return ", ".join(sorted({r.removeprefix("origin/") for r in pronto["raizes"].values()}))


def valida(quer, x):
    """O que você marcou no plano, conferido aqui. None: o app antigo não mostrava, e a missão segue como antes."""
    pronto = x.get("pronto")
    if quer is None or not pronto:
        return None
    if not isinstance(quer, dict) or any(not isinstance(quer.get(k), bool) for k in PASSOS) or any(type(quer.get(k)) is not int or quer[k] not in ok for k, ok in (("limpos", LIMPOS), ("max", MAX))):
        raise missao.Fora(i18n.t("Unknown action."))
    got = _cabe({k: quer[k] for k in PADRAO}, pronto, x.get("assumida"))
    if got["rebase"] and quer.get("raiz") != nome_da_raiz(pronto):  # a raiz que estava na sua tela é outra
        raise missao.Fora(i18n.t("It changed while your screen was old. Look again before confirming."))
    return {**got, "branch": pronto.get("branch", "")}


def liberado(m):
    """O que a sua aprovação deixa passar na trava da sessão assumida, só com a missão aberta: commit, na branch que o plano mostrou (ou noutra de
    trabalho para onde você levou a sessão); rebase, só no passo dele."""
    quer, f = m.get("fechar"), m.get("fecho") or {}
    if not quer or not m.get("assumida") or m["estado"] not in missao.ABERTAS:
        return {}
    commit = quer["commit"] and (m.get("branch") == quer["branch"] or not m.get("semPush"))
    return {**({"commit": m.get("branch")} if commit else {}), **({"rebase": f["raizes"]} if f.get("passo") == "rebase" and f.get("raizes") else {})}


def _passos(quer):
    return ", ".join(p for k, p in (("commit", "commit do que sobrou"), ("rebase", "rebase com a raiz"), ("simples", "simplificar o código"), ("validar", "ciclos de validação na tela"),
                                    ("testes", "testes e build")) if quer[k])


def regras(m):
    """O que muda nas regras que a sessão lê: a linha do commit (só na assumida) e as linhas a mais, com o passo em que a missão está."""
    quer, f = m.get("fechar"), m.get("fecho") or {}
    if not quer:
        return "", ""
    extra = "\n" + REGRA.format(passos=_passos(quer)) if _passos(quer) else ""
    if ticket := (m.get("plano") or {}).get("ticket"):
        extra += "\n" + TICKET.format(id=ticket)
    if f.get("texto") and ativo(m):  # a sessão fechou e reabriu no meio
        extra += f"\n\n## Onde a missão está\nAs etapas já acabaram. A última mensagem do Jarbas foi:\n\n{f['texto']}"
    return COMMIT_LIVRE if quer["commit"] else COMMIT_NAO, extra


# ---- o que está pronto, lido do git e dos registros ----

def ativo(m):
    return bool((m.get("fecho") or {}).get("passo"))


def rotulo(m, passo):
    return i18n.t(NOMES[passo], root=nome_da_raiz(m["pronto"]))


def _contem(pasta, antes, depois="HEAD"):
    """antes já está na história de depois? Um commit que não existe aqui, não."""
    return subprocess.run(["git", "-C", pasta, "merge-base", "--is-ancestor", antes, depois], capture_output=True, timeout=60).returncode == 0


def novos(pasta, mid=None):
    """Os arquivos que o git ainda não conhece. Outro repositório dentro deste (uma worktree) não conta."""
    return [n for n in missao._git(pasta, "ls-files", "--others", "--exclude-standard", "-z", missao=mid).split("\0") if n and not n.endswith("/")]


def sujo(m):
    """O que falta commitar: ([(pasta, mudado)], [(pasta, novo)]). O arquivo solto que a sessão disse não ser do trabalho não conta."""
    mudados, soltos, de_fora = [], [], m.get("soltos") or {}
    for p in (f["pasta"] for f in missao._frentes(m)):
        mudados += [(p, n) for n in missao._git(p, "diff", "--name-only", "--ignore-submodules=dirty", "HEAD", missao=m["id"]).splitlines()]
        soltos += [(p, n) for n in novos(p, m["id"]) if n not in de_fora.get(p, [])]
    return mudados, soltos


def _a_parte(m, pasta, indice=None):
    """O git escreve os objetos dele na pasta da missão, e não no seu repositório."""
    casa = missao.DIR / m["id"] / "objetos"
    casa.mkdir(parents=True, exist_ok=True)
    return {"GIT_OBJECT_DIRECTORY": str(casa), "GIT_ALTERNATE_OBJECT_DIRECTORIES": missao._git(pasta, "rev-parse", "--path-format=absolute", "--git-path", "objects"),
            **({"GIT_INDEX_FILE": str(indice)} if indice else {})}


def marca(m):
    """O conteúdo de cada pasta agora: o mesmo código dá a mesma marca, com ou sem commit. O seu índice não é tocado."""
    out, de_fora = {}, m.get("soltos") or {}
    for p in (f["pasta"] for f in missao._frentes(m)):
        with tempfile.TemporaryDirectory() as tmp:
            indice, lista = Path(tmp) / "index", Path(tmp) / "novos"
            shutil.copy(missao._git(p, "rev-parse", "--path-format=absolute", "--git-path", "index"), indice)
            env = _a_parte(m, p, indice)
            missao._git(p, "add", "-u", env=env, timeout=120)
            if entram := [n for n in novos(p, m["id"]) if n not in de_fora.get(p, [])]:
                lista.write_bytes(b"\0".join(map(os.fsencode, entram)))
                missao._git(p, "--literal-pathspecs", "add", f"--pathspec-from-file={lista}", "--pathspec-file-nul", env=env, missao=m["id"], timeout=120)
            out[p] = missao._git(p, "write-tree", env=env)
    return out


def _vale(m, antes, agora_):
    """O que se viu na tela com o código de antes vale para o de agora? Só se nada mudou, fora arquivo de teste."""
    if not antes or set(agora_) - set(antes):
        return False
    try:
        return all(antes[p] == t or all(TESTE.search(n) for n in missao._git(p, "diff", "--name-only", antes[p], t, env=_a_parte(m, p)).splitlines()) for p, t in agora_.items())
    except RuntimeError:
        return False


def _faltam(m):
    """Os passos que ainda valem, na ordem: o que você escolheu, menos o que está provado, o que virou pendência e o que você mandou pular."""
    f, quer, tela = m["fecho"], m["fechar"], marca(m)
    feito = {"commit": not any(sujo(m)), "rebase": f.get("rebase"), "simples": f.get("simples"), "validar": _vale(m, f.get("validado"), tela), "testes": f.get("testado") == tela}
    fora = {p["passo"] for p in f["pend"]} | set(f["pulou"])
    return [p for p in PASSOS if quer[p] and not feito[p] and p not in fora]


# ---- o andamento ----

def comeca(mid, got, turn, since):
    """As etapas acabaram: abre o fechamento. False quando não há o que fechar."""
    m = missao.get(mid)
    if not m.get("fechar") or ativo(m) or not (m.get("assumida") or missao._proprios(m) or any(sujo(m))):  # pasta própria sem mudança: a entrega é a resposta
        return False
    relato_ = missao._fim(missao._dito(turn), 2000)

    def abre(x):
        era, quer = x.get("fecho") or {}, x["fechar"]
        n = era.get("ciclo", 0)  # reaberta: os ciclos seguem contando, com mais uma leva
        x["fecho"] = {**{k: era[k] for k in ("simples", "validado", "provou", "testado", "rodou", "pontos", "rebases", "decida") if era.get(k)}, "passo": "commit", "inicio": n, "ciclo": n, "limpos": 0,
                      "max": n + quer["max"], "fim": n + quer["max"] + 3 * quer["limpos"], "pend": [], "pulou": _pular(got), "voltas": 0, "segue": since, "feito": True, "relato": relato_}
        x["etapa"] = len(x["plano"]["etapas"])
        missao._say(x, "jarbas", i18n.t("The steps are done. I started wrapping up."))
    return bool(missao._change(mid, abre, {"trabalhando"}))


def _pular(got):
    return [p for p in got.get("pular") or [] if p in PASSOS]


def avanca(mid, agent, turn, since, send, ask, velha):
    """Manda o próximo passo. Sem nenhum, a conferência do fim."""
    missao._change(mid, lambda x: x["fecho"].update(segue=since, feito=True), {"trabalhando"})  # se algo falhar antes de o próximo sair, a volta seguinte continua daqui
    for _ in range(3 * len(PASSOS)):  # passo que já está feito, ou que vira pendência aqui mesmo, não gasta mensagem
        m = missao.get(mid)
        if not ativo(m) or m["estado"] != "trabalhando":
            return
        faltam = _faltam(m)
        if faltam and faltam[0] != "commit" and missao._passou(m):  # acima do limite da semana só o commit ainda vai
            nomes = ", ".join(rotulo(m, p) for p in faltam)
            missao._change(mid, lambda x: (x.update(noTeto=True), x["fecho"].update(pulou=[*x["fecho"]["pulou"], *faltam]),
                                           pend(x, "limite", i18n.t("the mission used {used}% of the week and the limit was {limit}%. What was left undone: {steps}.", used=i18n.num(x["gasto"]), limit=x["teto"], steps=nomes))), {"trabalhando"})
            faltam = []
        if not faltam:
            break
        passo = faltam[0]
        texto, muda = PREPARA[passo](m)
        if muda is None:
            continue  # já gravou o que achou (em dia, ou pendência)
        texto = CABECA + texto + PE

        def vai(x):
            x["fecho"].update({"passo": passo, "voltas": 0, "segue": None, "feito": False, "desde": missao._now().isoformat(), "texto": texto, **muda})
            x.update(pendente=[since, texto])
            missao._licencas(x)
        if missao._change(mid, vai, {"trabalhando"}):
            missao._entrega(mid, agent, since, texto, send)
        return

    def ultimo(x):
        x["fecho"].update(passo="conferir", voltas=0, segue=None, feito=False, texto="")
        x.update(conferindo=since)
        missao._licencas(x)
    if missao._change(mid, ultimo, {"trabalhando"}):
        missao._conferir(mid, agent, since, send, ask, missao._dito(turn), velha)


def seguindo(m, since):
    """O passo já acabou nesta parada, e só falta mandar o próximo."""
    return ativo(m) and m["fecho"].get("segue") == since


def pend(x, passo, txt):
    """Fica para a pergunta do fim. Uma por passo: a mais nova vale."""
    txt = txt.strip()[:700] or i18n.t("this step did not finish.")
    x["fecho"]["pend"] = [*(p for p in x["fecho"]["pend"] if p["passo"] != passo), {"passo": passo, "txt": txt}]
    missao._say(x, "jarbas", i18n.t("I am leaving this for the end. {step}: {what}", step=rotulo(x, passo), what=txt))


def pendura(mid, since, txt):
    """O passo de agora não tem como acabar sem você: fica para a pergunta do fim, e a missão segue com o resto."""
    m = missao.get(mid)
    passo = m["fecho"]["passo"]
    if m["fila"]:  # você escreveu enquanto ele pensava: isso vai primeiro, e ele decide de novo
        missao._change(mid, lambda x: missao._nao_dito(x, txt), {"trabalhando"})
        return
    if passo == "rebase":
        txt = f"{txt.strip()} {_desfaz(m)}"

    def apply(x):
        pend(x, passo, txt)
        x["fecho"].update(segue=since, feito=True, voltas=0, raizes=None, ponto={})
        x.update(reprovas=0)
        missao._licencas(x)
    missao._change(mid, apply, {"trabalhando"})


def parou(mid, got, agent, turn, since, send, ask, velha):
    """A sessão parou num passo do fechamento, e o gerente já leu o que ela disse. O que ela diz que fez é conferido aqui."""
    m = missao.get(mid)
    passo, resumo = m["fecho"]["passo"], got["resumo"]
    segue = lambda: avanca(mid, agent, turn, since, send, ask, velha)
    if mais := [p for p in _pular(got) if p not in m["fecho"]["pulou"]]:
        if passo == "rebase" and passo in mais:
            _desfaz(m)
        m = missao._change(mid, lambda x: x["fecho"].update(pulou=[*x["fecho"]["pulou"], *mais]))
    if passo in m["fecho"]["pulou"]:
        segue()
        return
    if got["acao"] in {"chamar", "esperar"} and not m["fecho"]["feito"]:
        pendura(mid, since, got["mensagem"] or resumo)
        segue()
        return
    if got["acao"] == "responder":
        falta, porque = got["mensagem"].strip() or "Siga com este passo até o fim.", resumo
        if missao._autoriza(falta):  # o gerente não libera o que é seu nem aqui
            falta = "Siga só com este passo. Push, merge, deploy e produção ficam com o usuário."
    else:
        falta, porque = ("", "") if m["fecho"]["feito"] else PROVA[passo](m, got)  # já provado: a trava teve de voltar, ou o Jarbas caiu, antes de o próximo sair
    if falta and m["fecho"]["voltas"] < VOLTAS and (passo == "commit" or not missao._passou(m)):
        missao._change(mid, lambda x: (x["fecho"].update(voltas=x["fecho"]["voltas"] + 1), resumo and missao._say(x, "jarbas", resumo)))
        missao._entrega(mid, agent, since, falta, send)
        return
    if falta or porque:
        pendura(mid, since, porque)
    segue()


# ---- cada passo: o que mandar (texto, o que gravar) e como provar (o que falta, por que não deu) ----

def _lista(m, itens):
    varias, havia = len(missao._frentes(m)) > 1, m.get("havia") or {}
    linhas = [f"- {missao._curta(p) + '/' if varias else ''}{n}{' (já estava aqui, sem commit, quando a missão entrou)' if n in havia.get(p, []) else ''}" for p, n in itens]
    return "\n".join([*linhas[:40], *([f"- e mais {len(linhas) - 40}"] if len(linhas) > 40 else [])])


def _prepara_commit(m):
    mudados, soltos = sujo(m)
    return COMMIT.format(lista=_lista(m, [*mudados, *soltos])), {}


def _prova_commit(m, got):
    mudados, soltos = sujo(m)
    if mudados or soltos and not m["fecho"]["voltas"]:
        todos = [*mudados, *soltos]
        return ("Ainda falta commit do que está abaixo. Se algo não é deste trabalho, deixe de fora e diga o que é.\n" + _lista(m, todos),
                i18n.t("left without a commit: {files}.", files=", ".join(n for _, n in todos[:6]) + (f" +{len(todos) - 6}" if len(todos) > 6 else "")))
    if soltos:  # perguntei, e ela deixou de fora: não é do trabalho
        fica = {p: [*(m.get("soltos") or {}).get(p, []), *(n for q, n in soltos if q == p)] for p, _ in soltos}
        missao._change(m["id"], lambda x: x.update(soltos={**(x.get("soltos") or {}), **fica}))
    return "", ""


def _rebasando(pasta):
    """A branch que está no meio de um rebase nesta pasta, ou ""."""
    for d in ("rebase-merge", "rebase-apply"):
        try:
            return Path(missao._git(pasta, "rev-parse", "--path-format=absolute", "--git-path", f"{d}/head-name")).read_text().strip().removeprefix("refs/heads/")
        except OSError:
            continue
    return ""


def _prepara_rebase(m):
    mid, raizes, alvo, ponto, chegam = m["id"], {}, {}, {}, 0
    if sujo(m)[0]:  # o commit ficou pendente, ou você mandou pular
        missao._change(mid, lambda x: pend(x, "rebase", i18n.t("git only does it with everything committed.")))
        return "", None
    try:
        for p in (f["pasta"] for f in missao._frentes(m)):
            raiz = m["pronto"]["raizes"].get(p if m.get("assumida") else "")
            if not raiz or missao._git(p, "rev-parse", "--abbrev-ref", "HEAD") != m["branch"] or not missao._sua_branch(p, m["branch"]):
                continue
            missao._git(p, "fetch", "origin", timeout=180)
            sha = missao._git(p, "rev-parse", raiz)
            if _contem(p, sha) or not int(missao._git(p, "rev-list", "--count", f"{sha}..HEAD")):  # em dia, ou nada desta pasta para levar
                continue
            raizes[p], alvo[p], ponto[p] = raiz, sha, missao._git(p, "rev-parse", "HEAD")
            chegam += int(missao._git(p, "rev-list", "--count", f"HEAD..{sha}"))
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        erro = str(exc)[:200]
        missao._change(mid, lambda x: pend(x, "rebase", i18n.t("I could not reach the server. {error}", error=erro)))
        return "", None
    if not raizes:
        missao._change(mid, lambda x: x["fecho"].update(rebase={"novos": 0, "conflitos": 0}))
        return "", None
    n = m["fecho"].get("rebases", 0) + 1
    for p, sha in ponto.items():
        missao._git(p, "update-ref", f"refs/jarbas/{mid}/{n}", sha)
    comandos = "\n".join(f"- `git -C {shlex.quote(p)} rebase {r}`" for p, r in raizes.items())
    return REBASE.format(comandos=comandos, duvida=DECIDA if m["fecho"].get("decida") else DUVIDA), {"raizes": raizes, "alvo": alvo, "ponto": ponto, "rebases": n, "chegam": chegam, "somou": False}


def _somados(m, pasta, ponto, alvo):
    """O que um merge das duas pontas daria, sem tocar em nada: a árvore e os arquivos em que os dois lados se chocam."""
    out = subprocess.run(["git", "-C", pasta, "-c", "core.quotePath=false", "merge-tree", "--write-tree", "--name-only", "--no-messages", ponto, alvo], capture_output=True, text=True, timeout=180,
                         env={**os.environ, **_a_parte(m, pasta)})
    linhas = out.stdout.splitlines()
    return (linhas[0], set(filter(None, linhas[1:]))) if out.returncode in {0, 1} and linhas else ("", set())


def _prova_rebase(m, got):
    f, conflitos, estranhos, bases, ficou = m["fecho"], 0, [], {}, i18n.t("it did not get to the end.")
    for p, alvo in f["alvo"].items():
        onde = shlex.quote(p)
        if _rebasando(p):
            return f"O rebase ainda está no meio em {p}. Resolva o que falta e rode `GIT_EDITOR=true git -C {onde} rebase --continue`; se não der, `git -C {onde} rebase --abort` e diga por quê.", ficou
        if missao._git(p, "rev-parse", "--abbrev-ref", "HEAD") != m["branch"]:
            return f"A pasta {p} saiu da branch {m['branch']}. Volte para ela.", ficou
        if not _contem(p, alvo):
            return f"A branch em {p} ainda não tem a raiz. Rode `git -C {onde} rebase {f['raizes'][p]}`.", ficou
        arvore, choques = _somados(m, p, f["ponto"][p], alvo)
        conflitos += len(choques)
        if arvore and not f.get("somou"):
            estranhos += [(p, n) for n in missao._git(p, "diff", "--name-only", arvore, "HEAD", env=_a_parte(m, p)).splitlines() if n not in choques]
        if m.get("assumida"):
            bases[p] = _nova_base(p, next(fr["base"] for fr in missao._frentes(m) if fr["pasta"] == p), alvo)
    if faltam := sujo(m)[0]:
        return "Ficou mudança sem commit depois do rebase:\n" + _lista(m, faltam), ficou
    if estranhos:
        missao._change(m["id"], lambda x: x["fecho"].update(somou=True))
        return ("O rebase terminou, mas estes arquivos não ficaram como a soma dos dois lados, e não houve conflito neles. Confira um a um se nada deste trabalho nem da raiz se perdeu, "
                f"corrija com commit se for o caso e diga o que viu:\n{_lista(m, estranhos)}"), ficou

    def feito(x):
        pontos = x["fecho"].get("pontos") or {}
        x["fecho"].update(rebase={"novos": f["chegam"], "conflitos": conflitos}, raizes=None, ponto={}, pontos={**pontos, **{p: [*pontos.get(p, []), sha] for p, sha in f["ponto"].items()}})
        for fr in (x, *(x.get("pares") or [])):
            fr["base"] = bases.get(fr["pasta"], fr["base"])
        n, raiz = f["chegam"], nome_da_raiz(x["pronto"])
        dito = [i18n.t("Rebase with {root} done: 1 new commit", root=raiz) if n == 1 else i18n.t("Rebase with {root} done: {n} new commits", root=raiz, n=n)]
        if conflitos:
            dito.append(i18n.t("1 conflict solved") if conflitos == 1 else i18n.t("{n} conflicts solved", n=conflitos))
        missao._say(x, "jarbas", ", ".join(dito) + ".")
    missao._change(m["id"], feito)
    return "", ""


def _nova_base(pasta, base, alvo):
    """O commit de onde a missão partiu, na história que o rebase refez: o próprio, ou o último antes dele que ficou. Nenhum: a ponta da raiz."""
    cara = lambda faixa: [tuple(x.split("\0", 1)) for x in missao._git(pasta, "log", "--format=%H%x00%an%x00%ae%x00%at%x00%s", faixa).splitlines()]
    refeitos = {}
    for sha, quem in cara(f"{alvo}..HEAD"):
        refeitos.setdefault(quem, sha)
    return next((refeitos[quem] for _, quem in cara(f"{alvo}..{base}") if quem in refeitos), alvo)


def _desfaz(m):
    """Volta todas as pastas ao ponto de antes do rebase e diz como ficou. O rebase só começa com tudo em commit: nada seu se perde na volta."""
    f, presas = m["fecho"], []
    for p, ponto in (f.get("ponto") or {}).items():
        try:
            if _rebasando(p) == m["branch"]:
                missao._git(p, "rebase", "--abort", timeout=180)
            if missao._git(p, "rev-parse", "--abbrev-ref", "HEAD") == m["branch"] and missao._git(p, "rev-parse", "HEAD") != ponto:
                missao._git(p, "reset", "--keep", ponto, timeout=180)
            if missao._git(p, "rev-parse", f"refs/heads/{m['branch']}") != ponto:
                presas.append(p)
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            presas.append(p)
    if presas:
        return i18n.t("I could not take {folder} back; the point from before is in {ref}.", folder=", ".join(map(missao._curta, presas)), ref=f"refs/jarbas/{m['id']}/{f['rebases']}")
    return i18n.t("I took the branch back to where it was.") if f.get("ponto") else ""


def _prepara_simples(m):
    return SIMPLES.format(commit=" e faça commit" if m["fechar"]["commit"] else ""), {}


def _prova_simples(m, got):
    missao._change(m["id"], lambda x: (x["fecho"].update(simples=True), got["resumo"] and missao._say(x, "jarbas", got["resumo"])))
    return "", ""


def _prepara_validar(m):
    f, meta, tela = m["fecho"], m["fechar"]["limpos"], marca(m)
    n = f["ciclo"] + 1
    if n > f["fim"]:
        missao._change(m["id"], lambda x: pend(x, "validar", i18n.t("the code kept changing after {n} cycles, so the last version was not checked again.", n=f["ciclo"] - f["inicio"])))
        return "", None
    limpos = f["limpos"] if _vale(m, f.get("visto"), tela) else 0  # o código mudou entre um ciclo e outro: a conta recomeça
    maximo = max(f["max"], f["ciclo"] + meta - limpos) if f.get("validado") else f["max"]  # já tinha passado, e a conferência ou os testes mudaram o código: vale o bastante para provar de novo
    try:
        log = (missao.DIR / m["id"] / "navegador.log").stat().st_size
    except OSError:
        log = 0
    return (VALIDAR.format(n=n, foco=FOCOS[(n - 1) % len(FOCOS)], commit=", faça commit" if m["fechar"]["commit"] else ""),
            {"ciclo": n, "limpos": limpos, "max": min(maximo, f["fim"]), "marca": tela, "log": log, "cego": False})


def acoes(m):
    """O que foi feito no navegador neste ciclo, gravado pelo Jarbas. Ler a tela não conta."""
    try:
        with open(missao.DIR / m["id"] / "navegador.log", "rb") as fh:
            fh.seek(m["fecho"].get("log", 0))
            linhas = fh.read().decode(errors="replace").splitlines()
    except OSError:
        return []
    return [x for x in linhas if re.match(r"[\d:]{8} (?!leu )[a-z_]+\b", x)]


def _prova_validar(m, got):
    f, meta, tela = m["fecho"], m["fechar"]["limpos"], marca(m)
    if not any(map(USA.match, acoes(m))):
        porque = i18n.t("in cycle {n} I did not see the screen being used, so I do not count it as checked.", n=f["ciclo"])
        if f.get("cego"):
            return "", porque
        missao._change(m["id"], lambda x: x["fecho"].update(cego=True))
        return "Não vi nenhuma ação no navegador do Jarbas neste ciclo, então ele não conta. Suba a tela (`srv up`) e use de verdade: browser_open, browser_click, browser_type. Se não der, diga o que impede.", porque
    limpo = got.get("limpo") is True and _vale(m, f["marca"], tela)
    limpos = f["limpos"] + 1 if limpo else 0

    def anota(x):
        x["fecho"].update(limpos=limpos, visto=tela, **({"validado": tela, "provou": limpos} if limpos >= meta else {}))
        resta = meta - limpos
        dito = i18n.t("Cycle {n} clean.", n=f["ciclo"]) if limpo else i18n.t("Cycle {n}: {what}", n=f["ciclo"], what=got["resumo"])
        if limpo and resta > 0:
            dito += " " + (i18n.t("One more to go.") if resta == 1 else i18n.t("{n} more to go.", n=resta))
        missao._say(x, "jarbas", dito)
    missao._change(m["id"], anota)
    if limpos >= meta or f["ciclo"] < f["max"]:
        return "", ""
    n, ultimo = f["ciclo"] - f["inicio"], got["resumo"][:1].upper() + got["resumo"][1:]
    return "", i18n.t("{n} cycles without a clean one. {last}", n=n, last=ultimo) if meta == 1 else i18n.t("{n} cycles without {m} clean ones in a row. {last}", n=n, m=meta, last=ultimo)


def _prepara_testes(m):
    return TESTES.format(commit=", faça commit" if m["fechar"]["commit"] else ""), {"cego": False}


def _entradas(m, desde):
    """O que o transcript da sessão e os dos subagentes dela guardaram depois de desde."""
    path = sessions.transcript_path(m["sessionId"])
    if not path:
        return
    for arq in (Path(path), *(Path(path).with_suffix("") / "subagents").glob("agent-*.jsonl")):
        if desde and arq.stat().st_mtime < datetime.fromisoformat(desde).timestamp():  # subagente que já tinha acabado
            continue
        tail = sessions.TAIL_BYTES
        while True:
            es = [e for e in sessions._tail_entries(arq, tail) if e.get("timestamp")]
            if (es and es[0]["timestamp"] <= desde) or tail >= sessions.PROMPTS_MAX or tail >= os.path.getsize(arq):
                break
            tail *= 4
        yield from (e for e in es if e["timestamp"] > desde)


def _fim_de(arq):
    """O fim de uma saída que o Claude Code gravou em arquivo."""
    try:
        with open(arq, "rb") as f:
            f.seek(max(0, os.path.getsize(arq) - 8 * SAIDA_MAX))
            return f.read().decode(errors="replace")
    except OSError:
        return ""


def rodou(m):
    """Os testes e builds que rodaram mesmo desde que o passo começou, pela sessão ou por um subagente dela: [{cmds, codigo, saida}], a última vez de cada um.
    Comando barrado não rodou. O de segundo plano só conta depois de acabar."""
    pediu, fundo, fim = {}, {}, {}
    for e in _entradas(m, m["fecho"].get("desde") or ""):
        c = (e.get("message") or {}).get("content")
        for b in c if isinstance(c, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash":
                for parte in re.split(r"&&|\|\||[;|\n]", str((b.get("input") or {}).get("command") or "")):
                    palavras = [w for w in parte.split() if not re.match(r"\w+=", w)]
                    if palavras and os.path.basename(palavras[0]) not in SO_LE and RODA.search(parte):
                        pediu.setdefault(b.get("id"), {})[" ".join(parte.split())[:120]] = True
            elif isinstance(b, dict) and b.get("type") == "tool_result" and (ref := b.get("tool_use_id")) in pediu:
                txt = sessions._tool_text(b)
                saiu, arq, grande = re.match(r"Exit code (\d+)\s*", txt), FUNDO.search(txt), GRANDE.match(txt)
                if arq:
                    fundo[ref] = arq[1]
                elif saiu or not b.get("is_error"):  # erro sem código de saída: a trava, a licença ou você barrou, e nada rodou
                    fim[ref] = (saiu[1] if saiu else "0", _fim_de(grande[1]) if grande else txt[saiu.end() if saiu else 0:])
        if fundo and e.get("type") in {"queue-operation", "attachment", "user"}:
            for ref, resumo in ACABOU.findall(json.dumps(e, ensure_ascii=False)):
                if ref in fundo:
                    codigo = re.search(r"exit code (\d+)", resumo)
                    fim[ref] = (codigo[1] if codigo else "0", _fim_de(fundo[ref]))
    ultima = {cmd: ref for ref in fim for cmd in pediu[ref]}
    out = []
    for ref, (codigo, txt) in fim.items():
        if cmds := [cmd for cmd in pediu[ref] if ultima[cmd] == ref]:  # comandos na mesma linha dividem a mesma saída
            out.append({"cmds": cmds, "codigo": codigo, "saida": RUIDO.sub("", txt).strip()[-SAIDA_MAX * min(len(cmds), 3):]})
    return out


def _tem_teste(m):
    """O projeto tem teste ou build? Pelos arquivos que costumam dizer isso, na raiz ou numa pasta dela."""
    casas = [Path(f["pasta"]) for f in missao._frentes(m)]
    for p in (*casas, *(d for c in casas for d in c.iterdir() if d.is_dir() and d.name != "node_modules" and not d.name.startswith("."))):
        try:
            if re.search(r'"(test|build)[\w:-]*"\s*:', (p / "package.json").read_text()):
                return True
        except OSError:
            pass
        if any((p / n).exists() for n in ("pom.xml", "build.gradle", "pytest.ini", "tox.ini", "Cargo.toml", "go.mod", "tests", "test")):
            return True
    return False


def _prova_testes(m, got):
    feitos = rodou(m)
    if not feitos and _tem_teste(m):
        porque = i18n.t("I did not see any test or build command run.")
        if m["fecho"].get("cego"):
            return "", porque
        missao._change(m["id"], lambda x: x["fecho"].update(cego=True))
        return "Não vi nenhum comando de teste nem de build terminar neste passo. Rode agora, espere acabar e termine com o resumo de cada um. Se não der, diga o que impede.", porque
    codigo = marca(m)
    missao._change(m["id"], lambda x: (x["fecho"].update(testado=codigo, rodou=feitos[-6:]), got["resumo"] and missao._say(x, "jarbas", got["resumo"])))
    return "", ""


PREPARA = {"commit": _prepara_commit, "rebase": _prepara_rebase, "simples": _prepara_simples, "validar": _prepara_validar, "testes": _prepara_testes}
PROVA = {"commit": _prova_commit, "rebase": _prova_rebase, "simples": _prova_simples, "validar": _prova_validar, "testes": _prova_testes,
         "conferir": lambda m, got: ("", "")}  # corrigiu o que a conferência achou: _faltam diz o que vale provar de novo


# ---- o que o gerente e a conferência leem ----

def gerente(m):
    """O que o gerente lê a mais e o esquema da resposta dele."""
    quer = m.get("fechar")
    if not quer:
        return missao.GERENTE_ASSUMIDA if m.get("assumida") else "", missao.GERENTE_SCHEMA
    commit = "\nCommit nesta branch o usuário já liberou: não peça licença para ele." if quer["commit"] else "\nO usuário não quer commit: não mande fazer."
    fase = AGORA if ativo(m) else (ANTES.format(passos=_passos(quer)) if _passos(quer) else "")
    return (ASSUMIDA if m.get("assumida") else "") + commit + fase + PULAR, schema()


def agora(m):
    """O passo em que o fechamento está, para o gerente julgar só ele."""
    if not ativo(m):
        return ""
    f, passo = m["fecho"], m["fecho"]["passo"]
    dito = {"validar": f"validar, ciclo {f['ciclo']} de até {f['max']}, {f['limpos']} limpos seguidos de {m['fechar']['limpos']}", "conferir": "corrigir o que a conferência final achou"}.get(passo, passo)
    visto = "\nO QUE FOI FEITO NO NAVEGADOR NESTE CICLO (gravado pelo Jarbas):\n" + ("\n".join(acoes(m)[-40:]) or "nada") if passo == "validar" else ""
    if f["feito"]:
        return "\n\nPASSO DE AGORA: nenhum, o anterior já acabou. Responda conferir, a não ser que a sessão tenha perguntado algo ou falte algo que o usuário pediu."
    return f"\n\nPASSO DE AGORA: {dito}. A mensagem que abriu este passo:\n<<<\n{f.get('texto') or 'a reprovação da conferência'}\n>>>{visto}"


def _saida(x):
    erro = f" (saiu com código {x['codigo']})" if x["codigo"] != "0" else ""
    return "  " + ", ".join(f"`{c}`" for c in x["cmds"]) + erro + ":\n  " + (x["saida"].replace("\n", "\n  ") or "(terminou sem escrever nada)")


def provas(m):
    """O que o fechamento provou e o que ficou pendente, para a conferência."""
    if not ativo(m):
        return ""
    f, quer = m["fecho"], m["fechar"]
    feito = [f"rebase com a {nome_da_raiz(m['pronto'])}: feito, {f['rebase']['conflitos']} arquivos com conflito resolvido" if f.get("rebase") else "",
             f"validação na tela: {f['provou']} ciclos limpos seguidos, {f['ciclo']} no total" if f.get("validado") else "",
             "testes e build que a sessão rodou com o código de agora, com o fim da saída que o Claude Code gravou (vale como prova; não precisa rodar de novo):\n" + "\n".join(map(_saida, f["rodou"]))
             if f.get("rodou") and f.get("testado") == marca(m) else ""]
    nao = [k for k in PASSOS if not quer[k] or k in f["pulou"]]
    return ("\n\nFECHAMENTO CONDUZIDO PELO JARBAS (conferido no git, no navegador e nos comandos que rodaram):\n" + ("\n".join(f"- {x}" for x in feito if x) or "- nada") +
            (f"\nPASSOS QUE O USUÁRIO DISPENSOU OU QUE NÃO COUBERAM NO LIMITE (não cobre): {', '.join(nao)}" if nao else "") +
            ("\nPENDÊNCIAS QUE O USUÁRIO JÁ VAI VER (não reprove por elas):\n" + "\n".join(f"- {p['passo']}: {p['txt']}" for p in f["pend"]) if f["pend"] else ""))


def termina(x):
    """A missão ficou pronta: o que a sua aprovação liberava na trava acaba aqui."""
    if x.get("fecho"):
        x["fecho"].update(passo="", texto="", segue=None, raizes=None)
        missao._licencas(x)


def pergunta(m):
    """O que o celular diz quando ela fecha com pendências."""
    n = len((m.get("fecho") or {}).get("pend") or [])
    return "" if not n else i18n.t("I finished with 1 thing pending. How do I go on?") if n == 1 else i18n.t("I finished with {n} things pending. How do I go on?", n=n)


def como_voltar(m):
    """Você cancelou no meio do rebase: como deixar a branch como estava."""
    f = m.get("fecho") or {}
    if f.get("passo") != "rebase" or not f.get("ponto"):
        return ""
    return i18n.t("A rebase was in progress. To put the branch back where it was, run in the terminal:") + "\n\n```\n" + "\n".join(
        f"git -C {shlex.quote(p)} rebase --abort; git -C {shlex.quote(p)} reset --keep refs/jarbas/{m['id']}/{f['rebases']}" for p in f["ponto"]) + "\n```"


def relato(m, dito):
    """O relatório das etapas é o que conta o que mudou e o que ficou de fora; a última mensagem só fala do último passo."""
    return "\n\n".join(filter(None, [m["fecho"].get("relato"), missao._fim(dito, 900)])) if ativo(m) else dito


def prova(m):
    """A parte da prova que o Jarbas mesmo viu."""
    n = m["fecho"].get("provou") if ativo(m) else 0
    return "" if not n else i18n.t("1 clean cycle on the screen.") if n == 1 else i18n.t("{n} clean cycles in a row on the screen.", n=n)


# ---- o push do fim ----

def refez(m, pasta):
    """Os pontos de volta desta pasta, um por rebase que a missão fez nela."""
    return ((m.get("fecho") or {}).get("pontos") or {}).get(pasta) or []


def trocaria(m, pasta, sha):
    """O commit do servidor que este push trocaria, ou "" num push comum. Só o que já estava na branch antes de um rebase daqui pode ser trocado:
    o que chegou lá de outro lugar o próprio servidor recusa, como sempre foi."""
    if not refez(m, pasta):
        return ""
    la = (missao._git(pasta, "ls-remote", "origin", f"refs/heads/{m['branch']}", timeout=60).split() or [""])[0]
    if not la or _contem(pasta, la, sha):
        return ""
    return la if any(_contem(pasta, la, ponto) for ponto in refez(m, pasta)) else ""


def troca(m, heads):
    """O push do fim troca a versão do servidor em alguma pasta? E quantos dos commits refeitos são de outra pessoa? Sem rede não se sabe, e o push olha de novo."""
    try:
        trocam = {p: la for p, sha in heads.items() if (la := trocaria(m, p, sha))}
        return {"troca": bool(trocam), "deles": deles(m, trocam, heads)}
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return {"troca": False, "deles": 0}


def deles(m, trocam, heads):
    """Os commits do servidor que sobem com outro hash e têm outro autor. O nosso é quem fez o rebase: o git põe o nome dele no último commit."""
    n = 0
    for p, la in trocam.items():
        raiz = m["pronto"]["raizes"].get(p if m.get("assumida") else "")
        nosso = missao._git(p, "log", "-1", "--format=%ce", heads[p])
        n += sum(autor != nosso for autor in missao._git(p, "log", "--format=%ae", la, "--not", heads[p], *filter(None, [raiz])).splitlines())
    return n


def corte(m, pasta, sha):
    """Alguém mandou commits para a branch: o último commit daqui que já estava lá. O rebase troca o número dele, mas não a hora, o autor e o título.
    Só o que vem depois é da missão e falta pôr em cima: os commits que o rebase trouxe da raiz ficam de fora."""
    missao._git(pasta, "fetch", "origin", timeout=180)
    raiz, la, quem = ((m.get("pronto") or {}).get("raizes") or {}).get(""), f"refs/remotes/origin/{m['branch']}", "%at %ae %s"
    so = lambda formato, de, fora: missao._git(pasta, "log", f"--format={formato}", de, "--not", fora, *filter(None, [raiz])).splitlines()
    ja, ponto = set(so(quem, la, sha)), sha
    for linha in so(f"%H {quem}", sha, la):
        ponto, _, este = linha.partition(" ")
        if este in ja:
            return ponto
        ponto += "^"
    return missao._git(pasta, "rev-parse", ponto)


def limpa(m):
    """Subiu: os pontos de volta não servem mais."""
    for p in (f["pasta"] for f in missao._frentes(m)):
        for n in range(1, (m.get("fecho") or {}).get("rebases", 0) + 1):
            subprocess.run(["git", "-C", p, "update-ref", "-d", f"refs/jarbas/{m['id']}/{n}"], capture_output=True, timeout=30)


# ---- o que a tela mostra ----

def publico(m):
    """A faixa: o que falta para fechar e o passo de agora."""
    quer, f = m.get("fechar"), m.get("fecho") or {}
    if not quer:
        return None
    passo, pend = f.get("passo") or "", {p["passo"] for p in f.get("pend") or []}
    feito = {"commit": passo not in {"", "commit"}, "rebase": f.get("rebase"), "simples": f.get("simples"), "validar": f.get("validado") and passo in {"testes", "conferir"}, "testes": f.get("testado") and passo == "conferir"}
    estado = lambda k: "pend" if k in pend else "pulou" if k in (f.get("pulou") or []) else "now" if k == passo else "ok" if feito[k] else ""
    return {"passo": passo, "ciclo": f.get("ciclo", 0), "limpos": f.get("limpos", 0), "meta": quer["limpos"], "max": f.get("max") or quer["max"], "conflitos": (f.get("rebase") or {}).get("conflitos", 0),
            "raiz": nome_da_raiz(m["pronto"]), "passos": [{"k": k, "estado": estado(k)} for k in PASSOS if quer[k]],
            "pend": [{"passo": rotulo(m, p["passo"]), "txt": p["txt"]} for p in f.get("pend") or []], "troca": bool(m.get("troca")), "deles": m.get("deles") or 0}
