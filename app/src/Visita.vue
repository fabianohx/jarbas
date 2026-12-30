<script setup>
// O bloco no topo de Para você. Mockup aprovado: docs/mockups/sprints-2-3 (visita).
import { computed } from 'vue'
import { locale, t } from './i18n.js'
import { pendencias, YOU } from './missoes.js'
import { desde, fechaVisita } from './visita.js'

const props = defineProps({
  missoes: { type: Array, required: true },
  sessoes: { type: Array, required: true }, // as que não são de missão e que o Jarbas acompanha
  falhas: { type: Array, required: true },
})
const emit = defineEmits(['open-mission', 'open-session'])

const depois = (iso) => !!iso && Date.parse(iso) > Date.parse(desde.value)
const quando = computed(() => {
  const d = new Date(desde.value), hoje = new Date()
  const time = d.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
  if (d.toDateString() === hoje.toDateString()) return t('Since {time}', { time })
  hoje.setDate(hoje.getDate() - 1)
  if (d.toDateString() === hoje.toDateString()) return t('Since yesterday, {time}', { time })
  return t('Since {day}, {time}', { day: d.toLocaleDateString(locale(), { day: '2-digit', month: '2-digit' }), time })
})
function daMissao(m) {
  const fala = m.conversa.at(-1)?.at
  if (!depois(m.estado === 'pronta' ? m.pronta || fala : fala) && !(m.estado === 'erro' && depois(m.parou))) return null // erro ao planejar ou começar não vira fala
  if (m.estado === 'erro') return { erro: 1, txt: m.erro ? t('Stopped by an error: {error}', { error: m.erro }) : t('Stopped by an error') }
  if (YOU.includes(m.estado)) return { txt: t('Waiting for an answer from you') }
  if (m.estado === 'pronta') return { txt: pendencias(m) ? t('Ready, with something pending') : m.push || m.semCommit || m.semPush ? t('Delivered') : t('Delivered. Your push is missing') }
  return null
}
function daSessao(s) {
  const f = s.state !== 'trabalhando' && props.falhas.find((x) => x.sessionId === s.sessionId && depois(x.at) && !(Date.parse(s.since) > Date.parse(x.at)))
  if (f) return { erro: 1, txt: f.what === 'login' ? t('Stopped by an error: the login failed') : t('Stopped by an error: Jarbas could not answer') }
  if (!depois(s.since)) return null
  return s.state === 'espera' ? { txt: t('Waiting for an answer from you') } : s.state === 'concluida' || (s.state === 'parada' && s.goal?.reached) ? { txt: t('Finished what you asked') } : null
}
const linhas = computed(() => (desde.value ? [
  ...props.missoes.map((m) => ({ id: m.id, nome: m.nome, missao: true, ...daMissao(m) })),
  ...props.sessoes.map((s) => ({ id: s.sessionId, nome: s.name, ...daSessao(s) })),
].filter((x) => x.txt) : []))
</script>

<template>
  <section v-if="linhas.length" class="vis" :aria-label="quando">
    <h2>{{ quando }}<button type="button" class="linkish" @click="fechaVisita">{{ t('Close') }}</button></h2>
    <ul>
      <li v-for="x in linhas" :key="x.id"><button type="button" @click="emit(x.missao ? 'open-mission' : 'open-session', x.id)"><b>{{ x.nome }}</b><span :class="{ er: x.erro }">{{ x.txt }}</span></button></li>
    </ul>
  </section>
</template>

<style>
.vis { border: 1px solid var(--rule); border-radius: 14px; padding: 14px 16px; margin: 0 auto 22px; width: 100%; max-width: 880px; box-sizing: border-box; }
.vis h2 { margin: 0 0 8px; font-size: 15px; line-height: 21px; font-weight: 500; display: flex; }
.vis h2 button { margin-left: auto; }
.vis ul { margin: 0; padding: 0; list-style: none; }
.vis li button { width: 100%; min-height: 40px; display: grid; grid-template-columns: minmax(0, 210px) minmax(0, 1fr); gap: 4px 16px; align-items: baseline; border: 0; background: none; color: var(--ink); font: inherit; font-size: 15px; padding: 7px 0; text-align: left; cursor: pointer; }
.vis li button:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; border-radius: 6px; }
.vis li b { font-weight: 500; overflow-wrap: anywhere; }
.vis li span { color: var(--body); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
.vis li .er { color: var(--warn); }
@media (max-width: 720px) { .vis li button { grid-template-columns: minmax(0, 1fr); } .vis li { padding: 4px 0; } }
</style>
