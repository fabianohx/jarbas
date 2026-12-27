<script setup>
// Faixa do "Para você" (mockup B, 21/12): o bot em sombra que respondeu igual a você o bastante pergunta se pode agir sozinho.
// Não entra na fila das sessões. "Ainda não" espera mais 5 rodadas (bots.ready). Com a fila vazia, abre já com os acertos.
// back: o bot agia e você cancelou a resposta dele, então ele voltou para a sombra (decide.cancel); "Entendi" tira o aviso.
import { ref, watch } from 'vue'
import { clock, post } from './api.js'
import { t } from './i18n.js'

const props = defineProps({
  bot: { type: Object, default: null }, // { id, nome, iguais, total, exemplos: [{ at, session, question, mensagem, reply }] }
  back: { type: Object, default: null }, // { id, nome, at, sessionId, answer } no lugar de bot: voltou para a sombra
  sessionName: { type: Function, default: (id) => id },
  alone: Boolean,
  trocou: Boolean, // a lista de cartões acabou de mudar
  canAnswer: Boolean,
})
const open = ref(props.alone && !props.back)
watch(() => props.alone, (v) => { if (v) open.value = true })
const busy = ref(false)
const msg = ref('')
async function send(body) {
  if (busy.value || props.trocou || !props.canAnswer) return
  busy.value = true
  msg.value = ''
  try {
    await post('/api/regras', { id: (props.back ?? props.bot).id, ...body })
  } catch (e) {
    msg.value = e.message
    busy.value = false
  }
}
const q = () => props.back ? t('@{name} went back to shadow: you cancelled its answer in {session}.', { name: props.back.nome, session: props.sessionName(props.back.sessionId) }) : t('@{name} answered the same as you {same} of {total}. Can it act on its own?', { name: props.bot.nome, same: props.bot.iguais, total: props.bot.total })
</script>

<template>
  <section v-if="back" class="bp" :aria-label="q()">
    <div class="bp-top">
      <p class="bp-t">{{ q() }}</p>
      <span class="bp-acts">
        <button type="button" class="btn text bp-sm" :disabled="busy || trocou || !canAnswer" @click="send({ ligada: true, sombra: false })">{{ t('Let it act again') }}</button>
        <button type="button" class="btn rec bp-sm" :disabled="busy || trocou || !canAnswer" @click="send({ voltou: null })">{{ t('Got it') }}</button>
      </span>
    </div>
    <p class="bp-n">{{ t('It would have sent: “{answer}”. It acts again after it matches you 5 times.', { answer: back.answer }) }}</p>
    <p v-if="msg" class="mono note err" role="alert">{{ msg }}</p>
  </section>
  <section v-else class="bp" :class="{ open }" :aria-label="t('@{name} is ready to act', { name: bot.nome })">
    <div class="bp-top">
      <p class="bp-t">{{ q() }}</p>
      <span class="bp-acts">
        <button v-if="!open" type="button" class="btn text bp-sm" @click="open = true">{{ t('See matches') }}</button>
        <button type="button" class="btn text bp-sm" :disabled="busy || trocou || !canAnswer" @click="send({ adiado: bot.total })">{{ t('Not yet') }}</button>
        <button type="button" class="btn rec bp-sm" :disabled="busy || trocou || !canAnswer" @click="send({ ligada: true, sombra: false })">{{ t('Let it act') }}</button>
      </span>
    </div>
    <template v-if="open">
      <div class="bp-ev">
        <div v-for="x in bot.exemplos" :key="x.at + x.session" class="bp-e">
          <span class="mono bp-s">{{ clock(x.at) }} · {{ x.session }}</span>
          <p v-if="x.question" class="bp-q">{{ x.question }}</p>
          <div><span class="mono bp-l">@{{ bot.nome }}</span><p>“{{ x.mensagem }}”</p></div>
          <div><span class="mono bp-l">{{ t('you') }}</span><p>“{{ x.reply }}” <span class="mono bp-ok">✓</span></p></div>
        </div>
      </div>
      <p class="bp-n">{{ t('Commit, push and deploy stay with you.') }}</p>
    </template>
    <p v-if="msg" class="mono note err" role="alert">{{ msg }}</p>
  </section>
</template>

<style>
.bp { width: 100%; max-width: 880px; margin: 0 auto; box-sizing: border-box; border: 1px solid var(--tint-2); background: var(--tint); border-radius: 16px; padding: 12px 16px; display: flex; flex-direction: column; gap: 12px; }
.bp-top { display: flex; align-items: center; gap: 8px 14px; flex-wrap: wrap; }
.bp-t { flex: 1 1 260px; margin: 0; color: var(--ink); line-height: 22px; }
.bp.open .bp-t { font-size: 22px; line-height: 28px; letter-spacing: -0.4px; }
.bp-acts { display: flex; gap: 8px; flex-wrap: wrap; }
.bp .btn.bp-sm { flex: none; height: 32px; min-height: 0; padding: 0 14px; font-size: 13px; }
.bp-ev { display: flex; flex-direction: column; border-top: 1px solid var(--tint-2); }
.bp-e { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 4px 24px; padding: 12px 0; border-bottom: 1px solid var(--tint-2); }
.bp-e p { margin: 0; color: var(--body); }
.bp-s, .bp-q { grid-column: 1 / -1; }
.bp-s, .bp-l { font-size: 12px; color: var(--muted); }
.bp-l { display: block; margin-bottom: 2px; }
.bp-q { color: var(--ink) !important; }
.bp-ok { color: var(--orange-ink); }
.bp-n { margin: 0; font-size: 13px; color: var(--muted); }
@media (max-width: 720px) {
  .bp-e { grid-template-columns: minmax(0, 1fr); }
}
</style>
