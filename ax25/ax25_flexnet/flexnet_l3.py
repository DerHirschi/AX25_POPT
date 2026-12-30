# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
FlexNet neighbour protocol (PID 0xCE), behaviour as TheNetNode-CB shows it on the air
(spec foreign_protocols_netrom.md §6, TNN manual (L)INKS / (R)OUTES).

Frames (text, first character is the type):
  0<ssid_high><softid><version>   init: highest SSID of our call range, software id
  1<rtt>                          answer to '2': own link time (100 ms)
  2<blanks...>                    link time query (padded to 201 bytes)
  3...                            destinations "CALL  <ssid_low><ssid_high><time> " or
                                  token '+' (request) / '-' (handover)
  4<time>[!]                      max. destination time (100 ms) for reports, '!' = report all again
  6<hop><qso><src ... dest>       route test (forward)
  7<hop><qso><src ... dest>       route test answer

TNN-CB behaviour variants followed (names as TNN calls them):
  FLEX_TX_RTT_FIX   no second link time query directly after link setup
  FLEXTIMEFIX       a link time query may take up to 180 s before the link is dropped
  FLEX_ROUTINGFIX   only local (VC) and FlexNet (VC_FAR) destinations are reported to
                    FlexNet neighbours (find_best with FLEX_MASK), NET/ROM ones are not

All methods run in the routing worker thread.
"""
from ax25.ax25_netrom.codec import norm_call, split_call, is_valid_call
from ax25.ax25_netrom.l2_queue import count_l3_enqueue
from cfg.logger_config import logger
from core.routing.stability import of_engine, rx_report
from core.routing.constants import (
    FLEXNET, LOCAL_TYPES, VC_FAR, DG, FLEX_MASK, DEFAULT_LT, MESSTIME, DONT_CHANGE_QUAL,
)

FLEXNET_PID = 0xCE

SOFTKENNUNG = 0x23          # S_THENET (3) + bit 5, as TNN sends it
SOFTVERSION = 0x11

TOKEN_ER = 0                # he holds the token
TOKEN_ER_REQ = 1            # he holds it and wants it back after our reports
TOKEN_ICH = 2               # we hold the token
TOKEN_ICH_REQ = 3           # we asked for it

FLEX_MAXTIME_DEFAULT = 30000    # 10 ms (TNN start value of the max. destination time)
RTT_QUERY_TIMEOUT = 18000       # 10 ms, FLEXTIMEFIX (without: 6000)
TOKEN_WAIT = 120                # s: answer to '3+' expected within
BROADCAST_INTERVAL = 10         # s between two report rounds
FRAME_MAX = 256
ENTRY_LEN = 6 + 2 + 5
QUERY_HOPS = 20                 # '6' frames
# route test answer when the target is only reachable by NET/ROM (DG): TNN writes '<tnngate> ',
# PoPT names itself. Text only: TNN and PoPT read just the source call of a '7' frame (flex_route_reply)
# and show the rest to the user unchanged (checked 2026-12-19).
GATE_TEXT = '<poptgate> '
REPLY_HOPS = 40                 # '7' frames


def _out_ok(engine, peer, node, value, ssid_range) -> bool:
    """ PRIO 96 §4.1 output check of one destination entry (fail closed) """
    try:
        return of_engine(engine).out_ok(peer, 'flex', node.call, None, value, ssid_range=ssid_range)
    except Exception:       # noqa: BLE001  stability: counting never acts, send checks fail closed
        return False


def callcompare(call1: str, call2: str) -> int:
    """TNN callcompare() on the shifted AX.25 call: -1 LOWER / 1 HIGHER."""
    base1, ssid1 = split_call(call1)
    base2, ssid2 = split_call(call2)
    base1, base2 = base1.ljust(6), base2.ljust(6)
    for ch1, ch2 in zip(base1, base2):
        if ch1 != ch2:
            return -1 if ch1 < ch2 else 1
    return 1 if ssid1 > ssid2 else -1


def _call_str(call: str) -> str:
    base, ssid = split_call(call)
    return f'{base}-{ssid}' if ssid else base


class FlexNetL3:
    def __init__(self, engine):
        self.e = engine
        self.db = engine.db

    # ------------------------------------------------------------------ helpers
    @property
    def myid(self) -> str:
        return self.e.node_call

    def _send(self, peer, text) -> bool:
        conn = peer.conn
        if conn is None or not peer.is_up:
            return False
        data = text.encode('latin-1', 'replace') if isinstance(text, str) else bytes(text)
        count_l3_enqueue(peer, conn, lambda: conn.send_l3_frame(data, FLEXNET_PID))
        peer.stats['tx_frames'] += 1
        peer.stats['tx_bytes'] += len(data)
        self.e.trace('TX', peer, b'F' + data[:80], size=len(data), kind='flexnet')
        return True

    def ssid_range(self) -> tuple:
        """getSSIDrange(): SSIDs of the node call and of the not hidden L/L+ links with our call."""
        base, low = split_call(self.myid)
        high = low
        for peer in self.db.peers:
            if peer.typ not in LOCAL_TYPES or peer.alias.startswith('#') or peer.hidden:
                continue
            pbase, pssid = split_call(peer.call)
            if pbase == base:
                low, high = min(low, pssid), max(high, pssid)
        return low, high

    def max_ssid(self) -> int:
        """maxSSID(): highest SSID of our call range (sent in the init frame)."""
        return self.ssid_range()[1]

    def _in_own_range(self, call: str) -> bool:
        """Our own call with an SSID inside our FlexNet SSID range."""
        base, ssid = split_call(call)
        if base != split_call(self.myid)[0]:
            return False
        low, high = self.ssid_range()
        return low <= ssid <= high

    # ------------------------------------------------------------------ link events
    def link_up(self, peer):
        """flex_status(L2MCONNT): token rule, clear routes, init frame."""
        peer.token = TOKEN_ER if callcompare(peer.call, self.myid) < 0 else TOKEN_ICH
        self.db.clear_peer(peer)
        for entry in peer.routes.values():
            entry.reported_quality = 0
        self._send(peer, '0' + chr(self.max_ssid() + 0x30) + chr(SOFTKENNUNG) + chr(SOFTVERSION))
        peer.maxtime = FLEX_MAXTIME_DEFAULT
        peer.brotim = 0
        peer.rttstart = 0
        peer.rtt_time = 0

    def link_down(self, peer):
        """flex_status(L2MDISCF/L2MFAILW): neighbour unreachable."""
        self.db.update_peer_quality(peer, 0, DONT_CHANGE_QUAL)
        self.db.clear_peer(peer)
        peer.brotim = 0
        peer.rttstart = 0
        peer.rtt_time = 0

    # ------------------------------------------------------------------ service (1 s)
    def service(self):
        """local_flex_srv() part for FLEXNET peers."""
        tic = self.e.tic10()
        for peer in self.db.peers:
            if peer.typ != FLEXNET or not peer.is_up:
                continue
            if peer.rttstart:
                if tic - peer.rttstart >= RTT_QUERY_TIMEOUT:
                    logger.info(f'Routing: FlexNet {peer.call}: no link time answer, link dropped')
                    self.e.links.disconnect(peer)
                continue
            if peer.rtt_time <= 0:
                self.tx_rtt_query(peer)
            else:
                peer.rtt_time -= 1
            if peer.quality:
                if peer.brotim <= 0:
                    self.tx_routes(peer)
                else:
                    peer.brotim -= 1

    # ------------------------------------------------------------------ TX
    def tx_rtt_query(self, peer):
        if self._send(peer, '2'.ljust(201)):
            peer.rttstart = self.e.tic10()
            peer.stats['tx_rtt'] += 1

    def tx_rtt_reply(self, peer):
        if peer.my_quality:
            value = peer.my_quality // 10
        else:
            value = self.e.links.l2_srtt10(peer) // 10
        self._send(peer, f'1{value}')

    def tx_routes(self, peer):
        """flex_tx_routes(): token handling and destination reports."""
        if peer.token == TOKEN_ICH_REQ:
            logger.info(f'Routing: FlexNet token lost {peer.call}')
            self.e.links.disconnect(peer)
            return
        frame = None
        sent = 0
        for node in list(self.db.nodes.values()):
            if node.alias.startswith('#') or node.hidden:
                continue
            if node.call == peer.call:
                continue
            if self._in_own_range(node.call):
                continue                    # covered by our SSID range
            best_q, best = self.db.find_best(node.call, FLEX_MASK)
            quality = (best_q + 9) // 10
            entry = peer.routes.get(node.call)
            reported = (entry.reported_quality if entry is not None else 0) // 10
            if best is peer or (best is not None and getattr(best, 'stab_quarantine', False)):
                if not reported:
                    continue
                quality = 0                 # he becomes our upstream / B15: his ways are in quarantine - report 0
            else:
                if quality:
                    quality += peer.quality // 10
                if quality == reported:
                    continue
                diff = max(reported // 8, 2)
                if quality and reported and quality < reported and reported - quality <= diff:
                    continue
            if peer.token == TOKEN_ER:
                self._send(peer, '3+')
                peer.token = TOKEN_ICH_REQ
                peer.brotim = TOKEN_WAIT
                return
            if frame is None:
                frame = '3'
            if quality:
                self.db.update_route(peer, node.call, 0)
            if quality > peer.maxtime // 10:
                continue
            base, ssid = split_call(node.call)
            if not _out_ok(self.e, peer, node, quality * 10, (ssid, node.ssid_high or ssid)):
                continue                    # PRIO 96 §4.1: before, a 7 character call was cut to 6 (another node)
            frame += f'{base:<6.6}{chr(ssid + 0x30)}{chr((node.ssid_high or ssid) + 0x30)}{quality} '
            peer.route(node.call).reported_quality = quality * 10
            sent += 1
            if len(frame) >= FRAME_MAX - ENTRY_LEN:
                self._send(peer, frame)
                frame = None
        if peer.token == TOKEN_ER_REQ:
            frame = (frame or '3') + '-'
            peer.token = TOKEN_ER
        if frame:
            self._send(peer, frame)
        if sent:
            peer.stats['tx_nodes'] += 1
        peer.brotim = BROADCAST_INTERVAL

    # ------------------------------------------------------------------ RX
    def rx(self, peer, data: bytes):
        """flex_rx()"""
        if not data or peer.conn is None:
            return
        peer.stats['rx_frames'] += 1
        self.e.trace('RX', peer, b'F' + bytes(data[:80]), size=len(data), kind='flexnet')
        kind = chr(data[0])
        body = bytes(data[1:])
        if kind == '0':
            if len(body) < 3:
                return
            peer.ssid_high = max(0, min(15, body[0] - 0x30))
            soft = ('FlexNet', 'BayCom', 'DigiWare', 'TNN', 'SNet', 'XNet', '?', '?')[body[1] & 0x07]
            peer.version = f'{soft} {body[2]:02X}'
        elif kind == '1':
            self._rx_rtt_answer(peer, body)
        elif kind == '2':
            self.tx_rtt_reply(peer)
        elif kind == '3':
            self._rx_routes(peer, body)
        elif kind == '4':
            text = body.decode('latin-1', 'replace').replace('\r', '')
            peer.maxtime = _atoi(text) * 10
            if '!' in text:
                self.tx_routes(peer)
        elif kind == '6':
            self.route_query('6' + body.decode('latin-1', 'replace').replace('\r', ''))
        elif kind == '7':
            self.route_reply('7' + body.decode('latin-1', 'replace').replace('\r', ''))

    def _rx_rtt_answer(self, peer, body: bytes):
        if not peer.rttstart:
            return
        myrtt = self.e.tic10() - peer.rttstart
        myrtt += myrtt // 8 + 1             # ca. 12.5 %
        myrtt = max(myrtt, 10)
        hisrtt = max(_atoi(body.decode('latin-1', 'replace')) * 10, 10)
        self.db.update_peer_quality(peer, myrtt, hisrtt)
        node = self.db.add_route(peer, peer.call, peer.quality)
        if node is not None:
            self.db.update_lt(peer, peer.call, 1)
            if peer.alias and node.alias != peer.alias:
                node.alias = peer.alias[:6]
            node.ssid_high = getattr(peer, 'ssid_high', 0)
        peer.last_rtt = myrtt
        peer.rttstart = 0
        peer.rtt_time = MESSTIME
        peer.stats['rx_rtt'] += 1

    def _rx_routes(self, peer, body: bytes):
        text = body.decode('latin-1', 'replace')
        pos = 0
        count = 0
        while pos < len(text):
            ch = text[pos]
            if ch in '+-':
                if ch == '+':
                    peer.token = TOKEN_ER_REQ
                else:
                    peer.token = TOKEN_ICH
                self.tx_routes(peer)
                break
            if ch in ' \r':
                pos += 1
                continue
            if len(text) - pos < 6 + 2 + 1:
                break
            base = text[pos:pos + 6].strip().upper()
            ssid_low = ord(text[pos + 6]) - 0x30
            ssid_high = ord(text[pos + 7]) - 0x30
            pos += 8
            digits = ''
            while pos < len(text) and text[pos].isdigit():
                digits += text[pos]
                pos += 1
            pos += 1                        # separator
            if not is_valid_call(base) or not 0 <= ssid_low <= 15:
                continue
            quality = int(digits or 0)
            if quality >= 6000:
                quality = 0
            if quality:
                quality += quality // 5     # 20 % per hop (horizon)
            call = norm_call(f'{base}-{ssid_low}')
            if call == self.myid or self.e.is_own_call(call):
                continue
            if not rx_report(self.e, peer, call, quality * 10):
                continue                    # PRIO 96 P8: beyond new_dest_max new destinations this hour
            node = self.db.add_route(peer, call, quality * 10)
            if node is not None:
                self.db.update_lt(peer, call, DEFAULT_LT)
                node.ssid_high = max(0, min(15, ssid_high))
            count += 1
        if count:
            peer.stats['rx_nodes'] += 1
            self.db.drop_unreachable_nodes()

    # ------------------------------------------------------------------ route test (6 / 7)
    def route_query(self, buf: str):
        """flex_route_query(): '6' frame forward or answer."""
        if len(buf) < 8:
            return
        head, path = buf[:7], buf[7:]
        parts = path.split(' ')
        dstcal = parts[-1]
        if len(dstcal) > 9:
            return
        kind = '7'
        insert = ''
        target = None
        mask_flag = 0
        hop = chr(ord(head[1]) + 1)
        if ord(hop) < ord('!') + QUERY_HOPS:
            _node, pp, _q = self.db.iscall(dstcal, FLEX_MASK)
            if pp is not None:
                if norm_call(dstcal) != pp.call:
                    insert = _call_str(pp.call) + ' '
                    kind = '6'
                    target = pp
                mask_flag = pp.options
            else:
                _node, dg, _q = self.db.iscall(dstcal, DG)
                insert = GATE_TEXT if dg is not None else '??? '
        else:
            insert = '... '
        head = head[0] + hop + head[2:]
        if len(head) + len(path) + len(insert) + 1 >= 230:
            insert = '>>> ' if len(head) + len(path) + len(insert) + 1 < 250 else ''
            kind = '7'
            target = None
        prefix = ' '.join(parts[:-1])
        prefix = prefix + ' ' if prefix else ''
        if kind == '6' and target is not None:
            self._send(target, '6' + head[1:] + prefix + insert + dstcal + '\r')
        extended = ord(head[2]) >= 0x60
        if extended and mask_flag & VC_FAR and pp is not None:
            insert = f'({pp.quality // 10}) ' + insert
            kind = '7'
        if kind == '7':
            self.route_reply('7' + head[1:] + prefix + insert + dstcal)

    def route_reply(self, buf: str):
        """flex_route_reply(): answer for us or forward towards its source."""
        if len(buf) < 8:
            return
        src = buf[7:].split(' ', 1)[0]
        if not src or len(src) > 9:
            return
        if norm_call(src) == self.myid:
            qso = buf[2:7]
            first = ord(qso[0])
            qso = (chr(first & 0xBF) if first > 0x60 else ' ') + qso[1:]
            uid = _atoi(qso)
            self.e.nrr.flex_answer(uid, buf[7:])
            return
        hop = chr(ord(buf[1]) + 1)
        if ord(hop) >= ord('!') + REPLY_HOPS:
            return
        _node, pp, _q = self.db.iscall(src, FLEX_MASK)
        if pp is not None and pp.typ == FLEXNET and pp.conn is not None:
            self._send(pp, '7' + hop + buf[2:] + '\r')

    def start_route_test(self, uid: int, dest: str, extended: bool = False) -> bool:
        """'NODES <call>' for a destination whose best route is FlexNet."""
        buf = f'6!{uid:5d}{_call_str(self.myid)} {_call_str(dest)}'
        if extended:
            buf = buf[:2] + chr(ord(buf[2]) | 0x60) + buf[3:]
        self.route_query(buf)
        return True


def _atoi(text: str) -> int:
    text = text.strip()
    digits = ''
    for ch in text:
        if ch.isdigit():
            digits += ch
        else:
            break
    return int(digits) if digits else 0
