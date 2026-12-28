// Aviso de dados: abre ao instalar. Sem o "Permitir", o background não fala com o Jarbas nem lê página (consented, no i18n.js).
document.documentElement.lang = lang()
for (const el of document.querySelectorAll('[data-t]')) el.textContent = t(el.textContent)
const ask = document.getElementById('ask'), done = document.getElementById('done')
function allowed() { ask.hidden = true; done.textContent = t('Allowed. You can close this tab.') }
document.getElementById('allow').addEventListener('click', async () => { await chrome.storage.local.set({ consent: CONSENT }); allowed() })
document.getElementById('later').addEventListener('click', async () => { const tab = await chrome.tabs.getCurrent(); chrome.tabs.remove(tab.id) })
consented().then((ok) => { if (ok) allowed() })
