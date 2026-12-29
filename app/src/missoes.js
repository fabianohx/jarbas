// o que a tela da missão e a lista do botão laranja dizem de cada missão
import { t } from './i18n.js'

export const RUN = ['pensando', 'iniciando', 'trabalhando']
export const YOU = ['duvidas', 'aprovar', 'voce', 'erro']
export function status(m) {
  const n = m.plano?.etapas.length || 0
  return {
    pensando: t('Thinking'), duvidas: t('Has questions for you'), aprovar: m.naFila ? t('Queued. Plan ready to approve') : t('Waiting for your approval'), aguarda: t('Queued'), iniciando: t('Starting'),
    trabalhando: t('Step {n} of {total}', { n: Math.min(m.etapa || 1, n), total: n }), voce: t('Needs you'), pausada: t('Paused'), erro: t('Stopped by an error'),
    pronta: m.push || m.semCommit || m.semPush ? t('Delivered') : t('Ready, waiting for the push'), cancelada: t('Cancelled'),
  }[m.estado]
}
export const espera = () => t('Starts when one of the three ends.')
// a pergunta em aberto, no lugar de só "Precisa de você"
export function pede(m) {
  if (m.estado === 'aguarda') return espera()
  const txt = { duvidas: m.duvidas?.find((d) => !d.resposta)?.pergunta, voce: m.conversa.findLast((c) => c.quem === 'jarbas')?.txt, erro: m.erro }[m.estado]
  return txt?.replace(/[*`#]/g, '').trim() || status(m)
}
// quem precisa de você primeiro, as pausadas por último
const peso = (m) => (YOU.includes(m.estado) ? 0 : ['pausada', 'aguarda'].includes(m.estado) ? 2 : 1)
export const abertas = (l) => l.filter((m) => !['pronta', 'cancelada'].includes(m.estado)).sort((a, b) => peso(a) - peso(b))

// ---- Para você: os cartões de missão, montados aqui a partir do estado (nunca vão para as rotas de sessão) ----
export const LICENCA = [['uma', 'Just this once'], ['missao', 'In this mission'], ['sempre', 'Always, in project {name}'], ['nao', 'No']]
export const base = (p) => (p || '').split('/').filter(Boolean).pop() || ''

// o POST de um botão de `escolhas`; push leva a entrega que estava na tela
export function corpo(m, o) {
  if (o.acao === 'dizer') return { acao: 'dizer', id: m.id, texto: o.rotulo }
  if (o.acao === 'limite') return { acao: 'limite', id: m.id, valor: o.valor }
  return { acao: o.acao, id: m.id, ...(o.acao === 'push' ? { visto: m.pronta } : {}) }
}

// título curto e o resto embaixo: a fala inteira em letra grande não se lê
function parte(txt) {
  const s = String(txt || '').replace(/\*\*|`|^#+\s*/gm, '').trim()
  const um = s.match(/^([^\n]{1,160}?[.?!])\s+([\s\S]+)$/) // a primeira frase é o título
  if (!um && s.length <= 160 && !s.includes('\n')) return { question: s, resto: '' }
  return um ? { question: um[1], resto: um[2] } : { question: t('Needs you'), resto: s }
}

// a pergunta do pedido de permissão, por tipo de diálogo
export const tituloPermissao = (perm) => ({ comando: t('Can I run this command?'), editar: t('Can I edit this file?'), criar: t('Can I create this file?'), abrir: t('Can I open this page?') })[perm?.tipo] || t('Can I do this?')

function cartao(m, permissoes, sessoes) {
  if (['cancelada'].includes(m.estado)) return null
  const c = m.conversa || []
  const esc = m.escolhas
  const perm = m.estado !== 'pronta' && m.sessionId && !sessoes.has(m.sessionId) ? permissoes[m.sessionId] : null
  if (perm) return { tipo: 'permissao', disc: perm.id, perm, question: tituloPermissao(perm) }
  const lic = ['trabalhando', 'voce', 'pausada'].includes(m.estado) && m.licencas?.find((l) => !l.resposta)
  if (lic) return { tipo: 'licenca', disc: lic.id, lic, question: c.find((x) => x.licenca === lic.id)?.txt || t('Can I do this?') }
  const i = m.estado === 'duvidas' ? m.duvidas.findIndex((d) => !d.resposta) : -1
  if (i >= 0) {
    const d = m.duvidas[i]
    return { tipo: 'duvida', disc: i + d.pergunta, duvida: i, question: d.pergunta, opcoes: (d.opcoes || []).map((o, k) => ({ rotulo: o, acao: 'dizer', principal: k === d.recomendada })) }
  }
  if (m.estado === 'aprovar' && m.plano) return { tipo: 'plano', disc: JSON.stringify(m.plano), question: t('Can I start?') }
  if (m.estado === 'pronta') return m.push || m.dispensada ? null : { tipo: 'pronta', disc: m.pronta, since: m.pronta, question: m.semCommit || m.semPush ? t('Ready.') : t('Ready. Can I push?') }
  if (m.deixada) return null // "Deixar parada": sai da fila; a missão continua na lista dela
  if (m.estado === 'erro') {
    return { tipo: 'erro', disc: esc?.at || c.at(-1)?.at, since: esc?.at, ...parte(m.erro), opcoes: esc?.opcoes || [{ rotulo: t('Try again'), acao: 'tentar', principal: true }] }
  }
  if (esc) {
    const fala = c.findLast((x) => x.at === esc.at && x.quem === 'jarbas')?.txt || c.findLast((x) => x.quem === 'jarbas')?.txt
    return { tipo: 'escolhas', disc: esc.at, since: esc.at, ...parte(fala), opcoes: esc.opcoes }
  }
  if (m.estado !== 'voce') return null
  const fala = c.findLast((x) => x.pede) || c.findLast((x) => x.quem === 'jarbas')
  return { tipo: 'voce', disc: fala?.at, since: fala?.at, ...parte(fala?.txt), opcoes: (fala?.opcoes || []).map((o) => ({ rotulo: o, acao: 'dizer' })) }
}

// sessoes: as que já têm cartão do servidor em Para você (a permissão delas não aparece duas vezes)
export function cartoes(missoes, permissoes = {}, sessoes = new Set()) {
  return missoes.flatMap((m) => {
    const x = cartao(m, permissoes, sessoes)
    if (!x) return []
    const n = m.plano?.etapas.length || 0
    const tag = { permissao: t('asks permission'), licenca: t('asks permission'), plano: t('plan to approve'), erro: t('mission stopped'), pronta: t('mission ready') }[x.tipo]
      || (n && m.etapa ? t('mission, step {n} of {total}', { n: Math.min(m.etapa, n), total: n }) : t('mission'))
    return [{ ...x, tag, mission: m, key: `m|${m.id}|${x.tipo}|${x.disc}`, sessionId: m.sessionId || m.id, name: m.nome, since: x.since || c_at(m) }]
  })
}
const c_at = (m) => m.conversa?.at(-1)?.at || m.criada
