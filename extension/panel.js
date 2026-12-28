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

// como t(), mas {nome} vira um nó (negrito etc.); devolve a lista de pedaços
function tn(en, nodes) {
  return t(en).split(/(\{\w+\})/).map((p) => { const m = /^\{(\w+)\}$/.exec(p); return m && nodes[m[1]] ? nodes[m[1]] : p })
}

let semResposta = null // envio que ficou sem resposta: reenviar o mesmo leva o mesmo id, e o Jarbas não digita duas vezes
async function api(path, body) {
  const json = JSON.stringify(body || {})
  const p = semResposta?.chave === path + json && Date.now() - semResposta.falhou < 60000 ? semResposta : { chave: path + json, id: crypto.randomUUID(), desde: Date.now() }
  const envio = path === '/api/ext/pedido'
  const r = await fetch(JARBAS + path, { method: 'POST', headers: envio ? { ...HEADERS, 'X-Pedido': p.id, 'X-Desde': String(Date.now() - p.desde) } : HEADERS, body: json })
    .catch((e) => { if (envio) semResposta = { ...p, falhou: Date.now() }; throw e })
  if (envio) semResposta = null
  let d = {}
  try { d = await r.json() } catch (e) { d = { error: t('Jarbas sent an unexpected response.') } }
  if (!r.ok) { const e = new Error(d.error || t('Error {status}', { status: r.status })); e.data = d; throw e }
  return d
}
const hostOf = (u) => { try { return new URL(u).host.toLowerCase() } catch (e) { return '' } }

async function load() {
  S.off = !(await consented())
  if (S.off) return render()
  try {
    await findJarbas()
    S.data = await api('/api/ext/servers')
    S.err = ''
  } catch (e) {
    S.err = t('Jarbas is not running. Start it with: jarbas up (or srv up in the jarbas folder).')
  }
  render()
}
async function refreshTab() {
  if (!(await consented())) return
  const [t] = await chrome.tabs.query({ active: true, lastFocusedWindow: true })
  S.tab = t || null
  render()
}
const current = () => (S.data && S.tab ? S.data.servers.find((s) => hostOf(s.url) === hostOf(S.tab.url)) : null)

// ---- ações ----
async function startPick() {
  if (!S.tab) return
  if (S.points.length >= MAX) { S.msg = { err: true, text: t('At most {max} points per request.', { max: MAX }) }; return render() }
  S.msg = null
  const r = await chrome.runtime.sendMessage({ jarbas: 'pick-start', tabId: S.tab.id })
  if (r && r.error) { S.msg = { err: true, text: r.error }; S.picking = false } else S.picking = true
  render()
}
async function wholePage() {
  if (!S.tab) return
  if (S.points.length >= MAX) { S.msg = { err: true, text: t('At most {max} points per request.', { max: MAX }) }; return render() }
  S.msg = null
  const r = await chrome.runtime.sendMessage({ jarbas: 'shot-page', tabId: S.tab.id })
  if (!r || r.error) { S.msg = { err: true, text: (r && r.error) || t('Could not take the screenshot.') }; return render() }
  addPoint(r)
}
// um ponto novo no pedido: o número vai para o pino na página; os erros da aba entram uma vez, no primeiro
function addPoint(m) {
  if (S.points.length >= MAX) { S.msg = { err: true, text: t('At most {max} points per request.', { max: MAX }) }; return render() }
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
    S.msg = { text: r.queued ? t('Session {session} is working: I will send it when it stops.', { session: r.session }) : t('Sent to session {session}. When it finishes, the before and after shows up in To review.', { session: r.session }) }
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
const STATUS = { busy: t('working'), idle: t('idle'), waiting: t('waiting for you') }
const SRV_STATE = { 'no ar': t('up'), subindo: t('starting') } // o valor vem do srv e não muda; só o texto na tela
function srvRow(s, cur) {
  const dot = s.state === 'no ar' ? 'dot' : s.state === 'subindo' ? 'dot mid' : 'dot off'
  return h('button', { type: 'button', class: 'srv' + (cur && cur.name === s.name ? ' on' : ''), title: s.url, onclick: () => openServer(s) },
    h('span', { class: dot }), h('span', { class: 'u' }, s.name), h('span', { class: 'k' }, s.state === 'no ar' ? kind(s.repo) : SRV_STATE[s.state] || s.state),
    cur && cur.name === s.name ? null : h('span', { class: 'a' }, t('open')))
}
function looseNote(s) {
  const sessions = S.data.sessions
  const sug = s.suggest[0]
  const sel = h('select', { onchange: (e) => e.target.value && bind(s.name, e.target.value) },
    h('option', { value: '' }, t('Choose a session…')), sessions.map((x) => h('option', { value: x.sessionId }, x.name)))
  return h('div', { class: 'note' },
    s.owner && s.owner !== 'terminal' ? [h('b', {}, s.ownerOpen ? t('The session that started this server ({owner}) does not receive requests through Jarbas.', { owner: s.owner }) : t('The session that started this server ({owner}) was closed.', { owner: s.owner })), ' '] : [h('b', {}, t('Server started in the terminal.')), ' '],
    sug ? tn('Looks like it belongs to session {name}. Send the requests to it?', { name: h('b', {}, sug.name) }) : t('Choose the session that receives its requests.'),
    h('div', { class: 'row' }, sug ? h('button', { type: 'button', class: 'btn p s', onclick: () => bind(s.name, sug.sessionId) }, t('Yes, link it')) : null, sel))
}
const TOOLS = [['arrow', '↗', t('Arrow')], ['circle', '◯', t('Circle')], ['pen', '✎', t('Pen')]]
// o print do ponto com seta, círculo e caneta; os riscos ficam em p.strokes, em pixels da imagem
function drawer(p) {
  const img = h('img', { src: p.pick.shots.ponto || p.pick.shots.tela, alt: t('Screenshot of the point'), draggable: 'false' })
  const cv = h('canvas', { 'aria-label': t('Draw on the screenshot') })
  const count = h('small', {}), undo = h('button', { type: 'button', class: 'tool', title: t('Undo'), 'aria-label': t('Undo the last stroke') }, '↶')
  let cur = null
  const redraw = () => {
    if (!img.naturalWidth) return
    cv.width = img.naturalWidth; cv.height = img.naturalHeight
    const ctx = cv.getContext('2d'); ctx.clearRect(0, 0, cv.width, cv.height)
    JD.paint(ctx, cur ? [...p.strokes, cur] : p.strokes, cv.width)
  }
  const sync = () => { const n = p.strokes.length; count.textContent = n ? t(n > 1 ? '{n} strokes' : '{n} stroke', { n }) : t('draw on the screenshot'); undo.disabled = !n }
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
    h('div', { class: 'tools', role: 'toolbar', 'aria-label': t('Draw on the screenshot') },
      TOOLS.map(([k, ic, nm]) => h('button', { type: 'button', class: 'tool' + (S.tool === k ? ' on' : ''), title: nm, 'aria-label': nm, 'aria-pressed': String(S.tool === k), onclick: () => { S.tool = k; render() } }, ic)),
      h('span', { class: 'sep' }), undo, count)]
}
const where = (d) => d ? [d.selector.split(' > ').pop(), d.vue ? d.vue.split('/').pop() : d.component ? `<${d.component}>` : null].filter(Boolean).join(' · ') : t('whole screen')
function pointRow(p, i) {
  const open = i === S.open
  return h('div', { class: 'pt' + (open ? ' open' : '') },
    h('span', { class: 'pin' }, i + 1),
    h('div', { class: 'c' },
      h('button', { type: 'button', class: 's', title: p.pick.desc ? p.pick.desc.selector : '', onclick: () => { S.open = i; render(); focusText() } }, where(p.pick.desc)),
      open ? [drawer(p), h('textarea', { placeholder: t('What to fix at point {n}?', { n: i + 1 }), value: p.text, oninput: (e) => { p.text = e.target.value; syncSend() },
        onkeydown: (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) send() } })]
        : h('button', { type: 'button', class: 'tx' + (p.text.trim() ? '' : ' none'), onclick: () => { S.open = i; render(); focusText() } }, p.text.trim() || t('Note for point {n}…', { n: i + 1 }))),
    h('button', { type: 'button', class: 'rm', title: t('Remove this point'), 'aria-label': t('Remove point {n}', { n: i + 1 }), onclick: () => removePoint(i) }, '×'))
}
function extras() {
  const out = []
  const errs = S.errors || []
  if (errs.length && S.errOn) {
    const net = errs.filter((e) => / → /.test(e)).length, con = errs.length - net
    const what = [con ? t(con > 1 ? '{n} errors' : '{n} error', { n: con }) : null, net ? t(net > 1 ? '{n} failed requests' : '{n} failed request', { n: net }) : null].filter(Boolean).join(' · ')
    out.push(h('div', { class: 'ex' }, h('span', { class: 'ic e' }, '!'), h('div', { class: 'c' }, h('b', {}, what), h('small', { title: errs.join('\n') }, errs[errs.length - 1])),
      h('button', { type: 'button', class: 'rm', title: t('Do not send the errors'), 'aria-label': t('Do not send the errors'), onclick: () => { S.errOn = false; render() } }, '×')))
  }
  if (S.ref) {
    out.push(h('div', { class: 'ex' }, S.ref.image ? h('img', { class: 'ic th', src: S.ref.image, alt: '' }) : h('span', { class: 'ic r' }, '◫'),
      h('div', { class: 'c' }, h('b', {}, t('Should look like this')), h('small', {}, S.ref.artifact ? t('mockup “{title}”', { title: S.ref.title }) : t('reference screenshot'))),
      h('button', { type: 'button', class: 'rm', title: t('Remove the reference'), 'aria-label': t('Remove the reference'), onclick: () => { S.ref = null; render() } }, '×')))
  } else {
    out.push(h('button', { type: 'button', class: 'ex add', 'aria-expanded': String(S.refMenu), onclick: toggleRefMenu }, h('span', { class: 'ic r' }, '+'),
      h('div', { class: 'c' }, t('Should look like this'), h('small', {}, t('mockup or screenshot')))))
    if (S.refMenu) {
      const file = h('input', { type: 'file', accept: 'image/*', hidden: true, onchange: (e) => refFile(e.target.files[0]) })
      out.push(h('div', { class: 'refm' },
        S.arts === null ? h('p', {}, t('Loading mockups…')) : S.arts.length ? S.arts.map((a) => h('button', { type: 'button', onclick: () => { S.ref = { artifact: a.id, title: a.title }; S.refMenu = false; render() } }, h('span', {}, '◫'), a.title))
          : h('p', {}, t('No mockups in Jarbas.')),
        h('label', {}, h('span', {}, '⇪'), t('A screenshot (or paste with ⌘V)'), file)))
    }
  }
  return out
}
function composer(cur) {
  const target = cur && cur.session
  const sessions = (S.data && S.data.sessions) || []
  const n = S.points.length
  return h('div', { class: 'compose' },
    h('div', { class: 'ch' }, h('b', {}, t('Request')), h('span', {}, t(n > 1 ? '{n} points' : '{n} point', { n })),
      h('span', { class: 'ch-a' },
        h('button', { type: 'button', class: 'btn s', onclick: startPick, disabled: !S.tab || n >= MAX }, S.picking ? t('Selecting…') : t('+ point')),
        h('button', { type: 'button', class: 'btn s', onclick: wholePage, disabled: !S.tab || n >= MAX, title: t('A point with the whole screen') }, t('Screen')))),
    S.points.map(pointRow),
    h('div', { class: 'extras' }, extras()),
    h('div', { class: 'to' }, t('Goes to') + ' ',
      target && !S.sid && !S.swap ? h('span', { class: 'chip' }, h('span', { class: 'dot' }), target.name)
        : h('select', { onchange: (e) => { S.sid = e.target.value; syncSend() } }, h('option', { value: '' }, cur ? t('Choose a session…') : t('This tab is not one of the servers')),
          sessions.map((x) => h('option', { value: x.sessionId, selected: x.sessionId === S.sid }, x.name))),
      target && !S.sid && !S.swap ? h('button', { type: 'button', class: 'btn s', title: t('Send to another session'), onclick: () => { S.swap = true; render() } }, t('change')) : null),
    h('div', { class: 'cf' }, h('span', { class: 'hint' }, h('kbd', {}, '⌘↵'), ' ' + t('sends')),
      h('span', {}, h('button', { type: 'button', class: 'btn s', onclick: cancel }, t('Cancel')), ' ',
        h('button', { type: 'button', class: 'btn p s', id: 'send', onclick: send }, S.sending ? t('Sending…') : n > 1 ? t('Send {n}', { n }) : t('Send')))))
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
const ST = { trabalhando: t('working'), conferindo: t('taking the screenshot'), conferir: t('review'), fila: t('queued'), ok: t('looks good'), fechou: t('session closed') }
const ago = (t) => { const m = Math.max(0, Math.round((Date.now() / 1000 - t) / 60)); return m < 1 ? t('now') : m < 60 ? t('{m} min ago', { m }) : t('{h} h ago', { h: Math.round(m / 60) }) }
const printSrc = (name) => JARBAS + '/api/pedidos/print/' + encodeURIComponent(name)
function checkRow(e) {
  const p0 = (e.points || [])[0] || {}
  const thumb = p0.depois || e.telaDepois || p0.antes || e.tela
  return h('button', { type: 'button', class: 'chk', title: t('Open the before and after in the app'), onclick: () => chrome.tabs.create({ url: JARBAS + '/#/pedido/' + encodeURIComponent(e.id), index: S.tab ? S.tab.index + 1 : undefined }) },
    h('span', { class: 'th' }, thumb ? h('img', { src: printSrc(thumb), alt: '' }) : null),
    h('span', { class: 'tx' }, h('p', {}, e.pedido), h('small', {}, `${e.name} · ${ago(e.doneAt || e.sentAt || 0)}`)),
    h('span', { class: 'st ' + e.status }, ST[e.status] || e.status))
}
const waiting = () => ((S.data && S.data.acomp) || []).filter((e) => e.status !== 'ok' && e.status !== 'fechou')
const OFF = () => [h('div', { class: 'empty' }, h('p', {}, t('Jarbas is off until you allow it to read pages.')), h('button', { type: 'button', class: 'btn p', onclick: askConsent }, t('See the notice and allow')))]
function renderServers() {
  const cur = current()
  const out = []
  if (S.off) return OFF()
  if (S.err) return [h('div', { class: 'msg err' }, S.err)]
  if (!S.data) return [h('div', { class: 'empty' }, t('Loading…'))]
  if (S.points.length) out.push(composer(cur))
  else {
    out.push(h('div', { class: 'acts' },
      h('button', { type: 'button', class: 'btn p', onclick: startPick, disabled: !S.tab }, h('span', { class: 'cur' }), S.picking ? t('Selecting…') : t('Select')),
      h('button', { type: 'button', class: 'btn', onclick: wholePage, disabled: !S.tab }, t('Whole screen'))))
    out.push(S.picking ? h('div', { class: 'hint' }, t('Click the element') + ' · ', h('kbd', {}, 'Esc'), ' ' + t('exits') + ' · ', h('kbd', {}, '↑'), ' ' + t('goes up to the parent') + ' · ', h('kbd', {}, '↓'), ' ' + t('goes back'))
      : h('div', { class: 'here' }, cur ? [...tn('This tab: {name}', { name: h('b', {}, cur.name) }), cur.session ? ` → ${cur.session.name}` : ' ' + t('(no session)')] : t('This tab is not one of the servers.')))
  }
  if (S.msg) out.push(h('div', { class: 'msg ' + (S.msg.err ? 'err' : 'ok') }, S.msg.text))
  const chk = waiting().slice(0, 4)
  if (chk.length) out.push(h('h6', {}, t('To review')), ...chk.map(checkRow))
  const { groups, loose } = sessionRows(S.data.servers)
  for (const g of groups) {
    out.push(h('div', { class: 'grp' }, h('span', { class: 'nm' }, g.who.name), h('span', { class: 'st' }, '● ' + (STATUS[g.who.status] || g.who.status))))
    for (const s of g.items) out.push(srvRow(s, cur))
  }
  if (loose.length) {
    out.push(h('div', { class: 'grp' }, h('span', { class: 'nm' }, t('no open session'))))
    for (const s of loose) {
      out.push(srvRow(s, cur))
      if (s.state === 'no ar' && S.data.sessions.length) out.push(looseNote(s))
    }
  }
  if (!S.data.servers.length) out.push(h('div', { class: 'empty' }, t('No servers in srv. Start one with srv up in the project folder.')))
  return out
}
function renderPedidos() {
  if (S.off) return OFF()
  if (!S.data) return [h('div', { class: 'empty' }, t('Loading…'))]
  const out = []
  const acomp = S.data.acomp || []
  for (const q of S.data.fila || []) {
    out.push(h('div', { class: 'req' }, h('div', { class: 'tx' }, h('p', {}, q.pedido), h('small', {}, `${q.server} → ${q.name}`)), h('span', { class: 'st q' }, t('queued'))))
  }
  for (const p of S.data.pedidos || []) {
    const when = p.at ? new Date(p.at).toLocaleTimeString(lang(), { hour: '2-digit', minute: '2-digit' }) : ''
    out.push(h('div', { class: 'req' }, h('div', { class: 'tx' }, h('p', {}, p.pedido), h('small', {}, `${when} · ${p.server} → ${p.name}`),
      p.error ? h('small', {}, p.error) : null), h('span', { class: 'st ' + (p.ok ? 'ok' : 'err') }, p.ok ? t('sent') : t('not sent'))))
  }
  if (acomp.length) out.unshift(h('h6', {}, t('Tracking')), ...acomp.slice(0, 12).map(checkRow), ...(out.length ? [h('h6', {}, t('Sent'))] : []))
  if (!out.length) out.push(h('div', { class: 'empty' }, t('No requests yet. Select an element in the tab and write what to fix.')))
  return out
}
function render() {
  const n = S.data ? (S.data.fila || []).length + waiting().filter((e) => e.status === 'conferir').length : 0
  const tp = document.getElementById('tab-ped')
  tp.textContent = t('Requests')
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

document.documentElement.lang = lang()
document.getElementById('tab-srv').textContent = t('Servers')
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
chrome.storage.onChanged.addListener((c, area) => { if (area === 'local' && c.consent) { refreshTab(); load() } })
refreshTab()
load()
