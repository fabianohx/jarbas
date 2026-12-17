import { t } from './i18n.js'

// Riscos no print do ponto: seta, círculo e caneta, em pixels da imagem. O painel da extensão tem a mesma lógica (extension/draw.js).
export const INK = '#ff5900'

export const width = (w) => Math.max(3, Math.round(w / 140))

export function paint(ctx, strokes, w) {
  ctx.strokeStyle = INK
  ctx.lineWidth = width(w)
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  for (const s of strokes) {
    const [a, b] = [s.pts[0], s.pts[s.pts.length - 1]]
    if (!a) continue
    ctx.beginPath()
    if (s.tool === 'circle') {
      ctx.ellipse((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, Math.max(2, Math.abs(b[0] - a[0]) / 2), Math.max(2, Math.abs(b[1] - a[1]) / 2), 0, 0, Math.PI * 2)
    } else if (s.tool === 'arrow') {
      const ang = Math.atan2(b[1] - a[1], b[0] - a[0])
      const head = ctx.lineWidth * 4
      ctx.moveTo(a[0], a[1])
      ctx.lineTo(b[0], b[1])
      for (const d of [-0.5, 0.5]) {
        ctx.moveTo(b[0], b[1])
        ctx.lineTo(b[0] - head * Math.cos(ang + d), b[1] - head * Math.sin(ang + d))
      }
    } else {
      s.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)))
    }
    ctx.stroke()
  }
}

// o print com os riscos, como JPEG em data URL (sem riscos, devolve o print como veio)
export function flatten(src, strokes) {
  if (!strokes || !strokes.length) return Promise.resolve(src)
  return new Promise((resolve, reject) => {
    const im = new Image()
    im.onload = () => {
      const c = document.createElement('canvas')
      c.width = im.naturalWidth
      c.height = im.naturalHeight
      const ctx = c.getContext('2d')
      ctx.drawImage(im, 0, 0)
      paint(ctx, strokes, c.width)
      resolve(c.toDataURL('image/jpeg', 0.9))
    }
    im.onerror = () => reject(new Error(t("Couldn't read the screenshot to draw on it.")))
    im.src = src
  })
}

// um print de referência (arquivo ou colado) em JPEG de no máximo 1600 px, para não pesar no pedido
export function shrink(file, max = 1600) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const im = new Image()
    im.onload = () => {
      const k = Math.min(1, max / Math.max(im.naturalWidth, im.naturalHeight))
      const c = document.createElement('canvas')
      c.width = Math.round(im.naturalWidth * k)
      c.height = Math.round(im.naturalHeight * k)
      c.getContext('2d').drawImage(im, 0, 0, c.width, c.height)
      URL.revokeObjectURL(url)
      resolve(c.toDataURL('image/jpeg', 0.85))
    }
    im.onerror = () => { URL.revokeObjectURL(url); reject(new Error(t('That file is not an image.'))) }
    im.src = url
  })
}
