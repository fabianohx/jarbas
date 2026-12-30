<script>
import { ref as guarda, watch as vigia } from 'vue'
// por missão e fora da tela: sair para Sessões no meio do envio não perde o texto, o erro nem a espera
const rascunhos = guarda({})
const erros = guarda({})
const enviando = guarda({})
const teto = guarda(10)
const notas = guarda({}) // o que você escreveu para cada sessão: não se mistura com a tarefa nova
const pedido = guarda(localStorage.getItem('jarbas.pedido') || '')
vigia(pedido, (v) => localStorage.setItem('jarbas.pedido', v))
</script>

<script setup>
// Modo Autônomo: entregar uma tarefa e acompanhar a missão. Mockup aprovado: docs/mockups/autonomo/lov/index.html.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Entrega from './Entrega.vue'
import Faixa from './Faixa.vue'
import Permissao from './Permissao.vue'
import Pronto from './Pronto.vue'
import TelaViva from './TelaViva.vue'
import Texto from './Texto.js'
import { motivo, post } from './api.js'
import { useEspelho } from './espelho.js'
import { locale, t, tn } from './i18n.js'
import { abertas, aprova, base, comPendencias, corpo, entram, espera, LICENCA, pendencias, RUN, semRecado, status, tituloPermissao, YOU } from './missoes.js'
import MissoesBotao from './MissoesBotao.vue'

const props = defineProps({
  lendo: Boolean, // o estado ainda não chegou: não dá para saber se a missão da URL existe
  missoes: { type: Array, default: () => [] },
  selected: { type: String, default: null },
  projeto: { type: String, default: '' }, // veio da tela de uma sessão: a pasta dela
  sessao: { type: Object, default: null }, // { id, name }: assumir esta sessão, em vez de abrir outra
  canAnswer: Boolean,
  permissoes: { type: Object, default: () => ({}) },
  sessoes: { type: Array, default: () => [] },
  aba: { type: String, default: '' }, // a aba com que abrir ("Ver as mudanças")
})
const emit = defineEmits(['open', 'leave', 'settings', 'projeto', 'solta', 'teclado'])

// ---- início ----
const projetos = ref([])
const proj = ref('')
// o erro e a espera são de cada missão, ou da sessão a assumir ('' é a tarefa nova): trocar no meio do envio não leva um nem outro
const aqui = computed(() => props.selected || props.sessao?.id || '')
const msg = computed({ get: () => erros.value[aqui.value] || '', set: (v) => { erros.value[aqui.value] = v } })
const busy = computed(() => !!enviando.value[aqui.value])
const nomeProj = (p) => (projetos.value.some((x) => x !== p && base(x) === base(p)) ? `${base(p)} (${base(p.slice(0, p.lastIndexOf('/')))})` : base(p)) // nome repetido: mostra a pasta de cima
function pickProject() {
  const want = props.projeto || localStorage.getItem('jarbas.projeto') || ''
  const hit = projetos.value.filter((p) => want === p || want.startsWith(p + '/')).sort((a, b) => b.length - a.length)[0]
  if (!hit && props.projeto) projetos.value.unshift(props.projeto)
  proj.value = hit || props.projeto || projetos.value[0] || ''
}
onMounted(async () => {
  try { projetos.value = (await (await fetch('/api/missao/projetos')).json()).projetos || [] } catch { msg.value = t('No connection to Jarbas.') }
  pickProject()
})
watch(() => props.projeto, pickProject)
function escolheu() { // a escolha feita aqui vale mais que a pasta da sessão de onde você veio
  localStorage.setItem('jarbas.projeto', proj.value)
  emit('projeto', proj.value)
}

async function call(body) {
  const id = body.id || body.sessao || ''
  if (enviando.value[id]) return null
  enviando.value[id] = true
  erros.value[id] = ''
  const antes = JSON.stringify(doEstado.value)
  try {
    const { missao } = await post('/api/missao', body)
    if (body.id && body.id === props.selected && antes === JSON.stringify(doEstado.value)) fresca.value = { id: body.id, missao, antes }
    if (!body.id) fresca.value = { id: missao.id, missao, antes: 'null' } // recém-criada: aparece antes de o estado geral trazer
    return missao
  } catch (e) { erros.value[id] = e.message; return null } finally { enviando.value[id] = false }
}
const extra = computed({ get: () => (props.sessao ? notas.value[props.sessao.id] || '' : pedido.value), set: (v) => { if (props.sessao) notas.value[props.sessao.id] = v; else pedido.value = v } })
const podeIr = computed(() => props.canAnswer && !busy.value && (props.sessao ? true : !!extra.value.trim() && !!proj.value))
async function start() {
  if (!podeIr.value) return
  const v = extra.value, onde = aqui.value, sid = props.sessao?.id
  const m = await call(props.sessao ? { acao: 'criar', pedido: v, sessao: props.sessao.id, teto: teto.value } : { acao: 'criar', pedido: v, projeto: proj.value, teto: teto.value })
  if (!m) return
  if (!sid) localStorage.setItem('jarbas.projeto', proj.value)
  if (sid && notas.value[sid] === v) notas.value[sid] = '' // o que você digitou depois de enviar fica
  if (!sid && pedido.value === v) pedido.value = ''
  if (aqui.value !== onde) return // você já abriu outra: a nova aparece na lista e no botão da missão
  emit('solta')
  emit('open', m.id)
}
const tail = (m) => (m.naFila && ['aprovar', 'aguarda'].includes(m.estado)) ? espera() : m.conversa.filter((c) => c.quem === 'jarbas').slice(-3).map((c) => c.txt).join('\n') || m.conversa[0]?.txt || ''

// ---- a missão aberta ----
// o que o servidor respondeu vale na hora; o estado geral demora alguns segundos e só assume quando a missão mudar nele
const doEstado = computed(() => props.missoes.find((x) => x.id === props.selected) ?? null)
const fresca = ref(null)
const m = computed(() => (fresca.value?.id === props.selected ? fresca.value.missao : doEstado.value))
watch(() => JSON.stringify(doEstado.value), (v) => { if (fresca.value && v !== fresca.value.antes) fresca.value = null })
const emCurso = computed(() => abertas(props.missoes))
const chama = computed(() => emCurso.value.find((x) => x.id !== props.selected && YOU.includes(x.estado)) ?? null) // outra missão precisa de você
const tab = ref('')
const cel = ref(false)
const picking = ref(false)
const texto = computed({ get: () => rascunhos.value[props.selected] || '', set: (v) => { rascunhos.value[props.selected] = v } })
const input = ref(null)
const log = ref(null)
const cancelAsk = ref(false)
const VAZIO = { servidor: null, arquivos: [], artefato: null, testando: null }
const got = ref(VAZIO)
const mock = ref(false) // na prévia: o artefato (o que foi planejado) no lugar do browser (o que foi feito)
const screen = ref([])
const termErr = ref('')
const term = ref(null)
const narrow = window.matchMedia('(max-width: 820px)')
const { lines, vars } = useEspelho(term, () => screen.value, { estreita: () => narrow.matches })
const temTela = computed(() => m.value?.plano?.tem_tela !== false)
const TABS = computed(() => [['conversa', t('Conversation'), true], ...(temTela.value ? [['previa', t('Preview')]] : []), ['terminal', t('Terminal')], ['mudancas', t('Changes')]])
const visto = (id) => { if (!enviando.value[id || '']) erros.value[id || ''] = '' } // se o envio ainda corre, o erro espera você voltar
onBeforeUnmount(() => visto(aqui.value))
watch(() => props.sessao?.id, (_, saiu) => visto(saiu)) // o erro de assumir a sessão não é da tarefa nova
const reset = (_, saiu) => {
  if (saiu !== undefined) visto(saiu)
  tab.value = (saiu === undefined && props.aba) || (narrow.matches ? 'conversa' : m.value?.estado === 'pronta' ? 'mudancas' : temTela.value ? 'previa' : 'terminal')
  got.value = VAZIO
  abertos.value = {}
  limAberto.value = false
  screen.value = []
  termErr.value = ''
  cel.value = picking.value = cancelAsk.value = mock.value = false
}
// Mudanças: tocar no arquivo abre o que mudou nele
const abertos = ref({}) // nome → { lendo, erro, linhas, cortado }
const limAberto = ref(false)
async function abre(nome) {
  if (abertos.value[nome]) { delete abertos.value[nome]; return }
  le(nome)
}
async function le(nome) {
  const id = props.selected
  abertos.value[nome] = { lendo: true }
  let res
  try {
    const r = await fetch(`/api/missao/${id}/diff?arquivo=${encodeURIComponent(nome)}`)
    const data = await r.json().catch(() => ({}))
    if (!r.ok || !data.linhas) throw new Error(motivo(data) || t("Couldn't read this file."))
    res = data
  } catch (e) { res = { erro: e instanceof TypeError ? t('No connection to Jarbas. Try again.') : e.message } }
  if (id === props.selected && abertos.value[nome]) abertos.value[nome] = res
}
watch(() => props.selected, reset, { immediate: true })
watch(() => !!m.value, (veio) => { if (veio) reset() }) // aberta por link: a aba certa só se sabe quando a missão chega
// abriu estreito, na Conversa, e alargou: a conversa já fica ao lado, então o painel mostra a prévia
const alargou = () => { if (!narrow.matches && tab.value === 'conversa') tab.value = temTela.value ? 'previa' : 'terminal' }
narrow.addEventListener('change', alargou)
onBeforeUnmount(() => narrow.removeEventListener('change', alargou))
watch(temTela, (v) => { if (!v && tab.value === 'previa') tab.value = 'terminal' })

const worked = computed(() => ['trabalhando', 'voce', 'pausada', 'pronta', 'erro', 'cancelada'].includes(m.value?.estado) && !!m.value.branch)
let timer = null, volta = 0
async function poll() {
  clearTimeout(timer)
  const minha = ++volta // trocou de aba ou saiu no meio de uma leitura: a de antes não agenda outra
  const id = props.selected
  if (id && worked.value && !document.hidden) {
    if (tab.value === 'terminal') {
      try {
        const r = await post('/api/session', { sessionId: m.value.sessionId })
        if (id === props.selected) { screen.value = r.screen || []; termErr.value = '' }
      } catch (e) { if (id === props.selected) termErr.value = e.message }
    } else {
      try {
        const r = await fetch('/api/missao/' + id)
        if (r.ok && id === props.selected) got.value = await r.json()
      } catch { /* a próxima volta tenta de novo */ }
    }
  }
  if (minha === volta) timer = setTimeout(poll, 3000)
}
watch([() => props.selected, tab, worked], poll, { immediate: true })
onBeforeUnmount(() => { volta++; clearTimeout(timer); document.body.style.overflow = '' })
// o terminal abre no fim e segue nele; quem rolou para cima para ler fica onde está
watch([term, screen], ([el], [antes]) => {
  if (el && (el !== antes || noFim(el))) nextTick(() => { el.scrollTop = el.scrollHeight })
})
watch(() => !!m.value, (on) => { document.body.style.overflow = on ? 'hidden' : '' }, { immediate: true })

// a prévia: iframe no Mac; pela aba do Jarbas no iPhone (*.localhost não abre lá), para apontar e quando a página não deixa
const local = /(^|\.)localhost$/.test(location.hostname)
const verMock = computed(() => !!got.value.artefato && (mock.value || (!got.value.servidor && !got.value.testando)))
watch(() => got.value.artefato?.v, (v) => { if (v && !got.value.artefato.aprovado) mock.value = true }) // proposta nova para você escolher: aparece sozinha
watch(() => got.value.artefato?.aprovado, (v) => { if (v) mock.value = false }) // aprovado: volta para a tela de verdade assim que ela existir
const testando = computed(() => (picking.value ? null : got.value.testando))
const emFrame = computed(() => local && got.value.servidor?.iframe && !picking.value && !testando.value)
const licenca = (id) => m.value.licencas?.find((l) => l.id === id && !l.resposta)
const libera = (id, resposta) => call({ acao: 'licenca', id: m.value.id, licenca: id, resposta })

// a conversa: a dúvida não fica em conversa, só a sua resposta; aqui cada uma volta para antes da resposta dela
const items = computed(() => {
  if (!m.value) return []
  const c = m.value.conversa
  const done = m.value.duvidas.filter((d) => d.resposta)
  const whole = c.length < 100
  return c.flatMap((x, i) => {
    const q = whole && i > 0 && i <= done.length ? [{ key: `d${i}`, quem: 'jarbas', txt: done[i - 1].pergunta }] : []
    return [...q, { ...x, key: x.quem + x.at }]
  })
})
const lastAsk = computed(() => (m.value?.estado === 'voce' ? items.value.findLastIndex((x) => x.pede) : -1))
const doubt = computed(() => (m.value?.estado === 'duvidas' ? m.value.duvidas.find((d) => !d.resposta) : null))
const semResposta = computed(() => (doubt.value ? m.value.duvidas.filter((d) => !d.resposta) : []))
const recomendada = (d) => d.opcoes?.[d.recomendada] ?? d.opcoes?.[0] ?? t('What Jarbas recommends')
const aprovada = computed(() => !['pensando', 'duvidas', 'aprovar', 'pronta'].includes(m.value?.estado) && !!m.value?.plano && (m.value.etapa > 0 || m.value.conversa.some((c) => c.aprovou))) // já saiu do plano: a faixa diz o que falta
const down = () => nextTick(() => { if (log.value) log.value.scrollTop = log.value.scrollHeight })
const noFim = (el = log.value) => !el || el.scrollHeight - el.scrollTop - el.clientHeight < 80
// segue a conversa até o fim só quando chega algo novo, e sem puxar quem rolou para cima para ler
watch([() => props.selected, () => m.value?.conversa.at(-1)?.at, () => m.value?.estado, () => doubt.value?.pergunta], ([id, at], [antesId, antesAt] = []) => {
  if (id !== antesId || noFim() || (at !== antesAt && m.value?.conversa.at(-1)?.quem === 'voce')) down()
}, { immediate: true })
watch(tab, (k) => { if (k === 'conversa') down() })

// ---- botões das paradas (`escolhas`), limite, sinal de vida e tempo ----
const escolhas = computed(() => m.value?.escolhas?.opcoes?.length ? m.value.escolhas : null)
const comEscolhas = computed(() => (escolhas.value && m.value.estado !== 'pronta' ? items.value.findLastIndex((x) => x.quem === 'jarbas' && x.at === escolhas.value.at) : -1)) // na pronta, os botões vão no cartão do fim
const escolhe = (o) => call(corpo(m.value, o))
const perm = computed(() => (m.value && !['pronta', 'cancelada'].includes(m.value.estado) && props.permissoes[m.value.sessionId]) || null)
const noTerminal = computed(() => !perm.value && !!m.value?.sessionId && props.sessoes.some((s) => s.sessionId === m.value.sessionId && s.state === 'espera'))
const agora = ref(Date.now())
const relogio = setInterval(() => (agora.value = Date.now()), 1000)
onBeforeUnmount(() => clearInterval(relogio))
function dura(desde, ate = agora.value) {
  const s = Math.max(0, Math.round((ate - Date.parse(desde)) / 1000))
  if (s < 60) return t('{n} s', { n: s })
  const min = Math.floor(s / 60)
  return min < 60 ? t('{n} min', { n: min }) : t('{h} h {m} min', { h: Math.floor(min / 60), m: min % 60 })
}
const podePush = computed(() => m.value?.estado === 'pronta' && !m.value.push && !m.value.semCommit && !m.value.semPush)
const pct = (n) => (n || 0).toLocaleString(locale())
const gasto = computed(() => {
  if (!worked.value) return ''
  const p = m.value.teto ? t('{n}% of {limit}%', { n: pct(m.value.gasto), limit: m.value.teto }) : t('{n}%, no limit', { n: pct(m.value.gasto) })
  const tempo = m.value.inicio && RUN.includes(m.value.estado) ? dura(m.value.inicio) : ''
  return tempo ? `${tempo}, ${p}` : t('used {what}', { what: p })
})
const vida = computed(() => (m.value?.estado === 'trabalhando' && m.value.vida?.txt ? m.value.vida : null))
const LIMITES = [15, 20, 30, 50, 0]
const limBtn = ref(null)
const limEl = ref(null)
function fechaLim(foco = true) {
  limAberto.value = false
  if (foco) nextTick(() => limBtn.value?.focus())
}
const foraLim = (e) => { if (!limEl.value?.contains(e.target) && !limBtn.value?.contains(e.target)) fechaLim(!e.target.closest('button, a, input, textarea, select')) } // tocou em outro campo: o foco fica nele
const escLim = (e) => { if (e.key === 'Escape') { e.preventDefault(); fechaLim() } }
const ouveLim = (on) => { for (const [n, f] of [['click', foraLim], ['keydown', escLim]]) document[on ? 'addEventListener' : 'removeEventListener'](n, f) }
watch(limAberto, async (on) => {
  ouveLim(on)
  if (on) { await nextTick(); (limEl.value?.querySelector('[aria-pressed=true]:not(:disabled)') ?? limEl.value?.querySelector('button:not(:disabled)'))?.focus() }
})
onBeforeUnmount(() => ouveLim(false))
const limite = async (valor) => { if (await call({ acao: 'limite', id: m.value.id, valor })) fechaLim() }

// visto: o OK vale para o plano ou a entrega que estava nesta tela
const act = (acao) => call(acao === 'aprovar' ? aprova(m.value) : corpo(m.value, { acao }))
// Os botões trocam de lugar quando algo é respondido ou chega: "Dar push" nasce onde estava "Pausar", e a próxima dúvida ou licença
// onde estava a que você respondeu. Um toque atrasado não pode decidir outra coisa.
const mudou = ref(false)
let assenta = null
watch(() => [m.value?.id, m.value?.estado, !!chama.value, doubt.value?.pergunta, items.value[lastAsk.value]?.key, m.value?.estado === 'aprovar' && JSON.stringify([m.value.plano, m.value.pronto]), JSON.stringify(m.value?.escolhas), perm.value?.id, ...(m.value?.licencas || []).filter((l) => !l.resposta).map((l) => l.id)].join('|'), (e, antes) => { // texto: só dispara quando muda, e não a cada estado novo
  clearTimeout(assenta)
  mudou.value = e.split('|')[0] === antes.split('|')[0]
  if (mudou.value) assenta = setTimeout(() => { mudou.value = false }, m.value.estado === 'pronta' ? 1500 : 1000)
})
async function say(txt) {
  const duvida = doubt.value ? m.value.duvidas.indexOf(doubt.value) : undefined
  if (await call({ acao: 'dizer', id: m.value.id, texto: txt, duvida })) return true
}
async function send() {
  const v = texto.value.trim()
  const id = props.selected
  if (v && (await say(v)) && (rascunhos.value[id] || '').trim() === v) rascunhos.value[id] = ''
}
const canSay = computed(() => props.canAnswer && ['duvidas', 'aprovar', 'aguarda', 'iniciando', 'trabalhando', 'voce', 'pausada', 'pronta'].includes(m.value.estado) && !m.value.push)
async function cancel() {
  if (!cancelAsk.value) return (cancelAsk.value = true)
  cancelAsk.value = false
  const id = props.selected
  if ((await act('cancelar')) && id === props.selected) emit('leave')
}
function point() {
  picking.value = !picking.value
  if (picking.value) { tab.value = 'previa'; mock.value = false }
}
function picked(el) {
  if (!picking.value) return // desligou o Apontar antes da resposta
  picking.value = false
  const where = [el.selector?.split(' > ').slice(-2).join(' > '), el.vue || el.component].filter(Boolean).join(', ')
  texto.value = t('At this point ({where}): ', { where }) + texto.value
  if (narrow.matches) tab.value = 'conversa'
  nextTick(() => input.value?.focus())
}
const enter = (e, fn) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); fn() } }
const head = computed(() => ({ previa: '', terminal: m.value.tmux || '', mudancas: got.value.arquivos.length ? tn(got.value.arquivos.length, '{n} file', '{n} files') : m.value.branch || '' })[tab.value])
const placeholder = computed(() => (m.value.estado === 'duvidas' ? t('Or write your answer') : m.value.estado === 'voce' ? t('Write your answer') : ['aprovar', 'aguarda'].includes(m.value.estado) ? t('What should change in the plan?') : t('Ask for a change')))
</script>

<template>
  <main v-if="!m && selected && lendo" class="main solo"><p class="fq-empty-t">{{ t('Reading the sessions…') }}</p></main>
  <main v-else-if="!m" class="main solo ms-home">
    <section class="ms-hero">
      <h1>{{ sessao ? t('Take over {name}', { name: sessao.name || '…' }) : t('What do you want done?') }}</h1>
      <p v-if="sessao" class="ms-sub">{{ t('Jarbas reads the conversation and shows you the plan before starting. Same session, same branch.') }}</p>
      <form class="ms-box" @submit.prevent="start">
        <textarea v-model="extra" :aria-label="t('Task')" :placeholder="sessao ? t('Anything to add? You can leave it empty.') : t('Describe the result. Jarbas clears up its questions before starting.')" maxlength="8000" @keydown="enter($event, start)"></textarea>
        <div class="ms-bar">
          <button v-if="sessao" type="button" class="ms-pk" @click="emit('solta')">{{ t('Start a new task instead') }}</button>
          <label v-else class="ms-pk"><span>{{ t('Project: {name}', { name: nomeProj(proj) || '…' }) }}</span><select v-model="proj" :aria-label="t('Project')" @change="escolheu"><option v-for="p in projetos" :key="p" :value="p">{{ nomeProj(p) }}</option></select></label>
          <label class="ms-pk"><span>{{ t('Up to {n}% of the week', { n: teto }) }}</span><select v-model.number="teto" :aria-label="t('Weekly quota limit')"><option v-for="n in [3, 5, 10, 20, 30]" :key="n" :value="n">{{ n }}%</option></select></label>
          <button type="button" class="ms-pk" @click="emit('settings')">{{ t('Skills by task type') }}</button>
          <button class="ms-snd" :aria-label="t('Start')" :disabled="!podeIr"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" /></svg></button>
        </div>
      </form>
      <p v-if="msg" class="ms-err" role="status">{{ msg }}</p>
    </section>
    <section v-if="missoes.length" class="ms-list">
      <h2>{{ t('Missions') }}</h2>
      <div class="ms-gr">
        <button v-for="x in missoes" :key="x.id" type="button" @click="emit('open', x.id)">
          <div class="ms-th">{{ tail(x) }}</div>
          <b><i v-if="RUN.includes(x.estado)" class="ms-ring sm" aria-hidden="true"></i><i v-else-if="YOU.includes(x.estado)" class="ms-dot" aria-hidden="true"></i>{{ x.nome }}</b>
          <small>{{ status(x) }}</small>
        </button>
      </div>
    </section>
  </main>

  <div v-else class="ms-ws" :class="{ c: tab === 'conversa' }" role="dialog" aria-modal="true" :aria-label="m.nome">
    <header class="ms-wt">
      <div class="ms-l">
        <button type="button" class="close" :aria-label="t('Back')" @click="emit('leave')"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg></button>
        <h1>{{ m.nome }}</h1>
      </div>
      <div class="ms-tb" role="tablist" :aria-label="t('Mission parts')">
        <button v-for="[k, lb, mv] in TABS" :key="k" type="button" role="tab" :aria-selected="tab === k" :class="{ on: tab === k, mv }" @click="tab = k">{{ lb }}</button>
      </div>
      <div class="ms-r">
        <span v-if="gasto">{{ gasto }}</span>
        <button v-if="!['pronta', 'cancelada'].includes(m.estado)" type="button" class="btn text sm" :disabled="!canAnswer || busy || mudou" @click="cancel" @blur="cancelAsk = false">{{ cancelAsk ? t('Cancel it?') : t('Cancel') }}</button>
        <button v-if="['trabalhando', 'pausada'].includes(m.estado)" type="button" class="btn text sm" :disabled="!canAnswer || busy || mudou" @click="act('pausar')">{{ m.estado === 'pausada' ? t('Continue') : t('Pause') }}</button>
        <button v-if="podePush && !escolhas && !m.fecho?.troca && !m.ticket" type="button" class="btn rec sm" :disabled="!canAnswer || busy || mudou" @click="act('push')">{{ t('Push') }}</button>
        <button v-if="!['pronta', 'cancelada'].includes(m.estado)" ref="limBtn" type="button" class="eng" :aria-label="t('Mission limit')" aria-haspopup="dialog" :aria-expanded="limAberto" @click="limAberto = !limAberto"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h9M17 7h3M4 17h3M11 17h9" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" /></svg></button>
      </div>
      <div v-if="limAberto && !['pronta', 'cancelada'].includes(m.estado)" ref="limEl" class="lim" role="dialog" :aria-label="t('Mission limit')">
        <h2>{{ t('Limit of this mission') }}</h2>
        <p>{{ t('How much of your weekly quota it can use. It has used {n}%.', { n: pct(m.gasto) }) }}</p>
        <div class="lim-o"><button v-for="n in LIMITES" :key="n" type="button" :aria-pressed="(m.teto || 0) === n" :disabled="!canAnswer || busy || (n > 0 && n <= (m.gasto || 0))" @click="limite(n)">{{ n ? n + '%' : t('No limit') }}</button></div>
        <p v-if="busy" class="lim-s" role="status">{{ t('Sending…') }}</p>
        <p v-if="msg" class="ms-err" role="status">{{ msg }}</p>
      </div>
      <MissoesBotao v-if="chama" :missoes="emCurso" :alvo="chama" :resumo="t('needs you')" :atual="m.id" @open="(id) => emit('open', id)" />
    </header>

    <section class="ms-lc" :aria-label="t('Conversation')">
      <Faixa v-if="aprovada" :mission="m" @abre="noFim() && down()" />
      <div ref="log" class="ms-lg" aria-live="polite">
        <template v-for="(x, i) in items" :key="x.key">
          <div v-if="x.licenca && licenca(x.licenca)" class="ms-ask">
            <p>{{ x.txt }}</p>
            <p v-if="licenca(x.licenca).motivo" class="ms-why">{{ licenca(x.licenca).motivo }}</p>
            <code class="ms-cmd">{{ licenca(x.licenca).o_que }}</code>
            <div v-if="['trabalhando', 'voce', 'pausada'].includes(m.estado)" class="ms-op"><button v-for="[k, l] in LICENCA" :key="k" type="button" :class="{ rc: k === 'missao' }" :disabled="!canAnswer || busy || mudou" @click="libera(x.licenca, k)">{{ t(l, { name: base(m.projeto) }) }}</button></div>
          </div>
          <div v-else-if="i === comEscolhas" class="ms-ask">
            <Texto :txt="x.txt" />
            <div class="ms-op"><button v-for="(o, k) in escolhas.opcoes" :key="k" type="button" :class="{ rc: o.principal }" :disabled="!canAnswer || busy || mudou" @click="escolhe(o)">{{ o.rotulo }}</button></div>
          </div>
          <div v-else-if="i === lastAsk && !escolhas" class="ms-ask">
            <Texto :txt="x.txt" />
            <div v-if="x.opcoes" class="ms-op"><button v-for="(o, k) in x.opcoes" :key="k" type="button" :class="{ rc: k === 0 }" :disabled="!canAnswer || busy || mudou" @click="say(o)">{{ o }}</button></div>
          </div>
          <div v-else-if="x.quem === 'voce'" class="ms-me">{{ x.txt }}</div>
          <Texto v-else class="ms-ja" :txt="x.txt" />
        </template>
        <div v-if="m.estado === 'pensando'" class="ms-think"><span class="ms-ring" aria-hidden="true"></span>{{ m.duvidas.length || m.plano ? t('Putting the plan together') : t('Reading the project') }}</div>
        <div v-if="doubt" class="ms-ask">
          <Texto :txt="doubt.pergunta" />
          <div class="ms-op"><button v-for="(o, k) in doubt.opcoes" :key="k" type="button" :class="{ rc: k === doubt.recomendada }" :disabled="!canAnswer || busy || mudou" @click="say(o)">{{ o }}</button></div>
        </div>
        <div v-if="semResposta.length > 1" class="ms-pc">
          <h3>{{ tn(semResposta.length - 1, '1 more question after this one', '{n} more questions after this one') }}</h3>
          <p class="dv-p">{{ t('If you prefer, I follow what I recommend:') }}</p>
          <ul class="dv"><li v-for="d in semResposta" :key="d.pergunta"><span>{{ d.pergunta }}</span>{{ recomendada(d) }}</li></ul>
          <div class="ms-f"><button type="button" class="btn rec sm" :disabled="!canAnswer || busy || mudou" @click="call({ acao: 'recomendado', id: m.id, duvida: m.duvidas.indexOf(doubt) })">{{ t('Start with what you have') }}</button></div>
        </div>
        <div v-if="m.estado === 'aprovar'" class="ms-pc">
          <h3>{{ t('Can I start?') }}</h3>
          <dl>
            <dt>{{ t('Result') }}</dt><dd>{{ m.plano.resultado }}</dd>
            <dt>{{ t('Proof') }}</dt><dd>{{ m.plano.prova }}</dd>
            <template v-if="m.plano.assumidas.length || entram(m)"><dt>{{ t('I assumed') }}</dt><dd><div v-for="a in m.plano.assumidas" :key="a">{{ a }}</div><div v-if="entram(m)">{{ entram(m) }}</div></dd></template>
            <template v-if="m.plano.equipe.length"><dt>{{ t('Team') }}</dt><dd>{{ m.plano.equipe.join(', ') }}</dd></template>
            <template v-if="m.plano.skills.length"><dt>{{ t('Skills') }}</dt><dd>{{ m.plano.skills.join(', ') }}</dd></template>
            <template v-if="m.teto"><dt>{{ t('Spend') }}</dt><dd>{{ t('Up to {n}% of the week', { n: m.teto }) }}</dd></template>
          </dl>
          <ol><li v-for="(e, k) in m.plano.etapas" :key="k">{{ k + 1 }}. {{ e }}</li></ol>
          <Pronto v-if="m.pronto" :mission="m" :travado="!canAnswer || busy || mudou" />
          <div class="ms-f"><button type="button" class="btn rec sm" :disabled="!canAnswer || busy || mudou" @click="act('aprovar')">{{ m.naFila ? t('Approve and queue') : t('Approve and start') }}</button><button type="button" class="btn text sm" :disabled="!canAnswer" @click="input?.focus()">{{ t('Change something') }}</button></div>
        </div>
        <div v-if="m.estado === 'pronta'" class="ms-pc">
          <h3>{{ pendencias(m) ? comPendencias(pendencias(m)) : t('Ready') }}</h3>
          <Entrega :mission="m" :travado="!canAnswer" />
          <div v-if="escolhas && !m.push" class="ms-op"><button v-for="(o, k) in escolhas.opcoes" :key="k" type="button" :class="{ rc: o.principal }" :disabled="!canAnswer || busy || mudou || (o.acao === 'push' && semRecado(m))" @click="escolhe(o)">{{ o.rotulo }}<small>{{ o.nota }}</small></button></div>
          <div v-if="podePush && (m.ticket || (m.fecho?.troca && !escolhas))" class="ms-f">
            <button v-if="!escolhas" type="button" class="btn rec sm" :disabled="!canAnswer || busy || mudou || semRecado(m)" @click="act('push')">{{ m.ticket ? t('Push and notify') : t('Push') }}</button>
            <button v-if="m.ticket" type="button" class="btn text sm" :disabled="!canAnswer || busy || mudou" @click="escolhe({ acao: 'push', so: true })">{{ t('Just the push') }}</button>
          </div>
        </div>
        <p v-if="m.push && m.ticket?.indo" class="ms-wait">{{ t('Updating {ticket}…', { ticket: m.ticket.id }) }}</p>
        <p v-if="vida" class="vida"><span class="ms-ring" aria-hidden="true"></span><span>{{ t('{what}, {time} ago', { what: vida.txt, time: dura(vida.at) }) }}</span></p>
        <p v-if="gasto" class="gasto">{{ gasto }}</p>
        <div v-if="perm" class="ms-ask">
          <p>{{ tituloPermissao(perm) }}</p>
          <Permissao :key="perm.id" :session-id="m.sessionId" :perm="perm" :can-answer="canAnswer" :travado="mudou" lista />
        </div>
        <div v-else-if="noTerminal" class="ms-ask">
          <p>{{ t('Answer in the terminal.') }}</p>
          <div class="ms-f"><button type="button" class="btn text sm" :disabled="!canAnswer" @click="emit('teclado', m.sessionId)">{{ t('Use the keyboard') }}</button></div>
        </div>
        <div v-if="escolhas && comEscolhas < 0 && (m.estado !== 'pronta' || m.push)" class="ms-ask">
          <p v-if="m.erro || m.push">{{ m.erro || m.ticket?.erro }}</p>
          <div class="ms-op"><button v-for="(o, k) in escolhas.opcoes" :key="k" type="button" :class="{ rc: o.principal }" :disabled="!canAnswer || busy || mudou" @click="escolhe(o)">{{ o.rotulo }}</button></div>
        </div>
        <div v-if="m.estado === 'erro' && !escolhas" class="ms-ask"><p>{{ m.erro }}</p><div class="ms-f"><button type="button" class="btn rec sm" :disabled="!canAnswer || busy || mudou" @click="act('tentar')">{{ t('Try again') }}</button></div></div>
        <p v-if="m.estado === 'trabalhando' && m.espera" class="ms-wait">{{ t('Waiting: {why}', { why: m.espera }) }}</p>
        <p v-if="m.fila && !['voce', 'cancelada'].includes(m.estado)" class="ms-wait">{{ m.estado === 'pausada' ? t('Your message goes in when you continue.') : m.estado === 'erro' ? t('Your message goes in when you try again.') : t('Your message goes in when the current step ends.') }}</p>
      </div>
      <p v-if="msg" class="ms-err" role="status">{{ msg }}</p>
      <form class="ms-box" @submit.prevent="send">
        <textarea ref="input" v-model="texto" :aria-label="t('Message')" :placeholder="placeholder" maxlength="1500" :disabled="!canSay" @keydown="enter($event, send)"></textarea>
        <div class="ms-bar">
          <button v-if="got.servidor && temTela && canSay" type="button" class="ms-pk" :class="{ on: picking }" :aria-pressed="picking" @click="point">{{ picking ? t('Click on the screen') : t('Point at the screen') }}</button>
          <button class="ms-snd" :aria-label="t('Send')" :disabled="!canSay || busy || !texto.trim()"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" /></svg></button>
        </div>
      </form>
    </section>

    <section class="ms-pv" :aria-label="TABS.find(([k]) => k === tab)?.[1]">
      <p v-if="msg" class="ms-err ms-ec" role="status">{{ msg }}</p>
      <div class="ms-ur">
        <template v-if="tab === 'previa'">
          <span v-if="verMock" class="ms-ad">{{ got.artefato.aprovado ? t('approved mockup') : t('mockup for you to choose') }}</span>
          <a v-else-if="got.servidor" class="ms-ad" :href="got.servidor.url" target="_blank" rel="noopener">{{ got.servidor.url.replace(/^https?:\/\//, '') }}</a><span v-else>{{ t('no preview yet') }}</span>
          <span v-if="got.artefato && got.servidor" class="ms-sz ms-vw">
            <button type="button" :class="{ on: !verMock }" :aria-pressed="!verMock" @click="mock = false"><i v-if="got.testando" class="ms-dot" :title="t('Jarbas is testing')"></i><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2.5" /><path d="M3 9h18M6.5 6.6h.01M9.5 6.6h.01" /></svg>{{ t('Browser') }}</button>
            <button type="button" :class="{ on: verMock }" :aria-pressed="verMock" @click="mock = true; picking = false"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l4.5 7.5h-9z" /><rect x="3.5" y="14" width="7" height="7" rx="1" /><circle cx="17" cy="17.5" r="3.5" /></svg>{{ t('Artifact') }}</button>
          </span>
          <span v-if="verMock || (got.servidor && !testando)" class="ms-sz"><button type="button" :class="{ on: !cel }" :aria-pressed="!cel" @click="cel = false">Mac</button><button type="button" :class="{ on: cel }" :aria-pressed="cel" @click="cel = true">iPhone</button></span>
        </template>
        <span v-else>{{ head }}</span>
      </div>
      <div class="ms-stg">
        <template v-if="tab === 'previa'">
          <iframe v-if="verMock" :key="got.artefato.v" class="ms-fr" :class="{ cel }" :src="`/api/missao/${m.id}/artefato?v=${got.artefato.v}`" sandbox="allow-scripts allow-forms" :title="t('Artifact')"></iframe>
          <iframe v-else-if="emFrame" class="ms-fr" :class="{ cel }" :src="got.servidor.url" sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-modals" :title="t('Preview of {name}', { name: got.servidor.name })"></iframe>
          <TelaViva v-else-if="got.servidor" :server="got.servidor.name" :missao="m.id" :testando="testando" :cel="cel" :picking="picking" :can-answer="canAnswer" @pick="picked" />
          <div v-else class="ms-em"><template v-if="m.estado === 'iniciando'"><span class="ms-ring big" aria-hidden="true"></span>{{ t('Starting') }}</template><template v-else-if="m.estado === 'trabalhando'"><span class="ms-ring big" aria-hidden="true"></span>{{ t('Building the first preview') }}</template><template v-else>{{ m.estado === 'cancelada' ? t('Cancelled') : t('The screen shows up here as soon as it exists') }}</template></div>
        </template>
        <template v-else-if="tab === 'terminal'">
          <div v-if="worked && screen.length" ref="term" class="term-body ms-trm" :style="vars"><div v-for="(l, i) in lines" :key="i" class="tl" :class="l.cls" :style="l.style">{{ l.t || ' ' }}</div></div>
          <div v-else-if="m.estado === 'iniciando'" class="ms-em"><span class="ms-ring big" aria-hidden="true"></span>{{ t('Starting') }}</div>
          <div v-else class="ms-em">{{ !worked ? (m.estado === 'erro' ? t('Stopped by an error') : m.estado === 'cancelada' ? t('Cancelled') : t('The terminal opens when you approve')) : termErr || t('Reading the terminal…') }}</div>
        </template>
        <template v-else-if="tab === 'mudancas'">
          <div v-if="got.arquivos.length" class="ms-df">
            <div v-for="a in got.arquivos" :key="a.nome" class="arq">
              <button type="button" :disabled="a.link" :aria-expanded="a.link ? undefined : !!abertos[a.nome]" @click="abre(a.nome)"><b>{{ a.nome }}</b><span>{{ a.link ? t('shortcut') : a.novo ? t('new') : a.mais === null ? t('binary') : [a.mais && '+' + a.mais, a.menos && '-' + a.menos].filter(Boolean).join(' ') }}</span></button>
              <template v-if="abertos[a.nome]">
                <p v-if="abertos[a.nome].lendo" class="dif-s" role="status"><span class="ms-ring sm" aria-hidden="true"></span>{{ t('Reading the file…') }}</p>
                <p v-else-if="abertos[a.nome].erro" class="ms-err" role="status">{{ abertos[a.nome].erro }} <button type="button" class="linkish" @click="le(a.nome)">{{ t('Try again') }}</button></p>
                <template v-else>
                  <div v-if="abertos[a.nome].linhas.length" class="dif" tabindex="0"><div><i v-for="(l, k) in abertos[a.nome].linhas" :key="k" :class="{ m: l.t === '+', n: l.t === '-', h: l.t === '@' }">{{ l.t !== '@' ? l.t + ' ' + l.txt : l.txt.startsWith('@@') ? l.txt : '@@ ' + l.txt }}</i></div></div>
                  <p v-else class="dif-s">{{ t('Nothing to show for this file.') }}</p>
                  <p v-if="abertos[a.nome].cortado" class="dif-s">{{ t('The file is long: only the beginning is shown.') }}</p>
                </template>
              </template>
            </div>
          </div>
          <div v-else-if="m.estado === 'iniciando'" class="ms-em"><span class="ms-ring big" aria-hidden="true"></span>{{ t('Starting') }}</div>
          <div v-else class="ms-em">{{ t('No file changed') }}</div>
        </template>
      </div>
    </section>
  </div>
</template>

<style scoped>
.ms-home { max-width: none; padding: 0 32px 90px; display: block; }
.ms-hero { max-width: 760px; margin: 0 auto; padding-top: clamp(56px, 17vh, 150px); }
.ms-sub { margin: 0 0 26px; color: var(--muted); text-align: center; text-wrap: balance; }
.ms-hero h1 { margin: 0 0 26px; font-size: clamp(30px, 4vw, 44px); line-height: 1.1; font-weight: 400; letter-spacing: -1.4px; text-align: center; }
.ms-hero h1:has(+ .ms-sub) { margin-bottom: 10px; }
.ms-box { background: var(--card); border: 1px solid var(--ctl); border-radius: 26px; padding: 18px 18px 14px; }
.ms-box:focus-within { border-color: var(--accent-ink); }
.ms-box textarea { display: block; box-sizing: border-box; width: 100%; min-height: 92px; border: 0; outline: 0; background: none; resize: none; color: var(--ink); font: inherit; font-size: 18px; line-height: 27px; padding: 2px 4px; }
.ms-box textarea::placeholder { color: var(--muted); }
.ms-bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.ms-pk { position: relative; display: inline-flex; align-items: center; height: 36px; padding: 0 13px; border: 1px solid var(--ctl); border-radius: 18px; background: none; color: var(--body); font-size: 14px; cursor: pointer; }
label.ms-pk { max-width: 100%; box-sizing: border-box; }
label.ms-pk > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ms-pk.on { border-color: var(--accent-ink); color: var(--ink); }
.ms-pk select { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: pointer; font-size: 16px; }
.ms-pk:focus-within, .ms-pk:focus-visible, .ms-snd:focus-visible, .ms-tb button:focus-visible, .ms-gr button:focus-visible, .ms-sz button:focus-visible, .ms-op button:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.ms-snd { margin-left: auto; width: 42px; height: 42px; border: 0; border-radius: 50%; background: var(--accent); color: var(--on-accent); display: grid; place-items: center; cursor: pointer; }
.ms-snd:disabled { opacity: .45; cursor: default; }
.ms-err { margin: 12px 6px; color: var(--err); font-size: 14px; overflow-wrap: anywhere; }
.ms-ec { display: none; } /* estreito, fora da Conversa: o erro do cabeçalho (Dar push, Pausar) aparece no painel aberto */
.ms-list { max-width: 1060px; margin: 72px auto 0; }
.ms-list h2 { font-size: 17px; font-weight: 500; margin: 0 0 14px; }
.ms-gr { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 28px 20px; }
.ms-gr button { border: 0; background: none; color: var(--ink); padding: 0; text-align: left; cursor: pointer; min-width: 0; border-radius: 14px; }
.ms-gr b { display: flex; align-items: center; gap: 9px; font-size: 15px; font-weight: 500; margin-top: 12px; }
.ms-gr small { display: block; font-size: 13px; color: var(--muted); margin-top: 3px; }
.ms-th { height: 150px; box-sizing: border-box; border-radius: 14px; background: var(--card); border: 1px solid var(--rule); overflow: hidden; padding: 16px; font: 11px/18px var(--mono); color: var(--muted); white-space: pre-wrap; overflow-wrap: anywhere; }
.ms-dot { width: 9px; height: 9px; flex: none; border-radius: 50%; background: var(--orange); }

.ms-ws { position: fixed; inset: 0; z-index: 50; background: var(--paper); display: grid; grid-template: 56px minmax(0, 1fr) / 400px minmax(0, 1fr); padding: env(safe-area-inset-top) 0 env(safe-area-inset-bottom); }
.ms-wt { position: relative; grid-column: 1 / -1; display: grid; grid-template-columns: minmax(0, 400px) minmax(max-content, 1fr) max-content auto; align-items: center; padding-right: 14px; }
.ms-l { display: flex; align-items: center; gap: 10px; padding-left: 12px; min-width: 0; }
.ms-l h1 { margin: 0; font-size: 16px; line-height: 22px; letter-spacing: 0; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ms-l .close { width: 36px; height: 36px; margin: 0; flex: none; }
.ms-tb { display: flex; gap: 2px; }
.ms-tb button { height: 34px; padding: 0 14px; border: 0; border-radius: 10px; background: none; color: var(--muted); font-size: 14px; cursor: pointer; }
.ms-tb .on { background: var(--accent-soft); color: var(--ink); }
.ms-tb .mv { display: none; }
.ms-r { display: flex; gap: 8px; align-items: center; font-size: 13px; color: var(--muted); }
.ms-r { white-space: nowrap; }
.ms-lc { display: flex; flex-direction: column; min-height: 0; padding: 0 14px 14px; }
.ms-lg { flex: 1; overflow: auto; display: flex; flex-direction: column; gap: 16px; padding: 12px 6px 18px; }
.ms-lg > * { animation: ms-in .3s; flex: none; }
.ms-me { align-self: flex-end; max-width: 88%; box-sizing: border-box; background: var(--line); border-radius: 18px 18px 4px 18px; padding: 12px 16px; }
.ms-me, .ms-ja, .ms-ask .txt, .ms-ask p { font-size: 15px; line-height: 23px; white-space: pre-wrap; overflow-wrap: anywhere; }
.ms-ask { border: 1px solid var(--orange); border-radius: 16px; padding: 16px 18px; background: var(--tint); }
.ms-ask p { margin: 0; }
.dv-p { margin: 0; }
.dv { margin: 12px 0 0; padding: 0; list-style: none; display: grid; gap: 10px; font-size: 14px; line-height: 20px; overflow-wrap: anywhere; }
.dv span { display: block; color: var(--muted); }
.ms-op { display: flex; flex-direction: column; gap: 8px; margin-top: 14px; }
.ms-op button { text-align: left; padding: 11px 14px; border: 1px solid var(--ctl); border-radius: 12px; background: none; color: var(--ink); font-size: 15px; cursor: pointer; overflow-wrap: anywhere; }
.ms-op button:hover { border-color: var(--accent-ink); } .ms-op .rc { border-color: var(--orange); }
.ms-op .rc { background: var(--tint-2); }
.ms-op small { display: block; margin-top: 2px; font-size: 13px; line-height: 19px; color: var(--muted); }
.ms-think { display: flex; gap: 11px; align-items: center; font-size: 15px; color: var(--body); }
.ms-wait { margin: 0; font-size: 13px; line-height: 19px; color: var(--muted); overflow-wrap: anywhere; }
.ms-pc { border: 1px solid var(--line); border-radius: 16px; padding: 16px; background: var(--card); font-size: 14px; line-height: 20px; }
.ms-pc h3 { margin: 0 0 10px; font-size: 16px; font-weight: 500; }
.ms-pc ol, .ms-pc ul { margin: 0; padding: 0; list-style: none; }
.ms-pc li { padding: 5px 0; color: var(--body); overflow-wrap: anywhere; }
.ms-pc dl { display: grid; grid-template-columns: 78px minmax(0, 1fr); gap: 6px 10px; margin: 0 0 12px; }
.ms-pc dt { color: var(--muted); } .ms-pc dd { margin: 0; overflow-wrap: anywhere; }
.ms-f { display: flex; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
.ms-lc .ms-box { border-radius: 20px; padding: 12px; }
.ms-lc .ms-box textarea { min-height: 46px; font-size: 16px; line-height: 23px; }
.ms-lc .ms-snd { width: 36px; height: 36px; }
.ms-pv { margin: 0 14px 14px 0; border: 1px solid var(--line); border-radius: 16px; overflow: hidden; background: var(--card); display: flex; flex-direction: column; min-height: 0; min-width: 0; }
.ms-ur { display: flex; align-items: center; gap: 10px; min-height: 26px; padding: 9px 14px; border-bottom: 1px solid var(--rule); font: 12px var(--mono); color: var(--muted); }
.ms-ur a { color: inherit; }
.ms-ad { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ms-sz { margin-left: auto; display: flex; gap: 4px; flex: none; }
.ms-vw + .ms-sz { margin-left: 14px; }
.ms-vw button { display: inline-flex; align-items: center; gap: 6px; }
.ms-vw .ms-dot { width: 7px; height: 7px; }
.ms-fr { width: 100%; height: 100%; min-height: 0; border: 0; background: #fff; justify-self: center; }
.ms-fr.cel { max-width: 390px; max-height: 844px; }
.ms-ask .ms-why { margin-top: 6px; color: var(--body); font-size: 14px; line-height: 20px; }
.ms-cmd { display: block; margin-top: 10px; font: 13px/19px var(--mono); color: var(--body); overflow-wrap: anywhere; }
.ms-sz button { border: 0; background: none; color: var(--muted); font: inherit; padding: 4px 9px; border-radius: 7px; cursor: pointer; }
.ms-sz .on { background: var(--line); color: var(--ink); }
.ms-stg { flex: 1; min-height: 0; overflow: auto; display: grid; grid-template-columns: minmax(0, 1fr); background: var(--card-hi); }
.ms-df { min-width: 0; }
.ms-em { place-self: center; display: grid; justify-items: center; gap: 18px; color: var(--muted); font-size: 16px; text-align: center; padding: 24px; }
.term-body.ms-trm { height: auto; min-height: 0; padding: 20px 22px; background: var(--term-bg); }
.ms-df { padding: 18px 22px; font: 13px/22px var(--mono); color: var(--body); }
.arq { border-bottom: 1px solid var(--rule); }
.arq > button { width: 100%; min-height: 44px; display: flex; gap: 16px; align-items: center; padding: 9px 0; border: 0; background: none; color: var(--body); font: inherit; text-align: left; cursor: pointer; }
.arq > button:disabled { cursor: default; }
.arq > button:focus-visible, .dif:focus-visible, .eng:focus-visible, .lim-o button:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.arq b { font-weight: 400; min-width: 0; overflow-wrap: anywhere; } .arq > button > span { margin-left: auto; color: var(--muted); white-space: nowrap; }
.dif { box-shadow: inset 0 0 0 1px var(--term-line); margin: 0 0 14px; padding: 12px 0; border-radius: 10px; background: var(--term-bg); color: var(--term-fg); overflow: auto; }
.dif > div { width: max-content; min-width: 100%; }
.dif i { display: block; font-style: normal; padding: 0 14px; white-space: pre; min-height: 21px; }
.dif .m { background: var(--add-bg); color: var(--add-fg); } .dif .n { background: var(--del-bg); color: var(--del-fg); } .dif .h { color: var(--term-dim); }
.dif-s { display: flex; gap: 10px; align-items: center; margin: 0 0 12px; font: 13px/19px 'Roboto', sans-serif; color: var(--muted); }
.ms-df .ms-err { margin: 0 0 12px; font-family: 'Roboto', sans-serif; }
.vida { display: flex; gap: 10px; align-items: center; margin: 0; font-size: 14px; line-height: 20px; color: var(--body); overflow-wrap: anywhere; }
.vida .ms-ring { width: 14px; height: 14px; border-width: 2px; flex: none; }
.gasto { display: none; margin: 0; font-size: 13px; line-height: 19px; color: var(--muted); }
@media (max-width: 1280px) { .ms-ws:has(.ms-cal) .gasto { display: block; } } /* o aviso de outra missão tomou o lugar dele no topo */
.ms-ask :deep(.pm) { margin-top: 10px; } .ms-ask :deep(.pm-d) { margin: 8px 0 0; font-size: 14px; line-height: 20px; color: var(--body); }
.ms-ask :deep(.pm-op) { display: flex; flex-direction: column; gap: 8px; margin-top: 12px; }
.ms-ask :deep(.pm-op button) { text-align: left; padding: 11px 14px; border: 1px solid var(--ctl); border-radius: 12px; background: none; color: var(--ink); font: inherit; font-size: 15px; cursor: pointer; overflow-wrap: anywhere; }
.ms-ask :deep(.pm-op button:hover:not(:disabled)) { border-color: var(--accent-ink); }
.ms-ask :deep(.pm-op button:focus-visible) { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.ms-ask :deep(.pm-op button:disabled) { opacity: .55; cursor: default; }
.ms-ask :deep(.pm-op strong) { display: block; font-weight: 500; } .ms-ask :deep(.pm-op .fq-eff) { display: block; font-size: 13px; line-height: 19px; color: var(--muted); }
.eng { width: 36px; height: 36px; flex: none; display: grid; place-items: center; border: 0; border-radius: 10px; background: none; color: var(--ink); cursor: pointer; }
.eng:hover, .eng[aria-expanded=true] { background: var(--line); }
.lim { position: absolute; top: 52px; right: 14px; z-index: 60; width: 360px; max-width: calc(100vw - 20px); box-sizing: border-box; padding: 18px; border: 1px solid var(--line); border-radius: 18px; background: var(--card); box-shadow: 0 16px 44px var(--shade); white-space: normal; }
.lim h2 { margin: 0 0 4px; font-size: 16px; line-height: 22px; font-weight: 500; }
.lim p { margin: 0 0 14px; font-size: 14px; line-height: 20px; color: var(--body); }
.lim .lim-s, .lim .ms-err { margin: 12px 0 0; } .lim .ms-err { color: var(--err); }
.lim-o { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.lim-o button { height: 44px; border: 1px solid var(--ctl); border-radius: 12px; background: none; color: var(--ink); font: inherit; font-size: 15px; cursor: pointer; }
.lim-o button:last-child { grid-column: 1 / -1; }
.lim-o button:hover:not(:disabled), .lim-o [aria-pressed=true] { border-color: var(--accent-ink); }
.lim-o button:disabled { opacity: .45; cursor: default; }
@keyframes ms-in { from { opacity: 0; transform: translateY(6px); } }

@media (max-width: 820px) {
  .ms-home { padding: 0 16px 150px; }
  .ms-gr { grid-template-columns: 1fr; } .ms-th { height: 96px; } .ms-list { margin-top: 44px; }
  .ms-ws { grid-template: auto minmax(0, 1fr) / minmax(0, 1fr); }
  .ms-wt { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 8px; padding: 8px 10px 6px 0; }
  .ms-r span { display: none; }
  .gasto { display: block; }
  .eng { width: 44px; height: 44px; }
  .lim { right: 10px; }
  .ms-tb { grid-row: 2; grid-column: 1 / -1; padding-left: 10px; }
  .ms-tb button { flex: 1; padding: 0 6px; height: 40px; } .ms-tb .mv { display: block; }
  .ms-lc, .ms-pv { grid-row: 2; grid-column: 1; }
  .ms-pv { margin: 0 10px 10px; } .ms-ec { display: block; margin: 12px 14px; }
  .ms-ws.c .ms-pv, .ms-ws:not(.c) .ms-lc, .ms-sz:not(.ms-vw) { display: none; }
  .ms-ur { padding: 4px 6px 4px 14px; } .ms-vw button { height: 40px; }
}
@media (prefers-reduced-motion: reduce) { .ms-lg > * { animation: none; } }
</style>
