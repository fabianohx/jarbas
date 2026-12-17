<script setup>
import { previewLabel } from './api.js'
import { t, tn } from './i18n.js'
// Modo interativo: a fila de "Para você" em tela cheia, uma sessão por vez. Mandou, vem a próxima.
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({
  pending: { type: Array, required: true },
  canAnswer: Boolean,
  ago: { type: Function, required: true },
  blocked: { type: Function, required: true },
  reply: { type: Function, required: true }, // (p, body) → { ok, text }
  autoLeft: { type: Function, required: true },
  cancelAuto: { type: Function, required: true },
  hideClose: { type: Function, required: true },
  sendLabel: { type: Object, required: true },
})
const emit = defineEmits(['close', 'open-session'])

const qkey = (p) => p.sessionId + '|' + p.since
// a ordem é uma foto de quando abriu; pergunta nova entra no fim, nunca na frente da que está na tela
const order = ref(props.pending.map(qkey))
const results = ref({}) // qkey -> { kind: 'sent' | 'skipped' | 'gone', name, text }
const at = ref(0)
const byKey = computed(() => new Map(props.pending.map((p) => [qkey(p), p])))
watch(byKey, (m) => {
  const add = [...m.keys()].filter((k) => !order.value.includes(k))
  if (add.length) order.value = [...order.value, ...add]
})

const curKey = computed(() => order.value[at.value] ?? null)
const cur = computed(() => (curKey.value ? byKey.value.get(curKey.value) ?? null : null))
const lastName = ref({}) // qkey -> nome, para o resumo quando a pendência já saiu da lista
watch(byKey, (m) => { for (const [k, p] of m) lastName.value[k] = p.name }, { immediate: true })

function nextOpen(from) {
  for (let i = from; i < order.value.length; i++) {
    const k = order.value[i]
    if (!results.value[k] && byKey.value.has(k)) return i
  }
  return -1
}
const finished = computed(() => nextOpen(0) === -1)
// a pendência da vez saiu sozinha (respondida no terminal ou pelo Jarbas): avisa e segue
watch(cur, (p) => {
  const k = curKey.value
  if (p || !k || results.value[k]) return
  results.value = { ...results.value, [k]: { kind: 'gone', name: lastName.value[k], text: t('answered elsewhere') } }
  flash(t('{name} was already answered elsewhere', { name: lastName.value[k] || t('The session') }), '')
  advance()
})

const locked = ref(false) // depois de avançar, um toque duplo não pode responder a próxima sem ler
let lockTimer
function advance() {
  const i = nextOpen(at.value + 1)
  at.value = i === -1 ? nextOpen(0) : i
  if (at.value === -1) at.value = order.value.length
  editing.value = false
  draft.value = ''
  ctxOpen.value = false
  locked.value = true
  clearTimeout(lockTimer)
  lockTimer = setTimeout(() => (locked.value = false), 700)
}
function skip() {
  if (!curKey.value || locked.value) return
  results.value = { ...results.value, [curKey.value]: { kind: 'skipped', name: cur.value?.name, text: props.blocked(cur.value) ? t('terminal only') : t('skipped') } }
  advance()
}
const skipped = computed(() => order.value.filter((k) => results.value[k]?.kind === 'skipped' && byKey.value.has(k)))
function backToSkipped() {
  const r = { ...results.value }
  for (const k of skipped.value) delete r[k]
  results.value = r
  at.value = nextOpen(0)
}

const toast = ref(null)
let toastTimer
function flash(title, sub) {
  toast.value = { title, sub }
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => (toast.value = null), 2500)
}

// respostas: opção marcada (começa na do Jarbas), proposta, ou texto seu
const picks = ref({})
const primary = (p) => p.options.find((o) => p.rule?.label && o.label === p.rule.answer) ?? p.options.find((o) => o.label === p.jarbas?.choice) ?? p.options.find((o) => o.recommended) ?? p.options[0]
const pick = computed(() => (cur.value?.options?.length ? picks.value[curKey.value] ?? primary(cur.value)?.label : null))
const proposalLabel = (p) => (p.yours || !props.sendLabel[p.source] ? t('Send this answer') : props.sendLabel[p.source])
const editing = ref(false)
const draft = ref('')
const draftEl = ref(null)
const ctxOpen = ref(false)
const sending = ref(false)
const err = ref('')
async function edit(text) {
  draft.value = text || ''
  editing.value = true
  await nextTick()
  draftEl.value?.focus()
}
async function send(body, label) {
  const p = cur.value
  if (!p || locked.value || sending.value || props.blocked(p)) return
  sending.value = true
  err.value = ''
  const res = await props.reply(p, body)
  sending.value = false
  if (!res?.ok) return (err.value = res?.text || t("Couldn't send."))
  const said = body.text ?? label
  results.value = { ...results.value, [qkey(p)]: { kind: 'sent', name: p.name, text: said.length > 48 ? said.slice(0, 47) + '…' : said } }
  flash(t('{name} got the answer', { name: p.name }), t('“{said}” · the session moved on', { said: said.length > 60 ? said.slice(0, 59) + '…' : said }))
  advance()
}
function sendDraft() {
  const text = draft.value.trim()
  if (text) send({ text }, text)
}
async function dismiss(p) {
  await props.hideClose(p)
  results.value = { ...results.value, [qkey(p)]: { kind: 'sent', name: p.name, text: t('dismissed') } }
  advance()
}

const done = computed(() => order.value.filter((k) => results.value[k]))
const sentCount = computed(() => done.value.filter((k) => results.value[k].kind === 'sent').length)
const pos = computed(() => Math.min(at.value, order.value.length - 1) + 1)
const seg = (k, i) => (i === at.value && !finished.value ? 'now' : results.value[k]?.kind === 'sent' ? 'done' : results.value[k] ? 'skipd' : '')
const GLYPH = { sent: '✓', skipped: '↷', gone: '·' }

onBeforeUnmount(() => { clearTimeout(lockTimer); clearTimeout(toastTimer) })
</script>

<template>
  <div class="im" role="dialog" aria-modal="true" :aria-label="t('Answer in sequence')">
    <div v-if="toast" class="im-toast" role="status"><span class="im-ok" aria-hidden="true">✓</span><span>{{ toast.title }}<small v-if="toast.sub">{{ toast.sub }}</small></span></div>

    <header class="im-top">
      <div class="im-top-r">
        <button v-if="editing" type="button" class="im-ic" :aria-label="t('Back')" @click="editing = false">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M15 6l-6 6 6 6" /></svg>
        </button>
        <button v-else type="button" class="im-ic" :aria-label="t('Close')" @click="emit('close')">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
        </button>
        <span class="im-count mono">
          <template v-if="finished">{{ t('queue empty') }}</template>
          <template v-else><b>{{ pos }}</b> {{ t('of {total}', { total: order.length }) }}<template v-if="editing"> · {{ t('writing') }}</template></template>
        </span>
        <button v-if="editing" type="button" class="im-skip on" :disabled="!draft.trim() || sending || locked" @click="sendDraft">{{ t('Send') }}</button>
        <button v-else-if="!finished" type="button" class="im-skip" :disabled="locked" @click="skip">{{ t('Skip') }}<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M9 6l6 6-6 6" /></svg></button>
        <span v-else class="im-ic-sp"></span>
      </div>
      <div v-if="!editing" class="im-bar" aria-hidden="true"><i v-for="(k, i) in order" :key="k" :class="seg(k, i)"></i></div>
    </header>

    <!-- fim da fila -->
    <div v-if="finished" class="im-end">
      <span class="im-big" aria-hidden="true">✓</span>
      <h2 v-if="done.length">{{ tn(sentCount, '{n} reply sent', '{n} replies sent') }}.<template v-if="skipped.length"><br />{{ tn(skipped.length, '{n} question skipped', '{n} questions skipped') }}.</template></h2>
      <h2 v-else>{{ t('Nothing waiting for you.') }}</h2>
      <ul v-if="done.length" class="im-sum mono">
        <li v-for="k in done" :key="k"><b>{{ GLYPH[results[k].kind] }}</b><span>{{ results[k].name }} · {{ results[k].text }}</span></li>
      </ul>
      <button v-if="skipped.length" type="button" class="im-send" @click="backToSkipped">{{ tn(skipped.length, 'Back to the skipped one', 'Back to the {n} skipped') }}</button>
      <button type="button" class="im-ghost" @click="emit('close')">{{ t('Close') }}</button>
    </div>

    <!-- escrever ou editar -->
    <template v-else-if="cur && editing">
      <div class="im-body">
        <div class="im-who mono"><span class="sq-name" aria-hidden="true"></span><span class="im-nm">{{ cur.name }}</span></div>
        <p class="im-q-small">{{ cur.question }}</p>
        <textarea ref="draftEl" v-model="draft" class="im-edit" rows="6" :aria-label="t('Answer for {name}', { name: cur.name })" @keydown.meta.enter="sendDraft"></textarea>
        <p v-if="err" class="mono note err" role="status">{{ err }}</p>
      </div>
    </template>

    <!-- a pendência da vez -->
    <template v-else-if="cur">
      <div class="im-body">
        <div class="im-who mono">
          <span class="sq-name" aria-hidden="true"></span><span class="im-nm">{{ cur.name }}</span>· {{ ago(cur.since) }}
          <span v-if="cur.others?.length" class="im-more">{{ tn(cur.others.length, '+{n} pending item', '+{n} pending items') }}</span>
        </div>
        <h2 class="im-q">{{ cur.question }}</h2>
        <template v-if="cur.context">
          <p class="im-ctx" :class="{ open: ctxOpen }">{{ cur.context }}</p>
          <button v-if="cur.context.length > 110" type="button" class="im-ctx-more mono" @click="ctxOpen = !ctxOpen">{{ ctxOpen ? t('less ▴') : t('see context ▾') }}</button>
        </template>

        <p v-if="blocked(cur)" class="im-term mono">{{ blocked(cur) }}</p>
        <div v-if="cur.options.length" class="im-opts" role="radiogroup" :aria-label="t('Answers for {name}', { name: cur.name })">
          <button v-for="o in cur.options" :key="o.label" type="button" role="radio" class="im-o" :class="{ on: pick === o.label }" :aria-checked="pick === o.label"
                  :disabled="!!blocked(cur)" @click="picks = { ...picks, [curKey]: o.label }">
            <span class="im-r" aria-hidden="true"></span>
            <span class="im-l">{{ o.label }}<span v-if="o === primary(cur)" class="im-tag mono">{{ t('Jarbas recommends') }}</span></span>
            <span v-if="o.effect" class="im-e">{{ o.effect }}</span>
          </button>
        </div>
        <div v-else-if="cur.proposal" class="im-prop"><span class="im-k mono">{{ cur.rule ? t('Your rule') : t('Jarbas proposes sending') }}</span><p>“{{ cur.proposal }}”</p></div>

        <a v-if="cur.preview" class="preview" :href="cur.preview.url" target="_blank" rel="noopener">
          <img v-if="cur.preview.img" :src="cur.preview.img" :alt="t('Preview of the prototype the session published')" loading="lazy" />
          <span v-else class="preview-wait mono">{{ t('Generating the preview…') }}</span>
          <span class="preview-link"><span>{{ previewLabel(cur.preview)[0] }}</span><span class="mono">{{ previewLabel(cur.preview)[1] }}</span><span aria-hidden="true">↗</span></span>
        </a>
        <div v-if="autoLeft(cur) !== null" class="auto-bar" role="status">
          <span class="mono auto-sec">{{ autoLeft(cur) }}s</span>
          <span>{{ t('I will answer') }} <b>“{{ cur.autoAnswer }}”</b>{{ t(': simple, reversible decision.') }}</span>
          <button type="button" class="auto-cancel" :disabled="!canAnswer" @click="cancelAuto(cur)">{{ t('Cancel') }}</button>
        </div>
        <div v-if="cur.login" class="login-box" role="status"><span>{{ t('Jarbas handles the login at') }} <b>{{ cur.login.host }}</b>{{ t('. Details on the “Needs you” card.') }}</span></div>
        <p v-if="cur.conflict" class="mono note warn">{{ t('In the same folder and branch ({branch}) as {others}.', { branch: cur.conflict.branch, others: cur.conflict.with.join(', ') }) }}</p>
        <p v-if="err" class="mono note err" role="status">{{ err }}</p>
      </div>

      <footer class="im-foot">
        <button v-if="blocked(cur)" type="button" class="im-send alt" :disabled="locked" @click="skip">{{ t('Skip to the next') }}</button>
        <button v-else-if="cur.options.length" type="button" class="im-send" :disabled="locked || sending" @click="send({ label: pick }, pick)">
          {{ sending ? t('Sending reply…') : t('Send') }}<span v-if="!sending" class="im-what">· {{ pick }}</span>
        </button>
        <button v-else-if="cur.proposal" type="button" class="im-send" :disabled="locked || sending" @click="send({ text: cur.proposal }, proposalLabel(cur))">{{ sending ? t('Sending reply…') : proposalLabel(cur) }}</button>
        <button v-else type="button" class="im-send" :disabled="locked" @click="edit('')">{{ t('Write an answer') }}</button>
        <div class="im-subs mono">
          <button v-if="!blocked(cur) && cur.options.length" type="button" @click="edit('')">{{ t('Write another') }}</button>
          <button v-else-if="!blocked(cur) && cur.proposal" type="button" @click="edit(cur.proposal)">{{ t('Edit first') }}</button>
          <button v-if="cur.source === 'fechamento'" type="button" :disabled="!canAnswer" @click="dismiss(cur)">{{ t('Dismiss') }}</button>
          <button type="button" @click="emit('open-session', cur.sessionId)">{{ t('Open the session') }}</button>
        </div>
      </footer>
    </template>
  </div>
</template>
