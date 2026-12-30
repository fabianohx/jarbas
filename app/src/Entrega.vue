<script setup>
// O que a missão pronta entregou. Missão antiga sem `entrega`: cai no plano e no que decidiu.
import { computed } from 'vue'
import { t, tn } from './i18n.js'
import { escreve, recado } from './missoes.js'

const props = defineProps({ mission: { type: Object, required: true }, travado: Boolean })
const e = computed(() => props.mission.entrega || { resultado: props.mission.plano?.resultado, prova: props.mission.plano?.prova, decidi: props.mission.decidi, fora: [] })
const pend = computed(() => props.mission.fecho?.pend || [])
const lista = (v) => [v || []].flat().map((x) => (typeof x === 'string' ? x : x.txt || x.decisao || JSON.stringify(x)))
</script>

<template>
  <dl class="et">
    <template v-if="e.resultado"><dt>{{ t('Result') }}</dt><dd>{{ e.resultado }}</dd></template>
    <template v-if="pend.length"><dt>{{ t('Pending') }}</dt><dd><ul><li v-for="p in pend" :key="p.passo">{{ p.passo }}: {{ p.txt }}</li></ul></dd></template>
    <template v-if="e.prova"><dt>{{ pend.length ? t('Passed') : t('Proof') }}</dt><dd>{{ e.prova }}</dd></template>
    <template v-if="lista(e.decidi).length"><dt>{{ t('I decided for you') }}</dt><dd><ul><li v-for="d in lista(e.decidi)" :key="d">{{ d }}</li></ul></dd></template>
    <template v-if="lista(e.fora).length"><dt>{{ t('Left out') }}</dt><dd><ul><li v-for="d in lista(e.fora)" :key="d">{{ d }}</li></ul></dd></template>
    <template v-if="mission.fecho?.troca && !mission.push"><dt>{{ t('The push') }}</dt><dd>{{ mission.fecho.deles ? tn(mission.fecho.deles, 'The rebase redid commits that were already on the server, 1 of them from someone else. The push replaces the version there: their commit stays, with another hash, and they need to download the branch again.', 'The rebase redid commits that were already on the server, {n} of them from someone else. The push replaces the version there: their commits stay, with another hash, and they need to download the branch again.') : t('The rebase redid commits that were already on the server. The push replaces the version there, where nobody else changed anything.') }}</dd></template>
    <template v-if="mission.ticket && !mission.push"><dt>{{ t('Ticket') }}</dt><dd><label>{{ t('{ticket} moves to {state}, with this comment:', { ticket: mission.ticket.id, state: mission.ticket.estado }) }}<textarea class="tk" rows="4" maxlength="4000" :value="recado(mission)" :readonly="travado" @input="escreve(mission, $event.target.value)"></textarea></label></dd></template>
  </dl>
</template>

<style scoped>
.tk { display: block; box-sizing: border-box; width: 100%; margin: 8px 0 0; padding: 12px 14px; border: 1.5px solid var(--ctl); border-radius: 14px; background: var(--paper); color: var(--ink); font: inherit; font-size: 16px; line-height: 24px; resize: vertical; field-sizing: content; }
.tk:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 1px; }
</style>
