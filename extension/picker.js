// Seletor de elemento do painel do Jarbas: roda em cada frame da aba (content script, mundo isolado, junto do describe.js).
// Destaca o elemento sob o mouse; clique (ou Enter) escolhe, ↑ sobe para o pai, ↓ volta, Esc sai.
// A escolha vai para o background (que tira o print) e o painel abre o pedido. Nada é digitado na página.
;(() => {
  if (window.__jarbasPicker) { window.__jarbasPicker.start(); return }
  const ORANGE = '#ff5900'
  let host = null, root = null, box = null, tag = null, on = false, cur = null, stack = []
  const pins = [] // os pontos já escolhidos nesta aba: {el, n} (n chega do painel em pin-label)

  function build() {
    if (host && host.isConnected) return
    host = document.createElement('div')
    host.style.cssText = 'all:initial;position:fixed;inset:0;pointer-events:none;z-index:2147483647'
    root = host.attachShadow({ mode: 'closed' })
    const st = document.createElement('style')
    st.textContent = `.b{position:fixed;border:2px solid ${ORANGE};background:rgba(255,89,0,.10);border-radius:3px;box-shadow:0 0 0 2px #fff,0 0 0 4px #080808;display:none;transition:all .06s}
.t{position:fixed;display:none;font:600 11px/1 ui-monospace,Menlo,monospace;background:#080808;color:#fff;padding:5px 7px;border-radius:4px;white-space:nowrap;max-width:60vw;overflow:hidden;text-overflow:ellipsis}
.t i{font-style:normal;color:#ffb08a}
.p{position:fixed;border:2px solid ${ORANGE};border-radius:3px;box-shadow:0 0 0 2px #fff,0 0 0 4px #080808}
.p b{position:absolute;right:-11px;top:-11px;width:20px;height:20px;border-radius:50%;background:${ORANGE};color:#fff;font:700 11px/20px system-ui,sans-serif;text-align:center;box-shadow:0 0 0 2px #fff}
.p b:empty{display:none}`
    box = document.createElement('div'); box.className = 'b'
    tag = document.createElement('div'); tag.className = 't'
    root.append(st, box, tag)
    document.documentElement.appendChild(host)
  }

  const label = (el) => {
    let s = el.tagName.toLowerCase()
    if (el.id) s += '#' + el.id
    else if (el.classList.length) s += '.' + [...el.classList].slice(0, 2).join('.')
    return s
  }
  function show(el) {
    cur = el
    if (!el) { box.style.display = tag.style.display = 'none'; return }
    const r = el.getBoundingClientRect()
    Object.assign(box.style, { display: 'block', left: r.left - 2 + 'px', top: r.top - 2 + 'px', width: r.width + 4 + 'px', height: r.height + 4 + 'px' })
    tag.textContent = ''
    tag.append(label(el) + ' ')
    const i = document.createElement('i'); i.textContent = `${Math.round(r.width)}×${Math.round(r.height)}`
    tag.append(i)
    tag.style.display = 'block'
    const ty = r.top > 26 ? r.top - 26 : r.bottom + 6
    Object.assign(tag.style, { left: Math.max(4, Math.min(r.left, innerWidth - 300)) + 'px', top: ty + 'px' })
  }
  const mine = (e) => e.composedPath && e.composedPath().includes(host)
  function onMove(e) {
    if (!on || mine(e)) return
    const el = e.target
    if (!el || el.nodeType !== 1 || el === document.documentElement) return
    if (el.tagName === 'IFRAME') return show(null) // o iframe tem o picker dele
    if (el !== cur) { stack = []; show(el) }
  }
  function block(e) { if (on && !mine(e)) { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation() } }
  function onClick(e) { if (!on || mine(e)) return; block(e); if (cur) choose(cur) }
  function onKey(e) {
    if (!on) return
    if (e.key === 'Escape') { block(e); stop(); chrome.runtime.sendMessage({ jarbas: 'pick-cancel' }) }
    else if (e.key === 'ArrowUp' && cur && cur.parentElement && cur.parentElement !== document.documentElement) { block(e); stack.push(cur); show(cur.parentElement) }
    else if (e.key === 'ArrowDown' && stack.length) { block(e); show(stack.pop()) }
    else if (e.key === 'Enter' && cur) { block(e); choose(cur) }
  }
  function onOut(e) { if (on && !e.relatedTarget) show(null) } // o mouse saiu deste frame
  function choose(el) {
    const d = pgDescribe(el)
    stop(el)
    chrome.runtime.sendMessage({ jarbas: 'picked', desc: d })
  }
  const EV = ['pointerdown', 'mousedown', 'mouseup', 'pointerup', 'dblclick', 'contextmenu']
  function start() {
    build(); on = true; cur = null; stack = []
    document.documentElement.style.cursor = 'crosshair'
    addEventListener('mousemove', onMove, true)
    addEventListener('click', onClick, true)
    addEventListener('keydown', onKey, true)
    addEventListener('mouseout', onOut, true)
    for (const t of EV) addEventListener(t, block, true)
  }
  function stop(keep) {
    on = false
    if (!box) return
    show(null)
    document.documentElement.style.cursor = ''
    removeEventListener('mousemove', onMove, true)
    removeEventListener('click', onClick, true)
    removeEventListener('keydown', onKey, true)
    removeEventListener('mouseout', onOut, true)
    for (const t of EV) removeEventListener(t, block, true)
    if (keep) { // marca o escolhido enquanto você escreve o pedido no painel; o número vem depois (pin-label)
      const el = document.createElement('div'); el.className = 'p'; el.append(document.createElement('b'))
      const r = keep.getBoundingClientRect()
      Object.assign(el.style, { left: r.left - 2 + 'px', top: r.top - 2 + 'px', width: r.width + 4 + 'px', height: r.height + 4 + 'px' })
      root.append(el)
      pins.push({ el, n: 0 })
    }
  }
  function clear() { stop(); for (const p of pins.splice(0)) p.el.remove() }
  function numberPin(n) { const p = pins.find((x) => !x.n); if (p) { p.n = n; p.el.firstChild.textContent = n } }
  function drop(n) { // o ponto n saiu do pedido: some, e os de depois descem um número
    for (const p of [...pins]) {
      if (p.n === n) { p.el.remove(); pins.splice(pins.indexOf(p), 1) }
      else if (p.n > n) { p.n--; p.el.firstChild.textContent = p.n }
    }
  }
  chrome.runtime.onMessage.addListener((m) => {
    if (!m || m.jarbas === undefined) return
    if (m.jarbas === 'pick-stop') stop()
    else if (m.jarbas === 'pick-clear') clear()
    else if (m.jarbas === 'pin-label') numberPin(m.n)
    else if (m.jarbas === 'pin-drop') drop(m.n)
    else if (m.jarbas === 'pin-hide' && host) host.style.display = 'none'
    else if (m.jarbas === 'pin-show' && host) host.style.display = ''
  })
  window.__jarbasPicker = { start }
  start()
})()
