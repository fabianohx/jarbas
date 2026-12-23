<script setup>
// A tela de um servidor do srv, ao vivo, pela aba do grupo Jarbas (/api/tela). Usada na prévia da missão.
import { onBeforeUnmount, ref, watch } from 'vue'
import { post } from './api.js'
import { t } from './i18n.js'

const props = defineProps({ server: { type: String, required: true }, cel: Boolean, picking: Boolean, canAnswer: Boolean })
const emit = defineEmits(['pick'])
const shot = ref(null)
const err = ref('')
const box = ref(null)
const img = ref(null)
let loop = 0
const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const tela = (op, extra = {}) => post('/api/tela', { op, server: props.server, ...extra })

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
      await tela('open')
      await setSize()
      while (id === loop) {
        if (!document.hidden && !busy) { await grab(); err.value = '' }
        await wait(500)
      }
    } catch (e) {
      if (id === loop) err.value = e.message
      await wait(4000)
    }
  }
}
let busy = false // a extensão faz uma coisa por vez: o clique e a mira vão na frente
async function act(op, extra) {
  if (busy) return
  busy = true
  try {
    const got = await tela(op, extra)
    if (op === 'pick') emit('pick', got.element)
    else await grab()
  } catch (e) { err.value = e.message } finally { busy = false }
}
function click(e) {
  if (!props.canAnswer || !shot.value) return
  const r = img.value.getBoundingClientRect()
  act(props.picking ? 'pick' : 'click', { x: Math.round(((e.clientX - r.left) / r.width) * shot.value.w), y: Math.round(((e.clientY - r.top) / r.height) * shot.value.h) })
}
let dy = 0, timer = null
function wheel(e) {
  if (!props.canAnswer || !shot.value) return
  e.preventDefault()
  dy += e.deltaY
  clearTimeout(timer)
  timer = setTimeout(() => { const d = Math.round(dy); dy = 0; if (d) act('scroll', { dy: d }) }, 120)
}
watch(() => props.server, () => run(++loop), { immediate: true })
watch(() => props.cel, () => setSize().then(grab).catch((e) => { err.value = e.message }))
onBeforeUnmount(() => { loop++; clearTimeout(timer) })
</script>

<template>
  <div ref="box" class="tv" :class="{ cel, picking }">
    <img v-if="shot" ref="img" :src="shot.src" :alt="t('Preview of {name}', { name: server })" draggable="false" @click="click" @wheel="wheel" />
    <p v-if="err" class="tv-msg" role="status">{{ err }}</p>
    <p v-else-if="!shot" class="tv-msg"><span class="ms-ring" aria-hidden="true"></span>{{ t('Opening the preview') }}</p>
  </div>
</template>

<style scoped>
.tv { position: relative; min-height: 100%; width: 100%; }
.tv img { display: block; width: 100%; margin: 0 auto; cursor: default; }
.tv.cel img { max-width: 390px; }
.tv.picking img { cursor: crosshair; }
.tv-msg { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); display: flex; gap: 12px; align-items: center; margin: 0; padding: 12px 18px; border-radius: 12px; background: var(--card); color: var(--body); font-size: 15px; max-width: 80%; }
</style>
