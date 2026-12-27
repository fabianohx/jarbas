import { onScopeDispose, ref, watch } from 'vue'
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

// com o Jarbas fora do ar quem responde é o intermediário do endereço, com um código no lugar da frase
const FORA_DO_AR = /^(not_found|bad_gateway|gateway_timeout)$/
export const motivo = (data) => (FORA_DO_AR.test(data.error) ? t('No connection to Jarbas. Try again.') : data.error)

// O Safari do iPhone, voltando do bloqueio, às vezes manda o POST numa conexão que já caiu e falha com "Load failed" sem nem chegar ao Jarbas.
export async function post(url, body, opts) {
  try {
    return await envia(url, body, opts)
  } catch (e) {
    if (!LEITURAS.includes(url)) avisa(e.message)
    throw e
  }
}
// Cada pedido leva um id. Se a resposta não chegou, mandar o mesmo de novo em até 1 min usa o mesmo id, e o Jarbas devolve
// o resultado do primeiro em vez de fazer duas vezes. retry: quantas vezes insistir sozinho (a partir da 2ª, a cada 2 s).
// Só para o que entrega ou cria: Pausar, nível e tecla do terminal têm o mesmo corpo em dois pedidos diferentes.
const semResposta = new Map()
const unico = (url, body) => ['/api/answer', '/api/nudge', '/api/ask/do', '/api/pedido', '/api/pedido/conferir'].includes(url) ||
  (url === '/api/missao' && body.acao !== 'pausar') || (url === '/api/regras' && !body.id) || (url === '/api/artifacts/comment' && ['add', 'reply'].includes(body.op))
const aCaminho = new Map() // o mesmo pedido ainda sem resposta não sai de novo: quem repetiu (saiu da tela e voltou) espera o primeiro
export function envia(url, body, opts) {
  if (!unico(url, body)) return manda(url, body, opts)
  const chave = url + JSON.stringify(body)
  if (!aCaminho.has(chave)) aCaminho.set(chave, manda(url, body, opts).finally(() => aCaminho.delete(chave)))
  return aCaminho.get(chave)
}
async function manda(url, body, { retry = 0, keepalive = false } = {}) {
  const json = JSON.stringify(body)
  const chave = url + json
  let p = semResposta.get(chave)
  if (!p || Date.now() - p.falhou > 60000) p = { id: Math.random().toString(36).slice(2) + Date.now().toString(36), desde: Date.now() }
  semResposta.delete(chave)
  for (; ; retry--) {
    const r = await fetch(url, { method: 'POST', keepalive, headers: { ...appHeaders, 'X-Pedido': p.id, 'X-Desde': String(Date.now() - p.desde) }, body: json }).catch(() => null)
    const data = (await r?.json().catch(() => null)) || {}
    if (r && !FORA_DO_AR.test(data.error)) {
      if (!r.ok) throw new Error(data.error || t("That didn't work. Try again."))
      return data
    }
    if (retry > 1) await new Promise((ok) => setTimeout(ok, 2000))
    if (retry > 0) continue
    if (unico(url, body)) semResposta.set(chave, { ...p, falhou: Date.now() })
    throw new Error(t('No connection to Jarbas. Try again.'))
  }
}

// Botão que decide sobre algo que o servidor pode trocar: true logo depois da troca, para o toque a caminho não valer para o novo
export function recemTrocado(oQue, ms = 1000) {
  const on = ref(false)
  let assenta
  watch(oQue, () => {
    on.value = true
    clearTimeout(assenta)
    assenta = setTimeout(() => (on.value = false), ms)
  })
  onScopeDispose(() => clearTimeout(assenta))
  return on
}

export const clock = (iso) => (iso ? new Date(iso) : new Date()).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

// o link da prévia no card: artefato do Jarbas (/a/<id>) abre aqui, com os comentários abertos; senão, o Claude Artifacts
export const previewLabel = (pv) =>
  pv.url.startsWith('/a/') ? [t('Open in Jarbas'), pv.comments ? tn(pv.comments, '{n} comment', '{n} comments') : t('no comments')] : [t('Open the prototype'), pv.url.replace('https://', '')]
