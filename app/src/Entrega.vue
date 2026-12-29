<script setup>
// O que a missão pronta entregou. Missão antiga sem `entrega`: cai no plano e no que decidiu.
import { computed } from 'vue'
import { t } from './i18n.js'

const props = defineProps({ mission: { type: Object, required: true } })
const e = computed(() => props.mission.entrega || { resultado: props.mission.plano?.resultado, prova: props.mission.plano?.prova, decidi: props.mission.decidi, fora: [] })
const lista = (v) => [v || []].flat().map((x) => (typeof x === 'string' ? x : x.txt || x.decisao || JSON.stringify(x)))
</script>

<template>
  <dl class="et">
    <template v-if="e.resultado"><dt>{{ t('Result') }}</dt><dd>{{ e.resultado }}</dd></template>
    <template v-if="e.prova"><dt>{{ t('Proof') }}</dt><dd>{{ e.prova }}</dd></template>
    <template v-if="lista(e.decidi).length"><dt>{{ t('I decided for you') }}</dt><dd><ul><li v-for="d in lista(e.decidi)" :key="d">{{ d }}</li></ul></dd></template>
    <template v-if="lista(e.fora).length"><dt>{{ t('Left out') }}</dt><dd><ul><li v-for="d in lista(e.fora)" :key="d">{{ d }}</li></ul></dd></template>
  </dl>
</template>
