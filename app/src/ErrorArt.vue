<script setup>
// Ilustrações dos erros e vazios dos artefatos (direção A do mockup docs/mockups/artefatos-erros: moldura e pino).
// Traço fino das molduras do canvas; o pino laranja de comentário é o personagem. Cores do tema, sem rede.
defineProps({ kind: { type: String, required: true } }) // gone | offline | owner | empty | toast | inline

// o pino de comentário: redondo, com a ponta embaixo à esquerda (o mesmo dos mockups)
function pin(x, y, s = 28) {
  const r = s / 2
  return `M${x + r},${y}H${x + s - r}A${r},${r} 0 0 1 ${x + s},${y + r}V${y + s - r}A${r},${r} 0 0 1 ${x + s - r},${y + s}H${x + 2}A2,2 0 0 1 ${x},${y + s - 2}V${y + r}A${r},${r} 0 0 1 ${x + r},${y}Z`
}
</script>

<template>
  <!-- não existe / não é mais público: molduras vazias, tracejadas, e o pino perguntando -->
  <svg v-if="kind === 'gone'" class="ea" viewBox="0 0 280 170" aria-hidden="true">
    <rect class="dash" x="20" y="30" width="176" height="118" rx="8" />
    <rect class="dash" x="206" y="54" width="54" height="98" rx="10" />
    <path class="thin dashed" d="M20,48h176" />
    <g class="bob"><path class="pin" :d="pin(182, 12)" /><text class="glyph" x="196" y="27">?</text></g>
  </svg>

  <!-- sem conexão: a tela com o cabo solto da tomada -->
  <svg v-else-if="kind === 'offline'" class="ea" viewBox="0 0 280 180" aria-hidden="true">
    <rect class="frame" x="20" y="30" width="150" height="104" rx="8" />
    <path class="thin" d="M20,48h150" />
    <rect class="sk" x="36" y="64" width="80" height="6" rx="3" /><rect class="sk" x="36" y="80" width="110" height="6" rx="3" /><rect class="sk" x="36" y="96" width="60" height="6" rx="3" />
    <path class="thin" d="M95,134v14c0,10 8,12 18,12h62" />
    <rect class="frame" x="175" y="154" width="16" height="12" rx="2" /><path class="thin" d="M191,157h7M191,163h7" />
    <path class="spark" d="M207,150l4,-4M208,160h6M207,170l4,4" />
    <rect class="frame" x="222" y="146" width="26" height="28" rx="4" /><path class="thin" d="M231,156v4M239,156v4" />
    <g class="bob"><path class="pin" :d="pin(150, 12)" />
      <g class="blink"><circle cx="158" cy="26" r="1.8" /><circle cx="164" cy="26" r="1.8" /><circle cx="170" cy="26" r="1.8" /></g></g>
  </svg>

  <!-- lista só do dono: a pilha de mockups com o pino de cadeado -->
  <svg v-else-if="kind === 'owner'" class="ea" viewBox="0 0 280 170" aria-hidden="true">
    <rect class="frame back" x="56" y="18" width="160" height="104" rx="8" />
    <rect class="frame back" x="40" y="32" width="160" height="104" rx="8" />
    <rect class="frame" x="24" y="46" width="160" height="104" rx="8" />
    <path class="thin" d="M24,64h160" />
    <rect class="sk" x="40" y="80" width="90" height="6" rx="3" /><rect class="sk" x="40" y="96" width="120" height="6" rx="3" /><rect class="sk" x="40" y="112" width="70" height="6" rx="3" />
    <g class="bob"><path class="pin" :d="pin(170, 30)" />
      <path class="g" d="M180,43v-3a4,4 0 0 1 8,0v3" /><rect class="g" x="178" y="43" width="12" height="9" rx="2" /></g>
  </svg>

  <!-- nenhum ainda: molduras à espera e o pino só contornado -->
  <svg v-else-if="kind === 'empty'" class="ea" viewBox="0 0 280 170" aria-hidden="true">
    <rect class="dash" x="20" y="30" width="176" height="118" rx="8" />
    <rect class="dash" x="206" y="54" width="54" height="98" rx="10" />
    <circle cx="108" cy="89" r="16" class="halo" /><path class="g plus" d="M103,89h10M108,84v10" />
    <g class="bob"><path class="pin-o" :d="pin(182, 12)" /></g>
  </svg>

  <!-- pequenos: o aviso de conexão sobre o canvas e o erro dentro do balão -->
  <svg v-else-if="kind === 'toast'" class="ea-s" viewBox="0 0 28 28" aria-hidden="true">
    <path class="pin" :d="pin(0, 0)" /><g class="blink"><circle cx="8" cy="14" r="1.8" /><circle cx="14" cy="14" r="1.8" /><circle cx="20" cy="14" r="1.8" /></g>
  </svg>
  <svg v-else-if="kind === 'inline'" class="ea-s" viewBox="0 0 28 28" aria-hidden="true">
    <path class="pin" :d="pin(0, 0)" /><path class="g" d="M14,7v7" /><circle cx="14" cy="18" r="1.4" class="dot" />
  </svg>
</template>

<style scoped>
.ea { display: block; width: 100%; max-width: 300px; height: auto; margin: 0 0 18px -6px; overflow: visible; }
.ea-s { display: block; width: 22px; height: 22px; flex-shrink: 0; overflow: visible; }
.frame { stroke: var(--ink); stroke-width: 1.5; fill: var(--paper); stroke-linejoin: round; }
.frame.back { stroke: var(--quiet); }
.dash { stroke: var(--quiet); stroke-width: 1.5; fill: none; stroke-dasharray: 5 5; animation: ea-march 1.6s linear infinite; }
.thin { stroke: var(--quiet); stroke-width: 1.5; fill: none; stroke-linecap: round; }
.thin.dashed { stroke-dasharray: 5 5; }
.sk { fill: var(--rule); }
.pin { fill: var(--orange); }
.pin-o { fill: var(--paper); stroke: var(--orange); stroke-width: 1.5; stroke-dasharray: 4 3; }
.glyph { fill: var(--on-orange); font: 500 15px var(--mono); text-anchor: middle; dominant-baseline: central; }
.g { stroke: var(--on-orange); stroke-width: 1.6; fill: none; stroke-linecap: round; stroke-linejoin: round; }
.g.plus { stroke: var(--orange); }
.dot, .blink circle { fill: var(--on-orange); }
.halo { fill: var(--tint); }
.spark { stroke: var(--orange); stroke-width: 1.5; stroke-linecap: round; animation: ea-spark 1.6s ease-in-out infinite; }
.bob { animation: ea-bob 2.8s ease-in-out infinite; }
.blink circle { animation: ea-blink 1.2s ease-in-out infinite; }
.blink circle:nth-child(2) { animation-delay: 0.2s; }
.blink circle:nth-child(3) { animation-delay: 0.4s; }
@keyframes ea-march { to { stroke-dashoffset: -20; } }
@keyframes ea-bob { 50% { transform: translateY(-5px); } }
@keyframes ea-blink { 50% { opacity: 0.25; } }
@keyframes ea-spark { 0%, 100% { opacity: 0; } 40%, 60% { opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .dash, .spark, .bob, .blink circle { animation: none; } .spark { opacity: 1; } }
</style>
