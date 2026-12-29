// Navegador do Jarbas: pega no Jarbas as operações pendentes (abrir, ler, clicar, print, console, rede, performance, login)
// e faz pelo protocolo de depuração do Chrome, como o Claude in Chrome: sem mexer no mouse nem no foco.
// Só abas do grupo "Jarbas". Telas locais (localhost, 127.0.0.1, *.localhost) para o Jarbas/Age/login; as sessões (job.web)
// podem usar qualquer site http(s), com filtro de segredo fora do local. Nunca digita em campo sensível nem devolve o valor.
importScripts('i18n.js', 'describe.js') // pgDescribe: o mesmo do painel, para a tela ao vivo do app
const ADDRS = ['http://jarbas.localhost', 'http://127.0.0.1:4790'] // srv/portless ou o plugin (jarbas up)
let JARBAS = ADDRS[0]
async function findJarbas() {
  for (const u of ADDRS) {
    try { if ((await fetch(u + '/healthz', { signal: AbortSignal.timeout(2000) })).ok) return (JARBAS = u) } catch (e) { /* tenta o próximo */ }
  }
  return JARBAS
}
const LOCAL = /^(localhost|127\.0\.0\.1|([a-z0-9-]+\.)+localhost)$/
const HEADERS = { 'Content-Type': 'application/json', 'X-Jarbas-Ext': '1' }
const GROUP = 'Jarbas'
const IDLE_MS = 3 * 60 * 1000
const CLOSE_MS = 5000 // fechar uma aba: passou disso, o erro diz em que etapa parou
const JOB_MS = 85 * 1000 // um pedido preso (script que nunca termina) não segura os das outras sessões; o Jarbas desiste aos 90 s
const MARK = 'Jarbas · \u2060' // começo do nome da aba enquanto ele atua; o caractere invisível separa do título da página
const unmark = (s) => String(s).split(MARK).join('')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const isLocal = (url) => { try { const u = new URL(url); return ['http:', 'https:'].includes(u.protocol) && LOCAL.test(u.hostname) } catch (e) { return false } }
// qualquer site http(s) e about:blank; nada de chrome:, file:, data:, Web Store nem user:senha@host
const isWeb = (url) => {
  if (url === 'about:blank') return true
  try {
    const u = new URL(url)
    if (!['http:', 'https:'].includes(u.protocol) || u.username || u.password) return false
    const h = u.hostname.replace(/\.$/, '')
    if (h === 'chromewebstore.google.com' || (h === 'chrome.google.com' && /^\/+webstore/i.test(u.pathname))) return false
    return true
  } catch (e) { return false }
}
// contexto de cada pedido: { web, summary, job }. Vários andam juntos, mas só um por aba, então a aba diz de qual é.
// Aba sem pedido não tem licença para sair dos sites locais.
const NO_CTX = Object.freeze({ web: false, summary: '', job: {} })
const tabCtx = new Map()
const ctxOf = (tab) => tabCtx.get(Number(tab)) || NO_CTX
const allowed = (url, c) => (c.web ? isWeb(url) : isLocal(url))
const withScheme = (u) => { u = String(u || '').trim(); return /^[a-z][a-z0-9+.-]*:(\/\/|[^0-9])/i.test(u) ? u : 'https://' + u }
const NOT_ALLOWED = (c) => (c.web ? 'só http(s) de sites comuns (nada de chrome://, file://, Web Store, user:senha@)' : 'só telas locais: localhost, 127.0.0.1 ou *.localhost')
class Refused extends Error {}

// ---- filtro de segredo: tudo que sai de uma aba fora do local passa por aqui ----
const SECRET_NAME = '[\\w.-]*(?:key|token|secret|passw(?:or)?d|pwd|auth|session|sid|cookie|signature|sig|csrf|xsrf|jwt|credential|otp|code)[\\w.-]*'
const SECRET_VAL = '"[^"]*"|\'[^\']*\'|[^\\s&"\',;}\\])]+'
const RE_EQ = new RegExp('(' + SECRET_NAME + ')(\\s*=\\s*)(' + SECRET_VAL + ')', 'gi')
const RE_JSON = new RegExp('(["\'])(' + SECRET_NAME + ')\\1(\\s*:\\s*)(' + SECRET_VAL + ')', 'gi')
const luhn = (digits) => { let s = 0; for (let i = 0; i < digits.length; i++) { let d = +digits[digits.length - 1 - i]; if (i % 2) { d *= 2; if (d > 9) d -= 9 } s += d } return s % 10 === 0 }
const RED = '[REDACTED]'
function scrub(text) {
  return String(text)
    .replace(/^([ \t]*)(authorization|cookie|set-cookie)[ \t]*:.*$/gim, `$1$2: ${RED}`)
    .replace(/\b(Bearer|Basic|Token)\s+[A-Za-z0-9._~+\/=-]{8,}/g, `$1 ${RED}`)
    .replace(/eyJ[\w-]+\.[\w-]+\.[\w-]*/g, RED)
    .replace(/\b(?:sk_live_|pk_live_|sk-|ghp_|gho_|github_pat_|glpat-|xox[baprs]-|ya29\.)[\w.-]{6,}/g, RED)
    .replace(/\bAKIA[0-9A-Z]{16}\b/g, RED)
    .replace(/\bAIza[0-9A-Za-z_-]{35}/g, RED)
    .replace(RE_JSON, (m, q, n, sep, v) => (v.startsWith('[REDACTED') ? m : `${q}${n}${q}${sep}"${RED}"`))
    .replace(RE_EQ, (m, n, sep, v) => (v.startsWith('[REDACTED') ? m : `${n}${sep}${RED}`))
    .replace(/(\b[a-z][a-z0-9+.-]*:\/\/)[^\s\/@]+@/gi, `$1${RED}@`)
    .replace(/\b(?:\d[ -]?){12,18}\d\b/g, (m) => { const d = m.replace(/\D/g, ''); return d.length >= 13 && d.length <= 19 && luhn(d) ? RED : m })
    .replace(/[A-Za-z0-9_-]{32,}/g, RED)
}
// url: o caminho fica, query e fragmento passam pelo filtro
const scrubUrl = (url) => { url = String(url || '').replace(/^([a-z][a-z0-9+.-]*:\/\/)[^\/@?#]*@/i, `$1${RED}@`); const i = url.search(/[?#]/); return i < 0 ? url : url.slice(0, i) + scrub(url.slice(i)) }
// só filtra quando a aba não é local; webSeen lembra abas que já saíram do local (console/rede guardados antes)
const webSeen = new Set()
const needScrub = (tabId, url) => { if (!isLocal(url)) { webSeen.add(tabId); return true } return webSeen.has(tabId) }
const shown = (t) => (needScrub(t.id, t.url || t.pendingUrl) ? { url: scrubUrl(t.url || t.pendingUrl), title: scrub(unmark(t.title || '')) } : { url: t.url, title: unmark(t.title || '') })
chrome.tabs.onRemoved.addListener((id) => webSeen.delete(id))
const EVAL_FORBIDDEN = /document\s*(\.\s*cookie|\[\s*['"`]cookie)|cookieStore|localStorage|sessionStorage|indexedDB|navigator\s*(\.\s*credentials|\[\s*['"`]credentials)|(fetch|XMLHttpRequest)[\s\S]{0,400}credentials/i

// ---- depurador por aba: liga uma vez, guarda console e rede, solta depois de 3 min parada ----
const attached = new Map() // tabId -> { at, console: [], network: Map, drag }
chrome.debugger.onDetach.addListener((src) => attached.delete(src.tabId))
chrome.debugger.onEvent.addListener((src, method, p) => {
  const a = attached.get(src.tabId)
  if (!a || (src.sessionId && method !== 'Page.downloadWillBegin')) return // de dentro de iframe de outro site só interessa o download
  const keep = (list, item, n) => { list.push(item); if (list.length > n) list.shift() }
  if (method === 'Target.attachedToTarget' && p.targetInfo.type === 'iframe') {
    (a.oopif || (a.oopif = new Map())).set(p.targetInfo.targetId, { sessionId: p.sessionId, url: p.targetInfo.url })
    chrome.debugger.sendCommand({ tabId: src.tabId, sessionId: p.sessionId }, 'Page.enable').catch(() => {}) // para o download dele também ser barrado
  }
  else if (method === 'Target.detachedFromTarget') { for (const [k, v] of a.oopif || []) if (v.sessionId === p.sessionId) a.oopif.delete(k) }
  else if (method === 'Page.windowOpen') { winOpens.push({ tab: src.tabId, url: p.url, at: Date.now() }); if (winOpens.length > 10) winOpens.shift() }
  ovEvent(src.tabId, a, method, p)
  if (method === 'Runtime.consoleAPICalled') {
    keep(a.console, { at: Date.now(), type: p.type, text: (p.args || []).map((x) => x.value ?? x.description ?? '').join(' ').slice(0, 500) }, 200)
  } else if (method === 'Runtime.exceptionThrown') {
    const d = p.exceptionDetails || {}
    keep(a.console, { at: Date.now(), type: 'exception', text: ((d.exception && d.exception.description) || d.text || '').slice(0, 800) }, 200)
  } else if (method === 'Log.entryAdded') {
    keep(a.console, { at: Date.now(), type: p.entry.level, text: (p.entry.text || '').slice(0, 500), url: p.entry.url }, 200)
  } else if (method === 'Network.requestWillBeSent') {
    if (p.type === 'Document' && p.requestId === p.loaderId) { // navegação do quadro principal para outro domínio: a lista recomeça
      let h = ''; try { h = new URL(p.request.url).host } catch (e) { /* url estranha */ }
      if (h && a.host && h !== a.host) a.network.clear()
      if (h) a.host = h
    }
    a.network.set(p.requestId, { method: p.request.method, url: p.request.url.slice(0, 300), type: p.type, at: Date.now() })
    if (a.network.size > 300) a.network.delete(a.network.keys().next().value)
  } else if (method === 'Network.responseReceived') {
    const r = a.network.get(p.requestId); if (r) { r.status = p.response.status; r.mime = p.response.mimeType }
  } else if (method === 'Network.loadingFailed') {
    const r = a.network.get(p.requestId); if (r) r.failed = p.errorText
  } else if (method === 'Network.loadingFinished') {
    const r = a.network.get(p.requestId); if (r) r.bytes = p.encodedDataLength
  } else if (method === 'Input.dragIntercepted') {
    a.drag = p.data
  } else if (method === 'Page.javascriptDialogOpening') { // alert/confirm travam a aba: fecha na hora; confirm e prompt são cancelados (nada destrutivo passa sozinho)
    const accept = p.type === 'alert' || p.type === 'beforeunload'
    chrome.debugger.sendCommand({ tabId: src.tabId }, 'Page.handleJavaScriptDialog', { accept }).catch(() => {})
    keep(a.dialogs || (a.dialogs = []), { type: p.type, message: String(p.message || '').slice(0, 300), closed: accept ? 'ok' : 'cancelado' }, 10)
  } else if (method === 'Page.downloadWillBegin') { // quem decide é o onDeterminingFilename, que casa pela url
    const rec = { file: String(p.suggestedFilename || '').slice(0, 200), url: String(p.url || '').slice(0, 300), state: a.dlAllow ? 'baixando' : 'bloqueado', id: null }
    keep(a.downloads || (a.downloads = []), rec, 10)
    dlPending.push({ url: p.url, at: Date.now(), allow: !!a.dlAllow, rec }); if (dlPending.length > 20) dlPending.shift()
  }
})

// download que nasce numa aba do Jarbas: segurado antes de gravar; sem download:true é cancelado e some da lista do Chrome
const dlPending = []
chrome.downloads.onDeterminingFilename.addListener((item, suggest) => {
  if (!attached.size) return // nenhuma aba do Jarbas: download seu, nada muda
  ;(async () => {
    let p = null
    for (let i = 0; i < 20 && !p; i++) { // o evento da aba pode chegar depois deste
      const k = dlPending.findIndex((x) => (x.url === item.url || x.url === item.finalUrl) && Date.now() - x.at < 10000)
      if (k >= 0) p = dlPending.splice(k, 1)[0]; else await sleep(50)
    }
    if (!p) return suggest()
    p.rec.id = item.id
    if (p.allow) return suggest({ filename: 'Jarbas/' + String(item.filename || 'download').split(/[\\/]/).pop(), conflictAction: 'uniquify' })
    await chrome.downloads.cancel(item.id).catch(() => {})
    await chrome.downloads.erase({ id: item.id }).catch(() => {})
  })()
  return true
})

async function attach(tabId, { quiet = false } = {}) { // quiet: só ler (console, rede), sem a borda do Jarbas na página
  let a = attached.get(tabId)
  if (!a) {
    try { await chrome.debugger.attach({ tabId }, '1.3') } catch (e) { // o Chrome reiniciou a extensão e o depurador dela ficou preso na aba: solta e liga de novo
      if (!/already attached/i.test(String(e && e.message))) throw e
      await chrome.debugger.detach({ tabId }).catch(() => {})
      await chrome.debugger.attach({ tabId }, '1.3')
    }
    a = { at: Date.now(), console: [], network: new Map(), drag: null, ov: null }
    attached.set(tabId, a)
    const t = { tabId }
    for (const d of ['Runtime.enable', 'Log.enable', 'Network.enable', 'Page.enable', 'Performance.enable']) await chrome.debugger.sendCommand(t, d).catch(() => {})
    await chrome.debugger.sendCommand(t, 'Emulation.setFocusEmulationEnabled', { enabled: true }).catch(() => {})
    await chrome.debugger.sendCommand(t, 'Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true }).catch(() => {}) // iframe de outro site
  }
  a.at = Date.now()
  if (!quiet) await ovTouch(tabId, a)
  return a
}
async function detachIdle() {
  for (const [tabId, a] of attached) if (Date.now() - a.at > IDLE_MS) await ovRemove(tabId, a), await chrome.debugger.detach({ tabId }).catch(() => {}), attached.delete(tabId)
}

const cmd = (tabId, m, p) => chrome.debugger.sendCommand({ tabId }, m, p)
async function ev(tabId, expression, awaitPromise = false, extra = {}) {
  const r = await cmd(tabId, 'Runtime.evaluate', { expression, returnByValue: true, awaitPromise, ...extra })
  if (r.exceptionDetails) {
    const msg = (r.exceptionDetails.exception || {}).description || r.exceptionDetails.text || 'erro no script'
    throw new Error((webSeen.has(Number(tabId)) ? scrub(msg) : msg).slice(0, 300))
  }
  return r.result.value
}
// roda uma função da extensão dentro da página (ela não pode usar nada de fora); recebe (args, sens)
const inPage = (fn, args = {}) => `(${fn})(${JSON.stringify(args)}, ${pgSens})`
// modificadores do CDP: alt=1, ctrl=2, meta/cmd=4, shift=8
const MODS = { cmd: 4, meta: 4, command: 4, win: 4, windows: 4, ctrl: 2, control: 2, alt: 1, option: 1, shift: 8 }
function parseMods(s) {
  let m = 0
  for (const p of String(s || '').toLowerCase().split(/[+,\s]+/).filter(Boolean)) { if (!MODS[p]) throw new Refused(`modificador desconhecido: ${p}`); m |= MODS[p] }
  return m
}
async function clickAt(tabId, [x, y], { button = 'left', clicks = 1, mods = 0 } = {}) {
  const buttons = { left: 1, right: 2, middle: 4 }[button]
  await cmd(tabId, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none', buttons: 0, modifiers: mods })
  for (let i = 1; i <= clicks; i++) {
    await cmd(tabId, 'Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button, buttons, clickCount: i, modifiers: mods })
    await cmd(tabId, 'Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button, buttons: 0, clickCount: i, modifiers: mods })
  }
}
function keyOf(ch) { // code e keyCode de um caractere (layout US; acento e símbolo vão só com key e text)
  if (/^[a-z]$/i.test(ch)) return { code: 'Key' + ch.toUpperCase(), windowsVirtualKeyCode: ch.toUpperCase().charCodeAt(0) }
  if (/^[0-9]$/.test(ch)) return { code: 'Digit' + ch, windowsVirtualKeyCode: ch.charCodeAt(0) }
  if (ch === ' ') return { code: 'Space', windowsVirtualKeyCode: 32 }
  return {}
}
async function typeText(tabId, text) { // tecla a tecla: keydown, keypress, input e keyup em cada caractere
  const chars = [...String(text || '').slice(0, 5000)]
  // o Chrome mantém a ordem dos comandos: manda as teclas em lotes sem esperar cada uma (aba em segundo plano responde devagar);
  // ~12 lotes por texto, então ainda dá para ver digitando
  const lot = Math.max(4, Math.ceil(chars.length / 12))
  let pending = []
  for (const ch of chars) {
    if (ch === '\r') continue
    if (ch === '\n' || ch === '\t') { await Promise.all(pending); pending = []; await key(tabId, ch === '\n' ? 'Enter' : 'Tab'); continue }
    const k = keyOf(ch)
    pending.push(cmd(tabId, 'Input.dispatchKeyEvent', { type: 'keyDown', key: ch, text: ch, unmodifiedText: ch, ...k }),
      cmd(tabId, 'Input.dispatchKeyEvent', { type: 'keyUp', key: ch, ...k }))
    if (pending.length >= lot * 2) { await Promise.all(pending); pending = [] }
  }
  await Promise.all(pending)
  return chars.length
}
const KEYS = { Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Home: 36, End: 35, PageUp: 33, PageDown: 34, Space: 32 }
async function key(tabId, k) {
  const code = KEYS[k]
  if (!code) throw new Refused(`tecla desconhecida: ${k}`)
  for (const type of ['rawKeyDown', 'keyUp']) await cmd(tabId, 'Input.dispatchKeyEvent', { type, key: k === 'Space' ? ' ' : k, code: k, windowsVirtualKeyCode: code })
  if (k === 'Enter') await cmd(tabId, 'Input.dispatchKeyEvent', { type: 'char', text: '\r' })
}
async function loaded(tabId) {
  for (let i = 0; i < 80; i++) { if ((await chrome.tabs.get(tabId)).status === 'complete') return; await sleep(250) }
}

// ---- abas do grupo "Jarbas" ----
async function groupId(windowId) {
  const [g] = await chrome.tabGroups.query({ title: GROUP, windowId })
  return g ? g.id : null
}
async function jarbasTabs() {
  const out = []
  for (const g of await chrome.tabGroups.query({ title: GROUP })) out.push(...await chrome.tabs.query({ groupId: g.id }))
  return out
}
async function ownTab(tabId) {
  const t = await chrome.tabs.get(Number(tabId)).catch(() => null)
  if (!t || !(await jarbasTabs()).some((x) => x.id === t.id)) throw new Refused('essa aba não é do Jarbas (use browser_open)')
  const c = ctxOf(t.id)
  if (!allowed(t.url || t.pendingUrl, c)) throw new Refused(c.web ? 'a aba saiu dos sites permitidos (chrome://, file://, Web Store)' : 'a aba saiu das telas locais')
  needScrub(t.id, t.url || t.pendingUrl)
  return t
}
// espera carregar e confere o destino final (redirect); se não for permitido, volta para about:blank
async function settle(tab) {
  await sleep(300); await loaded(tab)
  const t = await chrome.tabs.get(tab)
  const url = t.url || t.pendingUrl || ''
  if (!allowed(url, ctxOf(tab))) {
    await chrome.tabs.update(tab, { url: 'about:blank' }).catch(() => {})
    let proto = ''; try { proto = new URL(url).protocol } catch (e) { /* url inválida */ }
    throw new Refused(`o destino final não é permitido (${proto || 'url inválida'}); a aba voltou para about:blank`)
  }
  needScrub(t.id, url)
  return t
}
async function go(tab, url) {
  const r = await cmd(tab, 'Page.navigate', { url })
  if (r.errorText) throw new Error(`não carregou: ${r.errorText}`)
  return settle(tab)
}
let groupQ = Promise.resolve() // um por vez: duas abas abertas juntas não criam dois grupos
async function open(url, c) {
  const target = url ? withScheme(url) : 'about:blank'
  if (!allowed(target, c)) throw new Refused(NOT_ALLOWED(c))
  const win = (await chrome.windows.getLastFocused({ windowTypes: ['normal'] }).catch(() => null)) || (await chrome.windows.create({ focused: false }))
  const tab = await chrome.tabs.create({ url: 'about:blank', active: false, windowId: win.id })
  tabCtx.set(tab.id, c)
  try {
    await (groupQ = groupQ.catch(() => {}).then(async () => {
      const gid = await groupId(win.id)
      const g = await chrome.tabs.group(gid ? { groupId: gid, tabIds: [tab.id] } : { tabIds: [tab.id], createProperties: { windowId: win.id } })
      if (!gid) await chrome.tabGroups.update(g, { title: GROUP, color: 'orange', collapsed: true })
    }))
    await loaded(tab.id)
    await attach(tab.id) // antes do navigate: console e rede pegam desde o início
    if (target !== 'about:blank') await go(tab.id, target)
  } catch (e) { await chrome.tabs.remove(tab.id).catch(() => {}); throw e }
  return tab.id
}
// aba aberta por clique (target=_blank, window.open) numa aba do Jarbas entra no grupo só se a url passar no guard;
// o resto (aba nova, chrome://newtab, destino proibido) não é adotado e, se o Chrome já a pôs no grupo, sai dele
// quem abriu cada uma fica guardado aqui: em target=_blank o Chrome diz que foi a aba da frente (que pode ser sua), então vale o
// Page.windowOpen da aba do Jarbas; é por isso que o popup é da sessão da mãe
const winOpens = []
function openedBy(t) {
  const url = t.pendingUrl || t.url || ''
  const k = winOpens.findIndex((w) => Date.now() - w.at < 3000 && (!url || w.url === url))
  return k < 0 ? null : winOpens.splice(k, 1)[0]
}
const mothers = async () => (await chrome.storage.session.get('mothers').catch(() => ({}))).mothers || {}
let motherQ = Promise.resolve()
const setMother = (id, by) => (motherQ = motherQ.then(async () => { const m = await mothers(); if (by == null) delete m[id]; else m[id] = by; await chrome.storage.session.set({ mothers: m }) }).catch(() => {}))
chrome.tabs.onRemoved.addListener((id) => setMother(id, null))
chrome.tabs.onCreated.addListener(async (t) => {
  try {
    const w = openedBy(t)
    if (!w && t.openerTabId == null) return
    const own = await jarbasTabs()
    const op = own.find((x) => x.id === (w ? w.tab : t.openerTabId))
    if (!op) return
    setMother(t.id, op.id)
    const url = t.pendingUrl || t.url || (w && w.url) || ''
    if (url && isWeb(url)) { await chrome.tabs.group({ groupId: op.groupId, tabIds: [t.id] }); return }
    const now = await chrome.tabs.get(t.id)
    if (now.groupId >= 0 && now.groupId === op.groupId) await chrome.tabs.ungroup(t.id)
  } catch (e) { /* aba já fechou */ }
})

// ---- o que o Jarbas mostra na aba: borda, cursor, anel, rótulo e pílula "Parar" ----
// Tudo vive num mundo isolado do depurador (a página não alcança as funções) e num host de shadow root fechado.
// Só opacidade e transform são animados; estilo por adoptedStyleSheets e DOM por createElement (CSP rígida não bloqueia).
const OV_WORLD = 'jarbas-overlay'
const OV_FADE_MS = 20000, OV_GONE_MS = 30000 // borda some em ~20 s sem ação; sem sinal por 30 s o overlay se remove sozinho
function ovMain() { // roda no mundo isolado da aba; devolve o controlador (uma vez por documento)
  if (globalThis.__jo) return globalThis.__jo
  if (window.parent !== window) return null // só o quadro principal
  const st = { host: null, w: null, bd: null, bp: null, cu: null, lb: null, pl: null, stop: null, x: null, y: null, active: false, faded: false, force: false, shot: false, busy: false, plain: false, pulse: null, t: {} }
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches
  const hid = () => document.hidden && !st.force
  const mkEl = (tag, cls, ns) => { const e = ns ? document.createElementNS(ns, tag) : document.createElement(tag); if (cls) e.setAttribute('class', cls); return e }
  const CSS = ':host{all:initial;display:contents}'
    + '.w{display:contents}'
    + '.bd,.pl,.cu,.rg,.tr{position:fixed;pointer-events:none;z-index:2147483647}'
    + '.bd{inset:0;opacity:0;transition:opacity .3s ease}'
    + '.bp{position:absolute;inset:0;box-shadow:inset 0 0 15px rgba(255,89,0,.55),inset 0 0 25px rgba(255,89,0,.35),inset 0 0 35px rgba(255,89,0,.22)}'
    + '.cu{left:0;top:0;transform-origin:0 0;opacity:0;transition:opacity .25s ease;will-change:transform}'
    + '.ci{display:block;margin:-4px 0 0 -4px;filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))}' // ponta da seta no ponto exato
    + '.tr{left:0;top:0;width:8px;height:8px;margin:-4px 0 0 -4px;border-radius:50%;background:#ff5900;box-shadow:0 0 0 1.5px #fff;opacity:0}'
    + '.lb{position:absolute;left:18px;top:20px;padding:7px 11px;border-radius:999px;background:#ff5900;color:#fff;font:700 13px/1 system-ui,sans-serif;white-space:nowrap;box-shadow:0 0 0 1.5px #fff,0 3px 10px rgba(0,0,0,.28);opacity:0;transition:opacity .25s ease}'
    + '.lb::after{content:attr(data-t)}'
    + '.lb.on{opacity:1}'
    + '.rg{left:0;top:0;width:56px;height:56px;margin:-28px 0 0 -28px;border-radius:50%;border:4px solid #ff5900;box-shadow:0 0 0 2px #fff,0 0 0 4px #1c1b1a;opacity:0}'
    + '.pl{left:50%;bottom:20px;transform:translateX(-50%);display:flex;align-items:center;gap:10px;padding:6px 6px 6px 14px;border-radius:999px;background:#1c1b1a;color:#fff;font:500 13px/1 system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.3);white-space:nowrap;opacity:0;transition:opacity .3s ease}'
    + '.pl i{display:block;width:8px;height:8px;border-radius:50%;background:#ff5900}'
    + '.st{pointer-events:none;cursor:pointer;border:0;margin:0;padding:7px 14px;border-radius:999px;background:#ff5900;color:#fff;font:600 13px/1 system-ui,sans-serif}'
    + '.pl span::after,.st::after{content:attr(data-t)}'
    + '.on .st{pointer-events:auto}'
    + '.busy .st,.shot .st{pointer-events:none!important}'
    + '.shot .bd,.shot .pl{transition:none!important;opacity:0!important}'
  function build() {
    if (st.host && st.host.isConnected) return
    const host = mkEl('div')
    host.setAttribute('data-jarbas-overlay', '')
    host.style.setProperty('all', 'initial', 'important'); host.style.setProperty('display', 'contents', 'important')
    const root = host.attachShadow({ mode: 'closed' })
    const sheet = new CSSStyleSheet(); sheet.replaceSync(CSS); root.adoptedStyleSheets = [sheet]
    const w = mkEl('div', 'w'); root.appendChild(w)
    st.bd = mkEl('div', 'bd'); st.bp = mkEl('div', 'bp'); st.bd.appendChild(st.bp)
    st.cu = mkEl('div', 'cu')
    const NS = 'http://www.w3.org/2000/svg'
    const svg = mkEl('svg', 'ci', NS); svg.setAttribute('width', '26'); svg.setAttribute('height', '26'); svg.setAttribute('viewBox', '0 0 24 24')
    const path = mkEl('path', '', NS) // seta de localização (estilo iPhone) laranja com borda branca, ponta no canto de cima à esquerda
    path.setAttribute('d', 'M4.2 3.1 L20.4 9.6 Q21.9 10.3 20.4 11.1 L13.4 13.4 L11.1 20.4 Q10.3 21.9 9.6 20.4 L3.1 4.2 Q2.7 2.7 4.2 3.1 Z')
    path.setAttribute('fill', '#ff5900'); path.setAttribute('stroke', '#fff'); path.setAttribute('stroke-width', '2'); path.setAttribute('stroke-linejoin', 'round')
    svg.appendChild(path); st.cu.appendChild(svg)
    st.lb = mkEl('span', 'lb'); st.lb.setAttribute('data-t', 'Jarbas'); st.cu.appendChild(st.lb)
    st.pl = mkEl('div', 'pl')
    const txt = mkEl('span'); txt.setAttribute('data-t', OV_T.using) // texto por attr(): window.find da página não o acha
    st.stop = mkEl('button', 'st'); st.stop.setAttribute('type', 'button'); st.stop.setAttribute('data-t', OV_T.stop); st.stop.setAttribute('aria-label', OV_T.stop)
    st.pl.append(mkEl('i'), txt, st.stop)
    st.trail = Array.from({ length: 8 }, () => mkEl('div', 'tr'))
    w.append(st.bd, ...st.trail, st.cu, st.pl)
    st.w = w; st.host = host
    document.documentElement.appendChild(host)
    document.addEventListener('visibilitychange', render)
  }
  // Parar: ouvinte de captura no window, registrado antes de qualquer script da página (corre primeiro) e decidido por coordenada,
  // então stopPropagation, cobertura por z-index/top layer ou pointer-events da página não o desligam.
  addEventListener('click', (e) => {
    if (!e.isTrusted || !st.host || !st.w || st.busy || st.shot || !st.w.classList.contains('on') || typeof globalThis.jarbasStop !== 'function') return
    const r = st.stop.getBoundingClientRect()
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) return
    e.stopImmediatePropagation(); e.preventDefault(); globalThis.jarbasStop('stop')
  }, true)
  const jsClicks = [] // el.click() de um browser_eval: o cursor vai até lá depois
  addEventListener('click', (e) => {
    const t = e.target
    if (e.isTrusted || !t || !t.getBoundingClientRect) return
    const r = t.getBoundingClientRect()
    if (!r.width && !r.height) return
    jsClicks.push([Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]); if (jsClicks.length > 5) jsClicks.shift()
  }, true)
  new MutationObserver(() => { // a página removeu o host ou pôs algo depois dele: recoloca no fim
    if (!st.host) return
    if (!st.host.isConnected || document.documentElement.lastElementChild !== st.host) document.documentElement.appendChild(st.host)
  }).observe(document, { childList: true, subtree: false })
  // a aba na barra do Chrome: ícone do Jarbas e "Jarbas · " antes do título, também com a aba em segundo plano. A página não é
  // dona disso, então o que ela tinha volta igual: o texto do <title> é editado no lugar e os ícones dela só ficam desligados.
  const ICON = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="8" fill="#ff5900"/><path d="M4.6 4.2 12 7.1 8.8 8.5 7.4 11.8Z" fill="#fff" stroke="#fff" stroke-width=".8" stroke-linejoin="round"/></svg>')
  const mk = { on: false, obs: null, link: null, made: null, n: 0 }
  const clean = (s) => s.split(OV_T.mark).join('')
  function titleText(create) {
    let el = document.head.querySelector('title')
    if (!el) { if (!create) return null; el = mk.made = mkEl('title'); document.head.appendChild(el) }
    if (!el.firstChild) { if (!create) return null; el.appendChild(document.createTextNode('')) }
    return el.firstChild
  }
  function paint() {
    if (!mk.on || !document.head || mk.n > 60) return // página que briga pelo título ou pelo ícone: ela ganha
    const tx = titleText(true), want = (st.plain ? '' : OV_T.mark) + clean(tx.data)
    if (tx.data !== want) { mk.n++; tx.data = want }
    for (const l of document.head.querySelectorAll('link[rel~="icon" i]')) {
      if (l === mk.link) continue
      mk.n++; l.setAttribute('data-jarbas-rel', l.getAttribute('rel')); l.setAttribute('rel', 'jarbas-off')
    }
    if (!mk.link) { mk.link = mkEl('link'); mk.link.setAttribute('rel', 'icon'); mk.link.setAttribute('type', 'image/svg+xml'); mk.link.setAttribute('href', ICON) }
    if (!mk.link.isConnected) { mk.n++; document.head.appendChild(mk.link) }
    if (mk.obs) mk.obs.takeRecords()
  }
  function markStart() {
    if (!mk.on || mk.obs || !document.head) return
    mk.obs = new MutationObserver(paint)
    mk.obs.observe(document.head, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['rel'] })
    paint()
  }
  function mark(on) {
    if (on === mk.on) return
    mk.on = on; mk.n = 0
    if (on) { // antes de a página ler o próprio <title>, criar um aqui tomaria o lugar dele
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', markStart, { once: true }); else markStart()
      return
    }
    if (mk.obs) mk.obs.disconnect()
    mk.obs = null
    if (!document.head) return
    const tx = titleText(false)
    if (tx && tx.data !== clean(tx.data)) tx.data = clean(tx.data)
    if (mk.made && !mk.made.textContent) mk.made.remove()
    // o Chrome relê os ícones quando um muda, não quando um sai: o nosso sai antes; sem nenhum da página, ele passa pelo /favicon.ico (ou vazio)
    const old = document.querySelectorAll('link[data-jarbas-rel]')
    if (mk.link && !old.length) {
      const l = mk.link, im = new Image()
      const put = (href) => { l.removeAttribute('type'); l.setAttribute('href', href); setTimeout(() => l.remove(), 1000) }
      im.onload = () => put('/favicon.ico')
      im.onerror = () => put('data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg"/>')) // página sem ícone nenhum: vazio
      im.src = '/favicon.ico'
    } else if (mk.link) mk.link.remove()
    for (const l of old) { l.setAttribute('rel', l.getAttribute('data-jarbas-rel')); l.removeAttribute('data-jarbas-rel') }
    mk.link = mk.made = null
  }
  function render() {
    mark(st.active && !st.faded)
    if (!st.host) return
    const show = st.active && !st.faded && !hid()
    st.bd.style.opacity = show ? '1' : '0'
    st.pl.style.opacity = show ? '1' : '0'
    st.cu.style.opacity = show && st.x != null ? '1' : '0'
    st.w.classList.toggle('on', show)
    st.w.classList.toggle('busy', st.busy)
    st.w.classList.toggle('shot', st.shot)
    if (show && !reduced()) {
      if (!st.pulse) st.pulse = st.bp.animate([{ opacity: 0.6 }, { opacity: 1 }], { duration: 1000, direction: 'alternate', iterations: Infinity, easing: 'ease-in-out' })
      if (st.pulse.playState !== 'running') st.pulse.play()
    } else if (st.pulse) st.pulse.pause()
  }
  function dispose() {
    for (const k of Object.keys(st.t)) clearTimeout(st.t[k])
    if (st.pulse) st.pulse.cancel()
    if (st.host) st.host.remove()
    document.removeEventListener('visibilitychange', render)
    mark(false)
    Object.assign(st, { host: null, w: null, pulse: null, x: null, y: null, active: false, faded: false, busy: false, shot: false, t: {} })
  }
  function wake(c) { // qualquer sinal do Jarbas: mostra e rearma o heartbeat
    build()
    if (c && c.force !== undefined) st.force = !!c.force
    st.active = true; st.faded = false
    clearTimeout(st.t.fade); clearTimeout(st.t.gone)
    st.t.fade = setTimeout(() => { st.faded = true; render() }, OV_FADE_MS)
    st.t.gone = setTimeout(dispose, OV_GONE_MS)
  }
  function place(x, y) { st.x = x; st.y = y; st.cu.style.transform = 'translate(' + x + 'px,' + y + 'px)' }
  function glide(x, y) { // desliza em curva do ponto anterior; devolve a duração
    const from = st.x == null ? { x: Math.max(0, x - 120), y: y + 90 } : { x: st.x, y: st.y }
    const dx = x - from.x, dy = y - from.y, dist = Math.hypot(dx, dy)
    const ms = dist < 2 ? 0 : Math.round(Math.min(900, Math.max(350, 300 + 120 * Math.log2(1 + dist / 40)))) // devagar o bastante para ver o caminho
    place(x, y)
    st.cu.classList.remove('rest')
    clearTimeout(st.t.rest); st.t.rest = setTimeout(() => st.cu && st.cu.classList.add('rest'), ms + 150)
    if (!ms || reduced() || hid()) return 0
    const ux = dx / dist, uy = dy / dist
    const arc = Math.min(30, dist * 0.12) * (dx >= 0 ? 1 : -1), over = Math.min(4, dist * 0.02), lean = 9 * Math.min(1, dist / 600) * (dx >= 0 ? 1 : -1)
    const keys = []
    for (let i = 0; i <= 14; i++) {
      const t = i / 14, bend = arc * Math.sin(Math.PI * t), k = t > 0.7 ? Math.sin(Math.PI * (t - 0.7) / 0.3) * over : 0
      keys.push({ offset: t, transform: 'translate(' + (from.x + dx * t - uy * bend + ux * k) + 'px,' + (from.y + dy * t + ux * bend + uy * k) + 'px) rotate(' + (lean * Math.sin(Math.PI * t)) + 'deg)' })
    }
    st.cu.animate(keys, { duration: ms, easing: 'cubic-bezier(.3,.1,.2,1)' })
    const path = keys.map((k) => ({ offset: k.offset, transform: k.transform.replace(/ rotate\([^)]*\)/, '') }))
    ;(st.trail || []).forEach((d, i) => {
      const peak = 0.55 * (1 - i / st.trail.length)
      d.animate(path.map((k) => ({ ...k, opacity: peak * Math.sin(Math.PI * k.offset) })), { duration: ms, delay: 25 * (i + 1), easing: 'cubic-bezier(.3,.1,.2,1)' })
    })
    return ms
  }
  function ring() {
    if (st.x == null || hid() || !st.host) return
    const r = mkEl('div', 'rg'); r.style.left = st.x + 'px'; r.style.top = st.y + 'px'; st.w.appendChild(r)
    const done = () => r.remove()
    const a = r.animate(reduced() ? [{ opacity: 0.9 }, { opacity: 0 }] : [{ transform: 'scale(.22)', opacity: 0.9 }, { transform: 'scale(1)', opacity: 0 }], { duration: 650, easing: 'ease-out' })
    a.onfinish = done; setTimeout(done, 900)
  }
  function tag(text, ms) { // rótulo junto ao cursor: some 1 s depois da ação
    st.lb.setAttribute('data-t', String(text || 'Jarbas').slice(0, 80)); st.lb.classList.add('on')
    clearTimeout(st.t.lb); st.t.lb = setTimeout(() => st.lb && st.lb.classList.remove('on'), 1000 + ms)
  }
  function state() {
    const h = !!(st.host && st.host.isConnected), show = h && st.active && !st.faded && !hid()
    let stopRect = null, hitHost = null
    if (h) {
      const r = st.stop.getBoundingClientRect()
      stopRect = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) }
      hitHost = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === st.host
    }
    return {
      host: h, hosts: document.querySelectorAll('[data-jarbas-overlay]').length, hidden: document.hidden, force: st.force, visible: show,
      border: show && !st.shot, pill: show && !st.shot, pulsing: !!st.pulse && st.pulse.playState === 'running',
      cursor: h && st.x != null ? { x: st.x, y: st.y, visible: show } : null,
      label: h && st.lb.classList.contains('on') ? st.lb.getAttribute('data-t') : '',
      pillText: h ? st.pl.textContent : '', stopRect, hitHost, busy: st.busy, shot: st.shot, faded: st.faded, reduced: reduced(), marked: mk.on && !!mk.link && mk.link.isConnected
    }
  }
  const api = {
    cmd(c) {
      switch (c.a) {
        case 'show': wake(c); if (c.x != null && st.x == null) place(c.x, c.y); render(); return { ok: true }
        case 'move': {
          wake(c); if (c.busy) st.busy = true
          if (st.x == null && c.from) { st.x = c.from.x; st.y = c.from.y } // página nova: sai de onde o cursor estava
          const ms = glide(c.x, c.y); render()
          if (!hid()) { tag(c.label, ms); if (c.ring) setTimeout(ring, ms) }
          return { ms, hidden: hid() }
        }
        case 'ring': ring(); return { ok: true }
        case 'idle': st.busy = false; render(); return { ok: true }
        case 'shot': st.shot = !!c.on; render(); return { ok: true }
        case 'force': st.force = !!c.on; render(); return { ok: true }
        case 'hide': st.active = false; render(); clearTimeout(st.t.gone); st.t.gone = setTimeout(dispose, 320); return { ok: true }
        case 'state': return state()
        case 'clicks': return jsClicks.splice(0)
        case 'plain': st.plain = !!c.on; paint(); return { ok: true } // durante um script da página, document.title é o dela
      }
      return null
    }
  }
  globalThis.__jo = api
  return api
}
const OV_TEXT = JSON.stringify({ using: t('Jarbas is using this tab'), stop: t('Stop'), mark: MARK }) // o overlay roda na página: os textos entram no código
const OV_SRC = `(${ovMain.toString().replace(/\bOV_T\b/g, () => OV_TEXT).replace(/OV_FADE_MS/g, OV_FADE_MS).replace(/OV_GONE_MS/g, OV_GONE_MS)})()`
async function ovPrep(tabId, a) { // script de novo documento + mundo isolado do quadro principal
  const ov = a.ov || (a.ov = { ctx: null, ready: null, script: null, frame: null, last: 0, shown: false, x: null, y: null, force: false })
  if (!ov.ready) {
    ov.ready = (async () => {
      await cmd(tabId, 'Runtime.addBinding', { name: 'jarbasStop', executionContextName: OV_WORLD }).catch(() => {}) // sem isso só o botão Parar fica mudo
      const r = await cmd(tabId, 'Page.addScriptToEvaluateOnNewDocument', { source: OV_SRC, worldName: OV_WORLD })
      ov.script = r.identifier
    })().catch((e) => { ov.ready = null; throw e })
  }
  await ov.ready
  if (!ov.ctx) {
    ov.frame = (await cmd(tabId, 'Page.getFrameTree')).frameTree.frame.id
    ov.ctx = (await cmd(tabId, 'Page.createIsolatedWorld', { frameId: ov.frame, worldName: OV_WORLD })).executionContextId
  }
}
async function ovCmd(tabId, a, c, create = true) { // nunca lança: o overlay não derruba a ação
  const ov = a.ov
  if (!ov || (!create && !ov.ctx)) return null
  const body = ov.force ? { ...c, force: true } : c
  for (let i = 0; i < 2; i++) {
    try {
      if (!ov.ctx) await ovPrep(tabId, a)
      const r = await cmd(tabId, 'Runtime.evaluate', { expression: `(globalThis.__jo || ${OV_SRC}).cmd(${JSON.stringify(body)})`, contextId: ov.ctx, returnByValue: true })
      return r.exceptionDetails ? null : r.result.value
    } catch (e) { ov.ctx = null; if (!create) return null }
  }
  return null
}
const within = (p, ms) => Promise.race([p.catch(() => null), sleep(ms).then(() => null)])
async function ovTouch(tabId, a) { // toda ação do Jarbas na aba: mostra a borda e rearma o heartbeat
  try {
    if (!a.ov) a.ov = { ctx: null, ready: null, script: null, frame: null, last: 0, shown: false, x: null, y: null, force: false }
    a.ov.last = Date.now(); a.ov.shown = true
    await within(ovCmd(tabId, a, { a: 'show' }), 400)
  } catch (e) { /* overlay é enfeite */ }
}
async function ovMove(tab, x, y, { ring = false, wait = true } = {}) { // cursor até o ponto, com o mouse de verdade junto (até 1 s)
  const a = attached.get(Number(tab))
  if (!a) return
  const from = a.mouse || null, t0 = Date.now()
  let ms = 0
  if (a.ov) {
    a.ov.x = x; a.ov.y = y; a.ov.last = Date.now()
    const r = await within(ovCmd(tab, a, { a: 'move', x, y, from, ring, busy: true, label: ctxOf(tab).summary || undefined }), 400)
    ms = r && r.ms ? Math.min(r.ms, 1000) : 0
    ;(a.ov.trace || (a.ov.trace = [])).push({ at: Date.now(), x: Math.round(x), y: Math.round(y), ms, waitMs: Date.now() - t0, hidden: r ? !!r.hidden : null, semResposta: !r })
    if (a.ov.trace.length > 10) a.ov.trace.shift() // os últimos movimentos, para overlay_state (testes)
  }
  a.mouse = { x, y }
  if (!wait) return
  // mousemove de verdade pelo mesmo caminho (hover, menus que abrem no caminho), no ritmo do cursor desenhado
  const steps = from && ms ? Math.max(2, Math.round(ms / 30)) : 1
  for (let i = 1; i <= steps; i++) {
    const p = i / steps, e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2
    const px = steps > 1 ? from.x + (x - from.x) * e : x, py = steps > 1 ? from.y + (y - from.y) * e : y
    await cmd(tab, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x: px, y: py, button: 'none', buttons: 0 }).catch(() => {})
    if (a.ov && a.ov.film && steps > 3 && i % Math.max(1, Math.floor(steps / 8)) === 0 && a.ov.film.length < 12) { // teste: quadros do meio do caminho
      const sh = await cmd(tab, 'Page.captureScreenshot', { format: 'jpeg', quality: 50 }).catch(() => null)
      if (sh) a.ov.film.push(sh.data)
    }
    const due = t0 + (ms * i) / steps - Date.now()
    if (due > 0) await sleep(due)
  }
}
async function ovIdle(tab) { // acabou o input: o overlay volta ao hit test
  const a = attached.get(Number(tab))
  if (a && a.ov) await within(ovCmd(tab, a, { a: 'idle' }, false), 200)
}
async function ovShot(tab, on) { // borda e pílula com opacidade 0 durante o print; o cursor fica
  const a = attached.get(Number(tab))
  if (!a || !a.ov || !a.ov.shown) return
  await within(ovCmd(tab, a, { a: 'shot', on }, false), 300)
  if (on) await sleep(30)
}
async function ovRemove(tabId, a) { // close, detach, reload, Parar: some com fade e o próximo documento não o recria
  const ov = a.ov
  if (!ov) return
  ov.shown = false
  await within(ovCmd(tabId, a, { a: 'hide' }, false), 300)
  if (ov.script) await within(cmd(tabId, 'Page.removeScriptToEvaluateOnNewDocument', { identifier: ov.script }), 500) // página ocupada não responde
  ov.script = null; ov.ready = null
}
async function ovStop(tabId) { // botão Parar: sai do grupo Jarbas e solta o depurador (a regra 1 recusa as próximas ações)
  const a = attached.get(tabId)
  if (a) await ovRemove(tabId, a)
  await chrome.tabs.ungroup(tabId).catch(() => {})
  await chrome.debugger.detach({ tabId }).catch(() => {})
  attached.delete(tabId)
}
function ovEvent(tabId, a, method, p) {
  const ov = a.ov
  if (!ov) return
  if (method === 'Runtime.executionContextCreated') {
    const c = p.context
    if (c.name !== OV_WORLD || (c.auxData && ov.frame && c.auxData.frameId !== ov.frame)) return
    ov.ctx = c.id
    if (ov.shown && Date.now() - ov.last < OV_FADE_MS) ovCmd(tabId, a, { a: 'show', x: ov.x, y: ov.y }, false) // depois de navegar: volta sozinho
  } else if (method === 'Runtime.executionContextDestroyed') { if (ov.ctx === p.executionContextId) ov.ctx = null }
  else if (method === 'Runtime.executionContextsCleared') ov.ctx = null
  else if (method === 'Page.frameNavigated') { if (!p.frame.parentId) ov.frame = p.frame.id }
  else if (method === 'Runtime.bindingCalled') { if (p.name === 'jarbasStop' && ov.ctx !== null && p.executionContextId === ov.ctx) ovStop(tabId) }
}

// ---- scripts que rodam na página (recebem (args, sens)); nunca o valor de senha, cartão ou código ----
function pgSens(el) { // campo sensível: senha, cartão, código de uso único
  return !!el && (el.type === 'password' || /(^| )(cc-number|cc-csc|cc-exp[a-z-]*|current-password|new-password|one-time-code)( |$)/i.test((el.getAttribute && el.getAttribute('autocomplete')) || ''))
}
const SNAPSHOT = `(function () {
  const sens = ${pgSens};
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=switch],[role=option],[contenteditable=true],[onclick]';
  document.querySelectorAll('[data-jarbas-ref]').forEach((e) => e.removeAttribute('data-jarbas-ref'));
  const out = []; let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (!vis(el)) continue;
    const ref = 'e' + (++n); el.setAttribute('data-jarbas-ref', ref);
    const val = sens(el) ? (el.value ? '••••' : '') : (el.value || '');
    const name = (el.getAttribute('aria-label') || el.innerText || val || el.placeholder || el.title || el.name || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
    const kind = el.getAttribute('role') || el.tagName.toLowerCase() + (el.type && el.tagName !== 'BUTTON' ? ':' + el.type : '');
    out.push('[' + ref + '] ' + kind + ' "' + name + '"' + (el.disabled ? ' (desabilitado)' : '') + (el.checked ? ' (marcado)' : ''));
    if (n >= 300) break;
  }
  return JSON.stringify({ url: location.href, title: document.title, elements: out, text: (document.body ? document.body.innerText : '').slice(0, 6000) });
})()`
const refCenter = (ref, scroll = true) => `(function () {
  const sens = ${pgSens};
  const el = document.querySelector('[data-jarbas-ref="${String(ref).replace(/[^a-z0-9]/gi, '')}"]');
  if (!el) return null;
  ${scroll ? "el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });" : ''}
  const r = el.getBoundingClientRect();
  return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2, left: r.left, top: r.top, w: r.width, h: r.height, iw: innerWidth, ih: innerHeight, password: sens(el) });
})()`
const VITALS = `new Promise((done) => {
  const v = {}; const nav = performance.getEntriesByType('navigation')[0];
  if (nav) Object.assign(v, { ttfb_ms: Math.round(nav.responseStart), domContentLoaded_ms: Math.round(nav.domContentLoadedEventEnd), load_ms: Math.round(nav.loadEventEnd), transfer_kb: Math.round(nav.transferSize / 1024) });
  const fcp = performance.getEntriesByName('first-contentful-paint')[0]; if (fcp) v.fcp_ms = Math.round(fcp.startTime);
  v.resources = performance.getEntriesByType('resource').length;
  let cls = 0;
  try { new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) cls += e.value; }).observe({ type: 'layout-shift', buffered: true }); } catch (e) {}
  try { new PerformanceObserver((l) => { const e = l.getEntries().pop(); if (e) v.lcp_ms = Math.round(e.startTime); }).observe({ type: 'largest-contentful-paint', buffered: true }); } catch (e) {}
  setTimeout(() => { v.cls = Math.round(cls * 1000) / 1000; done(JSON.stringify(v)); }, 300);
})`

function pgActiveSens(o, sens) { // desce shadow DOM e iframes de mesma origem; iframe de outra origem focado conta como sensível fora do local
  let el = document.activeElement
  for (let i = 0; el && i < 20; i++) {
    if (el.shadowRoot && el.shadowRoot.activeElement) { el = el.shadowRoot.activeElement; continue }
    if (/^I?FRAME$/.test(el.tagName)) {
      let d = null
      try { d = el.contentDocument } catch (e) { /* outra origem */ }
      if (!d) return o.mark ? 'frame' : !!o.web
      el = d.activeElement; continue
    }
    break
  }
  return sens(el)
}
function pgAutofill() { // senha com valor ou autopreenchida (o valor só aparece ao JS depois de um gesto), também em iframe de mesma origem
  const docs = [document]
  for (let i = 0; i < docs.length && docs.length < 50; i++) {
    for (const f of docs[i].querySelectorAll('iframe,frame')) { try { if (f.contentDocument) docs.push(f.contentDocument) } catch (e) { /* outra origem */ } }
  }
  const auto = (el) => { for (const s of [':-webkit-autofill', ':autofill']) { try { if (el.matches(s)) return true } catch (e) { /* seletor sem suporte */ } } return false }
  return docs.some((d) => [...d.querySelectorAll('input[type=password]')].some((el) => !!el.value || auto(el)))
}
function pgScroll(o) { // rolagem do primeiro ancestral rolável sob o ponto; o alvo é guardado antes da roda, porque depois dela outro elemento pode estar sob o ponto
  if (!o.pre && window.__jarbasScroller && window.__jarbasScroller.isConnected) {
    const el = window.__jarbasScroller; window.__jarbasScroller = null
    return { scrollY: Math.round(window.scrollY), panel: { scrollTop: Math.round(el.scrollTop), scrollLeft: Math.round(el.scrollLeft) } }
  }
  const rolls = (el) => { const s = getComputedStyle(el); return (/(auto|scroll|overlay)/.test(s.overflowY) && el.scrollHeight > el.clientHeight) || (/(auto|scroll|overlay)/.test(s.overflowX) && el.scrollWidth > el.clientWidth) }
  let el = document.elementFromPoint(o.x, o.y)
  while (el && el !== document.documentElement && el !== document.body && !rolls(el)) el = el.parentElement
  if (!el || el === document.documentElement || el === document.body) el = document.scrollingElement || document.documentElement
  if (o.pre) { window.__jarbasScroller = el; return null }
  return { scrollY: Math.round(window.scrollY), panel: { scrollTop: Math.round(el.scrollTop), scrollLeft: Math.round(el.scrollLeft) } }
}
function pgRead(o, sens) { // árvore da página; refs iguais ao snapshot
  const SEL = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=switch],[role=option],[contenteditable=true],[onclick]'
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' }
  const root = o.ref ? document.querySelector('[data-jarbas-ref="' + String(o.ref).replace(/[^a-z0-9]/gi, '') + '"]') : document.body
  if (!root) return null
  let n = 0
  if (!o.ref) document.querySelectorAll('[data-jarbas-ref]').forEach((e) => e.removeAttribute('data-jarbas-ref'))
  else n = Math.max(0, ...[...document.querySelectorAll('[data-jarbas-ref]')].map((e) => parseInt(e.getAttribute('data-jarbas-ref').slice(1), 10) || 0))
  const refOf = (el) => { let r = el.getAttribute('data-jarbas-ref'); if (!r) { r = 'e' + (++n); el.setAttribute('data-jarbas-ref', r) } return r }
  const clean = (s) => String(s || '').replace(/\s+/g, ' ').trim()
  const val = (el) => (el.tagName === 'SELECT' ? (el.selectedOptions[0] ? el.selectedOptions[0].text : '') : sens(el) ? (el.value ? '••••' : '') : el.value || '')
  const nameOf = (el) => {
    const field = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)
    const label = el.labels && el.labels[0] ? el.labels[0].innerText : ''
    return clean(el.getAttribute('aria-label') || (field ? label : el.innerText) || (field ? '' : val(el)) || el.placeholder || el.title || el.name || el.alt || '').slice(0, 120)
  }
  const states = (el) => (el.disabled ? ' (desabilitado)' : '') + (el.checked || el.getAttribute('aria-checked') === 'true' ? ' (marcado)' : '') + (el.getAttribute('aria-selected') === 'true' || el.selected ? ' (selecionado)' : '') + (el.getAttribute('aria-expanded') === 'true' ? ' (expandido)' : '')
  const kindOf = (el) => el.getAttribute('role') || el.tagName.toLowerCase() + (el.type && el.tagName !== 'BUTTON' ? ':' + el.type : '')
  const line = (el) => {
    const isField = /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && !/^(checkbox|radio|button|submit|reset)$/.test(el.type || '')
    const v = isField ? clean(val(el)).slice(0, 120) : ''
    const nm = nameOf(el)
    return '[' + refOf(el) + '] ' + kindOf(el) + ' "' + nm + '"' + (v && v !== nm ? ' = "' + v + '"' : '') + states(el)
  }
  const lines = []
  let cut = false
  if (o.filter === 'all') {
    const SKIP = new Set(['script', 'style', 'noscript', 'template', 'svg', 'head', 'link', 'meta', 'canvas', 'iframe', 'option'])
    const ROLE = { a: 'link', h1: 'heading', h2: 'heading', h3: 'heading', h4: 'heading', h5: 'heading', h6: 'heading', nav: 'navigation', main: 'main', header: 'banner', footer: 'contentinfo', aside: 'complementary', ul: 'list', ol: 'list', li: 'listitem', img: 'img', form: 'form', table: 'table', tr: 'row', td: 'cell', th: 'columnheader', article: 'article', section: 'region', p: 'paragraph' }
    const STRUCT = new Set(['navigation', 'main', 'banner', 'contentinfo', 'complementary', 'form', 'article', 'list', 'table', 'region'])
    const walk = (el, lvl) => {
      if (lines.length >= 3000) { cut = true; return }
      const tag = el.tagName.toLowerCase()
      if (SKIP.has(tag) || el.hidden || el.getAttribute('aria-hidden') === 'true' || el.hasAttribute('data-jarbas-overlay')) return
      const s = getComputedStyle(el)
      if (s.display === 'none' || s.visibility === 'hidden') return
      const pad = '  '.repeat(lvl)
      if (el.matches(SEL) && vis(el)) { lines.push(pad + line(el)); return }
      const role = el.getAttribute('role') || ROLE[tag]
      const own = clean([...el.childNodes].filter((c) => c.nodeType === 3).map((c) => c.nodeValue).join(' ')).slice(0, 300)
      let emitted = false
      if (role && (STRUCT.has(role) || own || (role === 'img' && el.alt))) {
        lines.push(pad + role + (role === 'heading' ? '(' + tag + ')' : '') + (own || el.alt ? ' "' + (own || clean(el.alt)) + '"' : '')); emitted = true
      } else if (own) { lines.push(pad + 'text "' + own + '"'); emitted = true }
      if (tag === 'img' || (emitted && lvl + 1 >= o.depth)) return
      for (const c of el.children) walk(c, emitted ? lvl + 1 : lvl)
    }
    walk(root, 0)
  } else {
    const list = [...root.querySelectorAll(SEL)]
    if (root.matches(SEL)) list.unshift(root)
    for (const el of list) { if (!vis(el)) continue; if (lines.length >= 300) { cut = true; break }; lines.push(line(el)) }
  }
  window.__jarbasRefN = n
  let tree = lines.join('\n')
  const total = tree.length
  if (total > o.max) { const i = tree.lastIndexOf('\n', o.max); tree = tree.slice(0, i > 0 ? i : o.max); cut = true }
  return { url: location.href, title: document.title, tree, truncated: cut, total_chars: total }
}
function pgText(o) { // texto principal: article > main > bloco maior > body, sem menus nem rodapé
  const len = (el) => (el.innerText || '').length
  let root = null, kind = ''
  const arts = [...document.querySelectorAll('article')].sort((a, b) => len(b) - len(a))
  if (arts.length) { root = arts[0]; kind = 'article' }
  else if ((root = document.querySelector('main'))) kind = 'main'
  else if ((root = document.querySelector('[role=main]'))) kind = 'main'
  else {
    root = document.body
    for (;;) {
      const kids = [...root.children].filter((c) => /^(DIV|SECTION)$/.test(c.tagName)).sort((a, b) => len(b) - len(a))
      if (kids[0] && len(kids[0]) >= 200 && len(kids[0]) >= 0.6 * len(root)) root = kids[0]; else break
    }
    kind = root === document.body ? 'body' : 'block'
  }
  const strip = kind === 'body' || kind === 'block'
  const SKIP = new Set(['script', 'style', 'noscript', 'template', 'svg', 'canvas', 'iframe', 'input', 'textarea', 'select', 'option', 'head'])
  const STRIP = new Set(['nav', 'header', 'footer', 'aside'])
  const BLOCK = new Set(['p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'tr', 'section', 'article', 'ul', 'ol', 'table', 'blockquote', 'pre', 'figcaption', 'dt', 'dd', 'form', 'main', 'br', 'hr'])
  const out = []; let size = 0
  const walk = (el) => {
    if (size > o.max * 2 + 2000) return
    const tag = el.tagName.toLowerCase()
    if (SKIP.has(tag) || el.hidden || el.getAttribute('aria-hidden') === 'true' || el.hasAttribute('data-jarbas-overlay')) return
    const s = getComputedStyle(el)
    if (s.display === 'none' || s.visibility === 'hidden') return
    if (strip && (STRIP.has(tag) || /^(navigation|banner|contentinfo|complementary|search)$/.test(el.getAttribute('role') || ''))) return
    if (!strip && el !== root && (tag === 'nav' || tag === 'aside' || /^(navigation|complementary|search)$/.test(el.getAttribute('role') || ''))) return
    const blk = BLOCK.has(tag)
    if (blk) out.push('\n')
    for (const c of el.childNodes) {
      if (c.nodeType === 3) { const t = c.nodeValue.replace(/\s+/g, ' '); out.push(t); size += t.length } else if (c.nodeType === 1) walk(c)
    }
    if (blk) out.push('\n')
  }
  walk(root)
  let text = out.join('').split('\n').map((l) => l.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n')
  const cut = text.length > o.max
  if (cut) { const i = text.lastIndexOf('\n', o.max); text = text.slice(0, i > 0 ? i : o.max) }
  return { url: location.href, title: document.title, text, root: kind, truncated: cut || size > o.max * 2 + 2000 }
}
function pgForm(o, sens) { // preenche um campo pelo ref, com os eventos certos; nunca senha/cartão/código
  const refuse = (m) => ({ refused: m })
  const el = document.querySelector('[data-jarbas-ref="' + String(o.ref).replace(/[^a-z0-9]/gi, '') + '"]')
  if (!el) return refuse('ref ' + o.ref + ' não existe mais (leia a página de novo)')
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' })
  const tag = el.tagName.toLowerCase(), type = (el.type || '').toLowerCase()
  if (sens(el)) return refuse('o Jarbas não preenche campo de senha, cartão ou código')
  const editable = el.isContentEditable && !/^(input|textarea|select)$/.test(tag)
  if (!editable && !/^(input|textarea|select)$/.test(tag)) return refuse('elemento não é campo')
  if (type === 'file') return refuse('campo de arquivo: use browser_file_upload')
  if (type === 'hidden') return refuse('campo oculto')
  if (el.disabled || el.readOnly) return refuse('campo desabilitado ou somente leitura')
  const fire = (names) => { for (const n of names) el.dispatchEvent(new Event(n, { bubbles: true })) }
  const v = o.value
  if (editable) { el.focus(); getSelection().selectAllChildren(el); return { editable: true } }
  if (tag === 'select') {
    const s = String(v), opts = [...el.options]
    const low = s.toLowerCase()
    const hit = opts.find((x) => x.value === s) || opts.find((x) => x.text.trim() === s) || opts.find((x) => x.text.toLowerCase().includes(low))
    if (!hit) return refuse('opção não encontrada; primeiras: ' + opts.slice(0, 10).map((x) => x.value + '=' + x.text.trim()).join(' | '))
    el.selectedIndex = hit.index; fire(['input', 'change'])
    return { ref: o.ref, tag, type, value: { value: el.value, text: el.options[el.selectedIndex].text.trim() } }
  }
  if (type === 'checkbox' || type === 'radio') {
    const want = typeof v === 'string' ? !['false', '0', '', 'off', 'no', 'não'].includes(v.toLowerCase()) : !!v
    if (type === 'radio' && !want) return refuse('radio só aceita true (marque outro da mesma opção)')
    if (el.checked !== want) el.click()
    return { ref: o.ref, tag, type, value: el.checked }
  }
  const proto = tag === 'textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  const set = (x) => Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, x)
  const old = el.value, str = String(v)
  set(str)
  if (/^(number|date|time|datetime-local|month|week|range|color)$/.test(type) && el.value !== str) { set(old); return refuse('valor inválido para type=' + type) }
  fire(['input', 'change'])
  return { ref: o.ref, tag, type, value: el.value }
}

function pgFind(o, sens) { // busca local por texto, rótulo, papel e placeholder; devolve refs sem renumerar
  const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
  const words = (s) => norm(s).split(/[^a-z0-9]+/).filter(Boolean)
  const STOP = new Set('o a os as um uma uns umas de da do das dos em no na nos nas the of to for and in on para por com e ou que'.split(' '))
  const SYN = [['enviar', 'submit', 'send'], ['salvar', 'save'], ['entrar', 'login', 'sign', 'signin'], ['buscar', 'busca', 'pesquisar', 'pesquisa', 'search'], ['fechar', 'close'], ['cancelar', 'cancel']]
  const HINT = { botao: 'button', botoes: 'button', button: 'button', link: 'link', campo: 'input', input: 'input', busca: 'input', search: 'input', texto: 'input', field: 'input', select: 'select', lista: 'select', dropdown: 'select', combobox: 'select', checkbox: 'checkbox', aba: 'tab', tab: 'tab', titulo: 'heading', heading: 'heading', senha: 'password', password: 'password' }
  let q = norm(o.query).replace(/caixa\s+de\s+selecao/g, ' checkbox ')
  const toks = [], hints = new Set()
  for (const w of words(q)) {
    if (STOP.has(w)) continue
    if (HINT[w]) hints.add(HINT[w])
    if (!HINT[w] || SYN.some((g) => g.includes(w))) toks.push(w)
  }
  const variants = (t) => { const g = SYN.find((x) => x.includes(t)); return g || [t] }
  const phrase = toks.join(' ')
  const tokMatch = (st, v) => st === v || (v.length >= 4 && st.startsWith(v)) || (st.length >= 4 && v.startsWith(st))
  const SEL = 'a[href],button,input,select,textarea,summary,[role],[onclick],[contenteditable=true],h1,h2,h3,h4,h5,h6,label,img[alt],[title],[aria-label]'
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' }
  const clean = (s) => String(s || '').replace(/\s+/g, ' ').trim()
  const kindHit = (el) => {
    const tag = el.tagName.toLowerCase(), type = (el.type || '').toLowerCase(), role = el.getAttribute('role') || ''
    const h = new Set()
    if (tag === 'button' || role === 'button' || (tag === 'input' && /^(submit|button|reset|image)$/.test(type))) h.add('button')
    if ((tag === 'a' && el.hasAttribute('href')) || role === 'link') h.add('link')
    if (tag === 'input' && type === 'password') h.add('password')
    else if (tag === 'textarea' || (tag === 'input' && !/^(submit|button|reset|image|checkbox|radio|hidden|file)$/.test(type)) || role === 'textbox' || role === 'searchbox') h.add('input')
    if (tag === 'select' || role === 'combobox' || role === 'listbox') h.add('select')
    if ((tag === 'input' && type === 'checkbox') || role === 'checkbox') h.add('checkbox')
    if (role === 'tab') h.add('tab')
    if (/^h[1-6]$/.test(tag) || role === 'heading') h.add('heading')
    return h
  }
  const isField = (el) => /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)
  const val = (el) => (sens(el) ? '' : el.tagName === 'SELECT' ? (el.selectedOptions[0] ? el.selectedOptions[0].text : '') : el.value || '')
  const label = (el) => (el.labels ? [...el.labels].map((l) => l.innerText).join(' ') : '')
  const found = []
  let idx = 0
  for (const el of document.querySelectorAll(SEL)) {
    if (idx > 3000) break
    idx++
    if (el.type === 'hidden' || el.hasAttribute('data-jarbas-overlay')) continue
    const btnVal = el.tagName === 'INPUT' && /^(submit|button|reset)$/.test(el.type) ? el.value : ''
    const srcs = [isField(el) ? '' : el.innerText, el.getAttribute('aria-label'), el.placeholder, el.title, el.alt, el.name, el.id, btnVal, label(el)].map(norm).filter(Boolean)
    let text = 0
    if (toks.length) {
      let tokScore = 0
      const seen = new Set()
      for (const s of srcs) {
        if (phrase && s === phrase) text = Math.max(text, 5)
        else if (phrase && s.includes(phrase)) text = Math.max(text, 3)
        const sw = words(s)
        toks.forEach((t, i) => { if (!seen.has(i) && variants(t).some((v) => sw.some((x) => tokMatch(x, v)))) seen.add(i) })
      }
      tokScore = seen.size
      text += tokScore
      if (!text) continue
    }
    const kh = kindHit(el)
    let hint = 0
    if (kh.has('password') && !hints.has('password')) continue // senha só aparece quando pedida
    if (hints.size) { hint = [...hints].some((h) => kh.has(h)) ? 2 : 0; if (!toks.length && !hint) continue }
    const v = vis(el)
    const score = text + hint + (v ? 1 : 0) - (el.disabled ? 2 : 0)
    found.push({ el, score, v, idx })
  }
  found.sort((a, b) => b.score - a.score || b.v - a.v || a.idx - b.idx)
  let n = Math.max(window.__jarbasRefN || 0, ...[...document.querySelectorAll('[data-jarbas-ref]')].map((e) => parseInt(e.getAttribute('data-jarbas-ref').slice(1), 10) || 0))
  const matches = found.slice(0, o.limit).map(({ el, score, v }) => {
    let ref = el.getAttribute('data-jarbas-ref')
    if (!ref) { ref = 'e' + (++n); el.setAttribute('data-jarbas-ref', ref) }
    const field = isField(el)
    const name = clean(el.getAttribute('aria-label') || (field ? label(el) : el.innerText) || (field ? '' : val(el)) || el.placeholder || el.title || el.name || el.alt || '').slice(0, 120)
    const r = el.getBoundingClientRect()
    const role = el.getAttribute('role') || el.tagName.toLowerCase() + (el.type && el.tagName !== 'BUTTON' ? ':' + el.type : '')
    return { ref, role, name, score, rect: { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) }, visible: v }
  })
  window.__jarbasRefN = n
  return { query: String(o.query).slice(0, 200), matches, total: found.length }
}

// teclas: 'cmd+a', 'shift+Tab', 'ArrowDown', 'F5'
const NAMED = { enter: ['Enter', 'Enter', 13], return: ['Enter', 'Enter', 13], tab: ['Tab', 'Tab', 9], escape: ['Escape', 'Escape', 27], esc: ['Escape', 'Escape', 27], backspace: ['Backspace', 'Backspace', 8], delete: ['Delete', 'Delete', 46], del: ['Delete', 'Delete', 46], arrowup: ['ArrowUp', 'ArrowUp', 38], arrowdown: ['ArrowDown', 'ArrowDown', 40], arrowleft: ['ArrowLeft', 'ArrowLeft', 37], arrowright: ['ArrowRight', 'ArrowRight', 39], home: ['Home', 'Home', 36], end: ['End', 'End', 35], pageup: ['PageUp', 'PageUp', 33], pagedown: ['PageDown', 'PageDown', 34], space: [' ', 'Space', 32], insert: ['Insert', 'Insert', 45] }
const PUNCT = { '-': ['Minus', 189], '=': ['Equal', 187], '+': ['Equal', 187], '[': ['BracketLeft', 219], ']': ['BracketRight', 221], '\\': ['Backslash', 220], ';': ['Semicolon', 186], "'": ['Quote', 222], ',': ['Comma', 188], '.': ['Period', 190], '/': ['Slash', 191], '`': ['Backquote', 192] }
function parseCombo(tok) {
  let parts, k
  if (tok.endsWith('++') || tok === '+') { k = '+'; parts = tok.slice(0, -1).split('+').filter(Boolean) } else { parts = tok.split('+'); k = parts.pop() }
  let mods = 0
  for (const p of parts) { if (!MODS[p.toLowerCase()]) throw new Refused(`modificador desconhecido: ${p}`); mods |= MODS[p.toLowerCase()] }
  const low = k.toLowerCase()
  let key, code, vk, text = ''
  if (NAMED[low]) { [key, code, vk] = NAMED[low]; if (key === ' ') text = ' '; if (key === 'Enter') text = '\r' }
  else if (/^f([1-9]|1[0-2])$/.test(low)) { key = code = k.toUpperCase(); vk = 111 + Number(low.slice(1)) }
  else if (/^[a-z]$/i.test(k)) { key = mods & 8 ? k.toUpperCase() : low; code = 'Key' + k.toUpperCase(); vk = k.toUpperCase().charCodeAt(0); text = key }
  else if (/^[0-9]$/.test(k)) { key = k; code = 'Digit' + k; vk = 48 + Number(k); text = k }
  else if (PUNCT[k]) { key = k; [code, vk] = PUNCT[k]; text = k }
  else if (k.length === 1 && k.charCodeAt(0) > 32 && k.charCodeAt(0) < 127) { key = k; code = ''; vk = k.toUpperCase().charCodeAt(0); text = k }
  else throw new Refused(`tecla desconhecida: ${tok}`)
  const isPaste = ((mods & 6) && low === 'v') || ((mods & 8) && low === 'insert')
  if (isPaste) throw new Refused('o Jarbas não cola a área de transferência na página')
  const commands = mods & 6 ? ({ a: ['selectAll'], c: ['copy'], x: ['cut'], z: [mods & 8 ? 'redo' : 'undo'] })[low] : undefined
  return { key, code, vk, mods, text, commands, printable: !!text && key !== 'Enter' && !(mods & 6) }
}

// erro que sai de aba fora do local passa pelo filtro (exceção da página, opções de select, mensagem de eval)
async function errText(e, tab) {
  const msg = String((e && e.message) || e)
  let web = tab === undefined || tab === null ? true : webSeen.has(Number(tab))
  if (!web && tab !== undefined && tab !== null) { const t = await chrome.tabs.get(Number(tab)).catch(() => null); web = !t || !isLocal(t.url || t.pendingUrl) }
  return (web ? scrub(msg) : msg).slice(0, 300)
}
// fora do local, senha preenchida ou autopreenchida na página: nada de clique nem tecla (seria entrar com a senha salva)
async function noAutofill(t) {
  if (needScrub(t.id, t.url || t.pendingUrl) && (await ev(t.id, `(${pgAutofill})()`))) throw new Refused('a página tem uma senha preenchida pelo Chrome; fora de telas locais o Jarbas não clica nem digita nela')
}

// popup da página cobrindo o alvo (modal, aviso, newsletter): acha o botão de fechar; nunca "aceitar", "sim" ou "confirmar"
const CLOSE_RE = /^(×|✕|✖|x|fechar|close|dismiss|cancelar|cancel|agora não|não, obrigado|não obrigado|no thanks|not now|pular|skip|depois|mais tarde|maybe later)$/i
function pgCover(o) {
  const el = document.querySelector('[data-jarbas-ref="' + o.ref + '"]')
  const hit = document.elementFromPoint(o.x, o.y)
  if (!el || !hit || el === hit || el.contains(hit) || hit.contains(el) || hit.closest('[data-jarbas-overlay]')) return null
  const shown = (e) => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none' }
  const SEL = 'dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]'
  const box = hit.closest(SEL) || [...document.querySelectorAll(SEL)].reverse().find((d) => shown(d) && !d.contains(el))
  if (!box) return { covered: (hit.innerText || hit.tagName).trim().slice(0, 80) }
  const re = new RegExp(o.re, 'i')
  const name = (b) => (b.getAttribute('aria-label') || b.getAttribute('title') || b.innerText || '').trim()
  const btn = [...box.querySelectorAll('button,a,[role=button],[aria-label]')].find((b) => shown(b) && (re.test(name(b)) || (typeof b.className === 'string' && /(^|[-_ ])close([-_ ]|$)/i.test(b.className))))
  const r = btn && btn.getBoundingClientRect()
  return { popup: (box.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 120), close: r ? { x: r.left + r.width / 2, y: r.top + r.height / 2, name: name(btn).slice(0, 40) } : null }
}
async function clearPopup(tab, ref, c) { // devolve o ponto do alvo de novo e o texto do popup fechado
  const arg = (p) => inPage(pgCover, { ref: String(ref).replace(/[^a-z0-9]/gi, ''), x: p.x, y: p.y, re: CLOSE_RE.source })
  let cover = await ev(tab, arg(c))
  if (!cover || !cover.popup) return { c, closed: null }
  const closed = cover.popup
  for (let i = 0; i < 2 && cover && cover.popup; i++) {
    if (cover.close) { await ovMove(tab, cover.close.x, cover.close.y, { ring: true }); await clickAt(tab, [cover.close.x, cover.close.y]) } else await key(tab, 'Escape')
    await sleep(400)
    c = await refPoint(tab, ref)
    cover = await ev(tab, arg(c))
  }
  if (cover && cover.popup) throw new Refused(`um popup cobre o alvo e não achei como fechar: "${cover.popup}"`)
  return { c, closed }
}

// download liberado só durante esta ação (vai para Downloads/Jarbas); espera até 15 s o arquivo terminar
async function withDownload(tab, act) {
  await ownTab(tab); const a = await attach(tab)
  const before = (a.downloads || []).length
  a.dlAllow = true
  try {
    const out = await act()
    for (let i = 0; i < 30; i++) {
      const mine = (a.downloads || []).slice(before)
      if (i >= 4 && !mine.length) break // 2 s sem começar: o clique não baixou nada
      for (const d of mine) {
        if (d.state !== 'baixando' || d.id == null) continue
        const [it] = await chrome.downloads.search({ id: d.id })
        if (it && it.state === 'complete') { d.state = 'baixado'; d.path = it.filename } else if (it && it.state === 'interrupted') d.state = 'falhou: ' + it.error
      }
      if (mine.length && mine.every((d) => d.state !== 'baixando')) break
      await sleep(500)
    }
    return out
  } finally {
    a.dlAllow = false
  }
}

// ---- iframes: lidos e usados por refs fNeM (N = iframe da última leitura da página, M = ref dentro dele) ----
const FRAME_MAX = 10, FRAME_WORLD = 'jarbas-frames'
const FRAME_REF = /^f(\d+)(e\d+)$/
const isFrameRef = (ref) => FRAME_REF.test(String(ref || ''))
async function frameCtx(tab, fr, scrollOwner = false) { // contexto isolado dentro do iframe + onde ele está na página
  const target = fr.sessionId ? { tabId: Number(tab), sessionId: fr.sessionId } : { tabId: Number(tab) }
  const ctx = (await chrome.debugger.sendCommand(target, 'Page.createIsolatedWorld', { frameId: fr.frameId, worldName: FRAME_WORLD })).executionContextId
  const run = async (expression, awaitPromise = false) => {
    const r = await chrome.debugger.sendCommand(target, 'Runtime.evaluate', { expression, contextId: ctx, returnByValue: true, awaitPromise })
    if (r.exceptionDetails) throw new Error(((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text || 'erro no iframe').slice(0, 300))
    return r.result.value
  }
  const box = async () => { // canto do conteúdo do iframe, em coordenadas da aba
    const { backendNodeId } = await cmd(tab, 'DOM.getFrameOwner', { frameId: fr.frameId })
    if (scrollOwner) await cmd(tab, 'DOM.scrollIntoViewIfNeeded', { backendNodeId }).catch(() => {})
    const m = (await cmd(tab, 'DOM.getBoxModel', { backendNodeId })).model
    return { x: m.content[0], y: m.content[1], w: m.width, h: m.height }
  }
  return { run, box, key: fr.key, url: fr.url }
}
async function frameList(tab, a) { // iframes filhos da página, visíveis, até 10; guarda a lista para os refs fN
  await cmd(tab, 'DOM.getDocument', { depth: 0 }).catch(() => {})
  const tree = (await cmd(tab, 'Page.getFrameTree')).frameTree
  const kids = (tree.childFrames || []).map((c) => ({ frameId: c.frame.id, url: c.frame.url, sessionId: null }))
  for (const [id, o] of a.oopif || []) { const k = kids.find((x) => x.frameId === id); if (k) Object.assign(k, { sessionId: o.sessionId, url: k.url || o.url }); else kids.push({ frameId: id, url: o.url, sessionId: o.sessionId }) }
  const out = []
  for (const k of kids) {
    if (out.length >= FRAME_MAX) break
    try {
      const f = await frameCtx(tab, { ...k, key: 'f' + (out.length + 1) })
      const b = await f.box()
      if (b.w < 20 || b.h < 20) continue // escondido ou de rastreio
      if (!k.url) k.url = f.url = await f.run('location.href').catch(() => '')
      out.push({ ...k, key: f.key, f, b })
    } catch (e) { /* iframe dentro de iframe, ou já saiu da página */ }
  }
  a.frames = out.map(({ f, b, ...x }) => x)
  return out
}
async function frameOf(tab, ref, scrollOwner = false) { // ref fNeM → contexto do iframe N e o ref M de dentro
  const m = FRAME_REF.exec(String(ref || ''))
  if (!m) return null
  const a = attached.get(Number(tab)), fr = a && a.frames && a.frames[Number(m[1]) - 1]
  if (!fr) throw new Refused(`ref ${ref} não existe mais (leia a página de novo)`)
  const f = await frameCtx(tab, fr, scrollOwner)
  const t = await chrome.tabs.get(Number(tab))
  f.web = needScrub(t.id, t.url) || !isLocal(fr.url)
  f.ref = m[2]
  if (f.web && (await f.run(`(${pgAutofill})()`))) throw new Refused('o iframe tem uma senha preenchida pelo Chrome; fora de telas locais o Jarbas não clica nem digita nela')
  return f
}
const hostOf = (u) => { try { return new URL(u).host || u } catch (e) { return String(u || '').slice(0, 60) } }
const frameRefs = (text, key) => String(text).replace(/\[e(\d+)\]/g, '[' + key + 'e$1]')

async function activeSens(tab, web) { // campo focado é sensível? desce também no iframe de outro site que estiver com o foco
  const r = await ev(tab, inPage(pgActiveSens, { web, mark: true }))
  if (r !== 'frame') return !!r
  for (const fr of await frameList(tab, attached.get(Number(tab)))) {
    const x = await fr.f.run(`document.hasFocus() ? ${inPage(pgActiveSens, { web: web || !isLocal(fr.url) })} : null`).catch(() => null)
    if (x !== null) return !!x
  }
  return true // não achou onde está o foco: na dúvida, não digita
}

// ---- operações ----
const num = (v) => (v === undefined || v === null || v === '' ? NaN : Number(v))
async function refPoint(tab, ref, scroll = true) {
  const f = await frameOf(tab, ref, scroll)
  const c = JSON.parse((await (f ? f.run(refCenter(f.ref, scroll)) : ev(tab, refCenter(ref, scroll)))) || 'null')
  if (!c) throw new Refused(`ref ${ref} não existe mais (leia a página de novo)`)
  if (f) { // dentro do iframe: soma onde ele está e mede contra a janela da aba
    const b = await f.box(); c.x += b.x; c.y += b.y; c.left += b.x; c.top += b.y; c.frame = f
    Object.assign(c, JSON.parse(await ev(tab, 'JSON.stringify({ iw: innerWidth, ih: innerHeight })')))
  }
  return c
}
async function point(tab, ref, x, y) { // alvo por ref ou x,y
  if (ref) return refPoint(tab, ref)
  if (!Number.isFinite(num(x)) || !Number.isFinite(num(y))) throw new Refused('informe ref ou x e y')
  return { x: num(x), y: num(y), password: false }
}
async function histMove(tab, direction) { // history e navigate url:"back"/"forward"
  if (!['back', 'forward', 'reload'].includes(direction)) throw new Refused('direction: back, forward ou reload')
  await ownTab(tab); await attach(tab)
  let moved = true
  if (direction === 'reload') await cmd(tab, 'Page.reload')
  else {
    const h = await cmd(tab, 'Page.getNavigationHistory')
    const to = h.entries[h.currentIndex + (direction === 'back' ? -1 : 1)]
    if (!to) moved = false
    else {
      if (!allowed(to.url, ctxOf(tab))) throw new Refused('a entrada do histórico não é permitida')
      await cmd(tab, 'Page.navigateToHistoryEntry', { entryId: to.id })
    }
  }
  const t = moved ? await settle(tab) : await chrome.tabs.get(tab)
  return { tab, ...shown(t), moved }
}
const summaryOf = (args) => String((args && args.action_summary) || '').replace(/[\u0000-\u001f\u007f]+/g, ' ').trim().slice(0, 80) // só rótulo: nunca executa nada
const OPS = {
  async reload() { // pega o código novo da pasta extension/ sem você abrir chrome://extensions
    draining = true // não pega mais nada e espera (até 15 s) o que as outras sessões têm em andamento
    for (let i = 0; i < 150 && active > 1; i++) await sleep(100)
    await Promise.all([...attached].map(([id, a]) => ovRemove(id, a)))
    setTimeout(() => chrome.runtime.reload(), 300)
    return { ok: true }
  },
  async tabs({ create_if_empty } = {}, c = NO_CTX) {
    if (create_if_empty === true && !(await jarbasTabs()).length) await open('', c) // sem aba do grupo: uma aba em branco, só ela no grupo
    await motherQ // popup que outra aba acabou de abrir já sai com a mãe
    const by = await mothers()
    return (await jarbasTabs()).map((t) => ({ tab: t.id, ...shown(t), active: t.active, local: isLocal(t.url || t.pendingUrl), window: t.windowId, opener: by[t.id] ?? t.openerTabId }))
  },
  async open({ url }, c = NO_CTX) {
    const tab = await open(url, c)
    return { tab, ...shown(await chrome.tabs.get(tab)) }
  },
  async navigate({ tab, url }) {
    const dir = String(url || '').trim().toLowerCase()
    if (dir === 'back' || dir === 'forward') return histMove(tab, dir)
    await ownTab(tab)
    const target = withScheme(url)
    const c = ctxOf(tab)
    if (!allowed(target, c)) throw new Refused(NOT_ALLOWED(c))
    await attach(tab)
    return { tab, ...shown(await go(tab, target)) }
  },
  async history({ tab, direction }) { return histMove(tab, direction) },
  async close({ tab }) {
    // fechar não exige url permitida: aba do grupo que saiu dos sites (ex.: file:// aberto por um arrasto) tem de poder ser fechada
    const id = Number(tab)
    let etapa = 'achar a aba no grupo'
    const fecha = async () => {
      if (!(await jarbasTabs()).some((x) => x.id === id)) throw new Refused('essa aba não é do Jarbas (use browser_open)')
      // sem o depurador (aba parada, pedido que estourou, extensão reiniciada) ninguém aceita o "sair da página?" e o remove não volta nunca
      etapa = 'ligar o depurador'
      await within(attach(id, { quiet: true }), 1000)
      etapa = 'tirar a borda do Jarbas'
      const ao = attached.get(id); if (ao) await ovRemove(id, ao)
      etapa = 'ver os popups dela'
      const by = await mothers()
      const popups = (await jarbasTabs()).filter((t) => by[t.id] === id).map((t) => t.id)
      etapa = 'o Chrome fechar a aba'
      const foi = chrome.tabs.remove(id).then(() => true)
      if (!(await within(foi, 1500))) await chrome.tabs.remove(id).catch(() => foi) // página travada não responde ao beforeunload: o 2º pedido fecha sem esperar por ela
      return { closed: tab, ...(popups.length ? { popups } : {}) }
    }
    return Promise.race([fecha(), sleep(CLOSE_MS).then(() => { throw new Error(`a aba não fechou em ${CLOSE_MS / 1000} s (parou em: ${etapa}); confira com browser_tabs antes de repetir`) })])
  },
  async snapshot({ tab }) {
    const t = await ownTab(tab); await attach(tab)
    const s = JSON.parse(await ev(tab, SNAPSHOT))
    const web = needScrub(t.id, t.url)
    for (const fr of await frameList(tab, attached.get(Number(tab)))) { // elementos dos iframes com refs fNeM
      const x = await fr.f.run(SNAPSHOT).then(JSON.parse).catch(() => null)
      if (x) s.elements.push(...x.elements.map((e) => { const l = frameRefs(e, fr.key) + ' (iframe ' + hostOf(fr.url) + ')'; return !web && !isLocal(fr.url) ? scrub(l) : l }))
    }
    if (!web) return s
    return { url: scrubUrl(s.url), title: scrub(s.title), elements: s.elements.map(scrub), text: scrub(s.text) }
  },
  async click({ tab, ref, x, y, button = 'left', clicks = 1, modifiers, download = false }) {
    if (download === true) return withDownload(tab, () => OPS.click({ tab, ref, x, y, button, clicks, modifiers }))
    const t = await ownTab(tab); await attach(tab)
    await noAutofill(t)
    if (!['left', 'right', 'middle'].includes(button)) throw new Refused('button: left, right ou middle')
    clicks = Number(clicks)
    if (!Number.isInteger(clicks) || clicks < 1 || clicks > 3) throw new Refused('clicks: 1, 2 ou 3')
    const mods = parseMods(modifiers)
    let c = await point(tab, ref, x, y), closed = null
    if (ref && !c.frame) ({ c, closed } = await clearPopup(tab, ref, c))
    await ovMove(tab, c.x, c.y, { ring: true })
    await clickAt(tab, [c.x, c.y], { button, clicks, mods })
    await sleep(300)
    return { clicked: ref || [c.x, c.y], at: [c.x, c.y], button, clicks, modifiers: modifiers || '', ...(closed ? { closedPopup: closed } : {}) }
  },
  async hover({ tab, ref, x, y }) {
    await ownTab(tab); await attach(tab)
    const c = await point(tab, ref, x, y)
    await ovMove(tab, c.x, c.y)
    for (const [px, py] of [[c.x - 20, c.y - 20], [c.x - 5, c.y - 5], [c.x, c.y]]) await cmd(tab, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x: px, y: py, button: 'none', buttons: 0 })
    await sleep(150)
    return { hovered: ref || [c.x, c.y], at: [c.x, c.y] }
  },
  async drag({ tab, ref, x, y, to_ref, to_x, to_y }) {
    const t = await ownTab(tab); const a = await attach(tab)
    await noAutofill(t)
    if (!to_ref && !(Number.isFinite(num(to_x)) && Number.isFinite(num(to_y)))) throw new Refused('informe o destino: to_ref ou to_x e to_y')
    let end = to_ref ? await refPoint(tab, to_ref) : { x: num(to_x), y: num(to_y), password: false }
    const from = await point(tab, ref, x, y)
    if (to_ref) end = await refPoint(tab, to_ref, false)
    if (from.password || end.password) throw new Refused('o Jarbas não arrasta de/para campo de senha, cartão ou código')
    await ovMove(tab, from.x, from.y)
    ovMove(tab, end.x, end.y, { wait: false }) // o cursor acompanha o arrasto sem segurá-lo
    const move = (p, buttons) => cmd(tab, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x: p.x, y: p.y, button: buttons ? 'left' : 'none', buttons })
    a.drag = null
    await cmd(tab, 'Input.setInterceptDrags', { enabled: true }).catch(() => {})
    try {
      await move(from, 0)
      await cmd(tab, 'Input.dispatchMouseEvent', { type: 'mousePressed', x: from.x, y: from.y, button: 'left', buttons: 1, clickCount: 1 })
      for (let i = 1; i <= 12; i++) { await move({ x: from.x + ((end.x - from.x) * i) / 12, y: from.y + ((end.y - from.y) * i) / 12 }, 1); await sleep(16) }
      await sleep(100)
      if (a.drag) { // HTML5 draggable: a página não recebe mouse, o drop é por evento de arrasto
        for (const type of ['dragEnter', 'dragOver', 'drop']) await cmd(tab, 'Input.dispatchDragEvent', { type, x: end.x, y: end.y, data: a.drag })
        a.drag = null
      }
      await cmd(tab, 'Input.dispatchMouseEvent', { type: 'mouseReleased', x: end.x, y: end.y, button: 'left', buttons: 0, clickCount: 1 })
    } finally {
      await cmd(tab, 'Input.setInterceptDrags', { enabled: false }).catch(() => {})
    }
    await sleep(200)
    return { from: [from.x, from.y], to: [end.x, end.y] }
  },
  async type({ tab, ref, text }) {
    const t = await ownTab(tab); await attach(tab)
    await noAutofill(t)
    let f = null
    if (ref) {
      const c = await refPoint(tab, ref)
      if (c.password) throw new Refused('o Jarbas não digita em campo de senha')
      f = c.frame || null
      await ovMove(tab, c.x, c.y, { ring: true })
      await clickAt(tab, [c.x, c.y])
    }
    const sensIn = f ? f.run(inPage(pgActiveSens, { web: f.web })) : activeSens(tab, needScrub(t.id, t.url || t.pendingUrl))
    if (await sensIn) throw new Refused('o Jarbas não digita em campo de senha')
    return { typed: await typeText(tab, text) }
  },
  async key({ tab, key: k }) {
    const t = await ownTab(tab); await attach(tab)
    await noAutofill(t)
    await key(tab, k)
    await sleep(200)
    return { key: k }
  },
  async keys({ tab, keys, repeat = 1 }) {
    const t = await ownTab(tab); await attach(tab)
    const web = needScrub(t.id, t.url || t.pendingUrl)
    const toks = String(keys || '').trim().split(/\s+/).filter(Boolean)
    if (!toks.length || toks.length > 20) throw new Refused('informe de 1 a 20 teclas')
    repeat = Number(repeat)
    if (!Number.isInteger(repeat) || repeat < 1 || repeat > 100) throw new Refused('repeat: 1 a 100')
    const combos = toks.map(parseCombo) // recusa antes de apertar qualquer uma
    let pressed = 0
    for (let r = 0; r < repeat; r++) {
      for (const c of combos) {
        await noAutofill(t) // a cada tecla: ArrowDown Enter escolhe a senha salva e a próxima envia
        if (c.printable && (await activeSens(tab, web))) throw new Refused('o Jarbas não digita em campo de senha, cartão ou código')
        const base = { key: c.key, code: c.code, windowsVirtualKeyCode: c.vk, modifiers: c.mods }
        await cmd(tab, 'Input.dispatchKeyEvent', { type: 'rawKeyDown', ...base, ...(c.commands ? { commands: c.commands } : {}) })
        if (c.text && !(c.mods & 6)) await cmd(tab, 'Input.dispatchKeyEvent', { type: 'char', ...base, text: c.text })
        await cmd(tab, 'Input.dispatchKeyEvent', { type: 'keyUp', ...base })
        pressed++
      }
    }
    await sleep(200)
    return { keys, repeat, pressed }
  },
  async scroll({ tab, dy = 600, dx = 0, x, y, direction, amount = 3 }) {
    await ownTab(tab); await attach(tab)
    if (direction !== undefined && direction !== null) {
      if (!['up', 'down', 'left', 'right'].includes(direction)) throw new Refused('direction: up, down, left ou right')
      const n = Math.min(10, Math.max(1, Math.round(Number(amount)) || 3)) * 100
      dy = direction === 'down' ? n : direction === 'up' ? -n : 0
      dx = direction === 'right' ? n : direction === 'left' ? -n : 0
    }
    const [w, h] = JSON.parse(await ev(tab, 'JSON.stringify([innerWidth, innerHeight])'))
    const at = [Number.isFinite(num(x)) ? num(x) : w / 2, Number.isFinite(num(y)) ? num(y) : h / 2]
    await ovMove(tab, at[0], at[1])
    await ev(tab, `(${pgScroll})(${JSON.stringify({ x: at[0], y: at[1], pre: true })})`)
    await cmd(tab, 'Input.dispatchMouseEvent', { type: 'mouseWheel', x: at[0], y: at[1], deltaX: Number(dx) || 0, deltaY: Number(dy) || 0 })
    await sleep(350)
    return { scrolled: Number(dy) || 0, dx: Number(dx) || 0, at, ...(await ev(tab, `(${pgScroll})(${JSON.stringify({ x: at[0], y: at[1] })})`)) }
  },
  async scroll_to({ tab, ref }) {
    await ownTab(tab); await attach(tab)
    if (!ref) throw new Refused('informe o ref')
    const c = await refPoint(tab, ref)
    return { ref, rect: { x: c.left, y: c.top, w: c.w, h: c.h }, inViewport: c.x >= 0 && c.y >= 0 && c.x <= c.iw && c.y <= c.ih }
  },
  async wait({ seconds }) {
    const s = Number(seconds)
    if (!Number.isFinite(s) || s < 0) throw new Refused('seconds: número de 0 a 10')
    if (s > 10) throw new Refused('máximo 10 segundos')
    await sleep(s * 1000)
    return { waited: s }
  },
  async screenshot({ tab, full = false, region, scale, overlay }) {
    await ownTab(tab); const a = await attach(tab)
    const [w, h, dpr] = await ev(tab, '[innerWidth, innerHeight, devicePixelRatio]')
    let clip
    if (region !== undefined && region !== null) {
      const r = Array.isArray(region) && region.length === 4 ? region.map(Number) : null
      if (!r || r.some((n) => !Number.isFinite(n))) throw new Refused('region: [x0,y0,x1,y1]')
      const [x0, y0, x1, y1] = r
      if (x1 <= x0 || y1 <= y0) throw new Refused('region invertida: precisa x1>x0 e y1>y0')
      if (x0 < 0 || y0 < 0 || x1 > w || y1 > h) throw new Refused(`region fora da janela (${w}x${h})`)
      if (x1 - x0 > 4000 || y1 - y0 > 4000) throw new Refused('region grande demais (máx 4000x4000)')
      clip = { x: x0, y: y0, width: x1 - x0, height: y1 - y0, scale: 1 }
    }
    if (scale !== undefined && scale !== null) {
      const s = Number(scale)
      if (!Number.isFinite(s) || s < 0.1 || s > 1) throw new Refused('scale: de 0.1 a 1')
      clip = { ...(clip || { x: 0, y: 0, width: w, height: h }), scale: s }
    }
    // sem region nem scale: em tela retina sai em pixel de CSS (1800 e não 3600 de largura): 1/4 dos bytes, e x,y do print
    // são os mesmos do browser_click. O zoom por region continua na resolução cheia.
    let beyond = !!full && !clip
    if (!clip && dpr > 1) {
      const m = await cmd(tab, 'Page.getLayoutMetrics')
      const vv = m.cssVisualViewport || m.visualViewport, cs = m.cssContentSize || m.contentSize
      clip = full ? { x: 0, y: 0, width: Math.ceil(cs.width), height: Math.ceil(cs.height), scale: 1 / dpr }
        : { x: vv.pageX, y: vv.pageY, width: w, height: h, scale: 1 / dpr }
    }
    if (overlay !== true) await ovShot(tab, true) // borda e pílula somem no print; overlay:true mantém tudo (prova e testes)
    let r
    try {
      const shot = cmd(tab, 'Page.captureScreenshot', { format: 'jpeg', quality: 70, captureBeyondViewport: beyond, fromSurface: true, ...(clip ? { clip } : {}) })
      r = await Promise.race([shot, sleep(10000).then(() => null)])
    } finally { if (overlay !== true) await ovShot(tab, false) }
    if (!r) throw new Refused('o Chrome não desenhou a aba em segundo plano a tempo')
    return { image: r.data, mime: 'image/jpeg', viewport: [w, h], dpr, ...(region ? { region } : {}) }
  },
  async inspect({ tab, x, y }) { // o elemento no ponto (x,y de CSS da janela), para o pedido de correção da tela ao vivo
    await ownTab(tab); await attach(tab)
    if (![x, y].every(Number.isFinite)) throw new Refused('x e y numéricos')
    const src = pgDescribe.toString()
    const d = await ev(tab, `(() => {
      let w = window, px = ${Number(x)}, py = ${Number(y)}, ox = 0, oy = 0, el = document.elementFromPoint(px, py)
      for (let i = 0; i < 3 && el && /^I?FRAME$/.test(el.tagName); i++) { // desce no iframe da mesma origem (as telas do Nectar)
        let inner = null
        try { inner = el.contentWindow && el.contentWindow.document } catch (e) { inner = null }
        if (!inner) break
        const r = el.getBoundingClientRect(); ox += r.left + el.clientLeft; oy += r.top + el.clientTop
        w = el.contentWindow; el = inner.elementFromPoint(px - ox, py - oy)
      }
      if (!el) return null
      const d = (${src})(el)
      if (w !== window) { d.frame = d.url; d.rect.x += ox; d.rect.y += oy; d.url = location.href; d.viewport = { w: innerWidth, h: innerHeight } }
      return d
    })()`)
    if (!d) throw new Refused('nada nesse ponto da tela')
    return d
  },
  async overlay_state({ tab, force, press_stop, film }) { // interno (fora do MCP): estado do overlay da aba, para os testes; force liga/desliga "tratar como visível"
    await ownTab(tab)
    const a = attached.get(Number(tab))
    if (!a || !a.ov) return { installed: false }
    if (film === true) { a.ov.film = []; return { filming: true } }
    if (film === false) { const f = a.ov.film || []; a.ov.film = null; return { film: f } }
    if (force !== undefined && force !== null) { a.ov.force = !!force; await ovCmd(Number(tab), a, { a: 'force', on: !!force }, false) }
    let st = await ovCmd(Number(tab), a, { a: 'state' }, false)
    if (press_stop === true && st && st.stopRect) { // clique de verdade (CDP, isTrusted) no Parar, para testar o botão fim a fim
      await clickAt(Number(tab), [st.stopRect.x + st.stopRect.w / 2, st.stopRect.y + st.stopRect.h / 2])
      await sleep(600)
      return { installed: true, pressed: true }
    }
    const fr = { frames: (a.frames || []).map((f) => ({ key: f.key, outroProcesso: !!f.sessionId })), oopif: a.oopif ? a.oopif.size : 0, moves: a.ov.trace || [] }
    const ct = await chrome.tabs.get(Number(tab)) // o que a barra de abas do Chrome mostra
    return st ? { installed: true, ...st, ...fr, barra: { nome: ct.title, icone: (ct.favIconUrl || '').slice(0, 80) } } : { installed: false, ...fr }
  },
  async read_page({ tab, filter = 'interactive', depth = 15, ref, max_chars = 50000 }) {
    const t = await ownTab(tab); await attach(tab)
    if (!['interactive', 'all'].includes(filter)) throw new Refused('filter: interactive ou all')
    const o = { filter, ref, depth: Math.min(50, Math.max(1, Math.round(Number(depth)) || 15)), max: Math.min(200000, Math.max(500, Math.round(Number(max_chars)) || 50000)) }
    const a = attached.get(Number(tab)), web = needScrub(t.id, t.url)
    const f = await frameOf(tab, ref)
    if (f) { // só a parte de dentro de um iframe
      const r = await f.run(inPage(pgRead, { ...o, ref: f.ref }))
      if (!r) throw new Refused(`ref ${ref} não existe mais (leia a página de novo)`)
      const tree = frameRefs(r.tree, f.key)
      return { ...r, url: f.web ? scrubUrl(r.url) : r.url, title: f.web ? scrub(r.title) : r.title, tree: f.web ? scrub(tree) : tree }
    }
    const r = await ev(tab, inPage(pgRead, o))
    if (!r) throw new Refused(`ref ${ref} não existe mais (leia a página de novo)`)
    if (web) Object.assign(r, { url: scrubUrl(r.url), title: scrub(r.title), tree: scrub(r.tree) })
    if (!ref) for (const fr of await frameList(tab, a)) { // iframes visíveis, cada um com seus refs fN…
      const fw = web || !isLocal(fr.url)
      try {
        const x = await fr.f.run(inPage(pgRead, { ...o, max: Math.min(o.max, 20000) }))
        if (!x || !x.tree) continue
        const tree = frameRefs(x.tree, fr.key).split('\n').map((l) => '  ' + l).join('\n')
        r.tree += `\niframe ${fr.key} "${fw ? scrub(hostOf(fr.url)) : hostOf(fr.url)}"\n` + (fw ? scrub(tree) : tree)
        r.truncated = r.truncated || x.truncated
      } catch (e) { r.tree += `\niframe ${fr.key} (não deu para ler)` }
    }
    return r
  },
  async page_text({ tab, max_chars = 50000 }) {
    const t = await ownTab(tab); await attach(tab)
    const max = Math.min(200000, Math.max(500, Math.round(Number(max_chars)) || 50000)), web = needScrub(t.id, t.url)
    const r = await ev(tab, inPage(pgText, { max }))
    if (web) Object.assign(r, { url: scrubUrl(r.url), title: scrub(r.title), text: scrub(r.text) })
    for (const fr of await frameList(tab, attached.get(Number(tab)))) {
      const fw = web || !isLocal(fr.url)
      const x = await fr.f.run(inPage(pgText, { max: 5000 })).catch(() => null)
      if (x && x.text && x.text.trim()) r.text += `\n\n[iframe ${fr.key} ${fw ? scrub(hostOf(fr.url)) : hostOf(fr.url)}]\n` + (fw ? scrub(x.text) : x.text)
    }
    return r
  },
  async form_input({ tab, ref, value }) {
    const t = await ownTab(tab); await attach(tab)
    if (!ref) throw new Refused('informe o ref')
    if (!['string', 'number', 'boolean'].includes(typeof value)) throw new Refused('value: texto, número ou booleano')
    await noAutofill(t)
    const f = await frameOf(tab, ref)
    const run = (expr) => (f ? f.run(expr) : ev(tab, expr))
    const web = needScrub(t.id, t.url) || !!(f && f.web)
    let r = await run(inPage(pgForm, { ref: f ? f.ref : ref, value }))
    if (r.refused) throw new Refused(web ? scrub(r.refused) : r.refused)
    if (r.ref && f) r.ref = ref
    if (r.editable) { // contenteditable: já selecionado, troca o conteúdo
      await cmd(tab, 'Input.insertText', { text: String(value).slice(0, 5000) })
      r = { ref, tag: 'contenteditable', type: '', value: await run(`(document.querySelector('[data-jarbas-ref="${String(f ? f.ref : ref).replace(/[^a-z0-9]/gi, '')}"]') || {}).innerText || ''`) }
    }
    if (web) r.value = typeof r.value === 'string' ? scrub(r.value) : r.value && typeof r.value === 'object' ? { value: scrub(r.value.value), text: scrub(r.value.text) } : r.value
    return r
  },
  async console({ tab, clear = false, pattern, only_errors, limit = 100 }) {
    const t = await ownTab(tab)
    const a = await attach(tab, { quiet: true })
    limit = Math.min(200, Math.max(1, Math.round(Number(limit)) || 100))
    let re = null
    if (pattern !== undefined && pattern !== null && pattern !== '') {
      if (typeof pattern !== 'string' || pattern.length > 100) throw new Refused('pattern: regex de até 100 caracteres')
      try { re = new RegExp(pattern, 'i') } catch (e) { throw new Refused('regex inválida') }
    }
    let out = [...a.console]
    if (needScrub(t.id, t.url)) out = out.map((m) => ({ ...m, text: scrub(m.text), ...(m.url ? { url: scrubUrl(m.url) } : {}) }))
    if (only_errors) out = out.filter((m) => ['error', 'exception', 'assert'].includes(m.type))
    if (re) out = out.filter((m) => re.test(m.text))
    const matched = out.length
    out = out.slice(-limit)
    const total = a.console.length
    if (clear) a.console.length = 0
    return { messages: out, matched, total, note: 'só o que aconteceu depois que o Jarbas se ligou na aba; recarregue para pegar desde o início' }
  },
  async network({ tab, clear = false, url_pattern, limit = 150 }) {
    const t = await ownTab(tab)
    const a = await attach(tab, { quiet: true })
    limit = Math.min(300, Math.max(1, Math.round(Number(limit)) || 150))
    let out = [...a.network.values()]
    if (needScrub(t.id, t.url)) out = out.map((r) => ({ ...r, url: scrubUrl(r.url) }))
    if (url_pattern !== undefined && url_pattern !== null && url_pattern !== '') {
      if (typeof url_pattern !== 'string') throw new Refused('url_pattern: texto')
      out = out.filter((r) => r.url.includes(url_pattern))
    }
    out = out.slice(-limit)
    if (clear) a.network.clear()
    return { requests: out }
  },
  async performance({ tab }) {
    await ownTab(tab); await attach(tab)
    const m = await cmd(tab, 'Performance.getMetrics')
    const pick = ['Documents', 'Nodes', 'JSEventListeners', 'LayoutCount', 'RecalcStyleCount', 'LayoutDuration', 'RecalcStyleDuration', 'ScriptDuration', 'TaskDuration', 'JSHeapUsedSize', 'JSHeapTotalSize']
    const metrics = Object.fromEntries(m.metrics.filter((x) => pick.includes(x.name)).map((x) => [x.name, x.name.endsWith('Size') ? Math.round(x.value / 1024) + ' KB' : x.name.endsWith('Duration') ? Math.round(x.value * 1000) + ' ms' : x.value]))
    return { vitals: JSON.parse(await ev(tab, VITALS, true)), metrics }
  },
  async eval({ tab, js, text }) {
    const t = await ownTab(tab); await attach(tab)
    const secure = needScrub(t.id, t.url)
    const expr = js === undefined || js === null ? text : undefined // js (corpo de função) vence; text é expressão
    if (secure && EVAL_FORBIDDEN.test(String(js ?? text ?? ''))) throw new Refused('fora de telas locais o Jarbas não lê cookie, storage nem credenciais')
    if (await ev(tab, secure ? `(${pgAutofill})()` : `[...document.querySelectorAll('input[type=password]')].some((e) => e.value)`)) throw new Refused('a página tem uma senha preenchida; o Jarbas não roda script nela')
    const a = attached.get(Number(tab))
    if (a && a.ov) await within(ovCmd(tab, a, { a: 'clicks' }), 300) // zera: só contam os cliques deste script
    const plain = (on) => (a && a.ov ? within(ovCmd(tab, a, { a: 'plain', on }, false), 300) : null)
    let v
    await plain(true)
    try {
      v = expr !== undefined
        ? JSON.stringify((await ev(tab, String(expr), true, { replMode: true })) ?? null) // como o console: await no topo, devolve a última expressão
        : await ev(tab, `(async () => { ${String(js || '')} })().then((v) => JSON.stringify(v === undefined ? null : v))`, true)
    } finally { await plain(false) }
    const clicks = a && a.ov ? await within(ovCmd(tab, a, { a: 'clicks' }, false), 300) : null
    for (const [x, y] of clicks || []) await ovMove(tab, x, y, { ring: true }) // você vê onde o script clicou
    if (clicks && clicks.length) await ovIdle(tab)
    // corta antes de filtrar (filtrar 340 KB para devolver 20 mil caracteres travava a extensão); a folga de 512 deixa
    // o filtro ver inteiro o segredo que atravessa o corte, e o que passa de 20000 sai do mesmo jeito
    return { value: (secure ? scrub(String(v).slice(0, 20512)) : String(v)).slice(0, 20000) }
  },
  async find({ tab, query, limit = 10 }) {
    const t = await ownTab(tab); await attach(tab)
    if (typeof query !== 'string' || !query.trim()) throw new Refused('informe query')
    limit = Math.min(20, Math.max(1, Math.round(Number(limit)) || 10))
    const r = await ev(tab, inPage(pgFind, { query, limit }))
    if (needScrub(t.id, t.url)) r.matches = r.matches.map((m) => ({ ...m, name: scrub(m.name) }))
    for (const fr of await frameList(tab, attached.get(Number(tab)))) { // também dentro dos iframes, com a posição na aba
      const fw = needScrub(t.id, t.url) || !isLocal(fr.url)
      const x = await fr.f.run(inPage(pgFind, { query, limit })).catch(() => null)
      if (!x) continue
      r.total += x.total
      for (const m of x.matches) r.matches.push({ ...m, ref: fr.key + m.ref, name: fw ? scrub(m.name) : m.name, frame: fr.key,
        rect: m.rect ? { ...m.rect, x: Math.round(m.rect.x + fr.b.x), y: Math.round(m.rect.y + fr.b.y) } : m.rect })
    }
    r.matches = r.matches.sort((p, q) => (q.score || 0) - (p.score || 0)).slice(0, limit)
    if (!r.matches.length) r.hint = 'nada encontrado; use browser_read_page para ver a página'
    return r
  },
  async resize({ tab, width, height, mode = 'viewport', reset = false }) {
    await ownTab(tab); const a = await attach(tab)
    if (!['viewport', 'window'].includes(mode)) throw new Refused('mode: viewport ou window')
    const win = (await chrome.tabs.get(Number(tab))).windowId
    const done = async () => ({ mode, ...(reset ? { reset: true } : { width: Number(width), height: Number(height) }), viewport: await ev(tab, '[innerWidth, innerHeight]') })
    if (reset) {
      if (mode === 'window') {
        if (a.winBefore) await chrome.windows.update(win, a.winBefore); a.winBefore = null
      } else await cmd(tab, 'Emulation.clearDeviceMetricsOverride')
      await sleep(150)
      return done()
    }
    const w = Math.round(Number(width)), h = Math.round(Number(height))
    if (!(w >= 200 && w <= 3840) || !(h >= 200 && h <= 2160)) throw new Refused('width 200-3840 e height 200-2160')
    if (mode === 'window') {
      const own = new Set((await jarbasTabs()).map((x) => x.id))
      if ((await chrome.tabs.query({ windowId: win })).some((x) => !own.has(x.id))) throw new Refused('a janela tem abas suas fora do grupo Jarbas; use mode viewport')
      if (!a.winBefore) { const cur = await chrome.windows.get(win); a.winBefore = { width: cur.width, height: cur.height, state: cur.state } }
      await chrome.windows.update(win, { width: w, height: h, state: 'normal' })
    } else {
      await cmd(tab, 'Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 0, mobile: false })
    }
    await sleep(250)
    return done()
  },
  async file_upload({ tab, ref, paths, x, y }) { // a validação das pastas vive no Python; aqui só o alvo e o envio
    const t = await ownTab(tab); await attach(tab)
    if (!Array.isArray(paths) || !paths.length || paths.length > 10 || paths.some((p) => typeof p !== 'string' || !p.startsWith('/'))) throw new Refused('paths: de 1 a 10 caminhos absolutos')
    if (!ref && Number.isFinite(num(x)) && Number.isFinite(num(y))) { // soltar o arquivo num ponto da página (evento de arrasto com arquivo)
      const at = { x: num(x), y: num(y) }
      await noAutofill(t)
      await ovMove(tab, at.x, at.y)
      const data = { items: [], files: paths, dragOperationsMask: 1 }
      // sem tratador de drop na página o Chrome abriria o arquivo (file://) numa aba; cancela só esse padrão, depois do tratador da página
      await ev(tab, `(function () { const f = (e) => e.preventDefault(); addEventListener('drop', f); addEventListener('dragover', f); setTimeout(() => { removeEventListener('drop', f); removeEventListener('dragover', f) }, 3000) })()`)
      for (const type of ['dragEnter', 'dragOver', 'drop']) await cmd(tab, 'Input.dispatchDragEvent', { type, ...at, data })
      await sleep(200)
      return { dropped: [at.x, at.y], files: paths.map((p) => p.split('/').pop()).map((n) => (needScrub(t.id, t.url) ? scrub(n) : n)) }
    }
    if (!ref) throw new Refused('informe o ref (ou x e y para soltar num ponto)')
    if (isFrameRef(ref)) throw new Refused('subir arquivo em campo dentro de iframe ainda não; use x e y para soltar o arquivo no ponto')
    const sel = `document.querySelector('[data-jarbas-ref="${String(ref).replace(/[^a-z0-9]/gi, '')}"]')`
    const st = await ev(tab, `(function () { const el = ${sel}; if (!el) return 'sem'; if (el.tagName !== 'INPUT' || el.type !== 'file') return 'tipo'; return el.disabled ? 'desab' : 'ok' })()`)
    if (st === 'sem') throw new Refused(`ref ${ref} não existe mais (leia a página de novo)`)
    if (st === 'tipo') throw new Refused('o ref não é um <input type=file>')
    if (st === 'desab') throw new Refused('o campo de arquivo está desabilitado')
    const o = await cmd(tab, 'Runtime.evaluate', { expression: sel, returnByValue: false })
    const objectId = o.result && o.result.objectId
    if (!objectId) throw new Refused(`ref ${ref} não existe mais (leia a página de novo)`)
    try {
      try { await cmd(tab, 'DOM.setFileInputFiles', { files: paths, objectId }) } catch (e) { await cmd(tab, 'DOM.enable').catch(() => {}); await cmd(tab, 'DOM.setFileInputFiles', { files: paths, objectId }) }
    } finally { await cmd(tab, 'Runtime.releaseObject', { objectId }).catch(() => {}) }
    await sleep(200)
    let files = await ev(tab, `(function () { const el = ${sel}; return el ? [...el.files].map((f) => ({ name: f.name, size: f.size })) : [] })()`)
    if (needScrub(t.id, t.url)) files = files.map((f) => ({ ...f, name: scrub(f.name) }))
    return { ref, files }
  },
  async gif({ tab, action, from = 0, count = 10 }) {
    await ownTab(tab); const a = await attach(tab)
    const rec = a.rec
    if (rec && rec.on && Date.now() - rec.startedAt > GIF_MAX_MS) rec.on = false // auto-stop em 5 min
    const st = () => ({ state: !rec ? 'idle' : rec.on ? 'recording' : 'stopped', frames: rec ? rec.frames.length : 0 })
    if (action === 'start') {
      if (rec && (rec.on || rec.frames.length)) throw new Refused('já há uma gravação; use stop/export ou clear antes de começar outra')
      a.rec = { frames: [], bytes: 0, on: true, startedAt: Date.now() }
      await gifFrame(tab, 'start', 'início', null)
      return { state: 'recording', frames: a.rec.frames.length }
    }
    if (action === 'stop') {
      if (!rec || !rec.on) throw new Refused('não há gravação em andamento')
      await gifFrame(tab, 'stop', 'fim', null)
      rec.on = false
      return st()
    }
    if (action === 'clear') { a.rec = null; return { state: 'idle', frames: 0 } }
    if (action === 'export') {
      if (!rec || !rec.frames.length) throw new Refused('não há gravação nesta aba')
      if (rec.on) throw new Refused('pare a gravação (stop) antes de exportar')
      from = Math.max(0, Math.round(Number(from)) || 0); count = Math.min(10, Math.max(1, Math.round(Number(count)) || 10))
      return { frames: rec.frames.slice(from, from + count), from, total: rec.frames.length }
    }
    throw new Refused('action: start, stop, export ou clear')
  },
  async batch({ actions, tab }, c = NO_CTX) {
    if (!Array.isArray(actions) || !actions.length) throw new Refused('actions: lista com 1 a 20 ações')
    if (actions.length > 20) throw new Refused('máximo 20 ações')
    let waits = 0
    for (const x of actions) {
      const op = x && x.op
      if (typeof op !== 'string' || !Object.hasOwn(OPS, op)) throw new Refused(`operação desconhecida: ${op}`)
      if (BATCH_NO.has(op) || (op === 'gif' && x.args && x.args.action === 'export')) throw new Refused(`${op === 'gif' ? 'gif export' : op} não pode ir num batch`)
      if (op === 'wait') waits += Number(x.args && x.args.seconds) || 0
      if (op === 'wait_for') waits += Number((x.args && x.args.timeout) ?? 8) || 0
    }
    if (waits > 45) throw new Refused('a soma dos wait e wait_for passa de 45 s')
    const results = []
    const base = c.summary, mine = c.job
    let stopped_at = null, size = 0
    for (let i = 0; i < actions.length; i++) {
      if (mine.dead) break
      const { op, args = {} } = actions[i]
      const a = { ...args }
      c.summary = summaryOf(a) || base
      if (tab !== undefined && tab !== null && a.tab === undefined && !['open', 'tabs'].includes(op)) a.tab = tab
      try {
        const data = plainTitle(await OPS[op](a, c))
        size += JSON.stringify(data).length
        if (size > 8e6) throw new Error('resultado do batch grande demais (8 MB)')
        results.push({ op, ok: true, data })
      } catch (e) {
        results.push({ op, ok: false, error: await errText(e, a.tab) })
        stopped_at = i
        break
      }
    }
    return { results, stopped_at }
  },
  login: signIn,
  // espera a página chegar num estado (texto na tela, url, elemento achável) ou sair dele (gone); devolve só quanto esperou
  async wait_for({ tab, text, url, find, gone = false, timeout = 8 }) {
    const t0 = Date.now(), mine = ctxOf(tab).job
    await ownTab(tab); await attach(tab)
    const s = Number(timeout)
    if (!Number.isFinite(s) || s <= 0 || s > 15) throw new Refused('timeout: de 0 a 15 segundos')
    const given = [['text', text], ['url', url], ['find', find]].filter(([, v]) => v !== undefined && v !== null && v !== '')
    if (given.length !== 1) throw new Refused('informe um só: text, url ou find')
    const [kind, raw] = given[0], q = String(raw)
    if (q.length > 200) throw new Refused(`${kind}: até 200 caracteres`)
    const check = async () => {
      if (kind === 'url') return ((await chrome.tabs.get(Number(tab))).url || '').includes(q)
      if (kind === 'find') return (await OPS.find({ tab, query: q, limit: 3 })).matches.some((m) => m.visible)
      return ev(tab, `(document.body ? document.body.innerText : '').toLowerCase().includes(${JSON.stringify(q.toLowerCase())})`)
    }
    for (;;) {
      if (mine.dead) throw new Error('interrompido')
      let hit = null
      try { hit = !!(await check()) } catch (e) { if (e instanceof Refused) throw e } // página trocando: tenta de novo
      if (hit !== null && hit !== !!gone) return { waited: Date.now() - t0, [kind]: q, ...(gone ? { gone: true } : {}) }
      if (Date.now() - t0 >= s * 1000) throw new Refused(`${kind} "${q}" não ${gone ? 'sumiu' : 'apareceu'} em ${s} s`)
      await sleep(300)
    }
  },
}

// alvo pela descrição: { find: 'botão Salvar' } vira, na hora da ação, o ref do melhor resultado da busca local (browser_find).
// Empate no topo recusa com os candidatos: num caminho que roda sozinho, clicar no errado é pior que parar.
async function byFind(a) {
  if (!a || a.find === undefined || a.find === null || a.ref || a.x !== undefined || a.y !== undefined) return a
  const q = String(a.find)
  if (!q.trim() || q.length > 100) throw new Refused('find: descrição de 1 a 100 caracteres')
  const { matches } = await OPS.find({ tab: a.tab, query: q, limit: 5 })
  const [m, n] = matches
  if (!m) throw new Refused(`find: nada parecido com "${q}" na página`)
  if (n && n.score === m.score && n.visible === m.visible) {
    const tied = matches.filter((x) => x.score === m.score && x.visible === m.visible).slice(0, 3).map((x) => `${x.ref} ${x.role} "${x.name}"`)
    throw new Refused(`find: "${q}" é ambíguo (${tied.join(', ')}); descreva melhor ou use o ref`)
  }
  const { find, ...rest } = a
  return { ...rest, ref: m.ref }
}
for (const op of ['click', 'hover', 'type', 'form_input', 'scroll_to']) { const f = OPS[op]; OPS[op] = async (a = {}) => f(await byFind(a)) }

// ---- gif: quadros por aba (rec em attached); quem monta o GIF é o Python ----
const GIF_MAX_MS = 5 * 60 * 1000, GIF_MAX_FRAMES = 40, GIF_MAX_BYTES = 3 * 1024 * 1024
const GIF_OPS = ['navigate', 'history', 'click', 'hover', 'drag', 'keys', 'type', 'key', 'scroll', 'scroll_to', 'form_input', 'file_upload']
const BATCH_NO = new Set(['reload', 'login', 'batch', 'file_upload'])
async function gifFrame(tab, op, label, at, from = null) {
  const a = attached.get(Number(tab)), rec = a && a.rec
  if (!rec || !rec.on) return
  if (Date.now() - rec.startedAt > GIF_MAX_MS) { rec.on = false; return }
  if (rec.frames.length >= GIF_MAX_FRAMES || rec.bytes >= GIF_MAX_BYTES) return
  try {
    const [w, h, dpr] = await ev(tab, '[innerWidth, innerHeight, devicePixelRatio]')
    const scale = Math.min(1, 800 / (w * dpr))
    await ovShot(tab, true)
    let r
    try { r = await Promise.race([cmd(tab, 'Page.captureScreenshot', { format: 'jpeg', quality: 40, fromSurface: true, clip: { x: 0, y: 0, width: w, height: h, scale } }), sleep(5000).then(() => null)]) } finally { await ovShot(tab, false) }
    if (!r || rec.bytes + r.data.length * 0.75 > GIF_MAX_BYTES) return
    rec.bytes += r.data.length * 0.75
    rec.frames.push({ image: r.data, meta: { op, label, at, from, t: Date.now() - rec.startedAt, vw: w, vh: h } })
  } catch (e) { /* quadro perdido não derruba a ação */ }
}
for (const name of ['click', 'hover', 'drag', 'type', 'scroll', 'file_upload']) { // acabou o input: o overlay volta ao hit test
  const f = OPS[name]
  OPS[name] = async (args = {}) => { try { return await f(args) } finally { await ovIdle(args.tab) } }
}
for (const name of GIF_OPS) { // cada ação grava um quadro depois de terminar
  const f = OPS[name]
  OPS[name] = async (args = {}) => {
    const r = await f(args)
    const at = r && (r.at || (Array.isArray(r.clicked) ? r.clicked : null) || r.to || null)
    await gifFrame(args.tab, name, summaryOf(args) || (args.ref ? `${name} ${args.ref}` : name), at, r && r.from)
    return r
  }
}

// ---- login com a senha salva no Chrome (aba existente ou nova, em segundo plano) ----
const EMAIL = "#login__input-email, input[type=email], input[autocomplete=username], input[name*=email i], input[name*=user i], input[name*=login i], input[type=text]"
const FIND = `const vis = (el) => el && el.offsetParent !== null;
  const pw = [...document.querySelectorAll('input[type=password]')].find(vis);
  const em = pw ? [...(pw.form || document).querySelectorAll(${JSON.stringify(EMAIL)})].find(vis) : null;`
// 'branco': nem formulário nem conteúdo (o Nectar com login vencido guardado dá 401 e não mostra nada); não é "já logado"
const BLANK = `!(document.body && document.body.innerText.trim())`
const PROBE = `(function () { ${FIND}
  if (!pw) return ${BLANK} ? 'branco' : 'sem-senha';
  pw.scrollIntoView({ block: 'center' });
  const at = (el) => { const r = el.getBoundingClientRect(); return [r.left + Math.min(r.width / 2, 40), r.top + r.height / 2]; };
  return JSON.stringify({ pw: at(pw), em: em ? at(em) : null });
})()`
const FILLED = `(function () { ${FIND}
  if (!pw) return 'sem-senha';
  return (pw.value.length ? 'cheio' : 'vazio') + (!em || em.value.length ? '+email' : '');
})()`
const SUBMIT = `(function () { ${FIND}
  const scope = (pw && pw.form) || document;
  const all = [...scope.querySelectorAll('button, input[type=submit]')].filter(vis); // em ordem do documento: o 1º pode ser "Esqueci a senha"
  const label = (el) => (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
  const btn = all.find((el) => /^(entrar|acessar|login|log in|sign in|fazer login)$/i.test(label(el))) || all.find((el) => el.type === 'submit');
  if (btn) btn.click(); else if (pw && pw.form) pw.form.requestSubmit();
  return 'ok';
})()`
const CHECK = `${BLANK} ? 'branco' : [...document.querySelectorAll('input[type=password]')].some((el) => el.offsetParent !== null) ? 'login' : 'dentro'`
// o que a tela diz quando o login não passa ("senha inválida", "usuário bloqueado"): texto curto e visível, nunca o valor de um campo
const PAGE_MSG = `(function () {
  const vis = (el) => el.offsetParent !== null;
  const hit = [...document.querySelectorAll('[role=alert], [class*=error], [class*=erro], [class*=invalid], [class*=toast], [class*=alert], [class*=notif], p, span, div')]
    .filter((el) => vis(el) && !el.querySelector('input') && el.children.length < 3)
    .map((el) => (el.innerText || '').trim()).filter((t) => t && t.length < 140 && /inv[áa]lid|incorret|errad|bloque|expir|venc|n[ãa]o (foi|encontr|exist)|tente|falh|erro/i.test(t));
  return [...new Set(hit)].slice(0, 2).join(' · ');
})()`

// clica no campo, apaga o que o Chrome tenha preenchido e digita o texto (o Vue e o Angular recebem input normal)
const CLEAR = `(function () { const el = document.activeElement; if (!el || el.tagName !== 'INPUT') return 'sem-campo';
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, '');
  el.dispatchEvent(new Event('input', { bubbles: true })); return 'ok'; })()`
async function typeInto(tabId, at, text) {
  await clickAt(tabId, at)
  await sleep(150)
  await ev(tabId, CLEAR)
  await cmd(tabId, 'Input.insertText', { text })
  await sleep(100)
}

async function signIn(job, c) {
  if (!isLocal(job.url)) return { error: 'naolocal' }
  const own = new Set((await jarbasTabs()).map((x) => x.id)) // nunca numa aba sua (regra 1)
  let tab = (await chrome.tabs.query({ url: job.origin + '/*' })).find((x) => own.has(x.id))
  if (tab) { await hold([tab.id], c); await chrome.tabs.update(tab.id, { url: job.url }); await sleep(300) } // aba velha pode mostrar a tela de antes do servidor reiniciar
  else tab = await chrome.tabs.get(await open(job.url, c))
  const id = tab.id
  await loaded(id)
  await attach(id)
  let probe = await readLogin(id)
  if (probe === 'branco') { // login vencido guardado: limpa o que essa tela local guardou e abre de novo, agora no formulário
    await ev(id, FORGET)
    await chrome.tabs.reload(id); await sleep(300); await loaded(id)
    probe = await readLogin(id)
  }
  if (probe === 'branco') return { error: 'branco' }
  if (probe === 'sem-senha') return { result: 'ja' }
  const pos = JSON.parse(probe)
  let st
  if (job.senha) { // login do ~/.jarbas/.env: digita como você digitaria (vale para todo host local e todo worktree)
    if (!pos.em) return { error: 'sememail' }
    await typeInto(id, pos.em, job.email)
    await typeInto(id, pos.pw, job.senha)
    st = await ev(id, FILLED)
  } else {
    await clickAt(id, pos.pw) // o clique libera o que o Chrome preencheu ao abrir
    await sleep(500)
    st = await ev(id, FILLED)
  }
  if (!job.senha && !st.startsWith('cheio') && pos.em) { // não preencheu sozinho: escolhe a 1ª sugestão do email
    await clickAt(id, pos.em)
    await sleep(800)
    await key(id, 'ArrowDown')
    await key(id, 'Enter')
    await sleep(600)
    st = await ev(id, FILLED)
  }
  if (!st.startsWith('cheio')) return { error: 'semsenha' }
  if (!st.endsWith('+email')) return { error: 'sememail' }
  // 12 s por vez; não entrou, tenta de novo na mesma aba, sem navegar (navegar derrubaria um login lento ainda em curso)
  for (let vez = 0; vez < 2; vez++) {
    let form = true
    if (vez) { // sem formulário não clica nem digita nada: o SUBMIT acharia outro botão na tela já logada
      let st2 = 'sem-senha'
      try { st2 = await ev(id, FILLED) } catch (e) { /* trocando de página */ }
      form = st2.startsWith('cheio') || st2.startsWith('vazio')
      if (form && !st2.startsWith('cheio+email') && job.senha) { // esvaziou: redigita, conferindo o formulário antes de cada campo
        for (const [k, val] of [['em', job.email], ['pw', job.senha]]) {
          let at = null
          try { at = JSON.parse(await ev(id, PROBE)) } catch (e) { /* entrou no meio: não digita */ }
          if (!at?.pw) { form = false; break }
          if (at[k]) await typeInto(id, at[k], val)
        }
      }
    }
    if (form) { await ev(id, SUBMIT); await sleep(2500) }
    for (let i = 0; i < 20; i++) {
      let st = 'login'
      try { st = await ev(id, CHECK) } catch (e) { /* trocando de página */ }
      if (st === 'dentro') { // sumir o formulário não prova o login: recarrega e confere que a tela de login não volta
        await chrome.tabs.reload(id); await sleep(300); await loaded(id)
        return (await waitProbe(id, CHECK)) === 'dentro' ? { result: 'logou' } : { error: 'continua' }
      }
      await sleep(500)
    }
  }
  let detail = ''
  try { detail = await ev(id, PAGE_MSG) } catch (e) { /* sem mensagem */ }
  return { error: 'continua', detail }
}
// app de página única mostra a casca antes de descobrir que a sessão caiu: olha por até 5 s; achou senha, é login
// o que a tela local guardou do login (só em host local: signIn já confere). Os cookies que o JS vê também contam:
// no Nectar, "atkn" e "biscoitinho" vencidos deixam o app em branco mesmo sem nada no localStorage
const FORGET = `(function () {
  localStorage.clear(); sessionStorage.clear();
  const h = location.hostname, up = h.split('.').slice(1).join('.');
  for (const c of document.cookie.split(';')) {
    const n = c.split('=')[0].trim(); if (!n) continue;
    for (const d of ['', h, '.' + h, up, '.' + up]) for (const p of ['/', '/crm', '/crm/'])
      document.cookie = n + '=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=' + p + (d ? '; domain=' + d : '');
  }
  return 'ok';
})()`
// o formulário pode piscar antes de o app perceber o login vencido e ficar em branco: confere de novo antes de digitar
async function readLogin(id) {
  let probe = await waitProbe(id, PROBE)
  if (probe === 'branco' || probe === 'sem-senha') return probe
  await sleep(1500)
  try { probe = await ev(id, PROBE) } catch (e) { /* trocando de página: fica a primeira leitura */ }
  return probe
}
// nome próprio: um 2º "settle" substituía o da navegação (que confere o destino final) em todo o arquivo
async function waitProbe(id, probe) {
  let out = 'sem-senha'
  for (let i = 0; i < 10; i++) {
    try { out = await ev(id, probe) } catch (e) { out = 'sem-senha' }
    if (!['sem-senha', 'dentro', 'branco'].includes(out)) return out
    await sleep(500)
  }
  return out
}

// ---- conversa com o Jarbas ----
const plainTitle = (d) => (d && typeof d.title === 'string' ? { ...d, title: unmark(d.title) } : d) // quem lê a página recebe o título dela
async function run(job) {
  const op = job.op || 'login'
  const c = { web: op !== 'login' && job.web === true, summary: summaryOf(job.args), job } // web: só a rota do MCP liga; login, Age e validação ficam no local
  try {
    await hold(tabsOf(job.args), c)
    return await runOp(op, job, c)
  } finally { for (const [t, x] of tabCtx) if (x === c) tabCtx.delete(t) }
}
const tabsOf = (args) => { const a = args || {}; return [...new Set([a.tab, ...(Array.isArray(a.actions) ? a.actions.map((x) => x && x.args && x.args.tab) : [])].map(Number).filter(Boolean))] }
// um pedido por aba: o Jarbas já manda assim; aqui vale para o login, que só descobre a aba dele no caminho
async function hold(tabs, c) {
  const t0 = Date.now()
  while (tabs.some((t) => tabCtx.has(t) && tabCtx.get(t) !== c)) {
    if (c.job.dead) throw new Error('interrompido')
    if (c.job.op === 'close' && Date.now() - t0 > CLOSE_MS) throw new Error('a aba está ocupada com outro pedido; tente fechar de novo quando ele acabar')
    await sleep(50)
  }
  if (c.job.dead) throw new Error('interrompido')
  for (const t of tabs) tabCtx.set(t, c)
}
async function runOp(op, job, c) {
  if (op === 'login') return signIn(job, c)
  if (!Object.hasOwn(OPS, op)) return { error: 'falha', detail: `operação desconhecida: ${op}` }
  const tab = Number((job.args || {}).tab)
  const dialogs = () => { // alert/confirm que apareceram nesta ação (fechados no evento)
    const a = attached.get(tab), d = a && a.dialogs ? a.dialogs.splice(0) : []
    return webSeen.has(tab) ? d.map((x) => ({ ...x, message: scrub(x.message) })) : d
  }
  const downloads = () => { // o que a aba tentou baixar nesta ação; bloqueado se não veio download:true
    const a = attached.get(tab), d = a && a.downloads ? a.downloads.splice(0) : []
    return d.map(({ id, ...x }) => ({ ...x,
      ...(x.state === 'bloqueado' ? { hint: 'para baixar, peça ao usuário e repita o browser_click com download:true' } : {}),
      url: webSeen.has(tab) ? scrubUrl(x.url) : x.url }))
  }
  try {
    const data = plainTitle(await OPS[op](job.args || {}, c))
    const d = dialogs(), dl = downloads()
    const extra = { ...(d.length ? { dialogs: d } : {}), ...(dl.length ? { downloads: dl } : {}) }
    return { result: 'ok', data: Object.keys(extra).length && data && typeof data === 'object' && !Array.isArray(data) ? { ...data, ...extra } : data }
  } catch (e) {
    const d = dialogs()
    return { error: e instanceof Refused ? 'recusado' : 'falha', detail: await errText(e, (job.args || {}).tab) + (d.length ? ` (diálogo ${d[0].type} "${d[0].message}" ${d[0].closed})` : '') }
  }
}

// quem é este navegador: id guardado no perfil (cada perfil/Chrome tem o seu) e um nome para a lista
let me = null
async function whoami() {
  if (me) return me
  let { browserId: id } = await chrome.storage.local.get('browserId')
  if (!id) { id = crypto.randomUUID().replace(/-/g, '').slice(0, 12); await chrome.storage.local.set({ browserId: id }) }
  const ua = navigator.userAgentData || {}
  const brand = (ua.brands || []).map((b) => b.brand).find((b) => !/not.?a.?brand|chromium/i.test(b)) || 'Chrome'
  me = { id, name: brand + (ua.platform ? ' · ' + ua.platform : '') + ' · ' + id.slice(0, 4) }
  return me
}

// o pedido que passa do limite: solta o depurador das abas dele (o que estava preso falha) e a fila anda
async function runLimited(job) {
  let timer
  const late = new Promise((r) => { timer = setTimeout(() => r(null), JOB_MS) })
  const out = await Promise.race([run(job).catch((e) => ({ error: 'falha', detail: String((e && e.message) || e).slice(0, 300) })), late])
  clearTimeout(timer)
  if (out) return out
  job.dead = true // o lote e a espera param na próxima volta, em vez de agir junto com o pedido seguinte
  const mine = [...tabCtx].filter(([, c]) => c.job === job).map(([t]) => t)
  for (const tab of mine) {
    tabCtx.delete(tab)
    attached.delete(tab)
    await within(chrome.debugger.detach({ tabId: tab }), 1000)
  }
  return { error: 'falha', detail: `passou de ${JOB_MS / 1000} s e foi interrompido` }
}
const BOOT = crypto.randomUUID() // muda quando o Chrome reinicia a extensão: o Jarbas sabe que o que estava em andamento se perdeu
const LANES = 12 // pedidos ao mesmo tempo, cada um numa aba; quase todos só esperam a página
let running = false, active = 0, draining = false
async function serve(job, headers) {
  try {
    const out = await runLimited(job)
    const send = () => fetch(JARBAS + '/api/ext/result', { method: 'POST', headers, body: JSON.stringify({ id: job.id, ...out }) })
    await send().catch(() => sleep(500).then(send))
  } catch (e) { /* Jarbas fora do ar: quem pediu desiste pelo prazo */ } finally { active-- }
}
async function loop() {
  await detachIdle()
  if (running) return
  running = true
  try {
    if (!(await consented())) return // sem o seu "Permitir" (consent.html), nem procura o Jarbas
    await findJarbas()
    for (const end = Date.now() + 10 * 60 * 1000; Date.now() < end && !draining;) { // ~10 min (por tempo: a tela ao vivo gasta vários pedidos por segundo); o alarme recomeça
      if (active >= LANES) { await sleep(50); continue }
      const w = await whoami()
      const headers = { ...HEADERS, 'X-Jarbas-Browser': w.id, 'X-Jarbas-Browser-Name': encodeURIComponent(w.name), 'X-Jarbas-Boot': BOOT }
      const r = await fetch(JARBAS + '/api/ext/next', { method: 'POST', headers, body: '{}' })
      if (!r.ok) break
      const { job } = await r.json()
      if (!job) { await detachIdle(); continue }
      active++
      serve(job, headers)
    }
  } catch (e) { /* Jarbas fora do ar: o alarme tenta de novo */ } finally {
    running = false
  }
}

chrome.alarms.create('jarbas', { periodInMinutes: 0.5 })
chrome.alarms.onAlarm.addListener(loop)
chrome.runtime.onStartup.addListener(loop)
chrome.runtime.onInstalled.addListener(async () => { if (await consented()) loop(); else askConsent() })
chrome.storage.onChanged.addListener((c, area) => { if (area === 'local' && c.consent) loop() })
loop()


// ---- painel lateral: servidores do srv, seletor de elemento e pedido de correção (ícone, ⌥⇧J ou ⌥⇧E) ----
chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {})
const pick = { tab: null, last: null }

const OFF = () => t('Jarbas is off until you allow it to read pages.')
async function pickStart(tabId) {
  if (!(await consented())) return { error: OFF() }
  pick.tab = tabId
  pick.last = null
  try {
    await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, files: ['describe.js', 'picker.js'] })
    return { ok: true }
  } catch (e) {
    return { error: t('Cannot select in this tab (Chrome page, store or local file).') }
  }
}
const toB64 = (buf) => {
  const u = new Uint8Array(buf); let s = ''
  for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000))
  return btoa(s)
}
async function crop(dataUrl, rect, dpr) {
  const bmp = await createImageBitmap(await (await fetch(dataUrl)).blob())
  const pad = 12
  const sx = Math.max(0, Math.floor((rect.x - pad) * dpr)), sy = Math.max(0, Math.floor((rect.y - pad) * dpr))
  const sw = Math.min(bmp.width - sx, Math.ceil((rect.w + pad * 2) * dpr)), sh = Math.min(bmp.height - sy, Math.ceil((rect.h + pad * 2) * dpr))
  if (sw < 2 || sh < 2) return null
  const c = new OffscreenCanvas(sw, sh)
  c.getContext('2d').drawImage(bmp, sx, sy, sw, sh, 0, 0, sw, sh)
  return 'data:image/png;base64,' + toB64(await (await c.convertToBlob({ type: 'image/png' })).arrayBuffer())
}
// o iframe onde o elemento está: soma a posição dele na página de cima (um nível; o comum nas telas do Nectar)
async function frameOffset(tabId, frameId, url) {
  if (!frameId) return { x: 0, y: 0, frame: null }
  try {
    const res = await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: (want) => {
      const clean = (u) => String(u || '').split('#')[0]
      for (const f of document.querySelectorAll('iframe, frame')) {
        if (clean(f.src) === clean(want)) {
          const r = f.getBoundingClientRect(), cs = getComputedStyle(f)
          return { x: r.left + parseFloat(cs.borderLeftWidth || 0) + parseFloat(cs.paddingLeft || 0), y: r.top + parseFloat(cs.borderTopWidth || 0) + parseFloat(cs.paddingTop || 0) }
        }
      }
      return null
    }, args: [url] })
    const hit = res.find((r) => r.result && r.frameId === 0) || res.find((r) => r.result)
    return { ...(hit ? hit.result : { x: 0, y: 0 }), frame: url }
  } catch (e) { return { x: 0, y: 0, frame: url } }
}
async function vueFile(tabId, frameId, selector) {
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId, frameIds: [frameId || 0] }, world: 'MAIN', args: [selector], func: (sel) => {
      let e = document.querySelector(sel)
      for (; e; e = e.parentElement) {
        let c = e.__vueParentComponent
        while (c && !(c.type && c.type.__file)) c = c.parent
        if (c) return c.type.__file
      }
      return null
    } })
    return r && r.result ? String(r.result).replace(/^.*?\/(src\/)/, '$1') : null
  } catch (e) { return null }
}
async function shoot(tabId, desc, frameId) {
  if (!(await consented())) throw new Error(OFF())
  const tab = await chrome.tabs.get(tabId)
  const off = await frameOffset(tabId, frameId, desc && desc.url)
  if (desc && !desc.vue) desc.vue = await vueFile(tabId, frameId, desc.selector)
  if (desc && off.frame) { desc.frame = off.frame; desc.rect = { ...desc.rect, x: desc.rect.x + off.x, y: desc.rect.y + off.y } }
  await chrome.tabs.sendMessage(tabId, { jarbas: 'pin-hide' }).catch(() => {})
  await sleep(80)
  let tela
  try { tela = await chrome.tabs.captureVisibleTab(tab.windowId, { format: 'jpeg', quality: 85 }) } finally {
    chrome.tabs.sendMessage(tabId, { jarbas: 'pin-show' }).catch(() => {})
  }
  const [vw, vh, dpr] = (await chrome.scripting.executeScript({ target: { tabId }, func: () => [innerWidth, innerHeight, devicePixelRatio] }))[0].result
  const ponto = desc ? await crop(tela, desc.rect, dpr) : null
  return { url: tab.url, title: unmark(tab.title || ''), desc: desc ? { ...desc, viewport: { w: vw, h: vh }, dpr } : null, shots: { ponto, tela } }
}

// os erros da aba para o pedido, como o pedidos.page_errors do jarbasd: só existe se o Jarbas já ouvia a aba (depurador ligado)
function pageErrors(tabId) {
  const a = attached.get(tabId)
  if (!a) return []
  const now = Date.now(), win = 120000, one = (s) => { s = String(s || '').split(/\s+/).join(' ').trim(); return s.length <= 200 ? s : s.slice(0, 199) + '…' }
  const out = []
  for (const c of a.console) if (['error', 'exception', 'assert'].includes(c.type) && now - (c.at || 0) <= win) { const l = String(c.text || '').trim().split('\n')[0]; if (l) out.push(one(l)) }
  for (const r of a.network.values()) {
    if (r.at && now - r.at > win) continue
    const bad = r.failed || (r.status >= 400 && r.status)
    if (bad) out.push(one(`${r.method || 'GET'} ${String(r.url || '').replace(/^https?:\/\/[^/]+/, '') || r.url} → ${bad}`))
  }
  return [...new Set(out.slice(-5))]
}

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (!m || typeof m.jarbas !== 'string') return
  const fromPage = !!sender.tab // o picker roda na página; o resto só vale vindo do painel (página da própria extensão)
  if (!fromPage && sender.id !== chrome.runtime.id) return
  if (fromPage && m.jarbas === 'picked' && sender.tab.id === pick.tab) {
    const tabId = sender.tab.id
    chrome.tabs.sendMessage(tabId, { jarbas: 'pick-stop' }).catch(() => {})
    shoot(tabId, m.desc, sender.frameId).then((r) => { pick.last = { tabId, ...r }; chrome.runtime.sendMessage({ jarbas: 'pick-result', ...pick.last }).catch(() => {}) },
      (e) => chrome.runtime.sendMessage({ jarbas: 'pick-error', error: String((e && e.message) || e) }).catch(() => {}))
    return
  }
  if (fromPage && m.jarbas === 'pick-cancel' && sender.tab.id === pick.tab) {
    chrome.tabs.sendMessage(sender.tab.id, { jarbas: 'pick-clear' }).catch(() => {})
    chrome.runtime.sendMessage({ jarbas: 'pick-cancelled' }).catch(() => {})
    return
  }
  if (fromPage) return
  if (m.jarbas === 'pick-start') { pickStart(m.tabId).then(reply); return true }
  if (m.jarbas === 'pick-clear') { if (pick.tab) chrome.tabs.sendMessage(pick.tab, { jarbas: 'pick-clear' }).catch(() => {}); pick.last = null; reply({ ok: true }); return }
  if (m.jarbas === 'pick-last') { reply(pick.last); return }
  if (m.jarbas === 'pin-label' || m.jarbas === 'pin-drop') { if (pick.tab) chrome.tabs.sendMessage(pick.tab, { jarbas: m.jarbas, n: Number(m.n) }).catch(() => {}); reply({ ok: true }); return }
  if (m.jarbas === 'page-errors') { reply(pageErrors(Number(m.tabId))); return }
  if (m.jarbas === 'shot-page') { shoot(m.tabId, null, 0).then((r) => { pick.tab = m.tabId; pick.last = { tabId: m.tabId, ...r }; reply(pick.last) }, (e) => reply({ error: String((e && e.message) || e) })); return true }
})
chrome.commands.onCommand.addListener(async (name, tab) => {
  if (name !== 'selecionar' || !tab) return
  chrome.sidePanel.open({ windowId: tab.windowId }).catch(() => {}) // atalho conta como gesto seu: o Chrome deixa abrir
  const r = await pickStart(tab.id)
  if (r.error) chrome.runtime.sendMessage({ jarbas: 'pick-error', error: r.error }).catch(() => {})
  else chrome.runtime.sendMessage({ jarbas: 'pick-started', tabId: tab.id }).catch(() => {})
})
