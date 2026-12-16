#!/bin/zsh
# Chamado pelo launchd (~/Library/LaunchAgents/com.jarbas.manter-no-ar.plist) ao entrar e a cada 5 min.
# srv up é idempotente: no ar → só devolve a URL; caiu → sobe de novo (e o Jarbas avisa a queda no celular).
export PATH="$HOME/bin:$HOME/.nvm/versions/node/v22.22.0/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
PY=/Library/Frameworks/Python.framework/Versions/3.13/bin/python3  # o que tem cryptography (push)
cd "$HOME/Developer/ideas/jarbas" || exit 1
if ! curl -sf -o /dev/null --max-time 5 http://jarbas.localhost/healthz; then
  # morto sem desligar, o portless não desfaz o tailscale serve: a 443 fica apontando para a porta velha
  tailscale serve --https=443 off >/dev/null 2>&1
  echo "$(date '+%F %T') fora do ar: subindo"
fi
echo "$(date '+%F %T') $(srv up -e PORTLESS_TAILSCALE=1 -- $PY -m jarbasd serve 2>&1 | tail -1)"
