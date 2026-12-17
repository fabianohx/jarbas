<script setup>
// O print de um ponto com as ferramentas de riscar. Os riscos ficam em `strokes` (do pai), em pixels da imagem.
import { onMounted, ref, watch } from 'vue'
import { paint } from './draw.js'
import { t, tn } from './i18n.js'

const props = defineProps({ src: { type: String, required: true }, strokes: { type: Array, required: true } })
const tool = ref('circle')
const img = ref(null)
const cv = ref(null)
let cur = null

function redraw() {
  const c = cv.value, im = img.value
  if (!c || !im || !im.naturalWidth) return
  c.width = im.naturalWidth
  c.height = im.naturalHeight
  const ctx = c.getContext('2d')
  ctx.clearRect(0, 0, c.width, c.height)
  paint(ctx, cur ? [...props.strokes, cur] : props.strokes, c.width)
}
function at(e) {
  const r = cv.value.getBoundingClientRect()
  return [Math.round(((e.clientX - r.left) / r.width) * cv.value.width), Math.round(((e.clientY - r.top) / r.height) * cv.value.height)]
}
function down(e) {
  e.preventDefault()
  cv.value.setPointerCapture(e.pointerId)
  cur = { tool: tool.value, pts: [at(e)] }
}
function move(e) {
  if (!cur) return
  const p = at(e)
  if (cur.tool === 'pen') cur.pts.push(p)
  else cur.pts[1] = p
  redraw()
}
function up() {
  if (cur && cur.pts.length > 1) props.strokes.push(cur)
  cur = null
  redraw()
}
function undo() { props.strokes.pop(); redraw() }
watch(() => props.strokes.length, redraw)
watch(() => props.src, () => { cur = null })
onMounted(redraw)
const TOOLS = [['arrow', 'Arrow'], ['circle', 'Circle'], ['pen', 'Pen']]
</script>

<template>
  <div class="ds">
    <div class="ds-pic">
      <div class="ds-in">
        <img ref="img" :src="src" :alt="t('Screenshot of the spot')" draggable="false" @load="redraw" />
        <canvas ref="cv" :aria-label="t('Draw on the screenshot')" @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="up"></canvas>
      </div>
    </div>
    <div class="ds-tools" role="toolbar" :aria-label="t('Draw on the screenshot')">
      <button v-for="[k, nm] in TOOLS" :key="k" type="button" class="tool" :class="{ on: tool === k }" :title="t(nm)" :aria-label="t(nm)" :aria-pressed="tool === k" @click="tool = k">
        <svg v-if="k === 'arrow'" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2 12 L12 2 M7 2h5v5" /></svg>
        <svg v-else-if="k === 'circle'" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6"><ellipse cx="7" cy="7" rx="5.5" ry="4" /></svg>
        <svg v-else viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2 11 C 4 6, 6 12, 8 7 S 11 4, 12 3" /></svg>
      </button>
      <span class="sep"></span>
      <button type="button" class="tool" :title="t('Undo')" :aria-label="t('Undo the last stroke')" :disabled="!strokes.length" @click="undo">↶</button>
      <small class="mono">{{ strokes.length ? tn(strokes.length, '{n} stroke', '{n} strokes') : t('draw on the screenshot') }}</small>
    </div>
  </div>
</template>

<style scoped>
.ds-pic { position: relative; border-radius: 8px; border: 1px solid var(--line); background: var(--card); overflow: hidden; display: grid; place-items: center; max-height: 200px; }
.ds-pic img { display: block; max-width: 100%; max-height: 198px; user-select: none; -webkit-user-select: none; }
.ds-in { position: relative; line-height: 0; }
.ds-pic canvas { position: absolute; inset: 0; width: 100%; height: 100%; cursor: crosshair; touch-action: none; }
.ds-tools { display: flex; gap: 4px; margin-top: 7px; align-items: center; }
.tool { width: 30px; height: 28px; border-radius: 7px; border: 1px solid var(--line); display: grid; place-items: center; color: var(--body); background: var(--paper); cursor: pointer; font: inherit; padding: 0; }
.tool svg { width: 14px; height: 14px; }
.tool.on { border-color: var(--orange); color: var(--orange-ink); background: var(--tint); }
.tool:disabled { opacity: .4; cursor: default; }
.sep { width: 1px; height: 18px; background: var(--line); margin: 0 3px; }
.ds-tools small { margin-left: auto; font-size: 10.5px; color: var(--muted); }
</style>
