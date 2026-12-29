<script setup>
// Miniatura de Para você nas cores de um tema: data-tema troca os tokens só aqui dentro.
defineProps({ tema: { type: String, required: true } })
</script>

<template>
  <span class="mt" :data-tema="tema" aria-hidden="true">
    <span class="mt-l"><i class="mt-ini"></i><i class="mt-on"><u></u></i><i class="mt-t"></i><i class="mt-t s"></i><i class="mt-t"></i></span>
    <span class="mt-c">
      <i class="mt-seg"><u></u><u></u><u></u></i>
      <i class="mt-q"></i><i class="mt-q s"></i><i class="mt-p"></i>
      <span class="mt-term"><i style="background: var(--tm-green)"></i><i style="background: var(--tm-blue)"></i><i style="background: var(--tm-yellow)"></i><i style="background: var(--tm-purple)"></i></span>
      <span class="mt-ops"><i class="rc"><u></u></i><i><u></u></i><i><u></u></i></span>
      <i class="mt-btn"></i>
    </span>
  </span>
</template>

<style scoped>
.mt { flex: 1; min-width: 0; display: flex; background: var(--paper); overflow: hidden; }
.mt i, .mt u { display: block; flex-shrink: 0; border-radius: 2px; }
.mt-l { flex: 0 0 25%; display: flex; flex-direction: column; gap: 6px; padding: 9px 6px; border-right: 1px solid var(--rule); }
.mt-ini { height: 9px; border-radius: 3px !important; background: var(--accent); }
.mt-on { height: 10px; padding: 3px 4px; box-sizing: border-box; border-radius: 3px !important; background: var(--accent-soft); }
.mt-on u { height: 4px; width: 70%; background: var(--ink); }
.mt-t { height: 3px; width: 60%; margin-left: 4px; background: var(--muted); } .mt-t.s { width: 42%; }
.mt-c { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; padding: 11px 10px; }
.mt-seg { display: flex !important; gap: 3px; } .mt-seg u { flex: 1; height: 2px; background: var(--line); } .mt-seg u:first-child { background: var(--accent); }
.mt-q { height: 5px; width: 88%; background: var(--ink); } .mt-q.s { width: 54%; } .mt-p { height: 3px; width: 72%; background: var(--muted); }
.mt-term { display: flex; gap: 4px; padding: 5px; border-radius: 3px; background: var(--term-bg); box-shadow: inset 0 0 0 1px var(--term-line); } .mt-term i { height: 3px; flex: 1; }
.mt-ops { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; }
.mt-ops i { height: 20px; padding: 4px; box-sizing: border-box; border: 1px solid var(--ctl); border-radius: 3px; } .mt-ops .rc { border-color: var(--orange); } .mt-ops u { height: 3px; background: var(--body); }
.mt-btn { height: 10px; width: 34%; border-radius: 5px !important; background: var(--accent); }
</style>
