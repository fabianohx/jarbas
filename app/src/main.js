import { createApp } from 'vue'
import App from './App.vue'
import ArtifactPage from './ArtifactPage.vue'
import { firme, segura } from './firme.js'
import './style.css'
import { vigiaTema } from './temas.js'

// /a e /a/<id>: o visualizador de artefatos, página à parte do app principal
createApp(/^\/a(\/|$)/.test(location.pathname) ? ArtifactPage : App).mixin(firme).mount('#app')
segura()
vigiaTema()
