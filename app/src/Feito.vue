<script setup>
// Feito: o que o Jarbas fez hoje e se bateu com você. Em cima, o que ele aprendeu com as suas respostas.
import { computed, ref } from 'vue'
import { post } from './api.js'
import { locale, t, tn } from './i18n.js'

const props = defineProps({
  decided: { type: Array, default: () => [] },
  learn: { type: Object, default: null }, // state.aprender: { sugestoes, ... }
  canAnswer: { type: Boolean, default: false },
  levelOf: { type: Function, required: true }, // sessionId → 'age' | 'avisa' | 'fora' | 'ignorada' | ''
  setLevel: { type: Function, required: true }, // (sessionId, level)
})
const emit = defineEmits(['rules'])

const clock = (iso) => new Date(iso).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
// "Errado": o estado geral demora alguns segundos; a marca vale na hora
const marcas = ref({})
const marcando = ref('')
const erro = ref({})
const errada = (d) => marcas.value[key(d)] ?? !!d.contested
const canMark = (d) => d.mode === 'auto' && d.ok && d.answer && ['answer', 'nudge', 'regra'].includes(d.what)
async function marca(d) {
  const k = key(d), desfazer = errada(d)
  marcando.value = k
  erro.value = {}
  try {
    await post('/api/errado', { sessionId: d.sessionId, at: d.at, desfazer })
    marcas.value = { ...marcas.value, [k]: !desfazer }
  } catch (e) { erro.value = { [k]: e.message } } finally { marcando.value = '' }
}
const short = (s) => (s && s.length > 80 ? s.slice(0, 79) + '…' : s || '')
const differ = (d) => d.verdict === 'diferente'

// Aprendi: sugestões da última leitura; "Adicionar" cria cada uma como regra em sombra (igual a Ajustes → Regras)
const added = ref(new Set())
const sugs = computed(() => (props.learn?.sugestoes ?? []).filter((x) => !added.value.has(x.id)))
const adding = ref(false)
const learnMsg = ref('')
async function addAll() {
  adding.value = true
  learnMsg.value = ''
  try {
    for (const x of sugs.value) {
      await post('/api/regras', { texto: '', quando: x.quando, faca: x.faca, onde: x.onde, sombra: true, sugestao: x.id })
      added.value = new Set(added.value).add(x.id)
    }
    learnMsg.value = t('Added in shadow. They act on their own once they match you.')
  } catch (e) {
    learnMsg.value = e.message
  } finally {
    adding.value = false
  }
}

// Sombra de hoje: o que ele teria respondido contra o que você respondeu
const judged = computed(() => props.decided.filter((d) => d.mode === 'sombra' && (d.verdict === 'igual' || differ(d))))
const same = computed(() => judged.value.filter((d) => !differ(d)).length)
const trust = computed(() => {
  const n = judged.value.length
  if (!n) return ''
  if (!same.value) return tn(n, 'Today it thought differently from you the one time.', 'Today it thought differently from you all {n} times.')
  if (same.value === n) return tn(n, 'Today it matched you the one time.', 'Today it matched you all {n} times.')
  return t('Today it matched you {same} of {n} times.', { same: same.value, n })
})

const DID = ['login', 'login-aviso', 'answer', 'nudge', 'devolutiva']
const glyph = (d) => (errada(d) ? '×' : d.mode === 'sombra' ? '◌' : d.gaveUp || !d.ok ? '✕' : DID.includes(d.what) ? '✓' : '↻')
const bad = (d) => (d.mode === 'sombra' ? differ(d) : d.gaveUp || !d.ok)
function text(d) {
  if (d.mode === 'sombra') return d.answer
  if (d.gaveUp) return t('gave up retrying')
  if (d.what === 'login' && d.ok && d.raised) return t('Brought {servers} back up, logged in to {host} and told the session', { ...d, servers: d.raised.join(', ') })
  if (d.what === 'login') return d.ok ? t('Logged in to {host} and told the session', d) : t('Could not log in to {host}: {error}', d)
  if (!d.ok) return t('Could not type “{answer}”', d)
  if (d.what === 'devolutiva') return t('Told the session the goal stopped moving')
  if (d.what === 'login-aviso') return t('Told the session: “{answer}”', d)
  return DID.includes(d.what) ? d.answer : t('Resumed with “{answer}”', d)
}
function sub(d) {
  if (errada(d)) return t('You marked it as wrong. I will not answer like this again.')
  if (d.mode === 'sombra') return { igual: t('you answered the same'), diferente: t('you answered something else'), pendente: t('you have not answered yet'), escolha: t('this choice is yours') }[d.verdict] || ''
  return d.ok && !d.gaveUp ? t('did it on its own') : ''
}
const canWatch = (d) => d.mode === 'auto' && d.ok && props.levelOf(d.sessionId) === 'age'
const hasWhy = (d) => d.ask || d.rule || (d.mode === 'sombra' && differ(d) && d.reply)
const open = ref('')
const key = (d) => d.at + d.sessionId
</script>

<template>
  <section id="decided" class="view on feito" aria-labelledby="dec">
    <h2 id="dec" class="sr">{{ t('Handled') }}</h2>

    <div v-if="sugs.length || learnMsg" class="learn">
      <div class="learn-top">
        <b v-if="sugs.length">{{ tn(sugs.length, 'I learned 1 thing from you', 'I learned {n} things from you') }}</b>
        <span class="learn-sp"></span>
        <button type="button" class="btn text sm" @click="emit('rules')">{{ t('See') }}</button>
        <button v-if="sugs.length" type="button" class="btn rec sm" :disabled="!canAnswer || adding" @click="addAll">{{ sugs.length === 1 ? t('Add it') : t('Add all {n}', { n: sugs.length }) }}</button>
      </div>
      <ul v-if="sugs.length">
        <li v-for="x in sugs" :key="x.id"><span>{{ x.quando }}</span><span aria-hidden="true">→</span><span>{{ x.faca }}</span></li>
      </ul>
      <p v-if="learnMsg" class="mono note" role="status">{{ learnMsg }}</p>
    </div>

    <p v-if="trust" class="trust-row">
      <span class="meter" aria-hidden="true"><i v-for="d in judged.slice(0, 12)" :key="key(d)" :class="differ(d) ? 'no' : 'ok'"></i></span>
      {{ trust }}
    </p>

    <h3 class="sg-h">{{ t('Today') }} <span class="mono">{{ decided.length || '' }}</span></h3>
    <ul v-if="decided.length" class="log">
      <li v-for="d in decided" :key="key(d)" :class="{ open: open === key(d) }">
        <div class="log-row">
          <span class="mono log-at">{{ clock(d.at) }}</span>
          <span class="mono log-g" :class="{ bad: bad(d) && d.mode !== 'sombra', sh: d.mode === 'sombra' }" aria-hidden="true">{{ glyph(d) }}</span>
          <span class="log-tx">
            <span class="mono log-s">{{ d.session }}</span>
            <span class="log-x" :class="{ err: bad(d) }">{{ open === key(d) ? text(d) : short(text(d)) }}</span>
            <small v-if="sub(d)" class="log-sub" :class="{ err: bad(d) }">{{ sub(d) }}</small>
            <small v-if="erro[key(d)]" class="log-sub err" role="status">{{ erro[key(d)] }}</small>
          </span>
          <span class="log-act">
            <button v-if="hasWhy(d)" type="button" class="linkish" :aria-expanded="open === key(d)" @click="open = open === key(d) ? '' : key(d)">{{ t('Why') }}</button>
            <button v-if="canMark(d)" type="button" class="linkish" :disabled="!canAnswer || marcando === key(d)" @click="marca(d)">{{ errada(d) ? t('Undo') : t('Wrong') }}</button>
            <button v-if="canWatch(d)" type="button" class="linkish" :disabled="!canAnswer" @click="setLevel(d.sessionId, 'avisa')">{{ t('Back to watching') }}</button>
          </span>
        </div>
        <div v-if="open === key(d)" class="why mono">
          <span v-if="d.ask"><b>{{ t('request') }}</b> {{ d.ask }}</span>
          <span v-if="d.rule"><b>{{ t('rule') }}</b> {{ d.rule }}</span>
          <span v-if="d.mode === 'sombra' && differ(d) && d.reply"><b>{{ t('you') }}</b> {{ d.reply }}</span>
        </div>
      </li>
    </ul>
    <p v-else class="empty">{{ t('Nothing done today.') }}</p>
  </section>
</template>

<style>
.feito { flex-direction: column; gap: 0; }
.feito .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
.learn { border: 1px solid var(--rule); border-radius: 12px; padding: 14px 16px; margin-bottom: 18px; }
.learn-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.learn-top b { font-weight: 500; }
.learn-sp { flex: 1; }
.learn ul { list-style: none; margin: 10px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; font-size: 14px; line-height: 19px; }
.learn li { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1.4fr); gap: 8px; }
.learn li span:first-child { color: var(--muted); }
.trust-row { display: flex; align-items: center; gap: 10px; margin: 0 0 18px; font-size: 14px; }
.feito .log-row { grid-template-columns: 42px 16px minmax(0, 1fr) auto; cursor: default; }
.log-sub { font-size: 12px; color: var(--muted); }
.log-sub.err { color: var(--warn); }
.log-act { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; font-size: 13px; }
</style>
