// "Desde ontem, 18:40": o que aconteceu enquanto você não olhava. A hora fica neste aparelho.
import { ref } from 'vue'

const CHAVE = 'jarbas.visto'
const FORA = 30 * 60000 // menos que isso não é ausência
const le = () => { try { return JSON.parse(localStorage.getItem(CHAVE)) || {} } catch { return {} } }
const grava = (v) => { try { localStorage.setItem(CHAVE, JSON.stringify(v)) } catch { /* sem espaço: só não lembra */ } }

export const desde = ref('')
export function olhou() {
  if (document.hidden) return
  const v = le(), agora = Date.now()
  if (v.visto && agora - v.visto >= FORA) v.desde = new Date(v.visto).toISOString()
  desde.value = v.desde || ''
  grava({ ...v, visto: agora })
}
export function fechaVisita() {
  desde.value = ''
  grava({ visto: Date.now() })
}
