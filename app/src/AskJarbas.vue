<script>
import { ref as guarda } from 'vue'
// fora do diálogo: fechar sem querer (Esc, toque fora) não perde o que você escreveu, e o que está indo não pode ir de novo
const rascunhos = guarda({}) // o "@Bot " da tela de um bot tem o seu, e não mexe no que você já escrevia
const actions = guarda(null) // null = ainda escrevendo; lista = plano na tela
const note = guarda('')
const results = guarda(null) // um por sessão: a mesma ação pode ter vários (`acao` diz de qual ela é)
const busy = guarda('')
const err = guarda('')
let chave = ''
const tentou = guarda(false) // já saiu daqui sem resposta: o plano fica como foi
let aberto = false
</script>

<script setup>
// Ask Jarbas (mockup C, docs/mockups/de-perto-falar): um pedido em texto, o plano em ações, e nada acontece antes do "Do it".
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { falhou, post } from './api.js'
import { t, tn } from './i18n.js'

const props = defineProps({
  sessions: { type: Array, default: () => [] },
  initial: { type: String, default: '' }, // sessionId da sessão de onde o diálogo foi aberto
  prefill: { type: String, default: '' }, // texto já escrito (a tela do bot abre com "@Nome ")
  bots: { type: Array, default: () => [] }, // os bots com nome, ligados: "@" no começo sugere
})
const emit = defineEmits(['close'])

const first = computed(() => props.sessions.find((s) => s.sessionId === props.initial) ?? null)
const scope = ref(first.value ? 'initial' : 'all') // initial | pick | all
const picked = ref([])
aberto = true
if (!busy.value && !results.value && !tentou.value) { // senão, reabre no pedido que ainda está indo, ou no resultado que você não viu
  chave = props.prefill
  actions.value = null
  err.value = ''
}
const text = ref(rascunhos.value[chave] || props.prefill)
watch(text, (v) => { rascunhos.value[chave] = v })
// "@" no começo: os bots que casam com o que já foi escrito (o bot roda numa sessão só)
const mention = computed(() => {
  const m = text.value.match(/^@([\wÀ-ÿ]*)$/)
  return m ? props.bots.filter((b) => b.nome.toLowerCase().startsWith(m[1].toLowerCase())).slice(0, 6) : []
})
function useBot(b) {
  text.value = '@' + b.nome + ' '
  nextTick(() => area.value?.focus())
}
const saiu = (i) => results.value?.filter((r) => r.acao === i) ?? []
const box = ref(null)
const area = ref(null)

const scopeBody = computed(() => {
  if (scope.value === 'all') return { kind: 'all', sessionIds: [] }
  return { kind: 'sessions', sessionIds: scope.value === 'initial' ? [props.initial] : picked.value }
})
const canSend = computed(() => !busy.value && text.value.trim() && (scope.value !== 'pick' || picked.value.length))
const planning = computed(() => actions.value !== null && !results.value)

function togglePick(id) {
  picked.value = picked.value.includes(id) ? picked.value.filter((x) => x !== id) : [...picked.value, id]
}

async function plan() {
  if (!canSend.value || actions.value) return
  busy.value = 'plan'
  err.value = ''
  try {
    const r = await post('/api/ask/plan', { text: text.value.trim(), scope: scopeBody.value })
    actions.value = r.actions || []
    note.value = r.note || ''
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = ''
  }
}

// volta ao texto, mantendo o pedido
function edit() {
  tentou.value = false
  actions.value = null
  err.value = ''
  nextTick(() => area.value?.focus())
}

async function run() {
  if (busy.value || !actions.value?.length) return
  busy.value = 'do'
  err.value = ''
  try {
    tentou.value = true
    const r = await post('/api/ask/do', { actions: actions.value }, { retry: 30 })
    tentou.value = false
    results.value = r.results || []
    const nao = results.value.filter((x) => !x.ok || (x.bot && !x.bot.enviada))
    if (results.value.some((x) => x.ok)) delete rascunhos.value[chave] // nada foi: o pedido fica para você tentar de novo
    if (!aberto && nao.length) falhou.value = nao.map((x) => (x.nome ? `${x.nome}: ` : '') + (x.error || (x.bot.porque === 'sombra' ? t('In shadow: not sent.') : t('Left with you: not sent.')))).join('\n')
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = ''
  }
}

function onAreaKey(e) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); plan() }
}
const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); emit('close') } } // preventDefault: não fecha também a sessão de trás
onMounted(() => { document.addEventListener('keydown', onKey); nextTick(() => area.value?.focus()) })
onBeforeUnmount(() => { aberto = false; if (results.value) { results.value = actions.value = null } document.removeEventListener('keydown', onKey) })
</script>

<template>
  <div class="ak-wrap">
    <div class="ak-scrim" aria-hidden="true" @click="emit('close')"></div>
    <section ref="box" class="ak" role="dialog" aria-modal="true" :aria-label="t('Ask Jarbas')">
      <div class="ak-scope" role="group" :aria-label="t('Applies to')">
        <button v-if="first" type="button" :aria-pressed="scope === 'initial'" :disabled="!!busy || planning || !!results" @click="scope = 'initial'"><span class="d" aria-hidden="true"></span>{{ first.name }}</button>
        <button type="button" :aria-pressed="scope === 'pick'" :disabled="!!busy || planning || !!results" @click="scope = 'pick'">{{ t('Pick sessions…') }}</button>
        <button type="button" :aria-pressed="scope === 'all'" :disabled="!!busy || planning || !!results" @click="scope = 'all'">{{ t('All sessions') }}</button>
      </div>
      <div v-if="scope === 'pick' && !planning && !results" class="ak-pick" role="group" :aria-label="t('Pick sessions…')">
        <label v-for="s in sessions" :key="s.sessionId" class="ak-pk">
          <input type="checkbox" :checked="picked.includes(s.sessionId)" @change="togglePick(s.sessionId)" />
          <span>{{ s.name }}</span>
        </label>
        <p v-if="!sessions.length" class="ak-empty">{{ t('No open sessions.') }}</p>
      </div>

      <textarea ref="area" v-model="text" rows="2" maxlength="2000" :readonly="!!busy || planning || !!results" :aria-label="t('What should Jarbas do?')"
        :placeholder="t('What should Jarbas do?')" @keydown="onAreaKey"></textarea>
      <div v-if="mention.length && !planning && !results" class="ak-bots" role="group" :aria-label="t('Bots')">
        <button v-for="b in mention" :key="b.id" type="button" @click="useBot(b)"><b>@{{ b.nome }}</b><span v-if="b.titulo">{{ b.titulo }}</span></button>
      </div>
      <div v-if="!planning && !results" class="ak-bar">
        <span class="ak-hint">{{ bots.length ? t('@ calls a bot · Jarbas shows the plan before doing anything') : t('Jarbas shows the plan before doing anything') }}</span>
        <button type="button" class="ak-send" :aria-label="busy === 'plan' ? t('Thinking…') : t('Send')" :disabled="!canSend" :aria-busy="busy === 'plan'" @click="plan">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7" /></svg>
        </button>
      </div>
      <p v-if="err" class="ak-err" role="alert">{{ err }}</p>

      <div v-if="actions" class="ak-plan" aria-live="polite">
        <span class="ak-k">{{ results ? t('Result') : t("Here's what I'll do") }}</span>
        <p v-if="!actions.length || (note && !results)" class="ak-note">{{ note || t('Nothing to do for that.') }}</p>
        <div v-for="(a, i) in actions" :key="i" class="ak-act">
          <span class="ic" aria-hidden="true">{{ i + 1 }}</span>
          <span class="w">
            <template v-if="a.type === 'bot'">{{ t('@{name} works now in {session}', { name: a.nome, session: a.names[0] }) }}<small>{{ a.modo === 'sombra' ? t('In shadow: shows what it would send, sends nothing') : t('Act: sends it to the session, unless the decision is yours') }}</small><q v-if="a.text">{{ a.text }}</q></template>
            <template v-else-if="a.type === 'send'">{{ t('Send to {names}', { names: (a.names || []).join(', ') }) }}<q>{{ a.text }}</q></template>
            <template v-else>{{ t('New rule for {where}', { where: a.whereLabel }) }}<small>{{ t('Settings → Rules, starts in shadow') }}</small><q>{{ t('When {quando} → {faca}', { quando: a.quando, faca: a.faca }) }}</q></template>
            <template v-for="(r, k) in saiu(i)" :key="k">
              <span v-if="r.bot" class="ak-bot"><q>{{ r.bot.mensagem }}</q><small v-if="r.bot.motivo">{{ r.bot.motivo }}</small><small>{{ r.bot.enviada ? t('Sent to the session.') : r.bot.porque === 'sombra' ? t('In shadow: not sent.') : t('Left with you: not sent.') }}</small></span>
              <span class="ak-res" :class="r.ok ? 'ok' : 'bad'" role="status">{{ r.ok ? '✓ ' + r.label : '✕ ' + (r.nome && a.names?.length > 1 ? r.nome + ': ' : '') + r.error }}</span>
            </template>
          </span>
          <button v-if="!results" type="button" class="ak-x" :disabled="busy === 'do' || tentou" :aria-label="t('Remove from the plan')" @click="actions.splice(i, 1)">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </div>
        <p v-if="busy === 'do' && actions.some((a) => a.type === 'bot')" class="ak-note" role="status">{{ t('The bot is reading the session. This can take a few minutes.') }}</p>
        <span v-if="!results" class="ak-guard">{{ t('Commit, push, delete and production still need you.') }}</span>
        <div class="ak-row">
          <template v-if="results"><button type="button" class="btn rec" @click="emit('close')">{{ t('Done') }}</button></template>
          <template v-else>
            <button type="button" class="btn text" :disabled="busy === 'do'" @click="edit">{{ t('Edit') }}</button>
            <button v-if="actions.length" type="button" class="btn rec" :disabled="busy === 'do'" @click="run">{{ busy === 'do' ? t('Doing…') : actions.length === 1 ? t('Do it') : tn(actions.length, 'Do {n}', 'Do all {n}') }}</button>
          </template>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.ak-wrap { position: fixed; inset: 0; z-index: 90; display: flex; justify-content: center; align-items: flex-start; padding: 12vh 24px 24px; overflow: auto; }
.ak-scrim { position: fixed; inset: 0; background: var(--shade); }
.ak { position: relative; width: min(600px, 100%); background: var(--card); border: 1px solid var(--rule); border-radius: 20px; box-shadow: 0 30px 80px rgba(0, 0, 0, 0.35); overflow: hidden; }

.ak-scope { display: flex; gap: 6px; padding: 14px 16px 0; flex-wrap: wrap; }
.ak-scope button { height: 30px; padding: 0 12px; border-radius: 30px; border: 1px solid var(--line); background: transparent; color: var(--body); font: inherit; font-size: 13px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; max-width: 100%; }
.ak-scope button[aria-pressed="true"] { background: var(--ink); color: var(--paper); border-color: var(--ink); }
.ak-scope button:disabled { cursor: default; }
.ak-scope button:disabled:not([aria-pressed="true"]) { opacity: 0.45; }
.ak-scope .d { width: 6px; height: 6px; border-radius: 50%; background: var(--orange); flex: none; }

.ak-pick { margin: 10px 16px 0; max-height: 168px; overflow: auto; border: 1px solid var(--rule); border-radius: 12px; padding: 4px 0; }
.ak-pk { display: flex; align-items: center; gap: 10px; padding: 6px 12px; font-size: 14px; color: var(--ink); cursor: pointer; }
.ak-pk input { accent-color: var(--accent); width: 16px; height: 16px; margin: 0; }
.ak-empty { margin: 0; padding: 8px 12px; font-size: 13px; color: var(--muted); }

.ak textarea { display: block; width: 100%; box-sizing: border-box; border: 0; background: transparent; color: var(--ink); font: inherit; font-size: 17px; line-height: 1.5; padding: 14px 18px 8px; resize: none; min-height: 84px; }
.ak textarea::placeholder { color: var(--muted); }
.ak textarea:focus-visible { outline: none; }
.ak-bar { display: flex; align-items: center; gap: 10px; padding: 10px 12px 12px 18px; }
.ak-hint { flex: 1; font-size: 12px; color: var(--muted); }
.ak-send { width: 36px; height: 36px; border-radius: 50%; border: 1px solid var(--accent); background: var(--accent); color: var(--on-accent); display: grid; place-items: center; cursor: pointer; flex: none; }
.ak-send:disabled { opacity: 0.45; cursor: not-allowed; }
.ak-send[aria-busy="true"] { opacity: 0.7; }
.ak-err { margin: 0; padding: 0 18px 12px; font-size: 13px; color: var(--err); }

.ak-plan { border-top: 1px solid var(--rule); padding: 16px 18px 18px; display: flex; flex-direction: column; gap: 12px; background: var(--card-hi); }
.ak-k { font-size: 13px; color: var(--muted); }
.ak-note { margin: 0; font-size: 14px; color: var(--body); }
.ak-act { display: flex; gap: 12px; align-items: flex-start; }
.ak-act .ic { width: 28px; height: 28px; border-radius: 8px; background: var(--tint); color: var(--orange-ink); display: grid; place-items: center; flex: none; font-size: 14px; }
.ak-act .w { flex: 1; min-width: 0; font-size: 14px; color: var(--ink); overflow-wrap: anywhere; }
.ak-act .w small { display: block; color: var(--muted); font-size: 13px; }
.ak-act q { display: block; margin-top: 6px; font-family: var(--mono); font-size: 12.5px; color: var(--body); background: var(--paper); border: 1px solid var(--rule); border-radius: 10px; padding: 8px 10px; quotes: none; white-space: pre-wrap; }
.ak-res { display: block; margin-top: 6px; font-size: 13px; }
.ak-res.ok { color: var(--ink); }
.ak-res.bad { color: var(--err); }
.ak-x { width: 28px; height: 28px; flex: none; border-radius: 50%; border: 0; background: transparent; color: var(--muted); display: grid; place-items: center; cursor: pointer; }
.ak-x:disabled { opacity: 0.45; cursor: default; }
.ak-x:hover { background: var(--tint); color: var(--ink); }
.ak-bots { display: flex; flex-wrap: wrap; gap: 6px; padding: 0 16px 6px; }
.ak-bots button { display: inline-flex; gap: 8px; align-items: baseline; height: 30px; padding: 0 12px; border-radius: 30px; border: 1px solid var(--line); background: transparent; color: var(--ink); font: inherit; font-size: 13px; cursor: pointer; }
.ak-bots button span { color: var(--muted); }
.ak-bots button:hover { border-color: var(--ink); }
.ak-bots button:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.ak-bot { display: flex; flex-direction: column; gap: 4px; }
.ak-bot small { display: block; color: var(--muted); font-size: 13px; }
.ak-guard { font-size: 12px; color: var(--muted); }
.ak-row { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; }
.ak-row .btn { height: 38px; padding: 0 18px; font-size: 14px; }

.ak-scope button:focus-visible, .ak-send:focus-visible, .ak-x:focus-visible, .ak-pk:focus-within { outline: 2px solid var(--accent-ink); outline-offset: 2px; }

@media (max-width: 720px) {
  .ak-wrap { padding: 0; align-items: flex-end; }
  .ak { width: 100%; border-radius: 24px 24px 0 0; padding-bottom: env(safe-area-inset-bottom); max-height: 92vh; overflow: auto; }
}
</style>
