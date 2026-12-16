// Painel lateral do Jarbas: os servidores do srv agrupados pela sessão dona, o seletor de elemento e o pedido de correção.
// Fala com o jarbasd pelas rotas /api/ext/* (origem da extensão + cabeçalho próprio, só pela máquina).
// O pedido é escrito aqui, nunca dentro da página: o que você digita não passa pelos scripts dela.
const ADDRS = ['http://jarbas.localhost', 'http://127.0.0.1:4790'] // srv/portless ou o plugin (jarbas up)
let JARBAS = ADDRS[0]
async function findJarbas() {
  for (const u of ADDRS) {
    try { if ((await fetch(u + '/healthz', { signal: AbortSignal.timeout(2000) })).ok) return (JARBAS = u) } catch (e) { /* tenta o próximo */ }
  }
  return JARBAS
}
const HEADERS = { 'Content-Type': 'application/json', 'X-Jarbas-Ext': '1' }
const main = document.getElementById('main')
const S = { view: 'srv', data: null, err: '', tab: null, picking: false, points: [], open: 0, errors: null, errOn: true, ref: null, refMenu: false, arts: null,
  tool: 'circle', sid: '', swap: false, sending: false, msg: null }
const JD = window.JarbasDraw
const MAX = 12

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v)
    else if (k === 'class') el.className = v
    else if (k === 'value') el.value = v
    else el.setAttribute(k, v === true ? '' : v)
  }
  for (const c of kids.flat(Infinity)) if (c !== null && c !== undefined && c !== false) el.append(c.nodeType ? c : String(c))
  return el
}

async function api(path, body) {
  const r = await fetch(JARBAS + path, { method: 'POST', headers: HEADERS, body: JSON.stringify(body || {}) })
  let d = {}
  try { d = await r.json() } catch (e) { d = { error: 'O Jarbas respondeu algo inesperado.' } }
  if (!r.ok) { const e = new Error(d.error || `Erro ${r.status}`); e.data = d; throw e }
  return d
}
const hostOf = (u) => { try { return new URL(u).host.toLowerCase() } catch (e) { return '' } }

async function load() {
  try {
    await findJarbas()
    S.data = await api('/api/ext/servers')
    S.err = ''
  } catch (e) {
    S.err = 'O Jarbas está fora do ar. Suba com: jarbas up (ou srv up na pasta do jarbas).'
  }
  render()
}
async function refreshTab() {
  const [t] = await chrome.tabs.query({ active: true, lastFocusedWindow: true })
  S.tab = t || null
  render()
}
const current = () => (S.data && S.tab ? S.data.servers.find((s) => hostOf(s.url) === hostOf(S.tab.url)) : null)

// ---- ações ----
async function startPick() {
  if (!S.tab) return
  if (S.points.length >= MAX) { S.msg = { err: true, text: `No máximo ${MAX} pontos por pedido.` }; return render() }
  S.msg = null
  const r = await chrome.runtime.sendMessage({ jarbas: 'pick-start', tabId: S.tab.id })
  if (r && r.error) { S.msg = { err: true, text: r.error }; S.picking = false } else S.picking = true
  render()
}
async function wholePage() {
  if (!S.tab) return
  if (S.points.length >= MAX) { S.msg = { err: true, text: `No máximo ${MAX} pontos por pedido.` }; return render() }
  S.msg = null
  const r = await chrome.runtime.sendMessage({ jarbas: 'shot-page', tabId: S.tab.id })
  if (!r || r.error) { S.msg = { err: true, text: (r && r.error) || 'Não consegui tirar o print.' }; return render() }
  addPoint(r)
}
// um ponto novo no pedido: o número vai para o pino na página; os erros da aba entram uma vez, no primeiro
function addPoint(m) {
  if (S.points.length >= MAX) { S.msg = { err: true, text: `No máximo ${MAX} pontos por pedido.` }; return render() }
  if (!S.points.length) { S.sid = ''; S.swap = false; S.errors = null; S.errOn = true; S.ref = null }
  S.points.push({ pick: m, text: '', strokes: [] })
  S.open = S.points.length - 1
  if (m.desc) chrome.runtime.sendMessage({ jarbas: 'pin-label', n: S.points.length }).catch(() => {})
  if (S.errors === null && m.tabId) chrome.runtime.sendMessage({ jarbas: 'page-errors', tabId: m.tabId }).then((e) => { S.errors = e || []; render() }).catch(() => { S.errors = [] })
  render(); focusText()
}
function removePoint(i) {
  S.points.splice(i, 1)
  chrome.runtime.sendMessage({ jarbas: 'pin-drop', n: i + 1 }).catch(() => {})
  if (!S.points.length) return cancel()
  S.open = Math.min(S.open, S.points.length - 1)
  render()
}
function cancel() {
  chrome.runtime.sendMessage({ jarbas: 'pick-clear' })
  S.points = []; S.open = 0; S.picking = false; S.sid = ''; S.swap = false; S.errors = null; S.ref = null; S.refMenu = false
  render()
}
async function send() {
  const srv = current()
  if (!canSend() || S.sending) return
  S.sending = true; render()
  try {
    const points = await Promise.all(S.points.map(async (p) => {
      const sh = p.pick.shots
      return { text: p.text.trim(), element: p.pick.desc || {}, ponto: p.strokes.length ? await JD.flatten(sh.ponto || sh.tela, p.strokes) : sh.ponto || undefined }
    }))
    const last = S.points[S.points.length - 1].pick
    const ref = S.ref ? (S.ref.artifact ? { artifact: S.ref.artifact } : { image: S.ref.image }) : undefined
    const r = await api('/api/ext/pedido', {
      server: srv ? srv.name : '', url: last.url, sessionId: S.sid || undefined, points, tela: last.shots.tela,
      errors: S.errOn ? S.errors || [] : [], ref,
    })
    S.msg = { text: r.queued ? `A sessão ${r.session} está trabalhando: mando quando ela parar.` : `Mandei para a sessão ${r.session}. Quando ela terminar, o antes e depois aparece em Para conferir.` }
    chrome.runtime.sendMessage({ jarbas: 'pick-clear' })
    S.points = []; S.open = 0; S.sid = ''; S.swap = false; S.errors = null; S.ref = null; S.refMenu = false
    load()
  } catch (e) {
    S.msg = { err: true, text: e.message }
    if (e.data && e.data.choose) S.sid = ''
  }
  S.sending = false
  render()
}
async function toggleRefMenu() {
  S.refMenu = !S.refMenu
  render()
  if (S.refMenu && S.arts === null) {
    try { S.arts = ((await (await fetch(JARBAS + '/api/artifacts')).json()).items || []).slice(0, 8) } catch (e) { S.arts = [] }
    render()
  }
}
async function refFile(f) {
  if (!f) return
  try { S.ref = { image: await JD.shrink(f), title: f.name || 'print' }; S.refMenu = false } catch (e) { S.msg = { err: true, text: e.message } }
  render()
}
async function bind(server, sessionId) {
  try { S.data = await api('/api/ext/bind', { server, sessionId }); S.msg = null } catch (e) { S.msg = { err: true, text: e.message } }
  render()
}
function openServer(s) {
  if (S.tab && hostOf(S.tab.url) === hostOf(s.url)) return
  chrome.tabs.create({ url: s.url, index: S.tab ? S.tab.index + 1 : undefined })
}
function focusText() { setTimeout(() => { const t = document.querySelector('.pt.open textarea'); if (t) t.focus() }, 0) }

// ---- tela ----
function sessionRows(list) {
  const groups = new Map()
  const loose = []
  for (const s of list) {
    if (s.session) {
      const k = s.session.sessionId
      if (!groups.has(k)) groups.set(k, { who: s.session, items: [] })
      groups.get(k).items.push(s)
    } else loose.push(s)
  }
  return { groups: [...groups.values()].sort((a, b) => a.who.name.localeCompare(b.who.name)), loose }
}
const kind = (repo) => (/^nectar-reloaded/.test(repo) ? 'vue' : /^nectarcrm/.test(repo) ? 'crm' : repo.replace(/^nectar-?/, '') || repo)
const STATUS = { busy: 'trabalhando', idle: 'parada', waiting: 'espera você' }
function srvRow(s, cur) {
  const dot = s.state === 'no ar' ? 'dot' : s.state === 'subindo' ? 'dot mid' : 'dot off'
  return h('button', { type: 'button', class: 'srv' + (cur && cur.name === s.name ? ' on' : ''), title: s.url, onclick: () => openServer(s) },
    h('span', { class: dot }), h('span', { class: 'u' }, s.name), h('span', { class: 'k' }, s.state === 'no ar' ? kind(s.repo) : s.state),
    cur && cur.name === s.name ? null : h('span', { class: 'a' }, 'abrir'))
}
function looseNote(s) {
  const sessions = S.data.sessions
  const sug = s.suggest[0]
  const sel = h('select', { onchange: (e) => e.target.value && bind(s.name, e.target.value) },
    h('option', { value: '' }, 'Escolher a sessão…'), sessions.map((x) => h('option', { value: x.sessionId }, x.name)))
  return h('div', { class: 'note' },
    s.owner && s.owner !== 'terminal' ? [h('b', {}, s.ownerOpen ? `A sessão que subiu este servidor (${s.owner}) não recebe pedidos pelo Jarbas.` : `A sessão que subiu este servidor (${s.owner}) foi fechada.`), ' '] : [h('b', {}, 'Servidor subido no terminal.'), ' '],
    sug ? ['Parece ser da sessão ', h('b', {}, sug.name), '. Mando os pedidos para ela?'] : 'Escolha a sessão que recebe os pedidos dele.',
    h('div', { class: 'row' }, sug ? h('button', { type: 'button', class: 'btn p s', onclick: () => bind(s.name, sug.sessionId) }, 'Sim, vincular') : null, sel))
}
const TOOLS = [['arrow', '↗', 'Seta'], ['circle', '◯', 'Círculo'], ['pen', '✎', 'Caneta']]
// o print do ponto com seta, círculo e caneta; os riscos ficam em p.strokes, em pixels da imagem
function drawer(p) {
  const img = h('img', { src: p.pick.shots.ponto || p.pick.shots.tela, alt: 'Print do ponto', draggable: 'false' })
  const cv = h('canvas', { 'aria-label': 'Riscar no print' })
  const count = h('small', {}), undo = h('button', { type: 'button', class: 'tool', title: 'Desfazer', 'aria-label': 'Desfazer o último risco' }, '↶')
  let cur = null
  const redraw = () => {
    if (!img.naturalWidth) return
    cv.width = img.naturalWidth; cv.height = img.naturalHeight
    const ctx = cv.getContext('2d'); ctx.clearRect(0, 0, cv.width, cv.height)
    JD.paint(ctx, cur ? [...p.strokes, cur] : p.strokes, cv.width)
  }
  const sync = () => { const n = p.strokes.length; count.textContent = n ? `${n} risco${n > 1 ? 's' : ''}` : 'risque no print'; undo.disabled = !n }
  const at = (e) => { const r = cv.getBoundingClientRect(); return [Math.round(((e.clientX - r.left) / r.width) * cv.width), Math.round(((e.clientY - r.top) / r.height) * cv.height)] }
  const up = () => { if (cur && cur.pts.length > 1) p.strokes.push(cur); cur = null; redraw(); sync() }
  img.addEventListener('load', redraw)
  cv.addEventListener('pointerdown', (e) => { e.preventDefault(); cv.setPointerCapture(e.pointerId); cur = { tool: S.tool, pts: [at(e)] } })
  cv.addEventListener('pointermove', (e) => { if (!cur) return; const q = at(e); if (cur.tool === 'pen') cur.pts.push(q); else cur.pts[1] = q; redraw() })
  cv.addEventListener('pointerup', up)
  cv.addEventListener('pointercancel', up)
  undo.addEventListener('click', () => { p.strokes.pop(); redraw(); sync() })
  sync()
  return [h('div', { class: 'draw' }, h('div', { class: 'din' }, img, cv)),
    h('div', { class: 'tools', role: 'toolbar', 'aria-label': 'Riscar no print' },
      TOOLS.map(([k, ic, nm]) => h('button', { type: 'button', class: 'tool' + (S.tool === k ? ' on' : ''), title: nm, 'aria-label': nm, 'aria-pressed': String(S.tool === k), onclick: () => { S.tool = k; render() } }, ic)),
      h('span', { class: 'sep' }), undo, count)]
}
const where = (d) => d ? [d.selector.split(' > ').pop(), d.vue ? d.vue.split('/').pop() : d.component ? `<${d.component}>` : null].filter(Boolean).join(' · ') : 'tela inteira'
function pointRow(p, i) {
  const open = i === S.open
  return h('div', { class: 'pt' + (open ? ' open' : '') },
    h('span', { class: 'pin' }, i + 1),
    h('div', { class: 'c' },
      h('button', { type: 'button', class: 's', title: p.pick.desc ? p.pick.desc.selector : '', onclick: () => { S.open = i; render(); focusText() } }, where(p.pick.desc)),
      open ? [drawer(p), h('textarea', { placeholder: `O que corrigir no ponto ${i + 1}?`, value: p.text, oninput: (e) => { p.text = e.target.value; syncSend() },
        onkeydown: (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) send() } })]
        : h('button', { type: 'button', class: 'tx' + (p.text.trim() ? '' : ' none'), onclick: () => { S.open = i; render(); focusText() } }, p.text.trim() || `Nota do ponto ${i + 1}…`)),
    h('button', { type: 'button', class: 'rm', title: 'Tirar este ponto', 'aria-label': `Tirar o ponto ${i + 1}`, onclick: () => removePoint(i) }, '×'))
}
function extras() {
  const out = []
  const errs = S.errors || []
  if (errs.length && S.errOn) {
    const net = errs.filter((e) => / → /.test(e)).length, con = errs.length - net
    const what = [con ? `${con} erro${con > 1 ? 's' : ''}` : null, net ? `${net} requisiç${net > 1 ? 'ões' : 'ão'} com falha` : null].filter(Boolean).join(' · ')
    out.push(h('div', { class: 'ex' }, h('span', { class: 'ic e' }, '!'), h('div', { class: 'c' }, h('b', {}, what), h('small', { title: errs.join('\n') }, errs[errs.length - 1])),
      h('button', { type: 'button', class: 'rm', title: 'Não mandar os erros', 'aria-label': 'Não mandar os erros', onclick: () => { S.errOn = false; render() } }, '×')))
  }
  if (S.ref) {
    out.push(h('div', { class: 'ex' }, S.ref.image ? h('img', { class: 'ic th', src: S.ref.image, alt: '' }) : h('span', { class: 'ic r' }, '◫'),
      h('div', { class: 'c' }, h('b', {}, 'Deveria ficar assim'), h('small', {}, S.ref.artifact ? `mockup “${S.ref.title}”` : 'print de referência')),
      h('button', { type: 'button', class: 'rm', title: 'Tirar a referência', 'aria-label': 'Tirar a referência', onclick: () => { S.ref = null; render() } }, '×')))
  } else {
    out.push(h('button', { type: 'button', class: 'ex add', 'aria-expanded': String(S.refMenu), onclick: toggleRefMenu }, h('span', { class: 'ic r' }, '+'),
      h('div', { class: 'c' }, 'Deveria ficar assim', h('small', {}, 'mockup ou print'))))
    if (S.refMenu) {
      const file = h('input', { type: 'file', accept: 'image/*', hidden: true, onchange: (e) => refFile(e.target.files[0]) })
      out.push(h('div', { class: 'refm' },
        S.arts === null ? h('p', {}, 'Carregando os mockups…') : S.arts.length ? S.arts.map((a) => h('button', { type: 'button', onclick: () => { S.ref = { artifact: a.id, title: a.title }; S.refMenu = false; render() } }, h('span', {}, '◫'), a.title))
          : h('p', {}, 'Nenhum mockup no Jarbas.'),
        h('label', {}, h('span', {}, '⇪'), 'Um print (ou cole com ⌘V)', file)))
    }
  }
  return out
}
function composer(cur) {
  const target = cur && cur.session
  const sessions = (S.data && S.data.sessions) || []
  const n = S.points.length
  return h('div', { class: 'compose' },
    h('div', { class: 'ch' }, h('b', {}, 'Pedido'), h('span', {}, `${n} ponto${n > 1 ? 's' : ''}`),
      h('span', { class: 'ch-a' },
        h('button', { type: 'button', class: 'btn s', onclick: startPick, disabled: !S.tab || n >= MAX }, S.picking ? 'Selecionando…' : '+ ponto'),
        h('button', { type: 'button', class: 'btn s', onclick: wholePage, disabled: !S.tab || n >= MAX, title: 'Um ponto com a tela inteira' }, 'Tela'))),
    S.points.map(pointRow),
    h('div', { class: 'extras' }, extras()),
    h('div', { class: 'to' }, 'Vai para ',
      target && !S.sid && !S.swap ? h('span', { class: 'chip' }, h('span', { class: 'dot' }), target.name)
        : h('select', { onchange: (e) => { S.sid = e.target.value; syncSend() } }, h('option', { value: '' }, cur ? 'Escolher a sessão…' : 'Esta aba não é de um dos servidores'),
          sessions.map((x) => h('option', { value: x.sessionId, selected: x.sessionId === S.sid }, x.name))),
      target && !S.sid && !S.swap ? h('button', { type: 'button', class: 'btn s', title: 'Mandar para outra sessão', onclick: () => { S.swap = true; render() } }, 'trocar') : null),
    h('div', { class: 'cf' }, h('span', { class: 'hint' }, h('kbd', {}, '⌘↵'), ' manda'),
      h('span', {}, h('button', { type: 'button', class: 'btn s', onclick: cancel }, 'Cancelar'), ' ',
        h('button', { type: 'button', class: 'btn p s', id: 'send', onclick: send }, S.sending ? 'Mandando…' : n > 1 ? `Mandar ${n}` : 'Mandar'))))
}
function canSend() {
  const cur = current()
  const hasTarget = S.sid || (cur && cur.session && !S.swap)
  return !!(S.points.length && S.points.every((p) => p.text.trim()) && hasTarget && cur)
}
function syncSend() {
  const b = document.getElementById('send')
  if (b) b.disabled = !canSend() || S.sending
}
// ---- para conferir: o antes e depois de cada pedido que a sessão terminou (o comparativo abre no app) ----
const ST = { trabalhando: 'trabalhando', conferindo: 'tirando o print', conferir: 'conferir', fila: 'na fila', ok: 'ficou bom', fechou: 'sessão fechou' }
const ago = (t) => { const m = Math.max(0, Math.round((Date.now() / 1000 - t) / 60)); return m < 1 ? 'agora' : m < 60 ? `há ${m} min` : `há ${Math.round(m / 60)} h` }
const printSrc = (name) => JARBAS + '/api/pedidos/print/' + encodeURIComponent(name)
function checkRow(e) {
  const p0 = (e.points || [])[0] || {}
  const thumb = p0.depois || e.telaDepois || p0.antes || e.tela
  return h('button', { type: 'button', class: 'chk', title: 'Abrir o antes e depois no app', onclick: () => chrome.tabs.create({ url: JARBAS + '/#/pedido/' + encodeURIComponent(e.id), index: S.tab ? S.tab.index + 1 : undefined }) },
    h('span', { class: 'th' }, thumb ? h('img', { src: printSrc(thumb), alt: '' }) : null),
    h('span', { class: 'tx' }, h('p', {}, e.pedido), h('small', {}, `${e.name} · ${ago(e.doneAt || e.sentAt || 0)}`)),
    h('span', { class: 'st ' + e.status }, ST[e.status] || e.status))
}
const waiting = () => ((S.data && S.data.acomp) || []).filter((e) => e.status !== 'ok' && e.status !== 'fechou')
function renderServers() {
  const cur = current()
  const out = []
  if (S.err) return [h('div', { class: 'msg err' }, S.err)]
  if (!S.data) return [h('div', { class: 'empty' }, 'Carregando…')]
  if (S.points.length) out.push(composer(cur))
  else {
    out.push(h('div', { class: 'acts' },
      h('button', { type: 'button', class: 'btn p', onclick: startPick, disabled: !S.tab }, h('span', { class: 'cur' }), S.picking ? 'Selecionando…' : 'Selecionar'),
      h('button', { type: 'button', class: 'btn', onclick: wholePage, disabled: !S.tab }, 'Tela inteira')))
    out.push(S.picking ? h('div', { class: 'hint' }, 'Clique no elemento · ', h('kbd', {}, 'Esc'), ' sai · ', h('kbd', {}, '↑'), ' sobe para o pai · ', h('kbd', {}, '↓'), ' volta')
      : h('div', { class: 'here' }, cur ? ['Esta aba: ', h('b', {}, cur.name), cur.session ? ` → ${cur.session.name}` : ' (sem sessão)'] : 'Esta aba não é de um dos servidores.'))
  }
  if (S.msg) out.push(h('div', { class: 'msg ' + (S.msg.err ? 'err' : 'ok') }, S.msg.text))
  const chk = waiting().slice(0, 4)
  if (chk.length) out.push(h('h6', {}, 'Para conferir'), ...chk.map(checkRow))
  const { groups, loose } = sessionRows(S.data.servers)
  for (const g of groups) {
    out.push(h('div', { class: 'grp' }, h('span', { class: 'nm' }, g.who.name), h('span', { class: 'st' }, '● ' + (STATUS[g.who.status] || g.who.status))))
    for (const s of g.items) out.push(srvRow(s, cur))
  }
  if (loose.length) {
    out.push(h('div', { class: 'grp' }, h('span', { class: 'nm' }, 'sem sessão aberta')))
    for (const s of loose) {
      out.push(srvRow(s, cur))
      if (s.state === 'no ar' && S.data.sessions.length) out.push(looseNote(s))
    }
  }
  if (!S.data.servers.length) out.push(h('div', { class: 'empty' }, 'Nenhum servidor no srv. Suba um com srv up na pasta do projeto.'))
  return out
}
function renderPedidos() {
  if (!S.data) return [h('div', { class: 'empty' }, 'Carregando…')]
  const out = []
  const acomp = S.data.acomp || []
  for (const q of S.data.fila || []) {
    out.push(h('div', { class: 'req' }, h('div', { class: 'tx' }, h('p', {}, q.pedido), h('small', {}, `${q.server} → ${q.name}`)), h('span', { class: 'st q' }, 'na fila')))
  }
  for (const p of S.data.pedidos || []) {
    const when = p.at ? new Date(p.at).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }) : ''
    out.push(h('div', { class: 'req' }, h('div', { class: 'tx' }, h('p', {}, p.pedido), h('small', {}, `${when} · ${p.server} → ${p.name}`),
      p.error ? h('small', {}, p.error) : null), h('span', { class: 'st ' + (p.ok ? 'ok' : 'err') }, p.ok ? 'foi' : 'não foi')))
  }
  if (acomp.length) out.unshift(h('h6', {}, 'Acompanhando'), ...acomp.slice(0, 12).map(checkRow), ...(out.length ? [h('h6', {}, 'Enviados')] : []))
  if (!out.length) out.push(h('div', { class: 'empty' }, 'Nenhum pedido ainda. Selecione um elemento na aba e escreva o que corrigir.'))
  return out
}
function render() {
  const n = S.data ? (S.data.fila || []).length + waiting().filter((e) => e.status === 'conferir').length : 0
  const tp = document.getElementById('tab-ped')
  tp.textContent = 'Pedidos'
  if (n) tp.append(h('span', { class: 'n' }, n))
  document.getElementById('tab-srv').className = S.view === 'srv' ? 'on' : ''
  tp.className = S.view === 'ped' ? 'on' : ''
  const keep = document.activeElement && document.activeElement.tagName === 'TEXTAREA'
  const y = main.scrollTop
  main.replaceChildren(...(S.view === 'srv' ? renderServers() : renderPedidos()))
  main.scrollTop = y
  syncSend()
  if (keep) focusText()
}

document.getElementById('tab-srv').addEventListener('click', () => { S.view = 'srv'; render() })
document.getElementById('tab-ped').addEventListener('click', () => { S.view = 'ped'; render() })
chrome.runtime.onMessage.addListener((m) => {
  if (!m || typeof m.jarbas !== 'string') return
  if (m.jarbas === 'pick-started') { S.picking = true; S.msg = null; S.view = 'srv'; refreshTab() }
  if (m.jarbas === 'pick-result') { S.picking = false; S.view = 'srv'; addPoint(m) }
  if (m.jarbas === 'pick-cancelled') { S.picking = false; render() }
  if (m.jarbas === 'pick-error') { S.picking = false; S.msg = { err: true, text: m.error }; render() }
})
chrome.tabs.onActivated.addListener(refreshTab)
chrome.tabs.onUpdated.addListener((id, info) => { if (S.tab && id === S.tab.id && info.url) refreshTab() })
chrome.windows.onFocusChanged.addListener(refreshTab)
setInterval(() => { if (!S.points.length && !document.hidden) load() }, 10000) // painel fechado ou escondido: não pergunta
document.addEventListener('visibilitychange', () => { if (!document.hidden && !S.points.length) load() })
document.addEventListener('paste', (e) => { // um print colado vira o "deveria ficar assim"
  if (!S.points.length) return
  const f = [...(e.clipboardData ? e.clipboardData.files : [])].find((x) => x.type.startsWith('image/'))
  if (f) { e.preventDefault(); refFile(f) }
})
chrome.runtime.sendMessage({ jarbas: 'pick-last' }).then((last) => { if (last && last.shots && !S.points.length) addPoint(last) }).catch(() => {})
refreshTab()
load()
