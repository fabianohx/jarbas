// Idioma do app: o texto-fonte é inglês; o português vem de locales/pt-BR (um arquivo por tela, chave = texto em inglês).
// Ajustes → Idioma manda ("auto" segue o navegador). O servidor guarda a escolha para avisos e mensagens às sessões.
import { computed, ref } from 'vue'

const parts = import.meta.glob('./locales/pt-BR/*.js', { eager: true, import: 'default' })
const DICTS = { 'pt-BR': Object.assign({}, ...Object.values(parts)) }

export const LANGS = [['auto', 'Automatic'], ['en', 'English'], ['pt-BR', 'Português (Brasil)']]
export const browserLang = () => ((navigator.languages?.[0] || navigator.language || 'en').toLowerCase().startsWith('pt') ? 'pt-BR' : 'en')

const KEY = 'jarbas.idioma'
export const idioma = ref(localStorage.getItem(KEY) || 'auto')
export const lang = computed(() => (idioma.value === 'auto' ? browserLang() : idioma.value))

// a escolha vem do servidor (ajustes.idioma); o localStorage só evita piscar em inglês antes do primeiro /api/state
export function setIdioma(value) {
  if (!value || value === idioma.value) return
  idioma.value = value
  localStorage.setItem(KEY, value)
}

// t('Stop at {time}', { time }) → texto no idioma atual, com {nome} trocado pelos parâmetros
export function t(en, params) {
  const s = DICTS[lang.value]?.[en] ?? en
  return params ? s.replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m)) : s
}

// plural: tn(n, '{n} session', '{n} sessions')
export const tn = (n, one, other, params) => t(n === 1 ? one : other, { n, ...params })

// data e hora no idioma do app
export const locale = () => (lang.value === 'pt-BR' ? 'pt-BR' : 'en-US')
