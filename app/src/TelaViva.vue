<script setup>
// A tela de um servidor do srv, ao vivo, pela aba do grupo Jarbas (/api/tela). Usada na prévia da missão.
// Com testando, é a aba em que o Jarbas está conferindo a missão: só olhar, com o cursor dele e o que ele acabou de fazer.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { post } from './api.js'
import { t } from './i18n.js'

const props = defineProps({ server: { type: String, default: '' }, missao: { type: String, default: '' }, testando: { type: Object, default: null }, cel: Boolean, picking: Boolean, canAnswer: Boolean })
const emit = defineEmits(['pick'])
const shot = ref(null)
const err = ref('')
const box = ref(null)
const img = ref(null)
const mirando = ref(false) // a mira pode levar segundos: o aviso fica do clique até a resposta ou o erro
const olhando = computed(() => mirando.value && props.picking && !!shot.value)
let loop = 0
const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const tela = (op, extra = {}) => post('/api/tela', { op, ...(props.testando ? { missao: props.missao } : { server: props.server }), ...extra })

function scale() {
  if (!box.value || !shot.value) return 0.6
  const want = (Math.min(box.value.clientWidth, props.cel ? 390 : 9999) * (window.devicePixelRatio || 1)) / (shot.value.w * shot.value.dpr)
  return Math.min(1, Math.max(0.3, Math.round(want * 20) / 20))
}
async function grab() {
  const r = await tela('shot', { scale: scale() })
  shot.value = { src: `data:${r.mime};base64,${r.image}`, w: r.viewport[0], h: r.viewport[1], dpr: r.dpr || 1 }
}
const setSize = () => tela('size', props.cel || window.innerWidth <= 820 ? { w: 390, h: 844 } : { reset: true })
async function run(id) {
  shot.value = null
  err.value = ''
  while (id === loop) { // abre a aba e fica olhando; se a tela cair, tenta abrir de novo
    try {
      if (!props.testando) { await tela('open'); await setSize() }
      while (id === loop) {
        if (!document.hidden && !busy) { await grab(); if (Date.now() > erroAte) err.value = '' }
        await wait(500)
      }
    } catch (e) {
      if (id === loop && !props.testando) err.value = e.message
      await wait(props.testando ? 1000 : 4000)
    }
  }
}
let erroAte = 0 // o erro de um clique fica 5 s ou até o próximo: a captura seguinte o apagava em menos de 1 s
let busy = false // a extensão faz uma coisa por vez: o clique e a mira vão na frente
async function act(op, extra) {
  if (busy) return
  busy = true
  mirando.value = op === 'pick'
  err.value = ''
  try {
    const got = await tela(op, extra)
    if (op === 'pick') emit('pick', got.element)
    else await grab()
  } catch (e) { err.value = e.message; erroAte = Date.now() + 5000 } finally { busy = mirando.value = false }
}
function click(e) {
  if (props.testando || !props.canAnswer || !shot.value) return
  const r = img.value.getBoundingClientRect()
  act(props.picking ? 'pick' : 'click', { x: Math.round(((e.clientX - r.left) / r.width) * shot.value.w), y: Math.round(((e.clientY - r.top) / r.height) * shot.value.h) })
}
let dy = 0, timer = null
function wheel(e) {
  if (props.testando || !props.canAnswer || !shot.value) return
  e.preventDefault()
  dy += e.deltaY
  clearTimeout(timer)
  timer = setTimeout(() => { const d = Math.round(dy); dy = 0; if (d) act('scroll', { dy: d }) }, 120)
}
watch(() => props.server + '|' + !!props.testando, () => run(++loop), { immediate: true })
watch(() => props.cel, () => props.testando || setSize().then(grab).catch((e) => { err.value = e.message }))
onBeforeUnmount(() => { loop++; clearTimeout(timer) })
</script>

<template>
  <div class="tv-w">
  <div ref="box" class="tv" :class="{ cel: cel && !testando, picking }">
    <div v-if="shot" class="tv-i">
      <img ref="img" :src="shot.src" :alt="t('Preview of {name}', { name: server })" draggable="false" @click="click" @wheel="wheel" />
      <p v-if="olhando || err" class="tv-msg tv-look" role="status"><span v-if="olhando" class="ms-ring" aria-hidden="true"></span>{{ olhando ? t('Looking at the point…') : err }}</p>
      <div v-if="testando" class="tv-did" role="status">{{ testando.txt }}</div>
    </div>
    <p v-else-if="err" class="tv-msg" role="status">{{ err }}</p>
    <p v-else class="tv-msg"><span class="ms-ring" aria-hidden="true"></span>{{ t('Opening the preview') }}</p>
    <svg v-if="shot && testando?.at" class="tv-cur" :style="{ left: (testando.at[0] / shot.w) * 100 + '%', top: (testando.at[1] / shot.w) * 100 + 'cqw' }" width="26" height="26" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3l14 8-6 1.6L10 19z" fill="#ff5900" stroke="#0b0a0b" stroke-width="1.4" /></svg>
  </div>
  </div>
</template>

<style scoped>
.tv-w { min-height: 100%; width: 100%; display: grid; }
.tv { position: relative; min-height: 100%; width: 100%; container-type: inline-size; grid-area: 1 / 1; }
.tv-cur { position: absolute; transition: left .8s, top .8s; filter: drop-shadow(0 2px 5px rgba(0, 0, 0, .5)); pointer-events: none; }
.tv-did { position: sticky; bottom: 16px; z-index: 1; place-self: end center; grid-area: 1 / 1; margin: 16px; padding: 10px 16px; border-radius: 12px; background: var(--ink); color: var(--paper); font-size: 14px; }
@media (prefers-reduced-motion: reduce) { .tv-cur { transition: none; } }
.tv img { display: block; width: 100%; margin: 0 auto; cursor: default; }
.tv.cel img { max-width: 390px; }
.tv.picking img { cursor: crosshair; }
.tv-msg { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); display: flex; gap: 12px; align-items: center; margin: 0; padding: 12px 18px; border-radius: 12px; background: var(--card); color: var(--body); font-size: 15px; max-width: 80%; }
/* a caixa tem a altura da imagem (a .tv só tem a da área visível): é o que deixa o aviso acompanhar a rolagem até o fim */
.tv-i { display: grid; align-items: start; min-height: 100%; }
.tv-i > * { grid-area: 1 / 1; }
.tv-look { position: sticky; left: auto; z-index: 1; justify-self: center; transform: translateY(-50%); pointer-events: none; }
</style>
