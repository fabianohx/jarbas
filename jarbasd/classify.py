"""Classificação da última mensagem de uma sessão parada, com o Haiku e cache por mensagem."""
import hashlib
import json
import os
import re
import subprocess
import threading
from pathlib import Path



def _home():
    """~/.jarbas, ou JARBAS_HOME. O código que está na pasta de uma missão (modo Autônomo no próprio Jarbas) usa a pasta de
    teste dela: dois Jarbas no ~/.jarbas de verdade responderiam as mesmas sessões, e o srv não repassa JARBAS_HOME."""
    if os.environ.get("JARBAS_HOME"):
        return Path(os.environ["JARBAS_HOME"])
    real = Path.home() / ".jarbas"
    here, missoes = Path(__file__).resolve(), (real / "missoes").resolve()
    return missoes / here.relative_to(missoes).parts[0] / "jarbas-teste" if here.is_relative_to(missoes) else real


HOME = _home()
CACHE_PATH = HOME / "cache.json"
MODEL = "haiku"
MAX_CHARS = 4000
WORK_CHARS = 6000
PROMPT_VERSION = "10"  # muda quando o prompt ou o schema mudam, para não usar resposta velha do cache
SKIP_ENV = "JARBAS_SKIP"  # guarda contra recursão nos hooks

SYSTEM = """Você é o Jarbas, assistente que acompanha as sessões do Claude Code do usuário e explica para ele, em português do Brasil, o que cada sessão parada espera dele.
Recebe o pedido do usuário, o que o Claude fez no turno e a última mensagem. Responda só pelo schema. Linguagem simples e direta, sem jargão desnecessário. Nunca invente fatos que não estão no texto.

kind:
- "pergunta": a última mensagem (ou uma PERGUNTA ABERTA) espera uma decisão ou resposta do usuário para seguir (pedido de OK, escolha entre opções, "posso commitar?", seção "Depende de você"). Um "?" dentro de exemplo, citação ou texto de interface NÃO conta.
- "parada": o trabalho não acabou, mas não há pergunta (relatou progresso e parou, ou espera o usuário fazer algo como logar).
- "concluida": entregou o que foi pedido e não espera nada.

trecho: cópia LITERAL, caractere por caractere, da frase que pede a decisão (até 200 caracteres), tirada da última mensagem ou da PERGUNTA ABERTA. Vazio se kind != pergunta.
pergunta: a pergunta reescrita em até 60 caracteres, na voz do Claude, sem nome de branch, arquivo, commit ou caminho (ex.: "Posso commitar e dar push da tela?", "Remover a worktree e a branch do Designer?"). Vazio se kind != pergunta.
porque_seu: por que é decisão do usuário, em até 5 palavras (ex.: "commit e push", "escolha de produto"). Vazio se kind != pergunta.
contexto: uma linha (até 140 caracteres) com o essencial para decidir.
feito: o que a sessão fez neste turno e em que pé está, em 2 a 4 frases curtas, para quem não acompanhou. Diga o que foi testado e o que ficou de fora, se o texto disser.
opcoes: as respostas possíveis (até 4). Se houver PERGUNTA ABERTA, use exatamente os rótulos das opções dela, na mesma ordem. Senão, até 3 respostas curtas (até 4 palavras) que o usuário daria, a recomendada pelo Claude primeiro. recomendada=true só na que o Claude recomendou. efeito: o que acontece se o usuário escolher essa opção, em 1 frase concreta de até 90 caracteres (o que muda, o que se perde ou não, se dá para desfazer). Vazio se kind != pergunta.
jarbas: a recomendação do Jarbas. escolha = o rótulo exato de uma das opcoes. porque = 1 ou 2 frases. Critérios do usuário: o mais simples que resolve; o que é reversível e dentro do escopo pode seguir; commit, push, deploy, apagar dados e mexer em produção pedem cuidado, então diga o que conferir antes. Se discordar do Claude, diga por quê. Vazios se kind != pergunta.
pode_seguir_sozinho: o Jarbas pode dar a escolha dele sem o usuário? true quando a escolha só deixa a sessão continuar um trabalho local e reversível que o usuário já pediu: confirmar "sim, segue", "pode testar", "corrige as duas", "aplica", seguir o plano ou a opção recomendada pelo Claude, rodar testes ou comandos que só leem, escrever rascunho ou spec, tentar de novo. Na dúvida entre duas formas igualmente reversíveis de fazer o que o usuário pediu, true com a recomendada. false quando a escolha autoriza commit, push, deploy, merge, apagar algo, produção, dados reais de clientes, mensagem para pessoas ou gasto; quando a pergunta pede uma informação que só o usuário tem (um dado, um nome, o que ele viu na tela, um resultado que ele conferiu); quando amplia de novo um limite, teto ou orçamento que o usuário fixou; quando depende de login ou ação física do usuário; quando é gosto pessoal de design ou de produto; ou quando kind != pergunta.
outras: o que MAIS a mensagem diz que depende do usuário, além da pergunta principal (outros itens de "Depende de você", pendências que já estavam com ele, ofertas como "posso trocar por X"). Uma linha curta cada (até 90 caracteres), até 5, sem repetir a pergunta nem as opções. Lista vazia se não houver.
parcial: só quando a mensagem pede VÁRIAS decisões e alguma delas é de commit, push, deploy, merge, apagar, produção, mensagem para pessoas, gasto ou login: a resposta, na voz do usuário e em até 240 caracteres, só para as OUTRAS decisões, cada uma com a opção que o Claude recomendou, numeradas como na mensagem (ex.: "1. B. 3. Mantém o nome do menu."). Não cite nem responda as decisões de commit, push, deploy, merge, apagar, produção, mensagem, gasto ou login. Não responda o que só o usuário sabe (um dado, um nome novo que ele precisa inventar, o que ele viu na tela). Vazio se não sobrar decisão assim ou se kind != pergunta.
resumo: o estado da sessão em até 70 caracteres (ex.: "menu de tabelas pronto", "commit 037a0c7 publicado").

Você também é o gerente de projeto da sessão: entende o objetivo e puxa a sessão para ele.
objetivo: o objetivo da sessão em até 120 caracteres, como resultado a entregar (ex.: "Chatbot Nectar AI validado e entregue em feat/chatbot-nectar-ai"). Se houver OBJETIVO DEFINIDO, repita-o. Senão, deduza do RESUMO DA SESSÃO e dos ÚLTIMOS PEDIDOS (o trabalho maior em andamento, não o detalhe do último turno).
mesmo_objetivo: com OBJETIVO DEFINIDO, false só se os últimos pedidos claramente passaram para outro trabalho; nesse caso escreva em objetivo o novo. Sem OBJETIVO DEFINIDO, true.
progresso: o que já está feito em direção ao objetivo, até 5 itens curtos (até 80 caracteres).
falta: o que falta para o objetivo, até 6 itens curtos (até 80 caracteres), na ordem em que deveriam acontecer. Inclua o que a sessão anotou como pendente ou frágil (teste instável, detalhe visual, push). de_quem = "voce" quando depende do usuário (decisão, commit, push, login), senão "sessao".
atingido: true só se o texto mostra o objetivo inteiro entregue e conferido.
proximo: o próximo passo concreto em até 90 caracteres. Vazio se atingido.
proposta: o que o Jarbas mandaria para a sessão, em até 280 caracteres, na voz do usuário, pensando no objetivo e não só na pergunta. Se kind = pergunta: a resposta completa (ex.: "Sim, commita no reloaded. Antes do push, deixa a lista mais visível no tema escuro e roda o teste instável 3 vezes."). Se kind = parada e o objetivo não foi atingido: a instrução para o próximo passo. Junte o que ficou pendente em vez de ignorar. Nunca autorize push, deploy, merge, apagar ou produção se a pergunta não pediu isso. Vazio se kind = concluida e atingido.
regra: se houver INSTRUÇÕES DO USUÁRIO e a situação do Quando de uma delas aconteceu nesta parada (na última mensagem ou na PERGUNTA ABERTA), o id dela, sem os colchetes. Só uma: a mais específica. Na dúvida, vazio. Se kind = pergunta, a instrução só vale quando o Faça dela responde ESSA pergunta: o que a sessão pede é a situação do Quando. Citar o tema de passagem não basta (ex.: uma instrução sobre subir servidor não vale para "Qual layout: A, B ou C?" nem para "Posso commitar?", mesmo que a mensagem fale do servidor). opcao: com PERGUNTA ABERTA, o rótulo exato da opção que a instrução escolhe (vazio se ela não escolhe nenhuma); sem PERGUNTA ABERTA, vazio. Uma instrução marcada BOT vale quando a situação do Quando aconteceu nesta parada, mesmo que a pergunta seja do usuário (ex.: "Posso commitar?" para um bot que revisa antes do commit): o bot só investiga e o Jarbas não responde por isso. Sem instrução que valha: id e opcao vazios.
login: se a sessão parou porque precisa que o usuário entre (faça login) numa tela, a URL dessa tela, copiada do texto (ex.: "http://localhost:7703", "https://feat-x.nectar-reloaded.localhost/login"). Se pede login mas não traz a URL (ex.: "faça login na aba do Claude e me diga logado"), escreva "?". Vazio se não for login."""

SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["pergunta", "parada", "concluida"]},
        "trecho": {"type": "string"},
        "pergunta": {"type": "string"},
        "porque_seu": {"type": "string"},
        "contexto": {"type": "string"},
        "feito": {"type": "string"},
        "opcoes": {"type": "array", "maxItems": 4, "items": {
            "type": "object",
            "properties": {"label": {"type": "string"}, "recomendada": {"type": "boolean"}, "efeito": {"type": "string"}},
            "required": ["label", "recomendada", "efeito"]}},
        "jarbas": {"type": "object",
                   "properties": {"escolha": {"type": "string"}, "porque": {"type": "string"}},
                   "required": ["escolha", "porque"]},
        "pode_seguir_sozinho": {"type": "boolean"},
        "outras": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "parcial": {"type": "string"},
        "resumo": {"type": "string"},
        "objetivo": {"type": "string"},
        "mesmo_objetivo": {"type": "boolean"},
        "progresso": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "falta": {"type": "array", "maxItems": 6, "items": {
            "type": "object", "properties": {"item": {"type": "string"}, "de_quem": {"type": "string", "enum": ["voce", "sessao"]}},
            "required": ["item", "de_quem"]}},
        "atingido": {"type": "boolean"},
        "proximo": {"type": "string"},
        "proposta": {"type": "string"},
        "login": {"type": "string"},
        "regra": {"type": "object", "properties": {"id": {"type": "string"}, "opcao": {"type": "string"}}, "required": ["id", "opcao"]},
    },
    "required": ["kind", "trecho", "pergunta", "porque_seu", "contexto", "feito", "opcoes", "jarbas", "pode_seguir_sozinho", "outras", "parcial", "resumo",
                 "objetivo", "mesmo_objetivo", "progresso", "falta", "atingido", "proximo", "proposta", "login", "regra"],
}


def ask_text(ask):
    """A AskUserQuestion aberta em texto: pergunta e opções com a descrição de cada uma."""
    if not ask:
        return ""
    lines = []
    for q in ask.get("questions") or []:
        lines.append(q.get("question", ""))
        for o in q.get("options") or []:
            desc = o.get("description")
            lines.append(f"- {o.get('label', '')}" + (f": {desc}" if desc else ""))
    return "\n".join(lines)


def language_note():
    """Idioma do que o usuário lê (muda o hash do cache quando ele troca de idioma)."""
    from . import i18n  # aqui dentro: i18n → ajustes → classify, import no topo faria ciclo
    return (f"IDIOMA: escreva em {i18n.name()} os campos que o usuário lê (pergunta, porque_seu, contexto, feito, efeito de cada opção, "
            f"jarbas.porque, outras, resumo, objetivo, progresso, falta, proximo), em vez do idioma indicado acima. Os rótulos das opcoes, "
            f"jarbas.escolha, trecho, regra e login seguem o texto original. Os campos proposta e parcial são mensagens para a sessão: "
            f"escreva no idioma da conversa da sessão.")


def compose(session_name, turn, context=None):
    """O documento que o modelo lê: objetivo, pedido, trabalho do turno, última mensagem e pergunta aberta."""
    work = "\n\n---\n\n".join(turn.get("work") or [])
    ctx = context or {}
    parts = [f"Sessão: {session_name}"]
    if ctx.get("goal"):
        parts.append(f"OBJETIVO DEFINIDO ({'pelo usuário' if ctx.get('source') == 'voce' else 'pelo /goal'}):\n<<<\n{ctx['goal']}\n>>>")
    if ctx.get("recap"):
        parts.append(f"RESUMO DA SESSÃO (escrito pelo Claude Code):\n<<<\n{ctx['recap']}\n>>>")
    if ctx.get("prompts"):
        parts.append("ÚLTIMOS PEDIDOS DO USUÁRIO (mais antigo primeiro):\n<<<\n" + "\n".join(f"- {p}" for p in ctx["prompts"]) + "\n>>>")
    if ctx.get("rules"):
        parts.append("INSTRUÇÕES DO USUÁRIO (valem nesta sessão):\n<<<\n" +
                     "\n".join(f"- [{r['id']}] Quando: {r['quando']} → " + (f"BOT @{r.get('nome') or 'bot'}" + (f" (serve para: {r['proposito']})" if r.get("proposito") else "") + ": investiga e responde por conta própria"
                                if r.get("agente") else f"Faça: {r['faca']}") for r in ctx["rules"]) + "\n>>>")
    parts += [
             f"PEDIDO DO USUÁRIO:\n<<<\n{(turn.get('prompt') or '')[-WORK_CHARS // 3:]}\n>>>",
             f"O QUE O CLAUDE FEZ ANTES (mais antigo primeiro):\n<<<\n{work[-WORK_CHARS:]}\n>>>",
             f"ÚLTIMA MENSAGEM DO CLAUDE:\n<<<\n{(turn.get('text') or '')[-MAX_CHARS:]}\n>>>"]
    if turn.get("ask"):
        parts.append(f"PERGUNTA ABERTA (diálogo de opções, ainda sem resposta):\n<<<\n{ask_text(turn['ask'])}\n>>>")
    parts.append(language_note())
    return "\n\n".join(parts)


_lock = threading.Lock()


def _load_cache():
    try:
        return json.loads(CACHE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save_cache(cache):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False))
    tmp.replace(CACHE_PATH)


def call_haiku(prompt, attempts=2, system=None, schema=None, model=None, timeout=120):
    """Chamada headless e enxuta; às vezes o modelo não devolve a saída estruturada, então tenta de novo."""
    for i in range(attempts):
        try:
            return _call_once(prompt, system or SYSTEM, schema or SCHEMA, model, timeout)
        except RuntimeError:
            if i == attempts - 1:
                raise


def _call_once(prompt, system, schema, model=None, timeout=120):
    result = subprocess.run(
        ["claude", "-p", "--model", model or MODEL, "--no-session-persistence", "--tools", "",
         "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
         "--system-prompt", system, "--output-format", "json", "--json-schema", json.dumps(schema)],
        input=prompt, capture_output=True, text=True, timeout=timeout,
        env={**os.environ, SKIP_ENV: "1"}, cwd=str(HOME),
    )
    payload = json.loads(result.stdout or "{}")
    if result.returncode != 0 or payload.get("is_error") or not payload.get("structured_output"):
        raise RuntimeError((payload.get("result") or result.stderr or "sem saída estruturada")[:300])
    return payload["structured_output"]


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[*`_>#]", "", s or "")).strip().lower()


def guard(result, text):
    """Pergunta só vale se o trecho citado estiver de fato na mensagem; senão o modelo inventou."""
    if result.get("kind") != "pergunta":
        return result
    quote = _norm(result.get("trecho"))
    if len(quote) >= 8 and quote[:80] in _norm(text):
        return result
    return {**result, "kind": "parada", "pergunta": "", "porque_seu": "", "opcoes": [], "jarbas": {"escolha": "", "porque": ""}, "pode_seguir_sozinho": False, "parcial": "", "descartada": True}


def forget(session_id):
    """Reavaliar: esquece a leitura guardada dessa sessão; a próxima rodada chama o modelo de novo."""
    with _lock:
        cache = _load_cache()
        if cache.pop(session_id, None) is not None:
            _save_cache(cache)


def classify(session_id, session_name, turn, context=None, caller=call_haiku):
    """Resultado do cache se o turno (e o objetivo) não mudou; senão chama o modelo e guarda."""
    doc = compose(session_name, turn, context)
    digest = hashlib.sha256((PROMPT_VERSION + doc).encode()).hexdigest()[:16]
    with _lock:
        hit = _load_cache().get(session_id)
    if hit and hit.get("hash") == digest:
        return hit["result"]
    HOME.mkdir(parents=True, exist_ok=True)
    result = caller(doc)
    if not turn.get("ask"):  # a pergunta aberta é fato; texto livre precisa do trecho literal
        result = guard(result, turn.get("text") or "")
    with _lock:
        cache = _load_cache()
        cache[session_id] = {"hash": digest, "result": result}
        _save_cache(cache)
    return result
