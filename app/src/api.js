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
    throw new Error('Sem conexão com o Jarbas. Tente de novo.')
  }
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(data.error || 'Não deu certo. Tente de novo.')
  return data
}

export const clock = (iso) => (iso ? new Date(iso) : new Date()).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })

// o link da prévia no card: artefato do Jarbas (/a/<id>) abre aqui, com os comentários abertos; senão, o Claude Artifacts
export const previewLabel = (pv) =>
  pv.url.startsWith('/a/') ? ['Abrir no Jarbas', pv.comments ? `${pv.comments} comentário${pv.comments > 1 ? 's' : ''}` : 'sem comentários'] : ['Abrir o protótipo', pv.url.replace('https://', '')]
