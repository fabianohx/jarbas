// Onde a sessão está, sem perguntar a ela: o que disse por último, há quanto tempo, a última ação e o que falta.
export function nowOf(s, ago) {
  const left = s.goal?.left || []
  const todo = left.filter((l) => l.who !== 'voce').map((l) => l.item)
  const yours = left.filter((l) => l.who === 'voce').map((l) => l.item)
  const since = s.state === 'trabalhando' ? `trabalhando ${ago(s.startedAt || s.since)}` : `${s.state === 'concluida' ? 'concluída' : 'parada'} ${ago(s.since)}`
  return {
    head: s.say || s.line || '',
    since,
    act: s.lastAction ? `última ação ${ago(s.lastAction.at)}: ${s.lastAction.text}` : '',
    done: (s.goal?.done || []).slice(-3),
    todo,
    yours,
    left: s.goal ? `falta ${todo.length}` : '',
    you: yours.length ? `depois: ${yours[0]} (seu)` : 'nada depende de você agora',
  }
}
