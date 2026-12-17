"""SAOLA recent layer, compact format v2 (encoder + decoder). Mirrors RecentLayer.kt.

Member `recent_<cc>_<kind>.bin` inside a zip, `kind` = full | delta:
  b'SRL2'  u32 header length  JSON header (UTF-8)  u32 record count  records
Header: country, kind, through, base_through (delta only), window_start, window_end, date_base,
        species [[species_key, scientific_name, group], ...], licences [label, ...], sources [label, ...]
Record (sorted by species index, then gbif key), all integers as zigzag varints unless noted:
  species index · latitude*1e5 (delta to previous record of the same species) ·
  longitude*1e5 (delta, same) · u8 day offset from date_base · u8 licence index ·
  weight (varint) · gbif key (delta to previous record of the same species) · u8 source index
"""
from __future__ import annotations

import datetime as dt, io, json, struct

MAGIC = b'SRL2'
SCALE = 100_000


def _zz(v: int) -> bytes:
    v = (v << 1) ^ (v >> 63)
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_zz(buf: io.BytesIO) -> int:
    shift = result = 0
    while True:
        byte = buf.read(1)
        if not byte:
            raise ValueError('truncated varint')
        b = byte[0]
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            break
        shift += 7
        if shift > 63:
            raise ValueError('varint too long')
    return (result >> 1) ^ -(result & 1)


def encode(header: dict, records: list[tuple]) -> bytes:
    """records: (lat, lon, species_key, scientific, group, date, gbif_key, licence, weight, source)."""
    species = sorted({(r[2], r[3], r[4]) for r in records})
    index = {s[0]: i for i, s in enumerate(species)}
    licences = sorted({r[7] for r in records})
    lic = {l: i for i, l in enumerate(licences)}
    sources = sorted({r[9] for r in records})
    src = {x: i for i, x in enumerate(sources)}
    base = dt.date.fromisoformat(header['window_start'])
    head = dict(header, date_base=base.isoformat(), species=[list(s) for s in species], licences=licences, sources=sources)
    raw_head = json.dumps(head, separators=(',', ':'), ensure_ascii=False).encode()
    out = io.BytesIO()
    out.write(MAGIC + struct.pack('<I', len(raw_head)) + raw_head + struct.pack('<I', len(records)))
    prev_species, plat, plon, pkey = None, 0, 0, 0
    for r in sorted(records, key=lambda r: (index[r[2]], r[6])):
        s = index[r[2]]
        if s != prev_species:
            prev_species, plat, plon, pkey = s, 0, 0, 0
        lat, lon = round(r[0] * SCALE), round(r[1] * SCALE)
        day = (dt.date.fromisoformat(r[5]) - base).days
        if not 0 <= day <= 255 or r[8] < 1:
            raise ValueError('record outside window')
        out.write(_zz(s) + _zz(lat - plat) + _zz(lon - plon) + bytes([day, lic[r[7]]]) + _zz(r[8]) + _zz(r[6] - pkey) + bytes([src[r[9]]]))
        plat, plon, pkey = lat, lon, r[6]
    return out.getvalue()


def decode(data: bytes) -> tuple[dict, list[tuple]]:
    buf = io.BytesIO(data)
    if buf.read(4) != MAGIC:
        raise ValueError('not a SAOLA recent layer')
    (n,) = struct.unpack('<I', buf.read(4))
    head = json.loads(buf.read(n).decode())
    (count,) = struct.unpack('<I', buf.read(4))
    base = dt.date.fromisoformat(head['date_base'])
    species, licences, sources = head['species'], head['licences'], head['sources']
    rows, prev_species, plat, plon, pkey = [], None, 0, 0, 0
    for _ in range(count):
        s = _read_zz(buf)
        if s != prev_species:
            prev_species, plat, plon, pkey = s, 0, 0, 0
        plat += _read_zz(buf); plon += _read_zz(buf)
        day, li = buf.read(1)[0], buf.read(1)[0]
        weight = _read_zz(buf); pkey += _read_zz(buf)
        source = sources[buf.read(1)[0]]
        key, name, group = species[s]
        rows.append((plat / SCALE, plon / SCALE, key, name, group, (base + dt.timedelta(days=day)).isoformat(), pkey, licences[li], weight, source))
    if buf.read(1):
        raise ValueError('trailing bytes')
    return head, rows
