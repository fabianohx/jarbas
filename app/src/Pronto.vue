<script setup>
// A linha "Pronto" do plano: como a missão fecha e o que o seu OK libera. Mockup aprovado: docs/mockups/missao-fecha.
import { computed, ref } from 'vue'
import { locale, t, tn } from './i18n.js'
import { fechar, marca, nomeDoPasso } from './missoes.js'

const props = defineProps({
  mission: { type: Object, required: true },
  travado: Boolean,
})
const aberto = ref(false)
const q = computed(() => fechar(props.mission))
const junta = (xs) => new Intl.ListFormat(locale(), { type: 'conjunction' }).format(xs.filter(Boolean))
const frase = computed(() => {
  const { commit, rebase, simples, validar, testes, limpos, max, raiz } = q.value
  const s = junta([commit && t('commit'), rebase && t('rebase with {root}', { root: raiz }), simples && t('simplified code'),
    validar && tn(limpos, '1 clean cycle in up to {max}', '{n} clean cycles in up to {max}', { max }), testes && t('tests'), testes && t('build')]) || t('only the steps above')
  return s[0].toUpperCase() + s.slice(1) + '.'
})
// na pasta própria o commit e o rebase já são da missão: não há o que liberar
const libera = computed(() => (props.mission.assumida ? junta([q.value.commit && t('the commit'), q.value.rebase && t('the rebase')]) : ''))
const passos = computed(() => {
  const { raiz, tela } = props.mission.pronto
  return [props.mission.assumida && 'commit', raiz && 'rebase', 'simples', tela && 'validar', 'testes'].filter(Boolean).map((k) => [k, nomeDoPasso(k, raiz)])
})
const ciclos = computed(() => [['limpos', t('Clean cycles in a row'), [1, 2, 3]], ['max', t('At most'), [5, 8, 15]]])
</script>

<template>
  <div class="pr">
    <dl><dt>{{ t('Done when') }}</dt><dd>{{ frase }} <button type="button" class="linkish" :aria-expanded="aberto" @click="aberto = !aberto">{{ aberto ? t('Close') : t('Change') }}</button></dd></dl>
    <div v-if="aberto" class="prl" role="group" :aria-label="t('Done when')">
      <template v-for="[k, nome] in passos" :key="k">
        <label class="pick-row"><span>{{ nome }}</span><input type="checkbox" role="switch" :checked="q[k]" :disabled="travado || (k === 'rebase' && !q.commit)" @change="marca(mission, { [k]: $event.target.checked })" /><span class="tgl" aria-hidden="true"></span></label>
        <template v-if="k === 'validar' && q.validar">
          <div v-for="[c, rotulo, ns] in ciclos" :key="c" class="prs">
            <span>{{ rotulo }}</span>
            <span class="seg" role="group" :aria-label="rotulo"><button v-for="n in ns" :key="n" type="button" :class="{ on: q[c] === n }" :aria-pressed="q[c] === n" :disabled="travado" @click="marca(mission, { [c]: n })">{{ n }}</button></span>
          </div>
        </template>
      </template>
    </div>
    <p v-if="libera">{{ t('When you approve, you allow {what} on this branch until the mission ends.', { what: libera }) }}</p>
  </div>
</template>

<style scoped>
.pr dl { display: grid; grid-template-columns: 132px minmax(0, 1fr); gap: 12px 20px; margin: 0; font-size: 15px; line-height: 23px; }
.pr dt { color: var(--muted); } .pr dd { margin: 0; overflow-wrap: anywhere; }
.pr p { margin: 10px 0 0; color: var(--muted); font-size: 13px; line-height: 19px; }
.prl { margin: 10px 0 0; }
.prl .pick-row { box-sizing: border-box; min-height: 44px; padding: 4px 0; color: var(--ink); }
.prl .pick-row > span:first-child { flex: 1; }
.prl .pick-row:has(:disabled) { color: var(--muted); cursor: default; }
.prs { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 4px 0; color: var(--body); }
.prs .seg button { height: 36px; }
@media (max-width: 820px) {
  .pr dl { grid-template-columns: minmax(0, 1fr); gap: 2px; }
  .prs .seg button { height: 44px; border-radius: 20px; } .prs .seg { border-radius: 24px; }
}
.ms-pc .pr { margin-top: 12px; }
.ms-pc .pr dl { grid-template-columns: 78px minmax(0, 1fr); gap: 6px 10px; font-size: inherit; line-height: inherit; }
</style>
