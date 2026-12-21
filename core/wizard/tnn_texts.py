"""
Station texts of the 'switch from TNN' wizard (W17 phase 2, DEV-Wizard; writer and config by DEV-CLI:
cfg/station_text_cfg.py, CLI>PLAN-WIZARD-2). Tk-free.

TNN keeps its texts as files next to the start file: CTEXT.TXT (connect text), CTEXT.<port> (extra text of
the port, it is APPENDED to the connect text, TNN send_ctext) and INFO.TXT (info text). They become texts of
the node station in PoPT:
  CTEXT.TXT  -> <Node>.ctx
  INFO.TXT   -> <Node>.itx
  CTEXT.<n>  -> variant 'tnnport<n>' (<Node>.tnnport<n>.ctx) on the PoPT port that TNN port n is mapped to,
                port_mode 'append' (exactly the TNN behaviour)
An existing text is only replaced with the 'overwrite' tick. A port text is left for the list when its TNN port
is not mapped, when two TNN ports go to the same PoPT port, when the station would get more than MAX_VARIANTS
variants, or when the station already has port variants that replace the text (port_mode 'replace'): switching
those to 'append' would change them.
"""
from __future__ import annotations

import os

MAX_TEXT_BYTES = 64 * 1024
PREFIX = 'tnnport'
# reasons a text is not taken over (shown in the checklist)
SKIP_EXISTS, SKIP_UNMAPPED, SKIP_DOUBLE, SKIP_FULL, SKIP_MODE = 'exists', 'unmapped', 'double', 'full', 'mode'


def variant(tnn_port: int) -> str:
    return f'{PREFIX}{int(tnn_port)}'


def _read(path):
    """ -> text or None (missing, too big, not text). latin-1 like the TNB. """
    try:
        if os.path.getsize(path) > MAX_TEXT_BYTES:
            return None
        with open(path, 'rb') as fh:
            data = fh.read(MAX_TEXT_BYTES + 1)
    except OSError:
        return None
    if b'\x00' in data:
        return None
    return data.decode('latin-1').replace('\r\n', '\n')


def scan(path: str) -> dict:
    """ The TNN texts in the folder of path (a file in it or the folder itself):
    {'ctx': (file name, text) or None, 'itx': ..., 'ports': {tnn port: (file name, text)}, 'bad': [file name]} """
    out = {'ctx': None, 'itx': None, 'ports': {}, 'bad': []}
    path = str(path or '').strip()
    if not path:
        return out
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    try:
        names = sorted(os.listdir(folder or '.'))
    except OSError:
        return out
    for name in names:
        low = name.lower()
        if low == 'ctext.txt':
            key = 'ctx'
        elif low == 'info.txt':
            key = 'itx'
        elif low.startswith('ctext.') and low[6:].isdigit():
            key = int(low[6:])
        else:
            continue
        text = _read(os.path.join(folder, name))
        if text is None:
            out['bad'].append(name)
        elif isinstance(key, int):
            out['ports'][key] = (name, text)
        else:
            out[key] = (name, text)
    return out


def found_names(found: dict) -> list:
    names = [found[k][0] for k in ('ctx', 'itx') if found.get(k)]
    return names + [found['ports'][n][0] for n in sorted(found.get('ports') or {})]


def jobs(found: dict, pmap: dict, old_cfg: dict, exists, overwrite: bool) -> tuple:
    """ -> ([job], [(file name, reason, extra)]); job = dict(kind, variant, text, name, port).
    exists(kind, variant) -> True when the station already has that text file with content. """
    from cfg.station_text_cfg import MAX_VARIANTS
    old_cfg = old_cfg or {}
    todo, skipped = [], []
    for kind in ('ctx', 'itx'):
        item = found.get(kind)
        if not item:
            continue
        if exists(kind, '') and not overwrite:
            skipped.append((item[0], SKIP_EXISTS, ''))
            continue
        todo.append(dict(kind=kind, variant='', text=item[1], name=item[0], port=None))
    ports = found.get('ports') or {}
    if not ports:
        return todo, skipped
    old_ports = dict(old_cfg.get('port_variant') or {})
    if old_ports and old_cfg.get('port_mode', 'replace') != 'append':
        skipped += [(ports[n][0], SKIP_MODE, '') for n in sorted(ports)]
        return todo, skipped
    names = list(old_cfg.get('variants') or [])
    taken = set(old_ports)
    for tnn in sorted(ports):
        name, text = ports[tnn]
        popt = (pmap or {}).get(tnn)
        if popt is None:
            skipped.append((name, SKIP_UNMAPPED, tnn))
            continue
        if popt in taken and old_ports.get(popt) != variant(tnn):
            skipped.append((name, SKIP_DOUBLE, popt))
            continue
        var = variant(tnn)
        if var not in names and len(names) >= MAX_VARIANTS:
            skipped.append((name, SKIP_FULL, MAX_VARIANTS))
            continue
        if exists('ctx', var) and not overwrite:
            skipped.append((name, SKIP_EXISTS, ''))
            continue
        if var not in names:
            names.append(var)
        taken.add(popt)
        todo.append(dict(kind='ctx', variant=var, text=text, name=name, port=popt))
    return todo, skipped


def new_text_cfg(old_cfg: dict, todo: list) -> dict:
    """ The station text config with the port variants of the jobs added (read-modify-write). """
    from cfg.station_text_cfg import normalize_station_text_cfg
    new = dict(old_cfg or {})
    port_jobs = [j for j in todo if j['port'] is not None]
    if not port_jobs:
        return normalize_station_text_cfg(new)
    names = list(new.get('variants') or [])
    ports = dict(new.get('port_variant') or {})
    for job in port_jobs:
        if job['variant'] not in names:
            names.append(job['variant'])
        ports[job['port']] = job['variant']
    new.update(variants=names, port_variant=ports, port_mode='append')
    return normalize_station_text_cfg(new)


def skip_text(name: str, reason: str, extra) -> str:
    """ One line of the checklist (German like the rest of the list). """
    return {
        SKIP_EXISTS: f'{name}: Text gibt es schon, nicht überschrieben (Einstellungen → Station → Texte)',
        SKIP_UNMAPPED: f'{name}: TNN-Port {extra} nicht zugeordnet, Port-Text von Hand',
        SKIP_DOUBLE: f'{name}: PoPT-Port {extra} hat schon einen Port-Text',
        SKIP_FULL: f'{name}: mehr als {extra} Text-Varianten gehen nicht',
        SKIP_MODE: f'{name}: die Station hat Port-Texte, die ersetzen statt anhängen – von Hand',
    }.get(reason, f'{name}: {reason}')
