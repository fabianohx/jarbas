<script setup>
// O que falta, sempre à vista no alto da conversa; um toque abre a lista. Mockup aprovado: docs/mockups/missao-fecha (B).
import { computed, ref, watch } from 'vue'
import { t, tn } from './i18n.js'
import { ciclo, fechando, nomeDoPasso, RUN, status } from './missoes.js'

const props = defineProps({ mission: { type: Object, required: true } })
const emit = defineEmits(['abre'])
const aberta = ref(false)
watch(() => props.mission.id, () => { aberta.value = false })

const f = computed(() => props.mission.fecho)
const etapas = computed(() => {
  const n = f.value?.passo ? Infinity : props.mission.etapa - 1
  return props.mission.plano.etapas.map((txt, i) => ({ txt, c: i < n ? 'ok' : i === n ? 'now' : '' }))
})
const nota = ({ k, estado }) => {
  const { conflitos, limpos } = f.value
  if (estado === 'pend') return t('left for the end')
  if (estado === 'pulou') return t('skipped')
  if (k === 'rebase' && estado === 'ok' && conflitos) return tn(conflitos, '1 conflict resolved', '{n} conflicts resolved')
  if (k === 'validar' && estado) return estado === 'ok' ? tn(limpos, '1 clean cycle', '{n} clean cycles') : ciclo(f.value)
  return ''
}
const passos = computed(() => (f.value?.passos || []).map((p) => ({ txt: nomeDoPasso(p.k, f.value.raiz), c: p.estado, nota: nota(p) })))
const frase = computed(() => {
  const m = props.mission
  if (!['trabalhando', 'voce', 'pausada'].includes(m.estado)) return status(m)
  const total = etapas.value.length, n = Math.min(m.etapa || 1, total)
  const where = f.value?.passo ? fechando(m) : t('Step {n} of {total}: {what}', { n, total, what: m.plano.etapas[n - 1] })
  return m.estado === 'pausada' ? t('Paused. {where}', { where }) : where
})
</script>

<template>
  <div class="fx" :class="{ still: !RUN.includes(mission.estado) }">
    <button type="button" :aria-expanded="aberta" @click="aberta = !aberta; emit('abre')"><span>{{ frase }}</span><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg></button>
    <div class="fx-b" aria-hidden="true"><i v-for="(e, k) in etapas" :key="k" :class="e.c"></i><template v-if="passos.length"><b></b><i v-for="p in passos" :key="p.txt" :class="p.c"></i></template></div>
    <div v-if="aberta" class="fx-l">
      <ul><li v-for="(e, k) in etapas" :key="k" :class="e.c" :aria-current="e.c === 'now' ? 'step' : undefined">{{ e.txt }}</li></ul>
      <template v-if="passos.length">
        <h2>{{ t('To wrap up') }}</h2>
        <ul><li v-for="p in passos" :key="p.txt" :class="p.c" :aria-current="p.c === 'now' ? 'step' : undefined"><span>{{ p.txt }}<small v-if="p.nota">{{ p.nota }}</small></span></li></ul>
      </template>
    </div>
  </div>
</template>

<style scoped>
.fx { flex: none; margin: 0 6px; border-bottom: 1px solid var(--rule); }
.fx > button { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 44px; padding: 6px 0; border: 0; background: none; color: var(--ink); font: inherit; font-size: 15px; line-height: 21px; text-align: left; overflow-wrap: anywhere; cursor: pointer; }
.fx > button:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; border-radius: 8px; }
.fx > button svg { flex: none; margin-left: auto; }
.fx > [aria-expanded=true] svg { transform: rotate(180deg); }
.fx-b { display: flex; gap: 4px; padding: 0 0 12px; }
.fx-b i { flex: 1; height: 4px; border-radius: 2px; background: var(--line); }
.fx-b .ok { background: var(--ink); } .fx-b .now { background: var(--orange); } .fx-b .pend { background: var(--warn-line); }
.fx-b b { flex: none; width: 8px; }
.fx-l { max-height: 50vh; overflow: auto; padding: 0 0 12px; font-size: 14px; line-height: 20px; }
.fx-l h2 { margin: 10px 0 2px; font-size: 14px; line-height: 20px; font-weight: 500; }
.fx-l ul { margin: 0; padding: 0; list-style: none; }
.fx-l li { display: grid; grid-template-columns: 18px minmax(0, 1fr); gap: 10px; align-items: center; padding: 5px 0; color: var(--body); overflow-wrap: anywhere; }
.fx-l small { display: block; color: var(--muted); font-size: 13px; line-height: 18px; font-weight: 400; }
.fx-l li::before { content: ''; width: 9px; height: 9px; margin: auto; border-radius: 50%; border: 1.5px solid var(--quiet); box-sizing: border-box; }
.fx-l .ok::before { background: var(--ink); border-color: var(--ink); }
.fx-l .pend::before { border-color: var(--orange); }
.fx-l .now { color: var(--ink); font-weight: 500; }
.fx-l .now::before { width: 14px; height: 14px; border: 2px solid color-mix(in srgb, var(--orange) 25%, transparent); border-top-color: var(--orange); animation: ms-sp .9s linear infinite; }
.still .fx-l .now::before { animation: none; border-color: var(--orange); }
@media (max-width: 820px) { .fx { margin-bottom: 4px; } }
@media (prefers-reduced-motion: reduce) { .fx-l .now::before { animation-duration: 3s; } }
</style>
