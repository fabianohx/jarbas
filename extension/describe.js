// Descreve um elemento da página para um pedido de correção: seletor único, caminho legível, texto, HTML curto,
// posição na janela e, quando der, o componente (.vue do Vite em dev, ou a tag do componente AngularJS).
// Roda na página: pelo painel (content script, junto do picker.js) e pela tela ao vivo (Runtime.evaluate do background).
// Não pode usar nada de fora dela mesma.
function pgDescribe(el) {
  const document = el.ownerDocument, win = document.defaultView || window // vale também para o elemento de dentro de um iframe
  const esc = (s) => (win.CSS && win.CSS.escape ? win.CSS.escape(s) : String(s).replace(/[^\w-]/g, '\\$&'))
  const NOISE = /^(is-|has-|v-|router-link|ng-|active$|hover$|focus|selected$|open$|show$)/
  const one = (e) => {
    if (e.id && !/\d{4,}/.test(e.id) && document.querySelectorAll('#' + esc(e.id)).length === 1) return '#' + esc(e.id)
    let s = e.tagName.toLowerCase()
    const cls = [...e.classList].filter((c) => !NOISE.test(c) && c.length < 40).slice(0, 2)
    if (cls.length) s += '.' + cls.map(esc).join('.')
    for (const a of ['data-testid', 'data-test', 'name', 'aria-label', 'role', 'type']) {
      const v = e.getAttribute(a)
      if (v && v.length < 40) { s += `[${a}="${v.replace(/["\\]/g, '\\$&')}"]`; break }
    }
    return s
  }
  const parts = []
  let e = el
  while (e && e.nodeType === 1 && e !== document.documentElement) {
    let p = one(e)
    const par = e.parentElement
    if (par && !p.startsWith('#')) {
      let same = []
      try { same = [...par.children].filter((c) => c.matches(p)) } catch (x) { same = [] }
      if (same.length > 1) p += `:nth-of-type(${[...par.children].filter((c) => c.tagName === e.tagName).indexOf(e) + 1})`
    }
    parts.unshift(p)
    let n = 2
    try { n = document.querySelectorAll(parts.join(' > ')).length } catch (x) { n = 2 }
    if (p.startsWith('#') || n === 1) break
    e = par
  }
  const trail = []
  for (let a = el, i = 0; a && a.nodeType === 1 && a !== document.body && i < 6; a = a.parentElement, i++) trail.unshift(one(a))

  let vue = null
  for (let a = el; a && !vue; a = a.parentElement) {
    const insp = a.getAttribute && a.getAttribute('data-v-inspector') // vite-plugin-vue-inspector: arquivo:linha:coluna
    if (insp) { vue = insp; break }
    let c = a.__vueParentComponent // só existe no mundo da página (Vue 3 em dev)
    while (c && !(c.type && c.type.__file)) c = c.parent
    if (c) vue = c.type.__file
  }
  let comp = null // componente AngularJS / web component: a tag com hífen mais próxima
  for (let a = el; a && a !== document.body; a = a.parentElement) if (a.tagName && a.tagName.includes('-')) { comp = a.tagName.toLowerCase(); break }

  const r = el.getBoundingClientRect()
  const full = el.outerHTML || ''
  const html = full.length <= 400 ? full : (el.cloneNode(false).outerHTML || '').replace(/><\/[\w-]+>$/, '>…')
  const text = ((el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('title') || '') + '').replace(/\s+/g, ' ').trim().slice(0, 80)
  return {
    selector: parts.join(' > '), path: trail.join(' › '), text, html: html.slice(0, 600),
    vue: vue ? String(vue).replace(/^.*?\/(src\/)/, '$1') : null, component: comp,
    rect: { x: r.left, y: r.top, w: r.width, h: r.height }, viewport: { w: win.innerWidth, h: win.innerHeight },
    url: win.location.href,
  }
}
