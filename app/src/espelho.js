// O terminal de verdade espelhado no app (telas da sessão e da missão). Ele tem a largura do painel no Rex (108 colunas dividido,
// 220 inteiro); a letra cresce ou encolhe para essas colunas ocuparem o quadro. O traço da caixa de digitação dá a largura exata.
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const RULE = /^\s*─{8,}/
// tabela ou caixa desenhada: quebrar a linha desmonta o desenho; essas linhas rolam para o lado
const BOX = /^\s*(?:[┌┐└┘├┤┬┴┼]|[│┃].*[│┃]\s*$)/ // só quem começa e fecha com a borda: a barra de status usa │ no meio, e o motivo de uma recusa, só na frente
const MARK = /^\s*[❯⏺●✻※*]\s/
const pen = document.createElement('canvas').getContext('2d')

// el: ref do quadro; screen: as linhas do servidor; estreita: tela de celular; fonte e tam: o que a pessoa escolheu (0 = automático)
export function useEspelho(el, screen, { estreita, fonte = () => "'IBM Plex Mono', monospace", tam = () => 0 }) {
  const width = ref(0)
  const cols = ref(0)
  watch(screen, (s) => {
    if (!s?.length) { cols.value = 0; return }
    const widest = Math.max(...s.map((l) => l.t.length))
    cols.value = s.some((l) => RULE.test(l.t)) ? widest : Math.max(cols.value, widest)
  })
  const charW = computed(() => { // largura de uma letra, em relação ao tamanho da fonte escolhida
    pen.font = '100px ' + fonte()
    return pen.measureText('0').width / 100
  })
  const autoSize = computed(() => {
    const min = estreita() ? 10 : 9
    if (!width.value || cols.value < 40) return estreita() ? 10 : 12
    const fit = width.value / (cols.value * charW.value)
    return Math.min(20, Math.max(min, Math.floor(fit * 10) / 10))
  })
  const size = computed(() => tam() || autoSize.value)
  const ro = new ResizeObserver(([e]) => { if (e.contentRect.width) width.value = e.contentRect.width })
  watch(el, (novo) => { ro.disconnect(); if (novo) ro.observe(novo) }, { flush: 'post', immediate: true })
  onBeforeUnmount(() => ro.disconnect())
  const aoFim = () => requestAnimationFrame(() => { if (el.value) el.value.scrollTop = el.value.scrollHeight })
  watch(size, aoFim)
  // Com outro tamanho cabem mais ou menos colunas do que o terminal tem: o traço e o vão das linhas alinhadas à direita
  // esticam ou encolhem até a borda, e o texto que não cabe quebra embaixo do próprio texto, não na margem.
  const lines = computed(() => {
    const room = Math.floor(width.value / (size.value * charW.value)) || cols.value
    const diff = room - cols.value
    return (screen() || []).map((l) => {
      const rule = RULE.test(l.t), box = BOX.test(l.t)
      let text = l.t
      if (!box && diff && (rule || text.length >= cols.value - 4)) {
        const run = (text.match(rule ? /─+/g : /(?<=\S) {3,}(?=\S)|^ {30,}(?=\S)/g) || []).sort((a, b) => b.length - a.length)[0]
        if (run) text = text.replace(run, (rule ? '─' : ' ').repeat(Math.max(2, run.length + diff)))
      }
      const pad = !box && !rule && text.length > room ? text.match(/^\s*(?:[-•*⏺●○❯✻※⎿│┃]\s+|\d+\.\s+)?/)[0].length : 0
      return { t: text, cls: { dim: l.dim, rule, box, mark: MARK.test(text) }, style: pad && pad < room / 2 ? { paddingLeft: pad + 'ch', textIndent: -pad + 'ch' } : null }
    })
  })
  const vars = computed(() => ({ '--tfs': size.value + 'px', '--tlh': Math.round(size.value * 1.5) + 'px' }))
  return { autoSize, lines, vars, aoFim }
}
