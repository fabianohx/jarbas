import { createApp } from 'vue'
import App from './App.vue'
import ArtifactPage from './ArtifactPage.vue'
import './style.css'

// /a e /a/<id>: o visualizador de artefatos, página à parte do app principal
createApp(/^\/a(\/|$)/.test(location.pathname) ? ArtifactPage : App).mount('#app')
