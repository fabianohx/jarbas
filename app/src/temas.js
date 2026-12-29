// Tema do app: escolha deste aparelho (localStorage). Quem aplica é o script do index.html, antes do CSS; as cores estão em temas.css.
import { ref } from 'vue'

export const CLAROS = [['claro', 'Jarbas light'], ['github', 'GitHub Light']]
export const ESCUROS = [['jarbas', 'Jarbas dark'], ['darcula', 'Darcula'], ['onedark', 'One Dark'], ['dracula', 'Dracula'], ['nord', 'Nord'], ['solarized', 'Solarized Dark']]
export const TEMAS = [ESCUROS[0], CLAROS[0], ...ESCUROS.slice(1), CLAROS[1]]

const le = () => {
  let s = {}
  try { s = JSON.parse(localStorage.getItem('jarbas.tema')) || {} } catch {}
  return { modo: 'sistema', claro: 'claro', escuro: 'jarbas', ...s }
}
export const tema = ref(le())
export function setTema(x) {
  tema.value = { ...tema.value, ...x }
  try { localStorage.setItem('jarbas.tema', JSON.stringify(tema.value)) } catch {}
  window.aplicaTema()
}

// barra do navegador e do iPhone na cor do fundo
const barra = () => { document.querySelector('meta[name="theme-color"]').content = getComputedStyle(document.documentElement).getPropertyValue('--paper').trim() }
export function vigiaTema() {
  barra()
  addEventListener('jarbas-tema', () => { tema.value = le(); barra() })
}
