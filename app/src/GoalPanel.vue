<script setup>
// Objetivo da sessão: de onde veio, progresso, o que falta e o que foi feito; editar, trocar e responder sozinho.
import { ref, watch } from 'vue'
import { post, recemTrocado } from './api.js'
import { t, tn } from './i18n.js'

const props = defineProps({ item: { type: Object, required: true }, canAnswer: Boolean, showAuto: { type: Boolean, default: true }, compact: Boolean })
const sourceLabel = (s) => ({ voce: t('set by you'), goal: t('from /goal'), inferido: t('inferred from your requests') })[s]
const total = (g) => (g?.done?.length || 0) + (g?.left?.length || 0)
const pct = (g) => (total(g) ? Math.round((g.done.length * 100) / total(g)) : 0)
const editing = ref(false)
const doneOpen = ref(false) // compacto: o feito fica recolhido numa linha
const draft = ref('')
const msg = ref('')
watch(() => props.item.sessionId, () => { editing.value = false; msg.value = '' })

async function send(url, body) {
  msg.value = ''
  try {
    await post(url, body)
    return true
  } catch (e) {
    msg.value = e.message
    return false
  }
}
function start() {
  draft.value = props.item.goal?.text || ''
  editing.value = true
}
const trocou = recemTrocado(() => [props.item.sessionId, props.item.goal?.suggest].join('|'))
const saving = ref(false) // trava o formulário: Cancelar no meio não desfaria o que já foi
async function save(text) {
  if (saving.value) return
  const escrito = draft.value, sid = props.item.sessionId
  saving.value = true
  const ok = await send('/api/goal', { sessionId: sid, text })
  saving.value = false
  if (ok && draft.value === escrito && props.item.sessionId === sid) editing.value = false
}
const keep = () => send('/api/goal', { sessionId: props.item.sessionId, keep: props.item.goal.suggest })
const setAuto = (on) => send('/api/auto', { sessionId: props.item.sessionId, on })
</script>

<template>
  <section class="block goal-sec" :aria-labelledby="`goal-${item.sessionId}`">
    <div class="goal-head">
      <h3 :id="`goal-${item.sessionId}`" class="eyebrow">{{ t('Goal') }}</h3>
      <span v-if="item.goal && !compact" class="chip src">{{ sourceLabel(item.goal.source) }}</span>
      <button v-if="!editing" type="button" class="link" :disabled="!canAnswer" @click="start">{{ item.goal ? t('Edit') : t('Set') }}</button>
    </div>
    <form v-if="editing" class="goal-edit" :inert="saving" @submit.prevent="save(draft)">
      <textarea v-model="draft" rows="2" maxlength="200" :aria-label="t('Session goal')" :placeholder="t('The result this session needs to deliver')"></textarea>
      <div class="goal-edit-actions">
        <button type="submit" class="btn alt" :disabled="!draft.trim() || saving">{{ saving ? t('Saving…') : t('Save') }}</button>
        <button type="button" class="btn text" @click="editing = false">{{ t('Cancel') }}</button>
        <button v-if="item.goal?.source === 'voce'" type="button" class="link" @click="save('')">{{ t('Back to inferred') }}</button>
      </div>
    </form>
    <template v-else-if="item.goal">
      <p class="goal-big">{{ item.goal.text }}<span v-if="item.goal.reached" class="chip ok">{{ t('reached') }}</span></p>
      <span v-if="total(item.goal)" class="prog wide"><span class="bar"><span :style="{ width: pct(item.goal) + '%' }"></span></span><span class="mono">{{ t('{done} of {total}', { done: item.goal.done.length, total: total(item.goal) }) }}</span></span>
      <div v-if="item.goal.suggest" class="goal-suggest">
        <p>{{ t('It looks like the goal changed to') }} <b>“{{ item.goal.suggest }}”</b>{{ t(', based on your latest requests.') }}</p>
        <div><button type="button" class="link" :disabled="trocou || saving" @click="save(item.goal.suggest)">{{ t('Switch') }}</button><button type="button" class="link" :disabled="trocou || saving" @click="keep">{{ t('Keep current') }}</button></div>
      </div>
      <ol v-if="compact && item.goal.left.length" class="todo">
        <li v-for="(l, i) in item.goal.left" :key="l.item"><span class="mono n">{{ i + 1 }}</span><span>{{ l.item }}</span><span class="mono who" :class="{ you: l.who === 'voce' }">{{ l.who === 'voce' ? t('you') : t('session') }}</span></li>
      </ol>
      <div v-else-if="item.goal.left.length">
        <p class="mono list-eye">{{ t('Left') }}</p>
        <div v-for="l in item.goal.left" :key="l.item" class="check"><span class="box" aria-hidden="true"></span><span>{{ l.item }}</span><span class="mono who" :class="{ you: l.who === 'voce' }">{{ l.who === 'voce' ? t('waits for you') : t('the session') }}</span></div>
      </div>
      <button v-if="compact && item.goal.done.length" type="button" class="fold mono" :aria-expanded="doneOpen" @click="doneOpen = !doneOpen">
        <span>✓ {{ tn(item.goal.done.length, '{n} item done', '{n} items done') }}<template v-if="!doneOpen"> · {{ t('last: {last}', { last: item.goal.done[item.goal.done.length - 1] }) }}</template></span><span>{{ doneOpen ? '▾' : '▸' }}</span>
      </button>
      <div v-if="item.goal.done.length && (!compact || doneOpen)">
        <p v-if="!compact" class="mono list-eye">{{ t('Done') }}</p>
        <div v-for="d in item.goal.done" :key="d" class="check done"><span class="box" aria-hidden="true"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" style="stroke: var(--paper)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5L19 7" /></svg></span><span>{{ d }}</span></div>
      </div>
    </template>
    <p v-else class="mono">{{ t("Jarbas hasn't inferred this session's goal yet. It reads when the session stops; set one yourself if you like.") }}</p>
    <p v-if="msg" class="mono note err" role="status">{{ msg }}</p>
    <label v-if="showAuto && item.scope === 'atua'" class="pick-row auto-row">
      <span class="ses-text">
        <span class="auto-title">{{ t('Act: keeps going on its own for simple decisions') }}</span>
        <span class="mono path wrap">{{ t('Answers safe options Claude recommended and, if the session stops before the goal, sends the next step (up to 5 per hour; stops if the goal does not move in 2). Never commit, push, deploy or delete. Warns 1 min before, and you can cancel.') }}</span>
      </span>
      <input type="checkbox" role="switch" :checked="item.auto" :disabled="!canAnswer" @change="setAuto($event.target.checked)" />
      <span class="tgl" aria-hidden="true"></span>
    </label>
  </section>
</template>
