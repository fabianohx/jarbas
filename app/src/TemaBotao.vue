<script setup>
// Troca rápida de tema no topo. Fica aberto depois da escolha, para experimentar; as miniaturas estão em Ajustes → Aparência.
import { onBeforeUnmount, ref, watch } from 'vue'
import { t } from './i18n.js'
import { setTema, tema, TEMAS } from './temas.js'

const open = ref(false)
const raiz = ref(null)
const botao = ref(null)
const fora = (e) => { if (!raiz.value?.contains(e.target)) open.value = false }
const esc = (e) => { if (e.key === 'Escape') { e.preventDefault(); open.value = false; botao.value?.focus() } }
const ouve = (on) => { for (const [n, f] of [['pointerdown', fora], ['keydown', esc]]) document[on ? 'addEventListener' : 'removeEventListener'](n, f) }
watch(open, ouve)
onBeforeUnmount(() => ouve(false))
</script>

<template>
  <span ref="raiz" class="tb">
    <button ref="botao" type="button" class="tb-b" :aria-label="t('Appearance')" :title="t('Appearance')" :aria-expanded="open" @click="open = !open">
      <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="1.8" /><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" /></svg>
    </button>
    <span v-if="open" class="tb-m" role="group" :aria-label="t('Appearance')">
      <button type="button" :aria-pressed="tema.modo === 'sistema'" @click="setTema({ modo: 'sistema' })"><span class="tb-par" aria-hidden="true"><i :data-tema="tema.claro"></i><i :data-tema="tema.escuro"></i></span>{{ t('Follow the system') }}</button>
      <button v-for="[k, nome] in TEMAS" :key="k" type="button" :aria-pressed="tema.modo === k" @click="setTema({ modo: k })"><i :data-tema="k" aria-hidden="true"></i>{{ t(nome) }}</button>
    </span>
  </span>
</template>

<style>
.tb { position: relative; display: inline-flex; flex: none; margin-left: auto; }
.tb + .set-btn { margin-left: 0; }
.tb-b { width: 36px; height: 36px; display: grid; place-items: center; padding: 0; border: 1px solid var(--ctl); border-radius: 18px; background: none; color: var(--ink); cursor: pointer; }
.tb-b:hover, .tb-b[aria-expanded="true"] { border-color: var(--ink); }
.tb-b:focus-visible, .tb-m button:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 1px; }
.tb-m { position: absolute; z-index: 40; top: 44px; right: 0; width: 232px; box-sizing: border-box; padding: 6px; display: grid; border: 1px solid var(--line); border-radius: 16px; background: var(--card); box-shadow: 0 16px 44px var(--shade); }
.tb-m button { display: flex; align-items: center; gap: 12px; min-height: 40px; padding: 0 10px; border: 0; border-radius: 10px; background: none; color: var(--ink); font: 15px Roboto, -apple-system, sans-serif; text-align: left; cursor: pointer; }
.tb-m button:hover { background: var(--line); }
.tb-m button[aria-pressed="true"] { background: var(--accent-soft); font-weight: 500; }
.tb-m i { flex: none; width: 20px; height: 20px; box-sizing: border-box; border: 1px solid var(--ctl); border-radius: 50%; background: linear-gradient(90deg, var(--paper) 50%, var(--accent) 50%); }
.tb-par { display: flex; width: 20px; } .tb-par i { width: 10px; border-radius: 10px 0 0 10px; background: var(--paper); } .tb-par i + i { border-radius: 0 10px 10px 0; }
@media (min-width: 1181px) { .top .tb { position: absolute; top: 22px; right: 16px; } .tb-m { right: auto; left: 0; } }
@media (pointer: coarse) { .tb-m button { min-height: 44px; } }
</style>
