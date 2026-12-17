"""Authenticate the exact catalogue bytes; older Android readers ignore the signature field."""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
TRUST = HERE.parent / 'preview/catalog-trust.json'
HEADER = re.compile(rb'^\{"_saola_signature":"([A-Za-z0-9+/=]+)",')


def signature(channel, payload, signed=None):
    if channel not in ('main', 'preview'):
        raise ValueError('Unknown catalogue channel')
    with tempfile.TemporaryDirectory() as tmp:
        message, sig = Path(tmp)/'message', Path(tmp)/'sig'
        message.write_bytes(b'SAOLA catalog v1\n' + channel.encode() + b'\n' + payload)
        if signed is not None:
            sig.write_bytes(base64.b64decode(signed, validate=True))
        subprocess.run(['pwsh','-NoProfile','-File',str(HERE/'catalog_key.ps1'),
                        'sign' if signed is None else 'verify',str(message),str(sig)], check=True)
        return base64.b64encode(sig.read_bytes())


def authenticated(channel, raw):
    match = HEADER.match(raw)
    if match:
        payload = b'{' + raw[match.end():]
        signature(channel, payload, match[1])
    else:
        bootstrap = json.loads(TRUST.read_bytes())['bootstrap'][channel]
        if hashlib.sha256(raw).hexdigest() != bootstrap:
            raise ValueError('Catalogue signature missing or bootstrap checksum changed')
        payload = raw
    return json.loads(payload)


def sign_request(body):
    payload = base64.b64decode(body['content'], validate=True)
    if not payload.startswith(b'{') or '_saola_signature' in json.loads(payload):
        raise ValueError('Unexpected catalogue serialization')
    # A resumable monthly build can be older than a weekly catalogue issued
    # yesterday. Its pack stays immutable, but the catalogue is issued today.
    data = json.loads(payload)
    if re.fullmatch(r'\d{4}\.\d{2}\.\d{2}\.monthly[0-9]+', data.get('catalog_version', '')):
        from datetime import date
        if data['updated'] != date.today().isoformat():
            raise ValueError('Incorrect monthly catalogue date')
        data['catalog_version'] = data['updated'].replace('-', '.') + '.monthly'
        payload = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()
    signed = b'{"_saola_signature":"' + signature(body['branch'],payload) + b'",' + payload[1:]
    body['content'] = base64.b64encode(signed).decode()
