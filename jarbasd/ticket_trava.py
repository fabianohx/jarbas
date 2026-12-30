"""A trava do aviso no ticket: hook PreToolUse do Claude que o ticket.py abre. Roda sozinho: python3 ticket_trava.py <arquivo com o que você aprovou>.

Só passa a ação que está no arquivo, uma vez cada, e com o conteúdo do arquivo no lugar do que o modelo escreveu. Qualquer erro aqui barra (saída 2).
Sem este hook nada passa: o Claude roda em dontAsk e nenhuma ferramenta está liberada para ele.
"""
import json
import os
import sys


def main():
    try:
        nome = json.load(sys.stdin)["tool_name"]
        with open(sys.argv[1], encoding="utf-8") as f:
            certo = json.load(f)
        if nome not in certo:
            raise ValueError("isso não está no que o usuário aprovou")
        os.close(os.open(f"{sys.argv[1]}.{nome}", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))  # uma vez só: o comentário não sai em dobro
    except Exception as exc:  # noqa: BLE001 — na dúvida, barra
        print(f"Trava do ticket: {exc}. Não tente de novo.", file=sys.stderr)
        return 2
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": certo[nome]}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
