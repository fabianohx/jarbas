import { locale, t, tn } from './i18n.js'

// pedidos que mudam algo: mesma origem, cabeçalho do app e JSON (o servidor confere os três)
export const appHeaders = { 'Content-Type': 'application/json', 'X-Jarbas': '1' }

// retry: só para pedido que dá para repetir sem efeito duplo (Reavaliar). O Safari do iPhone, voltando do bloqueio,
// às vezes manda o POST numa conexão que já caiu e falha com "Load failed" sem nem chegar ao Jarbas.
export async function post(url, body, { retry = false } = {}) {
  let r
  try {
    r = await fetch(url, { method: 'POST', headers: appHeaders, body: JSON.stringify(body) })
  } catch {
    if (retry) return post(url, body)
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
