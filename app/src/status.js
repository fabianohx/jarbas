// Onde a sessão está, sem perguntar a ela: o que disse por último, há quanto tempo, a última ação e o que falta.
import { t } from './i18n.js'

export function nowOf(s, ago) {
  const left = s.goal?.left || []
  const todo = left.filter((l) => l.who !== 'voce').map((l) => l.item)
  const yours = left.filter((l) => l.who === 'voce').map((l) => l.item)
  const since = s.state === 'trabalhando' ? t('working {ago}', { ago: ago(s.startedAt || s.since) }) : s.state === 'concluida' ? t('done {ago}', { ago: ago(s.since) }) : t('stopped {ago}', { ago: ago(s.since) })
  return {
    head: s.say || s.line || '',
    since,
    act: s.lastAction ? t('last action {ago}: {text}', { ago: ago(s.lastAction.at), text: s.lastAction.text }) : '',
    done: (s.goal?.done || []).slice(-3),
    todo,
    yours,
    left: s.goal ? t('{n} left', { n: todo.length }) : '',
    you: yours.length ? t('next: {item} (yours)', { item: yours[0] }) : t('nothing depends on you now'),
  }
}
