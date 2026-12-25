import { ref } from 'vue'
import { locale, t, tn } from './i18n.js'

// pedidos que mudam algo: mesma origem, cabeçalho do app e JSON (o servidor confere os três)
export const appHeaders = { 'Content-Type': 'application/json', 'X-Jarbas': '1' }

// Um pedido seu falhou e a tela não deixou o motivo à vista (fora da dobra, atrás do terminal, ou sem lugar para ele): o App mostra por cima.
export const falhou = ref('')
const LEITURAS = ['/api/session', '/api/session/screen', '/api/tela', '/api/validation/shot'] // repetem sozinhas, e cada tela mostra o próprio erro
let some
export function avisa(text, completo = text) { // completo: o que dizer quando o motivo aparece longe de onde ele nasceu
  setTimeout(() => { // a tela desenha o dela primeiro
    const achou = [...document.querySelectorAll('[role=status], [role=alert], .err')].some((el) => {
      if (!el.textContent.includes(text)) return false
      const r = el.getBoundingClientRect()
      return el.contains(document.elementFromPoint(r.left + Math.min(r.width / 2, 40), r.top + r.height / 2))
    })
    if (achou) return
    falhou.value = completo
    clearTimeout(some)
    some = setTimeout(() => (falhou.value = ''), 8000)
  }, 200)
}

// retry: só para pedido que dá para repetir sem efeito duplo (Reavaliar). O Safari do iPhone, voltando do bloqueio,
// às vezes manda o POST numa conexão que já caiu e falha com "Load failed" sem nem chegar ao Jarbas.
export async function post(url, body, opts) {
  try {
    return await envia(url, body, opts)
  } catch (e) {
    if (!LEITURAS.includes(url)) avisa(e.message)
    throw e
  }
}
async function envia(url, body, { retry = false } = {}) {
  let r
  try {
    r = await fetch(url, { method: 'POST', headers: appHeaders, body: JSON.stringify(body) })
  } catch {
    if (retry) return envia(url, body)
    throw new Error(t('No connection to Jarbas. Try again.'))
  }
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(data.error || t("That didn't work. Try again."))
  return data
}

export const clock = (iso) => (iso ? new Date(iso) : new Date()).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

// o link da prévia no card: artefato do Jarbas (/a/<id>) abre aqui, com os comentários abertos; senão, o Claude Artifacts
export const previewLabel = (pv) =>
  pv.url.startsWith('/a/') ? [t('Open in Jarbas'), pv.comments ? tn(pv.comments, '{n} comment', '{n} comments') : t('no comments')] : [t('Open the prototype'), pv.url.replace('https://', '')]
