<script>
import { reactive } from 'vue'
// fora da tela: pular no meio do envio ou da escrita não perde o texto, o erro nem a espera
const rascunhos = reactive(new Map())
const estado = reactive(new Map()) // chave do cartão → { vai, erro }
</script>

<script setup>
// Cartão de uma missão em Para você. As ações vão só para /api/missao (e a permissão para a rota dela).
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import Entrega from './Entrega.vue'
import Permissao from './Permissao.vue'
import Pronto from './Pronto.vue'
import Texto from './Texto.js'
import { post, recemTrocado } from './api.js'
import { aprova, base, corpo, entram, LICENCA, semRecado } from './missoes.js'
import { locale, t } from './i18n.js'

const props = defineProps({
  item: { type: Object, required: true }, // de cartoes()
  canAnswer: Boolean,
  travado: Boolean,
  pular: Boolean, // há outro cartão para onde ir
  noTerminal: Boolean, // a sessão dela espera no terminal
  ago: { type: Function, required: true },
  hue: { type: Number, required: true },
  feito: { type: Function, required: true }, // (chave): respondido, a fila anda
})
const emit = defineEmits(['skip', 'open', 'teclado'])

const m = computed(() => props.item.mission)
const tipo = computed(() => props.item.tipo)
const chave = computed(() => props.item.key)
const s = computed(() => estado.get(chave.value) || {})
const novo = ref(true)
const assenta = setTimeout(() => (novo.value = false), 1000)
onBeforeUnmount(() => clearTimeout(assenta))
const trocou = recemTrocado(() => JSON.stringify([chave.value, props.item.question, props.item.opcoes, m.value.plano, m.value.pronto, m.value.entrega]))
const parado = computed(() => !props.canAnswer || props.travado || novo.value || trocou.value || !!s.value.vai)

async function manda(body, qual) {
  if (parado.value) return false
  const k = chave.value
  estado.set(k, { vai: qual })
  try {
    await post('/api/missao', body)
    estado.delete(k)
    rascunhos.delete(k)
    props.feito(k)
    return true
  } catch (e) {
    estado.set(k, { erro: e.message })
    return false
  }
}
const act = (acao, extra) => manda({ acao, id: m.value.id, ...extra }, acao)
const escolhe = (o, k) => manda({ ...corpo(m.value, o), ...(tipo.value === 'duvida' ? { duvida: props.item.duvida } : {}) }, k)
// número do teclado: só para resposta escrita (dizer, resolver); push, limite, licença e permissão pedem toque
const porTecla = (o) => ['dizer', 'resolver'].includes(o.acao)
function tecla(n) {
  const o = props.item.opcoes?.[n - 1]
  if (!o || !porTecla(o) || writing.value) return false
  escolhe(o, n - 1)
  return true
}
defineExpose({ tecla })

const writing = computed(() => rascunhos.has(chave.value))
const draft = computed({ get: () => rascunhos.get(chave.value) || '', set: (v) => rascunhos.set(chave.value, v) })
const draftEl = ref(null)
async function write() {
  if (!rascunhos.has(chave.value)) rascunhos.set(chave.value, '')
  await nextTick()
  draftEl.value?.focus()
}
function send() {
  const texto = draft.value.trim()
  if (texto) manda({ acao: 'dizer', id: m.value.id, texto, ...(tipo.value === 'duvida' ? { duvida: props.item.duvida } : {}) }, 'texto')
}
const longo = computed(() => (m.value.plano?.etapas.length || 0) > 6) // plano grande se aprova na missão, com tudo à vista
const outra = computed(() => ({ duvida: t('Other answer'), voce: t('Other answer'), escolhas: t('Other answer'), erro: null, pronta: props.item.opcoes ? t('Other answer') : t('Request a change'), plano: t('Change something') })[tipo.value])
const podeDizer = computed(() => !!outra.value && !m.value.push)
const cols = (n) => Math.min(n, n === 4 ? 2 : 3)
const push = (so) => manda(corpo(m.value, { acao: 'push', so }), so ? 'so' : 'push') // so: sem avisar no ticket
const teclado = computed(() => tipo.value !== 'permissao' && props.noTerminal && m.value.sessionId)
</script>

<template>
  <article class="fq-item" :aria-labelledby="`fq-m-${m.id}`">
    <div class="fq-who">
      <button type="button" class="mono fq-name" :style="{ '--h': hue }" :aria-label="t('Open the mission') + ' ' + m.nome" @click="emit('open', m.id)">{{ m.nome }}</button>
      <span class="mono">{{ ago(item.since) }}</span>
      <span class="fq-tag">{{ item.tag }}</span>
    </div>
    <h2 :id="`fq-m-${m.id}`" class="fq-q-big">{{ item.question }}</h2>
    <Texto v-if="item.resto" class="fq-ctx fq-resto" :txt="item.resto" />

    <Entrega v-if="tipo === 'pronta' && !writing" :mission="m" :travado="!canAnswer" />
    <form v-if="writing" class="fq-write" @submit.prevent="send">
      <textarea ref="draftEl" v-model="draft" rows="4" maxlength="1500" :aria-label="t('Answer for {name}', { name: m.nome })" @keydown.meta.enter.prevent="send" @keydown.esc="rascunhos.delete(chave)"></textarea>
      <div class="fq-write-a">
        <button type="submit" class="btn rec" :disabled="parado || !draft.trim()">{{ s.vai === 'texto' ? t('Sending…') : t('Send') }}</button>
        <button type="button" class="btn text" @click="rascunhos.delete(chave)">{{ t('Cancel') }}</button>
      </div>
    </form>

    <Permissao v-else-if="tipo === 'permissao'" :key="item.perm.id" :session-id="m.sessionId" :perm="item.perm" :can-answer="canAnswer" :travado="travado" />

    <template v-else-if="tipo === 'licenca'">
      <div class="pm">{{ item.lic.o_que }}</div>
      <p v-if="item.lic.motivo" class="pm-d">{{ item.lic.motivo }}</p>
      <div class="fq-opts" :style="{ '--cols': 4 }" role="group" :aria-label="t('Options')">
        <button v-for="[k, l] in LICENCA" :key="k" type="button" class="fq-opt curta" :class="{ jarbas: k === 'missao' }" :disabled="parado" @click="act('licenca', { licenca: item.lic.id, resposta: k })">
          <strong>{{ s.vai === 'licenca' ? t('Sending…') : t(l, { name: base(m.projeto) }) }}</strong>
        </button>
      </div>
    </template>

    <template v-else-if="tipo === 'plano'">
      <dl class="et">
        <dt>{{ t('Result') }}</dt><dd>{{ m.plano.resultado }}</dd>
        <template v-if="!longo">
          <dt>{{ t('Proof') }}</dt><dd>{{ m.plano.prova }}</dd>
          <template v-if="m.plano.assumidas?.length || entram(m)"><dt>{{ t('I assumed') }}</dt><dd><ul><li v-for="a in m.plano.assumidas" :key="a">{{ a }}</li><li v-if="entram(m)">{{ entram(m) }}</li></ul></dd></template>
          <dt>{{ t('Steps') }}</dt><dd><ul><li v-for="(e, k) in m.plano.etapas" :key="k">{{ k + 1 }}. {{ e }}</li></ul></dd>
          <template v-if="m.teto"><dt>{{ t('Spend') }}</dt><dd>{{ t('Up to {n}% of the week', { n: m.teto.toLocaleString(locale()) }) }}</dd></template>
        </template>
      </dl>
      <Pronto v-if="m.pronto && !longo" :mission="m" :travado="parado" />
      <div class="fq-send">
        <button v-if="longo" type="button" class="btn rec" @click="emit('open', m.id)">{{ t('Open to approve ({n} steps)', { n: m.plano.etapas.length }) }}</button>
        <button v-else type="button" class="btn rec" :disabled="parado" @click="manda(aprova(m), 'aprovar')">{{ s.vai === 'aprovar' ? t('Sending…') : m.naFila ? t('Approve and queue') : t('Approve and start') }}</button>
      </div>
    </template>

    <div v-else-if="tipo === 'pronta' && !item.opcoes" class="fq-send">
      <button v-if="!m.semCommit && !m.semPush" type="button" class="btn rec" :disabled="parado || semRecado(m)" @click="push()">{{ s.vai === 'push' ? t('Sending…') : m.ticket ? t('Push and notify') : t('Push') }}</button>
      <button v-if="m.ticket" type="button" class="btn text" :disabled="parado" @click="push(true)">{{ s.vai === 'so' ? t('Sending…') : t('Just the push') }}</button>
      <button type="button" class="btn text" @click="emit('open', m.id, 'mudancas')">{{ t('See the changes') }}</button>
    </div>

    <div v-else-if="item.opcoes?.length" class="fq-opts" :style="{ '--cols': cols(item.opcoes.length) }" role="group" :aria-label="t('Answers for {name}', { name: m.nome })">
      <button v-for="(o, k) in item.opcoes" :key="k" type="button" class="fq-opt" :class="{ jarbas: o.principal }" :disabled="parado || (o.acao === 'push' && semRecado(m))" @click="escolhe(o, k)">
        <span class="fq-opt-h"><kbd v-if="porTecla(o)" class="mono fq-key">{{ k + 1 }}</kbd><span v-if="o.principal" class="fq-chip jarbas">Jarbas</span></span>
        <strong>{{ s.vai === k ? t('Sending…') : o.rotulo }}</strong>
        <span v-if="o.nota" class="fq-eff">{{ o.nota }}</span>
      </button>
    </div>
    <div v-else class="fq-send"><button type="button" class="btn rec" :disabled="!canAnswer" @click="write">{{ t('Write an answer') }}</button></div>

    <p v-if="s.erro" class="mono note err" role="status">{{ s.erro }}</p>

    <div class="fq-acts">
      <button v-if="pular" type="button" @click="emit('skip')">{{ t('Skip') }} <kbd class="mono">→</kbd></button>
      <button v-if="podeDizer && !writing && (item.opcoes?.length || tipo === 'pronta' || tipo === 'plano')" type="button" :disabled="!canAnswer" @click="write">{{ outra }}</button>
      <button v-if="tipo === 'pronta' && item.opcoes && m.ticket" type="button" :disabled="parado" @click="push(true)">{{ s.vai === 'so' ? t('Sending…') : t('Just the push') }}</button>
      <button v-if="tipo === 'pronta' && !item.opcoes" type="button" :disabled="parado" @click="act('dispensar')">{{ s.vai === 'dispensar' ? t('Sending…') : t('Dismiss') }}</button>
      <button v-if="teclado || (tipo === 'permissao' && m.sessionId)" type="button" :disabled="!canAnswer" @click="emit('teclado', m.sessionId)">{{ t('Use the keyboard') }}</button>
      <button type="button" @click="emit('open', m.id)">{{ t('Open the mission') }}</button>
    </div>
  </article>
</template>
