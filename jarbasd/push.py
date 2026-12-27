"""Aviso no celular por Web Push (RFC 8291 aes128gcm + VAPID RFC 8292), sem serviço de terceiros além do push do aparelho."""
import base64
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import i18n
from .classify import HOME

VAPID = HOME / "vapid.json"
SUBS = HOME / "push.json"
SENT = HOME / "pushed.json"
SUBJECT = "mailto:jarbas@example.com"  # genérico: o serviço de push não precisa saber quem é você
_lock = threading.Lock()


def b64e(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64d(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _raw_public(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def vapid():
    """(chave privada, chave pública em base64url); cria e guarda na primeira vez, só legível por você."""
    if VAPID.exists():
        d = json.loads(VAPID.read_text())
        key = ec.derive_private_key(int.from_bytes(b64d(d["private"]), "big"), ec.SECP256R1())
    else:
        HOME.mkdir(parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        d = {"private": b64e(key.private_numbers().private_value.to_bytes(32, "big"))}
        fd = os.open(VAPID, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
    return key, b64e(_raw_public(key))


def _hkdf(salt, ikm, info, length):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload, p256dh, auth, _as_key=None, _salt=None):
    """Corpo aes128gcm de uma mensagem para a assinatura (p256dh e auth em base64url)."""
    ua_public = b64d(p256dh)
    as_key = _as_key or ec.generate_private_key(ec.SECP256R1())
    as_public = _raw_public(as_key)
    secret = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = _hkdf(b64d(auth), secret, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = _salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(as_public)) + as_public + body


def jwt(endpoint, key, now=None):
    u = urlparse(endpoint)
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int((now or time.time()) + 12 * 3600), "sub": SUBJECT}
    head = b64e(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64e(json.dumps(claims, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"{head}.{body}.{b64e(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def subscriptions():
    try:
        return json.loads(SUBS.read_text())
    except (OSError, ValueError):
        return []


def _save_subs(subs):
    HOME.mkdir(parents=True, exist_ok=True)
    fd = os.open(SUBS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(subs, f)


def subscribe(sub, device=""):
    endpoint = sub.get("endpoint", "")
    keys = sub.get("keys") or {}
    if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError(i18n.t("invalid subscription"))
    with _lock:
        subs = [s for s in subscriptions() if s["endpoint"] != endpoint]
        subs.append({"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]},
                     "device": device[:120], "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        _save_subs(subs)
    return len(subs)


def send_one(sub, message, ttl=3600):
    key, public = vapid()
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), sub["keys"]["p256dh"], sub["keys"]["auth"])
    req = urllib.request.Request(sub["endpoint"], data=body, method="POST", headers={
        "Authorization": f"vapid t={jwt(sub['endpoint'], key)}, k={public}",
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
        "TTL": str(ttl), "Urgency": "high",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError):
        return 0


def send_all(message):
    """Manda para todos os aparelhos; tira os que o serviço diz que não existem mais (404/410)."""
    results, gone = [], []
    for sub in subscriptions():
        status = send_one(sub, message)
        results.append({"device": sub.get("device", ""), "status": status})
        if status in (404, 410):
            gone.append(sub["endpoint"])
    if gone:
        with _lock:
            _save_subs([s for s in subscriptions() if s["endpoint"] not in gone])
    return results


def message_for(p):
    """O aviso leva o contexto: a pergunta e o que o Jarbas recomenda."""
    body = p.get("question") or i18n.t("A session needs you.")
    choice = (p.get("jarbas") or {}).get("choice")
    if p.get("stuck"):
        body = i18n.t("Stuck: {why}. Needs you.", why=p.get("autoHeld") or i18n.t("the goal is not moving"))
    elif p.get("autoAnswer"):
        body += "\n" + i18n.t("I will answer “{answer}” in 1 min. Tap to cancel.", answer=p["autoAnswer"])
    elif choice:
        body += "\n" + i18n.t("Jarbas recommends: {choice}", choice=choice)
    return {"title": p.get("name") or "Jarbas", "body": body[:240], "tag": p["sessionId"],
            "url": f"/?open={p['sessionId']}"}


def _sent():
    try:
        return json.loads(SENT.read_text())
    except (OSError, ValueError):
        return None


def notify_new(pending, sender=None):
    """Um aviso por pergunta nova (sessão + since). Na primeira vez só marca o que já existe, sem avisar.
    Devolve [(pendência, resultado do envio por aparelho)]."""
    sender = sender or send_all
    keys = [f"{p['sessionId']}|{p.get('since')}" for p in pending]
    with _lock:
        sent = _sent()
        first = sent is None
        sent = sent or []
        new = [p for p, k in zip(pending, keys) if k not in sent and p.get("question")]
        SENT.parent.mkdir(parents=True, exist_ok=True)
        _grava_sent(sent + [k for p, k in zip(pending, keys) if k not in sent])
    if first:
        return []
    return [(p, sender(message_for(p))) for p in new]


def _grava_sent(keys):
    tmp = SENT.with_suffix(".tmp")  # cortado no meio, pareceria a 1ª vez e a pergunta nova sairia sem aviso
    tmp.write_text(json.dumps(keys[-500:]))
    tmp.replace(SENT)


def mark_seen(keys):
    """Marca perguntas já abertas como avisadas: ligar uma sessão ou passar para "todas" não dispara uma rajada."""
    with _lock:
        sent = _sent() or []
        SENT.parent.mkdir(parents=True, exist_ok=True)
        _grava_sent(sent + [k for k in keys if k not in sent])
