<script>
import { reactive } from 'vue'
// por diálogo e fora da tela: trocar de cartão no meio do envio não reabre os botões
const estado = reactive(new Map()) // sessão|diálogo → { vai, erro, foi }
</script>

<script setup>
// Permissão lida do terminal: o comando inteiro e as opções do diálogo. Só toque da pessoa responde (nenhum atalho),
// e os botões ficam travados ~1 s quando o conteúdo aparece ou troca.
import { computed, onBeforeUnmount, ref } from 'vue'
import { post, recemTrocado } from './api.js'
import { t } from './i18n.js'

const props = defineProps({
  sessionId: { type: String, required: true },
  perm: { type: Object, required: true }, // { id, comando, detalhe, opcoes: [{ n, rotulo, efeito? }] }
  canAnswer: Boolean,
  travado: Boolean, // a fila mudou de lugar
  lista: Boolean, // na conversa da missão: opções empilhadas
})
const chave = computed(() => props.sessionId + '|' + props.perm.id)
const s = computed(() => estado.get(chave.value) || {})
const novo = ref(true)
const assenta = setTimeout(() => (novo.value = false), 1000)
onBeforeUnmount(() => clearTimeout(assenta))
const trocou = recemTrocado(() => JSON.stringify([chave.value, props.perm.comando, props.perm.opcoes]))
const parado = computed(() => !props.canAnswer || props.travado || novo.value || trocou.value || !!s.value.vai || !!s.value.foi)

async function responde(o) {
  if (parado.value) return
  const k = chave.value
  estado.set(k, { vai: o.n })
  try {
    await post('/api/session/permissao', { sessionId: props.sessionId, id: props.perm.id, opcao: o.n })
    estado.set(k, { foi: true })
    setTimeout(() => estado.delete(k), 10000) // o id é o texto do diálogo: o mesmo comando pedido de novo não pode nascer travado
  } catch (e) { estado.set(k, { erro: e.message }) }
}
</script>

<template>
  <div class="pm">{{ perm.comando }}</div>
  <div v-if="perm.detalhe && ['editar', 'criar'].includes(perm.tipo)" class="pm pm-trecho" tabindex="0">{{ perm.detalhe }}</div>
  <p v-else-if="perm.detalhe" class="pm-d">{{ perm.detalhe }}</p>
  <div :class="lista ? 'ms-op pm-op' : 'fq-opts'" :style="lista ? null : { '--cols': Math.min(perm.opcoes.length, 3) }" role="group" :aria-label="t('Options')">
    <button v-for="o in perm.opcoes" :key="o.n" type="button" :class="lista ? null : 'fq-opt'" :disabled="parado" :aria-busy="s.vai === o.n" @click="responde(o)">
      <strong>{{ s.vai === o.n ? t('Sending…') : o.rotulo }}</strong>
      <span v-if="o.efeito" class="fq-eff">{{ o.efeito }}</span>
    </button>
  </div>
  <p v-if="s.foi" class="mono note ok" role="status">{{ t('Sent. The session moved on.') }}</p>
  <p v-if="s.erro" class="mono note err" role="status">{{ s.erro }}</p>
</template>
