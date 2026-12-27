// O botão que saiu do lugar não aceita o toque que já estava a caminho: a lista andou (um item saiu, chegou um aviso) e o dedo
// mirava o vizinho. Vale para o app inteiro. Fora: teclado, o que você mesmo está digitando e [data-livre].
const ESPERA = 600
const ANDOU = 12 // px
const movido = new WeakMap() // botão → quando saiu do lugar
let antes = null
let digitou = 0
let tocou = 0

const TOCAVEL = 'button, a[href], input[type="checkbox"], [data-toque]' // [data-toque]: a linha inteira que abre algo
const botoes = () => [...document.querySelectorAll(TOCAVEL)]
const mede = () => new Map(botoes().map((el) => [el, el.getBoundingClientRect()]))

export const firme = {
  beforeUpdate() {
    antes ??= mede()
  },
  updated() { // roda depois de todas as telas atualizarem: a primeira compara por todas
    const era = antes
    antes = null
    if (!era || Date.now() - digitou < 100) return // o campo cresceu com o que você escreveu
    const vagos = [] // onde havia um botão que saiu dali
    for (const [el, a] of era) {
      if (!a.width) continue
      const b = el.isConnected ? el.getBoundingClientRect() : null
      if (b?.width && Math.hypot(b.left - a.left, b.top - a.top) <= ANDOU) continue
      vagos.push(a)
      if (b?.width) movido.set(el, Date.now())
    }
    if (!vagos.length || Date.now() - tocou < 100) return // a tela que abriu com o seu toque já vale
    for (const el of botoes()) { // a linha nova, ou a que trocou de grupo, nasce no lugar de outra
      if (era.has(el)) continue
      const b = el.getBoundingClientRect()
      if (b.width && vagos.some((v) => b.left < v.right && b.right > v.left && b.top < v.bottom && b.bottom > v.top)) movido.set(el, Date.now())
    }
  },
}

export function segura() {
  document.addEventListener('input', () => (digitou = Date.now()), true)
  document.addEventListener('click', (e) => {
    const alvo = e.detail && e.target.closest?.(TOCAVEL + ', label')
    const el = alvo && (alvo.control ?? alvo)
    if (!el || el.closest('[data-livre]') || Date.now() - (movido.get(el) ?? 0) > ESPERA) return (tocou = Date.now())
    e.preventDefault()
    e.stopImmediatePropagation()
  }, true)
}
