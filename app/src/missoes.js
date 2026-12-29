// o que a tela da missão e a lista do botão laranja dizem de cada missão
import { t } from './i18n.js'

export const RUN = ['pensando', 'iniciando', 'trabalhando']
export const YOU = ['duvidas', 'aprovar', 'voce', 'erro']
export function status(m) {
  const n = m.plano?.etapas.length || 0
  return {
    pensando: t('Thinking'), duvidas: t('Has questions for you'), aprovar: t('Waiting for your approval'), iniciando: t('Starting'),
    trabalhando: t('Step {n} of {total}', { n: Math.min(m.etapa || 1, n), total: n }), voce: t('Needs you'), pausada: t('Paused'), erro: t('Stopped by an error'),
    pronta: m.push || m.semCommit || m.semPush ? t('Delivered') : t('Ready, waiting for the push'), cancelada: t('Cancelled'),
  }[m.estado]
}
// a pergunta em aberto, no lugar de só "Precisa de você"
export function pede(m) {
  const txt = { duvidas: m.duvidas?.find((d) => !d.resposta)?.pergunta, voce: m.conversa.findLast((c) => c.quem === 'jarbas')?.txt, erro: m.erro }[m.estado]
  return txt?.replace(/[*`#]/g, '').trim() || status(m)
}
// quem precisa de você primeiro, as pausadas por último
const peso = (m) => (YOU.includes(m.estado) ? 0 : m.estado === 'pausada' ? 2 : 1)
export const abertas = (l) => l.filter((m) => !['pronta', 'cancelada'].includes(m.estado)).sort((a, b) => peso(a) - peso(b))
