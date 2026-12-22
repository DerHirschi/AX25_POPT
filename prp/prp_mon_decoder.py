# prp/prp_mon_decoder.py
"""
PRP im Monitor mitlesbar machen (Phase 3a, ROADMAP Abschnitt 3a).

Im Amateurfunk muss jeder mitlesen können. Ein PRP-Frame verteilt sich meist auf mehrere I-Frames,
die Folge-Frames haben keinen Kopf, und der Inhalt ist oft LZHUF-komprimiert. Ein zustandsloser
Monitor zeigt davon nur Binärmüll. Dieser Decoder setzt den Strom je AX.25-Link wieder zusammen
und liefert pro AX.25-Frame eine kleine Beschreibung, die die Monitor-Formatter nur noch ausgeben:

    ax25_frame_conf['prp_mon'] = {
        'dup':   True, wenn dieser I-Frame eine Wiederholung ist (gleiche N(S) + gleicher Inhalt)
        'items': [...]  in der Reihenfolge im Frame:
                 {'k': 'head',  opt, tx, z, len, got, total}         Frame beginnt, noch nicht komplett
                 {'k': 'cont',  opt, tx, z, len, got, total, part}   Folge-Frame eines laufenden PRP-Frames
                 {'k': 'frame', opt, tx, z, len, wire, parts, info}  PRP-Frame komplett (CRC geprüft)
                 {'k': 'abort', opt, got, total}                     angefangener Frame per ABORT verworfen
                 {'k': 'crc',   opt, len}                            CRC falsch -> kein PRP, neu suchen
                 {'k': 'gap',   opt, got, total}                     I-Frame verpasst, Frame unvollständig
                 {'k': 'dgram', opt, answer, service, req_id, counter, req_counter, data, len}
                                                                     PRP-Datagramm im UI-Frame (OPT 40, PRIO 76)
                 {'k': 'dgram_bad', opt, why}                        sieht aus wie OPT 40, ist aber kaputt
                 {'k': 'obj', opt, text}                             Objekt-Frame (OPT 41/42, Anhang C)
                 {'k': 'obj_bad', opt, why}                          sieht aus wie OPT 41/42, ist aber kaputt
        'rest':  bytes, Daten außerhalb von PRP-Frames (normaler Text) - oder b''
    }

Eine Instanz pro Datenquelle (lokale Ports: MON_DECODER; Remote-Monitor: je PRP-Verbindung).
Schlüssel ist Port + From + To (richtungsgetrennt), nur I-Frames mit PID F0.
Grenzen: Frame ≤ 64 kB, Dekompression ≤ 64 kB Ergebnis, höchstens MAX_LINKS Links, Ablauf nach
LINK_EXPIRE s ohne Daten. Thread-sicher (Port-Threads).
"""
import json
import threading
import time
import zlib
from collections import OrderedDict, deque

from fnc.crc_fnc import crc16_ccitt
from fnc.lzhuf import LZHUF_Comp, MAX_S_PRP
from prp.prp_const import (PRP_FLAG, PRP_FEND, PRP_ABORT_FRAME, PRP_CTL_TAB, PRP_FESC_TFEND, PRP_FESC_TFESC,
                           PRP_FESC)
from prp.prp_dec_fnc import unpack_6bit_int_and_bool
from prp.prp_rx_budget import SpendWindow

MAX_LINKS       = 64
LINK_EXPIRE     = 600          # s
MAX_FRAME       = 64 * 1024    # Bytes auf dem Band
MAX_DECOMP      = 64 * 1024    # Bytes nach LZHUF (Schutz vor Dekompressionsbomben / CPU im Port-Thread)
DUP_WINDOW      = 7            # N(S) wiederholt sich frühestens nach 8 Frames
INFO_TEXT_MAX   = 4000         # so viel Klartext höchstens in info['lines']
MON_LZ_OUT      = 256 * 1024   # LZHUF je Decoder und 60 s: Bytes (SECURITY>PRP-38 SOLL-2, wie vor dem Login)
MON_LZ_S        = 10.0         # LZHUF je Decoder und 60 s: Sekunden

OPT_CLI_ESC = 62
OPT_BATCH   = 63
OPT_ADMIN   = 27
OPT_LOG     = 28
OPT_STATE   = 26

_KNOWN_OPTS = set(range(20)) | set(PRP_CTL_TAB)


def opt_name(opt: int) -> str:
    if opt < 20:
        return f'Remote-Mon P{opt}'
    name = PRP_CTL_TAB.get(opt, f'OPT {opt}')
    return name[4:] if name.startswith('PRP-') else name


def _unescape(data: bytes) -> bytes:
    return bytes(data).replace(PRP_FESC_TFEND, PRP_FEND).replace(PRP_FESC_TFESC, PRP_FESC)


def _hms(ts):
    return ts.strftime('%H:%M:%S') if ts else '--:--:--'


def _lzhuf_size(data: bytes):
    return int.from_bytes(bytes(data[:4]), 'little') if len(data) >= 4 else 0


class _Link:
    __slots__ = ('buf', 'need', 'opt', 'tx', 'z', 'len', 'parts', 'recent', 'recent_prp', 'last', 'last_ns',
                 'tail', 'chk')

    def __init__(self):
        self.buf = bytearray()       # laufendes PRP-Frame ab Flag
        self.need = 0                # Gesamtlänge (Header + Payload + CRC), 0 = Kopf noch nicht da
        self.opt = self.tx = self.z = self.len = None
        self.parts = 0
        self.recent = deque(maxlen=DUP_WINDOW)
        self.recent_prp = deque(maxlen=DUP_WINDOW)   # Signaturen der Frames mit PRP-Anteil
        self.last = 0.0
        self.last_ns = None
        self.tail = b''              # letztes Byte 0x8D: evtl. halbes Flag
        self.chk = 5                 # bis hierhin ist das Escaping geprüft

    def reset(self):
        self.buf = bytearray()
        self.need = 0
        self.chk = 5
        self.opt = self.tx = self.z = self.len = None
        self.parts = 0


class PRPMonDecoder:
    def __init__(self):
        self._links = OrderedDict()
        self._lock = threading.Lock()
        self._sm = None
        self._lz_lock = threading.Lock()
        self._lz_window = SpendWindow(MON_LZ_OUT, MON_LZ_S)   # unpack budget of this decoder

    # ======================================================================
    def feed(self, conf: dict):
        """
        Einen Monitor-Frame verarbeiten. Setzt conf['prp_mon'] (oder nichts, wenn kein PRP-Bezug)
        und gibt die Beschreibung zurück.
        """
        from ax25.ax25_util.ax25monitor import eax_mon_view
        src, _marker = eax_mon_view(conf)     # EAX frame of other stations: modulo-128 reading (P0)
        modulo = 128 if src is not conf else 8
        if src.get('ctl_flag') == 'UI':
            return self._feed_ui(conf, src)
        if src.get('ctl_flag') != 'I' or src.get('pid_hex') != '0xf0':
            return None
        payload = bytes(src.get('payload') or b'')
        if not payload:
            return None
        # Richtung gehört zum Schlüssel: bei Loopback/eigenen Verbindungen erscheint derselbe Frame als
        # TX und als RX - das sind zwei Kopien, keine Wiederholung (sonst 'repeated frame' statt Inhalt)
        key = (conf.get('port'), bool(conf.get('tx')), conf.get('from_call_str'), conf.get('to_call_str'))
        now = time.time()
        with self._lock:
            self._expire(now)
            link = self._links.get(key)
            if link is None:
                # Nur Links anlegen, auf denen PRP vorkommt - sonst bleibt der Monitor unberührt
                if PRP_FLAG not in payload and not payload.endswith(PRP_FEND):
                    return None
                link = _Link()
                self._links[key] = link
                while len(self._links) > MAX_LINKS:
                    self._links.popitem(last=False)
            self._links.move_to_end(key)
            link.last = now
            ns = src.get('ctl_ns')
            sig = (ns, zlib.crc32(payload))
            if sig in link.recent:
                if sig not in link.recent_prp:
                    return None           # wiederholter Klartext: normal anzeigen wie immer
                res = {'dup': True, 'items': [], 'rest': b''}
                conf['prp_mon'] = res
                return res
            items = []
            if (ns is not None and link.last_ns is not None and link.need
                    and ns != (link.last_ns + 1) % modulo):
                items.append({'k': 'gap', 'opt': link.opt, 'got': len(link.buf), 'total': link.need})
                link.reset()
            link.recent.append(sig)
            link.last_ns = ns
            rest = self._scan(link, payload, items)
            pending = bool(link.buf or link.tail)
            # nur Frames mit PRP-Anteil gelten bei Wiederholung als 'schon gezeigt'
            if items or pending or len(rest) < len(payload):
                link.recent_prp.append(sig)
        if not items and not pending:
            return None
        res = {'dup': False, 'items': items, 'rest': rest}
        conf['prp_mon'] = res
        return res

    @staticmethod
    def _feed_ui(conf, src):
        """ PRP over UI (OPT 40): one datagram = one UI frame, no link state. Everyone can read it (header and
        data are plain, the tag only proves the origin). """
        from prp.prp_ui.frame import PRP_OPT_UI_DGRAM, decode, is_ui_dgram
        from prp.prp_ui import obj_frame
        payload = bytes(src.get('payload') or b'')
        if src.get('pid_hex') != '0xf0':
            return None
        if obj_frame.is_obj_frame(payload):
            opt = obj_frame.frame_opt(payload)
            try:
                item = {'k': 'obj', 'opt': opt, 'text': obj_monitor_text(payload, src.get('to_call_str'))}
            except ValueError as ex:
                item = {'k': 'obj_bad', 'opt': opt, 'why': str(ex)}
            res = {'dup': False, 'items': [item], 'rest': b''}
            conf['prp_mon'] = res
            return res
        if not is_ui_dgram(payload):
            return None
        try:
            dg = decode(payload)
        except ValueError as ex:
            item = {'k': 'dgram_bad', 'opt': PRP_OPT_UI_DGRAM, 'why': str(ex)}
        else:
            item = {'k': 'dgram', 'opt': PRP_OPT_UI_DGRAM, 'answer': dg.answer, 'service': dg.service,
                    'req_id': dg.req_id, 'counter': dg.counter, 'req_counter': dg.req_counter,
                    'data': bytes(dg.data), 'len': len(dg.data)}
        res = {'dup': False, 'items': [item], 'rest': b''}
        conf['prp_mon'] = res
        return res

    def _expire(self, now):
        for k in [k for k, l in self._links.items() if now - l.last > LINK_EXPIRE]:
            del self._links[k]

    # ======================================================================
    def _scan(self, link: _Link, data: bytes, items: list) -> bytes:
        """ Daten eines I-Frames in den Link-Strom; gibt die Nicht-PRP-Bytes zurück """
        rest = bytearray()
        if link.tail:
            data = link.tail + data
            link.tail = b''
        if link.buf:
            link.parts += 1
        abort_len = len(PRP_ABORT_FRAME)
        i, n = 0, len(data)
        while i < n:
            if not link.buf:
                # == außerhalb eines Frames: Flag suchen
                pos = data.find(PRP_FLAG, i)
                if pos == -1:
                    if data[-1:] == PRP_FEND:          # halbes Flag am Ende
                        rest += data[i:-1]
                        link.tail = data[-1:]
                    else:
                        rest += data[i:]
                    break
                rest += data[i:pos]
                link.buf = bytearray(data[pos:pos + 2])
                link.parts = 1
                i = pos + 2
                continue
            if not link.need:
                # == Kopf vervollständigen
                take = min(5 - len(link.buf), n - i)
                link.buf += data[i:i + take]
                i += take
                if len(link.buf) < 5:
                    break
                if not self._header(link):
                    # Kein gültiger Kopf: das Flag war Daten, ab dem zweiten Byte weitersuchen
                    data = bytes(link.buf[1:]) + data[i:]
                    rest += link.buf[:1]
                    link.reset()
                    i, n = 0, len(data)
                    continue
            # == ABORT innerhalb des angefangenen Frames (auch über die I-Frame-Grenze hinweg)?
            remaining = link.need - len(link.buf)
            back = min(len(link.buf) - 5, abort_len - 1)
            probe = bytes(link.buf[len(link.buf) - back:]) + data[i:i + remaining + abort_len - 1]
            apos = probe.find(PRP_ABORT_FRAME)
            if apos != -1 and apos - back < remaining:
                items.append({'k': 'abort', 'opt': link.opt, 'got': len(link.buf) + max(0, apos - back),
                              'total': link.need})
                link.reset()
                i += apos - back + abort_len
                continue
            take = min(remaining, n - i)
            link.buf += data[i:i + take]
            i += take
            if not self._escaping_ok(link):
                # Phantom-Kopf im Klartext: verschluckte Bytes wieder als Text ausgeben
                items.append({'k': 'crc', 'opt': link.opt, 'len': link.len})
                data = bytes(link.buf[1:]) + data[i:]
                rest += link.buf[:1]
                link.reset()
                i, n = 0, len(data)
                continue
            if len(link.buf) < link.need:
                items.append({'k': 'head' if link.parts == 1 else 'cont', 'opt': link.opt, 'tx': link.tx,
                              'z': link.z, 'len': link.len, 'got': len(link.buf), 'total': link.need,
                              'part': link.parts})
                break
            if not self._complete(link, items):
                data = bytes(link.buf[1:]) + data[i:]
                rest += link.buf[:1]
                link.reset()
                i, n = 0, len(data)
        return bytes(rest)

    @staticmethod
    def _escaping_ok(link: _Link) -> bool:
        """ Im Payload gibt es kein rohes 0x8D, und 0x8F steht nur vor 0x92/0x9B """
        end = min(len(link.buf), 5 + link.len)
        seg = link.buf[link.chk:end]
        if PRP_FEND[0] in seg:
            return False
        j = seg.find(PRP_FESC)
        while j != -1:
            if j + 1 < len(seg):
                if seg[j + 1] not in (0x92, 0x9B):
                    return False
            elif link.chk + j + 1 < end:
                return False
            else:
                end -= 1          # 0x8F am Ende: im nächsten Durchlauf mit Folgebyte prüfen
                break
            j = seg.find(PRP_FESC, j + 2)
        link.chk = end
        return True

    @staticmethod
    def _header(link: _Link) -> bool:
        opt, tx, z = unpack_6bit_int_and_bool(bytes(link.buf[2:3]))
        length = int.from_bytes(link.buf[3:5], 'little')
        if opt not in _KNOWN_OPTS or 5 + length + 2 > MAX_FRAME:
            return False
        link.opt, link.tx, link.z, link.len = opt, bool(tx), bool(z), length
        link.need = 5 + length + 2
        return True

    def _complete(self, link: _Link, items) -> bool:
        """ False: CRC falsch (Phantom-Frame, R1) - der Aufrufer untersucht die Bytes neu """
        frame = bytes(link.buf)
        body = frame[2:5 + link.len]
        if crc16_ccitt(body) != frame[5 + link.len:7 + link.len]:
            items.append({'k': 'crc', 'opt': link.opt, 'len': link.len})
            return False
        info = self.describe(link.opt, link.tx, link.z, frame[5:5 + link.len])
        items.append({'k': 'frame', 'opt': link.opt, 'tx': link.tx, 'z': link.z, 'len': link.len,
                      'wire': len(frame), 'parts': link.parts, 'info': info})
        link.reset()
        return True

    # ======================================================================
    # Inhalt
    # ======================================================================
    def describe(self, opt, tx, z, raw):
        """ -> {'name', 'detail', 'lines', 'size'} für ein vollständiges Frame """
        info = {'name': opt_name(opt), 'detail': '', 'lines': [], 'size': None}
        data = _unescape(raw)
        if z:
            size = _lzhuf_size(data)
            info['size'] = size
            if size > MAX_DECOMP:
                info['detail'] = f'{size} B packed, not unpacked'
                return info
            with self._lz_lock:
                out_left, s_left = self._lz_window.left()
            if size > out_left or s_left <= 0:
                info['detail'] = f'{size} B packed, not unpacked (budget)'
                return info
            start = time.monotonic()
            try:
                data = bytes(LZHUF_Comp().decode(data, max_out=MAX_DECOMP, max_s=min(MAX_S_PRP, s_left)))
            except (IndexError, ValueError, TypeError):
                info['detail'] = 'LZHUF error'
                return info
            finally:
                with self._lz_lock:
                    self._lz_window.spend(size, time.monotonic() - start)
        try:
            handler = {OPT_CLI_ESC: self._d_cli, OPT_LOG: self._d_log, OPT_ADMIN: self._d_admin,
                       OPT_STATE: self._d_state, OPT_BATCH: self._d_batch, 20: self._d_handshake,
                       21: self._d_abort, 23: self._d_login_req, 24: self._d_login_resp}.get(opt)
            if opt < 20:
                self._d_remote_mon(info, opt, tx, data)
            elif handler is not None:
                handler(info, tx, data)
            elif not data:
                info['detail'] = ''
            else:
                info['detail'] = f'{len(data)} B'
        except (IndexError, ValueError, TypeError, KeyError, UnicodeDecodeError) as e:
            info['detail'] = f'undecodable ({type(e).__name__})'
        return info

    @staticmethod
    def _text_lines(data: bytes):
        text = bytes(data[:INFO_TEXT_MAX]).decode('utf-8', errors='replace')
        return [l for l in text.replace('\r', '\n').split('\n') if l.strip()]

    def _d_cli(self, info, tx, data):
        info['lines'] = self._text_lines(data)
        info['detail'] = f"{len(info['lines'])} lines" if info['lines'] else ''

    def _d_log(self, info, tx, data):
        from prp.prp_log_stream import decode_records, LOG_SOURCES
        recs = decode_records(data)
        lines = [r for r in recs if 'meta' not in r]
        names = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}
        worst = max((r['level'] for r in lines), default=0)
        srcs = sorted({LOG_SOURCES[r['src']][1] for r in lines if r['src'] < len(LOG_SOURCES)})
        info['detail'] = f"{len(lines)} lines" + (f", up to {names.get(worst, worst)}" if worst else '') + \
                         (f", {', '.join(srcs)}" if srcs else '')
        for r in recs:
            if 'meta' in r:
                info['lines'].append(f"{_hms(r['time'])} ({'repeated' if r['meta'] == 1 else 'dropped'} "
                                     f"{r['count']}x)")
            else:
                info['lines'].append(f"{_hms(r['time'])} {names.get(r['level'], '?')} {r['text']}")

    @staticmethod
    def _d_admin(info, tx, data):
        from prp.prp_admin.prpAdmin_handler import SUB_OP_NAME
        from prp.prp_admin.prpAdmin_v2 import parse_part, ST_NAME
        flag, seq, body = data[0], data[1], bytes(data[2:])
        sub = SUB_OP_NAME.get(flag & 0x1F, str(flag & 0x1F))
        parts = [('REQ' if tx else 'RESP'), sub, f'#{seq}']
        if tx and flag & 0x80:
            body = body[:-4]          # HMAC-Tag (signierte Anfrage), nichts Lesbares
            parts.append('signed')
        if not tx and flag & 0x40:
            parts.append('NACK')
        elif not tx and flag & 0x20:
            p = parse_part(body)
            parts.append(ST_NAME.get(p['status'], '?'))
            if p['multi']:
                parts.append(f"part {p['idx'] + 1}/{p['total']}")
            body = b'' if p['multi'] or p['z'] else p['data']
            if body and p['status'] == 0:
                from prp.prp_admin.prpAdmin_v2 import read_uvarint
                hlen, pos = read_uvarint(body)
                body = body[pos:pos + hlen]
        info['detail'] = ' '.join(parts)
        if body and len(body) <= 200:
            try:
                obj = json.loads(body.decode('utf-8'))
                obj.pop('h', None)
                info['lines'] = [json.dumps(obj, ensure_ascii=False, separators=(',', ':'))]
            except (ValueError, UnicodeDecodeError, AttributeError):
                info['lines'] = PRPMonDecoder._text_lines(body)[:2]

    def _d_state(self, info, tx, data):
        if not tx:
            info['detail'] = 'NACK' if data == b'NACK' else ('ACK' if not data else 'accepted')
        if self._sm is None:
            from prp.prp_state_manager import PRPStateManager
            self._sm = PRPStateManager(None)
        if data and data != b'NACK':
            upd = self._sm.decode_payload(data)
            text = ', '.join(f'{k}={v}' for k, v in upd.items())
            info['detail'] = (info['detail'] + ' ' if info['detail'] else '') + (text or f'{len(data)} B')

    @staticmethod
    def _d_batch(info, tx, data):
        counts, i = {}, 0
        while i + 5 <= len(data):
            if data[i:i + 2] != PRP_FLAG:
                i += 1
                continue
            opt, _, _ = unpack_6bit_int_and_bool(bytes(data[i + 2:i + 3]))
            length = int.from_bytes(data[i + 3:i + 5], 'little')
            counts[opt] = counts.get(opt, 0) + 1
            i += 7 + length
        info['detail'] = ', '.join(f'{opt_name(o)} x{c}' for o, c in sorted(counts.items())) or f'{len(data)} B'

    @staticmethod
    def _d_remote_mon(info, opt, tx, data):
        from ax25.ax25_l2.ax25dec_enc import AX25Frame
        frame = AX25Frame()
        from ax25.ax25_util.ax25monitor import eax_mon_view
        frame.decode_ax25frame(bytes(data[3:]))
        conf, marker = eax_mon_view(frame.get_frame_conf())   # EAX frames: modulo-128 reading (P0)
        info['detail'] = (f"{'TX' if tx else 'RX'} {conf['from_call_str']}>{conf['to_call_str']} "
                          f"{conf['ctl_mon_str']}{marker} {conf['payload_len']} B")

    @staticmethod
    def _d_handshake(info, tx, data):
        text = bytes(data[:60]).decode('ascii', errors='replace')
        printable = ''.join(c for c in text if c.isprintable())
        info['detail'] = ('request' if tx else 'response') + (f' {printable[:40]}' if printable else '')

    @staticmethod
    def _d_abort(info, tx, data):
        info['detail'] = 'request' if tx else 'frame discarded'

    # Login: keine Nonces und Hashes anzeigen
    @staticmethod
    def _d_login_req(info, tx, data):
        info['detail'] = 'request' if tx else 'challenge'

    @staticmethod
    def _d_login_resp(info, tx, data):
        if tx:
            info['detail'] = 'response'
        else:
            info['detail'] = bytes(data[:8]).decode('ascii', errors='replace') or 'ACK'


# Lokale Ports (eine Instanz für alle Monitore: dekodiert einmal an der Eingangsstelle)
MON_DECODER = PRPMonDecoder()


# ======================================================================
# Anzeige (gemeinsam für GUI- und CLI-Monitor)
# ======================================================================
PRP_DEC_OFF   = 'off'      # wie früher: nur Kopfzeilen am Frame-Anfang
PRP_DEC_SHORT = 'short'    # Kurzzeilen, CLI-ESC-Klartext gekürzt (Standard)
PRP_DEC_FULL  = 'full'     # alles, was lesbar ist
PRP_DEC_MODES = (PRP_DEC_OFF, PRP_DEC_SHORT, PRP_DEC_FULL)
SHORT_TEXT_LINES = 10


def _size_text(it):
    if it.get('z'):
        size = (it.get('info') or {}).get('size')
        return f"{it['len']} B LZHUF" + (f" -> {size} B" if size else '')
    return f"{it['len']} B"


def _item_line(it):
    tag = f"[PRP {opt_name(it['opt']) if it.get('opt') is not None else '?'}]"
    k = it['k']
    if k == 'head':
        return f"{tag} start {it['got']}/{it['total']} B" + (', LZHUF' if it['z'] else '')
    if k == 'cont':
        pct = int(100 * it['got'] / it['total']) if it['total'] else 0
        return f"{tag} part {it['part']}, {it['got']}/{it['total']} B ({pct} %)"
    if k == 'abort':
        return f"{tag} aborted after {it['got']}/{it['total']} B, will be resent"
    if k == 'crc':
        return f"{tag} CRC mismatch, not a PRP frame"
    if k == 'gap':
        return f"{tag} incomplete, a frame was not heard ({it['got']}/{it['total']} B)"
    if k == 'dgram':
        kind = f"answer to #{it['req_counter']}" if it.get('answer') else 'request'
        return (f"[PRP-UI] {kind}, service {it['service']}, id {it['req_id']}, #{it['counter']}, "
                f"{it['len']} B, signed")
    if k == 'dgram_bad':
        return f"[PRP-UI] not a valid datagram ({it['why']})"
    if k == 'obj':
        return it['text']
    if k == 'obj_bad':
        return f"[PRP-UI] not a valid object frame ({it['why']})"
    info = it.get('info') or {}
    line = f"{tag} {_size_text(it)}"
    if it.get('parts', 1) > 1:
        line += f" in {it['parts']} frames"
    if info.get('detail'):
        line += f": {info['detail']}"
    return line


def _dgram_lines(data: bytes):
    """ data of a datagram: text if it is printable, else hex (16 bytes per line) """
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        text = None
    if text is not None and all(c.isprintable() or c in '\r\n\t' for c in text):
        return [line for line in text.replace('\r', '\n').split('\n')]
    return [data[i:i + 16].hex(' ') for i in range(0, len(data), 16)]


def _content_lines(it, mode):
    """ Klartext unter einem kompletten Frame: CLI-ESC immer (gekürzt), Rest nur bei 'full' """
    if it['k'] == 'dgram':                 # readable for everyone: data always, short mode cut like CLI-ESC
        lines = _dgram_lines(it.get('data') or b'')
        if mode == PRP_DEC_SHORT and len(lines) > SHORT_TEXT_LINES:
            return lines[:SHORT_TEXT_LINES] + [f'... (+{len(lines) - SHORT_TEXT_LINES} lines)']
        return lines
    lines = (it.get('info') or {}).get('lines') or []
    if not lines:
        return []
    if it['opt'] == OPT_CLI_ESC:
        if mode == PRP_DEC_SHORT and len(lines) > SHORT_TEXT_LINES:
            return lines[:SHORT_TEXT_LINES] + [f'... (+{len(lines) - SHORT_TEXT_LINES} lines)']
        return lines
    return lines if mode == PRP_DEC_FULL else []


def render_prp_mon(prp_mon: dict, mode: str, more_follows: bool, width: int):
    """
    -> (text, rest_payload)
       text: Zeilen im Stil des Monitors ('   ├─▶ ...', Inhalt als '├►'-Block)
       rest_payload: Nicht-PRP-Daten dieses Frames (der Formatter zeigt sie wie normalen Payload)
    """
    if prp_mon.get('dup'):
        end = '├' if more_follows else '└'
        return f"   {end}─▶ [PRP] repeated frame (already shown)\n", b''
    rest = prp_mon.get('rest') or b''
    blocks = []
    for it in prp_mon.get('items', []):
        blocks.append((_item_line(it), _content_lines(it, mode) if it['k'] in ('frame', 'dgram') else []))
    out = ''
    for n, (line, content) in enumerate(blocks):
        last = n == len(blocks) - 1 and not content and not rest and not more_follows
        out += f"   {'└' if last else '├'}─▶ {line}\n"
        if content:
            out += "┌──┴─▶ Text▽\n"
            flat = []
            for c in content:
                while len(c) > width:
                    flat.append(c[:width])
                    c = c[width:]
                flat.append(c)
            for m, c in enumerate(flat):
                end_block = m == len(flat) - 1
                tail_more = n < len(blocks) - 1 or rest or more_follows
                out += f"{'└' if end_block and not tail_more else '├'}►{c}\n"
            if n < len(blocks) - 1:
                out += "└──┐\n"
            elif rest or more_follows:
                out += "└──┐\n"
    return out, rest


def obj_monitor_text(info, to_call) -> str:
    """ spec appendix C.14: one line for an object frame (OPT 41/42); ValueError when it does not decode """
    from prp.prp_ui import obj_frame as of
    to = str(to_call or '').strip().upper()
    broadcast = to == of.BC_CALL
    if of.frame_opt(info) == of.OPT_PIECE:
        p = of.decode_piece(info)
        return f"[PRP-UI] PIECE {p.oid4.hex()} #{p.index} r{p.round}" + (' (last)' if p.last else '')
    o = of.decode_octl(info, signed=not broadcast)
    oid = o.oid[:4].hex()
    sign = '→ PRPDAT, unsigned' if broadcast else 'signed'
    if o.typ == of.T_ANN:
        a = o.value
        comp = f", LZHUF {int(100 * a.size / a.orig) if a.orig else 0} %" if a.comp == of.COMP_LZHUF else ''
        return (f"[PRP-UI] ANN obj {oid}…, {a.orig} B → {a.n} × {a.psize} B, {a.nb} blocks{comp}, "
                f"{a.name!r}, {sign}")
    if o.typ == of.T_QRY:
        return f"[PRP-UI] QRY {oid} r{o.value}, {sign}"
    if o.typ == of.T_GAPS:
        g = o.value
        if g.have == of.HAVE_ALL:
            return f"[PRP-UI] GAPS {oid} r{g.round}: complete, {sign}"
        missing = sum(length for _s, length in g.ranges)
        return f"[PRP-UI] GAPS {oid} r{g.round}: {len(g.ranges)} ranges, {missing} pieces missing, {sign}"
    if o.typ == of.T_DONE:
        result = {of.DONE_OK: 'ok', of.DONE_GIVEN_UP: 'given up', of.DONE_REFUSED: 'refused'}.get(o.value)
        return f"[PRP-UI] DONE {oid} {result}, {sign}"
    return f"[PRP-UI] CANCEL {oid} reason {o.value}, {sign}"
