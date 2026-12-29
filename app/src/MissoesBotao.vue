<script setup>
// O botão laranja: com duas ou mais missões abertas, abre a lista; com uma só, vai direto. Mockup aprovado: docs/mockups/lista-missoes.
import { onBeforeUnmount, ref, watch } from 'vue'
import { t } from './i18n.js'
import { pede, RUN, YOU } from './missoes.js'

const props = defineProps({
  missoes: { type: Array, required: true }, // as abertas, já em ordem
  alvo: { type: Object, required: true }, // a que dá nome ao botão
  resumo: { type: String, required: true },
  atual: { type: String, default: null }, // dentro de uma missão: a que está na tela
})
const emit = defineEmits(['open'])
const open = ref(false)
const botao = ref(null)
const lista = ref(null)
const toca = () => { if (props.missoes.length > 1) open.value = !open.value; else emit('open', props.alvo.id) }
const vai = (id) => { open.value = false; if (id !== props.atual) emit('open', id) }
const fora = (e) => { if (!botao.value?.contains(e.target) && !lista.value?.contains(e.target)) open.value = false }
const esc = (e) => { if (e.key === 'Escape') { e.preventDefault(); open.value = false; botao.value?.focus() } }
const ouve = (on) => { for (const [n, f] of [['pointerdown', fora], ['keydown', esc]]) document[on ? 'addEventListener' : 'removeEventListener'](n, f) }
watch(open, ouve)
watch(() => props.missoes.length > 1, (v) => { if (!v) open.value = false })
onBeforeUnmount(() => ouve(false))
</script>

<template>
  <button ref="botao" type="button" :class="atual ? 'ms-cal' : 'ms-pill'" :aria-expanded="missoes.length > 1 ? open : undefined" @click="toca">
    <span v-if="RUN.includes(alvo.estado)" class="ms-ring" aria-hidden="true"></span><i v-else class="ms-pill-dot" aria-hidden="true"></i>
    <span class="ms-nm">{{ alvo.nome }} <small>{{ resumo }}</small></span>
    <svg v-if="missoes.length > 1" class="ms-sv" :class="{ up: open === !!atual }" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
  </button>
  <ul v-if="open" ref="lista" class="ml" :class="{ dentro: atual }" :aria-label="t('Open missions')">
    <li v-for="x in missoes" :key="x.id">
      <button type="button" :aria-current="x.id === atual ? 'page' : undefined" @click="vai(x.id)">
        <i :class="YOU.includes(x.estado) ? 'ms-pt' : RUN.includes(x.estado) ? 'ms-ring sm' : 'ms-pz'" aria-hidden="true"></i><b>{{ x.nome }}</b><small :class="{ q: YOU.includes(x.estado) }">{{ pede(x) }}</small>
      </button>
    </li>
  </ul>
</template>
