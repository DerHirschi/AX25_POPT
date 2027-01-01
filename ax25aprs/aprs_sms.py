"""
APRS Short Message Service
"""
import threading
import time
from datetime import datetime

from ax25aprs.aprs_dec import parse_aprs_fm_aprsframe, is_cq_call
from ax25aprs.aprs_constant import APRS_SW_ID, is_special_addressee
from ax25aprs.aprs_port_id import has_port
from ax25aprs.aprs_msg_store import BULLETIN_FORMATS, MSG_FINAL_STATES, bulletin_id, can_resend, clean_tx_path, \
    INET_PORT_IDS, bln_alarm_params, bln_groups, bulletin_key, bulletin_wanted, log_bulletin, \
    msg_default_path, own_keep_days, prune, prune_messages, reply_ack_field, reply_ack_on, retry_interval, \
    retry_params, split_msg_no, store_limits, upsert_bulletin
from ax25aprs.aprs_runtime import aprs_store, get_runtime, put_if_changed
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import LockedDict
from fnc.str_fnc import zeilenumbruch_lines, convert_umlaute_to_ascii


class APRSsms:
    def __init__(self, aprs_main, port_handler):
        logger.info("APRS-SMS: Init")
        self._aprs_main    = aprs_main
        self._port_handler = port_handler

        """ """
        # PRIO 32 T1/T2: spooler, pool and RX dupe window are changed from the port/IS RX threads,
        # the APRS tasker and the GUI
        self._spool_lock        = threading.RLock()
        self._pool_lock         = threading.RLock()
        self._rx_lock           = threading.Lock()
        self._prune_time        = 0.0
        self._bln_realarm_at    = 0.0     # E6: next re-sound of an unread bulletin line, 0 = none
        self._spooler_buffer    = {}
        # Q4: (own call, station) -> newest message number received from a station that uses reply-acks
        self._reply_ack_peers   = {}
        self._del_spooler_tr    = False
        # runtime data (message pool, ack counter): data/aprs_runtime.popt
        self._ack_counter       = get_runtime('aprs_msg_ack_c', 0) or 0
        self.aprs_msg_pool      = LockedDict()
        arps_pool_load = get_runtime('aprs_msg_pool', {}) or {}

        self.aprs_msg_pool.add("message",  arps_pool_load.get("message",  []))
        self.aprs_msg_pool.add("bulletin", arps_pool_load.get("bulletin", []))


        # Convert old data set
        for arps_msg in self.aprs_msg_pool['message']:
            if arps_msg.get('addresse', ''):
                arps_msg['address'] = str(arps_msg.get('addresse', ''))
                # del arps_msg['addresse']
        self._close_open_after_restart()
        self._prune_pool()

        self._callbacks = []  # Liste von Callbacks
        # RX duplicates (retries, copies via other digis/IS): key -> last seen (time.time())
        self._rx_seen      = {}
        self._rx_seen_purge = 0
        self._init_rx_seen()

    def _close_open_after_restart(self):
        """ Fehlerjagd r42: the spooler lives in memory only. Messages still waiting at the last end ('queued' /
        'sent') got no further try after a restart, but kept their hourglass for ever, counted as open in the
        statistics and could not be sent again. They are given up now, like the spooler does after its last
        try: 'timeout' if a try went out, else 'unsent'. Nothing is sent; 'Send again' works; an ack that
        still comes in later sets 'ack' as before. """
        closed = 0
        with self._pool_lock:
            for msg in self.aprs_msg_pool['message']:
                state = msg.get('ack_state', '')
                if state in ('queued', 'sent') and msg.get('msgNo'):
                    msg['ack_state'] = 'timeout' if state == 'sent' else 'unsent'
                    msg['closed_at_start'] = True
                    closed += 1
        if closed:
            logger.info(f"APRS-SMS: {closed} message(s) still open at the last end given up (no retry after a restart)")

    # ====================
    # RX duplicate detection (storage/notification only - ACKs are still sent for every copy)
    _DUP_WINDOW_NUMBERED = 2 * 3600     # message with msgNo: retries over a long time
    _DUP_WINDOW_OTHER    = 30 * 60      # message without msgNo
    # bulletins: no window, the board itself is the dupe check (upsert_bulletin, review N4)

    @staticmethod
    def _rx_dup_key(aprs_pack: dict):
        return (aprs_pack.get('format', ''),
                aprs_pack.get('from', ''),
                aprs_pack.get('addresse', ''),
                aprs_pack.get('message_text', ''),
                str(aprs_pack.get('msgNo', '') or ''))

    def _rx_dup_window(self, key):
        if key[4]:
            return self._DUP_WINDOW_NUMBERED
        return self._DUP_WINDOW_OTHER

    def _init_rx_seen(self):
        # bulletins: the board itself is the dupe check (upsert_bulletin)
        for pack in self.aprs_msg_pool['message']:
            rx_time = pack.get('rx_time', None)
            if pack.get('tx_time') or not hasattr(rx_time, 'timestamp'):
                continue
            key = self._rx_dup_key(pack)
            self._rx_seen[key] = max(self._rx_seen.get(key, 0), rx_time.timestamp())

    def _is_rx_duplicate(self, aprs_pack: dict):
        now = time.time()
        key = self._rx_dup_key(aprs_pack)
        with self._rx_lock:
            if now > self._rx_seen_purge:
                self._rx_seen_purge = now + 600
                self._rx_seen = {k: t for k, t in self._rx_seen.items()
                                 if now - t < self._rx_dup_window(k)}
            last = self._rx_seen.get(key, None)
            self._rx_seen[key] = now
        return last is not None and now - last < self._rx_dup_window(key)

    # ====================
    # Pool (E8: limits after store_limits(), user decision Q6)
    def _pool_add(self, typ: str, pack: dict):
        max_n = store_limits()[1] if typ == 'message' else 0      # read outside the lock (review N1)
        own_calls = POPT_CFG.get_stat_CFG_keys() if max_n else ()
        with self._pool_lock:
            self.aprs_msg_pool[typ].append(pack)
            if max_n and len(self.aprs_msg_pool[typ]) > max_n:
                # C2: the count limit drops the oldest messages of others, never an own one (OWN_MSG_MAX)
                self.aprs_msg_pool[typ] = prune_messages(self.aprs_msg_pool[typ], 0, max_n, 0, own_calls)

    def _prune_pool(self):
        msg_days, msg_max, bln_days = store_limits()
        own_days, own_calls = own_keep_days(), POPT_CFG.get_stat_CFG_keys()
        with self._pool_lock:
            self.aprs_msg_pool['message'] = prune_messages(self.aprs_msg_pool['message'], msg_days, msg_max,
                                                           own_days, own_calls)
            old = self.aprs_msg_pool['bulletin']
            self.aprs_msg_pool['bulletin'] = prune(old, bln_days)
            kept = {id(b) for b in self.aprs_msg_pool['bulletin']}
            gone = [b for b in old if id(b) not in kept]
        for line in gone:
            log_bulletin('expired', line)

    def _own_user_line(self, pack: dict) -> bool:
        """ 5 (A12): a user line of this station heard from the air counts as own (never unread, no alarm) """
        service = getattr(self._aprs_main, 'bln', None)
        check = getattr(service, 'is_user_line', None)
        if not callable(check):
            return False
        try:
            return bool(check(pack.get('from', ''), pack.get('bln_id', '')))
        except Exception:       # noqa: BLE001 - unknown: a foreign line
            return False

    def _bulletin_rx(self, pack: dict, keep_text: bool = False) -> str:
        """ E5: one line per sender + bulletin id; -> 'new' | 'changed' | 'same' | 'stale'.
        keep_text (5, A12): an own line heard from the air; another text than the stored one is a late echo of an
        older text - the board keeps the text the station sent last ('stale', nothing changes) """
        with self._pool_lock:
            old = self.aprs_msg_pool['bulletin']
            if keep_text:
                key = bulletin_key(pack)
                if any(bulletin_key(b) == key and b.get('message_text', '') != pack.get('message_text', '')
                       for b in old):
                    return 'stale'
            new, status = upsert_bulletin(old, pack)
            if status != 'same':
                self.aprs_msg_pool['bulletin'] = new
            kept = {id(b) for b in new}
            replaced = [b for b in old if id(b) not in kept]
        for line in replaced:
            log_bulletin('replaced', line)         # E9: the old line goes to the bulletin log
        return status

    # ====================
    # M5 (route view): extra ways of a message, receive side only - nothing is sent because of them
    MSG_COPIES_MAX = 7          # + the stored packet itself = 8 routes (aprs_msg_route.ROUTES_MAX)
    MSG_HEARD_MAX = 8

    @staticmethod
    def _same_msg(msg: dict, pack: dict) -> bool:
        return (msg.get('from', '') == pack.get('from', '') and msg.get('addresse', '') == pack.get('addresse', '')
                and msg.get('message_text', '') == pack.get('message_text', '')
                and str(msg.get('msgNo', '') or '') == str(pack.get('msgNo', '') or ''))

    def _note_copy(self, pack: dict) -> bool:
        """ a duplicate of a stored message: keep its way (path, via, port, time) for the route view """
        copy = {'path': list(pack.get('path', []) or []), 'via': pack.get('via', '') or '',
                'port_id': str(pack.get('port_id', '') or ''), 'rx_time': pack.get('rx_time')}
        with self._pool_lock:
            for msg in reversed(self.aprs_msg_pool['message']):
                if not self._same_msg(msg, pack):
                    continue
                ways = [(list(msg.get('path', []) or []), str(msg.get('port_id', '')))]
                ways += [(c.get('path', []), c.get('port_id', '')) for c in msg.get('copies', [])]
                if (copy['path'], copy['port_id']) in ways or len(msg.get('copies', [])) >= self.MSG_COPIES_MAX:
                    return False
                msg['copies'] = list(msg.get('copies', [])) + [copy]
                return True
        return False

    def _note_own_echo(self, pack: dict) -> bool:
        """ our own message heard back: remember the digis it went over (route view: planned hop -> used);
        -> False if it is not one of our stored messages (then it is handled like before) """
        used = [p.rstrip('*').upper() for p in (pack.get('path', []) or []) if str(p).endswith('*')]
        with self._pool_lock:
            for msg in reversed(self.aprs_msg_pool['message']):
                if not self._same_msg(msg, pack):
                    continue
                heard = list(msg.get('heard', []))
                for call in used:
                    if call not in heard and len(heard) < self.MSG_HEARD_MAX:
                        heard.append(call)
                msg['heard'] = heard
                return True
        return False

    def _set_ack_state(self, pack: dict, state: str):
        """ E2: our sent message (from = pack addresse, to = pack from, msgNo) gets 'ack' or 'rej';
        -> copy of the message or None """
        own, dest, msg_no = pack.get('addresse', ''), pack.get('from', ''), str(pack.get('msgNo', ''))
        with self._pool_lock:
            for msg in reversed(self.aprs_msg_pool['message']):
                if msg.get('from', '') == own and msg.get('addresse', '') == dest \
                        and str(msg.get('msgNo', '')) == msg_no:
                    changed = msg.get('ack_state', '') != state
                    msg['ack_state'] = state
                    copy = dict(msg)
                    break
            else:
                return None
        if changed:
            self._count('msg:' + state)     # statistics only: 'msg:ack' / 'msg:rej' / 'msg:timeout'
        return copy

    def _count(self, name: str):
        """ statistics hour ring (DEV-Statistik, area aprs_traffic): counting only, never changes sending """
        count = getattr(self._aprs_main, 'count_stat', None)
        if count is not None:
            count(name)

    def msg_open_count(self) -> int:
        """ own messages still waiting for an answer ('queued' / 'sent'), for the statistics KPI """
        with self._pool_lock:
            return sum(1 for msg in self.aprs_msg_pool['message']
                       if msg.get('ack_state', '') in ('queued', 'sent'))

    # ====================
    def aprs_sms_save(self):
        logger.info("APRS-SMS: Save Conf")

        self.save_runtime()

    def save_runtime(self):
        """ Message pool and ack counter into the APRS runtime store (only if changed).
        Review M1 S1: copied under the pool lock, one level deep - RX and acks set keys ('last_rx',
        'ack_state') in stored dicts; the deepcopy in put_if_changed then works on the copies. """
        with self._pool_lock:
            pool = {key: [dict(p) for p in self.aprs_msg_pool[key]] for key in self.aprs_msg_pool}
        return put_if_changed(aprs_msg_pool=pool, aprs_msg_ack_c=int(self._ack_counter))

    # ====================
    def aprs_sms_tasker(self):
        now = time.time()
        if now > self._prune_time:
            self._prune_time = now + 600
            self._prune_pool()
        # PN MSG Spooler
        if self._del_spooler_tr:
            self._flush_spooler_buff()
            self._del_spooler_tr = False
        self._spooler_task()
        self._bulletin_realarm(now)

    # ====================
    def aprs_sms_rx(self, aprs_pack: dict):
        if not aprs_pack:
            return False
        # APRS PN/BULLETIN MSG
        if aprs_pack.get("format", '') in ('message', 'thirdparty') + BULLETIN_FORMATS:
            self._aprs_msg_sys_rx(aprs_pack=aprs_pack)
            return True
        return False

    # ====================
    def _aprs_msg_sys_rx(self, aprs_pack: {}):
        if aprs_pack.get('format', '') == 'thirdparty':
            # print(f"THP > {aprs_pack['subpacket']}")
            path    = aprs_pack.get('path', [])
            port_id = aprs_pack.get('port_id', '')
            rx_time = aprs_pack.get('rx_time', datetime.now())
            loc     = aprs_pack['locator']
            dist    = aprs_pack['distance']

            aprs_pack               = dict(aprs_pack['subpacket'])
            aprs_pack['path']       = path
            aprs_pack['port_id']    = port_id
            aprs_pack['rx_time']    = rx_time
            aprs_pack['locator']    = loc
            aprs_pack['distance']   = dist
            # aprs_pack['message_text'], ack = extract_ack(aprs_pack.get('message_text', ''))

        fmt = aprs_pack.get('format', '')
        if fmt != 'message' and fmt not in BULLETIN_FORMATS:
            return
        reply_ack = aprs_pack.get('ackMsgNo') or None          # APRS 1.1 reply-ack 'text{12}AB' (aprslib)
        # bulletins carry no message number (review N2)
        if fmt == 'message' and aprs_pack.get('msgNo', None) is None and 'message_text' in aprs_pack:
            aprs_pack['message_text'], aprs_pack['msgNo'], fb_reply = split_msg_no(aprs_pack['message_text'])
            reply_ack = reply_ack or fb_reply
        if 'message_text' in aprs_pack:
            if fmt == 'message':
                own_calls = POPT_CFG.get_stat_CFG_keys()
                to_us = aprs_pack.get('addresse', '') in own_calls
                if aprs_pack.get('from', '') in own_calls and not to_us and self._note_own_echo(aprs_pack):
                    return              # M5: our own message heard back via a digi - only the route is noted
                if not self._is_rx_duplicate(aprs_pack):
                    self._pool_add('message', aprs_pack)
                    self._aprs_msg_sys_new_msg(dict(aprs_pack))
                    if to_us:
                        self._count('msg:rx')
                else:
                    self._note_copy(aprs_pack)      # M5: another way of the same message (RF/IS, other digi)
                if to_us and aprs_pack.get('msgNo', None) is not None and reply_ack_field(aprs_pack.get('raw', '')):
                    self._note_reply_ack_peer(aprs_pack)
                if to_us and aprs_pack.get('msgNo', None) is not None:
                    self._send_ack(aprs_pack)
                if to_us and reply_ack:
                    # E3: the reply carries the ack for our message <reply_ack> (only read, M1)
                    self._handle_response(dict(aprs_pack, msgNo=reply_ack, response='ack'))
                self._reset_address_in_spooler(aprs_pack)
            else:
                # E1: bulletin, announcement (BLNA-Z), group bulletin (BLNnGROUP)
                aprs_pack['bln_id'] = bulletin_id(aprs_pack)
                own = (str(aprs_pack.get('from', '')).upper() in POPT_CFG.get_stat_CFG_keys()
                       or self._own_user_line(aprs_pack))
                aprs_pack['unread'] = not own and bulletin_wanted(aprs_pack, bln_groups())   # E6/E7
                if self._bulletin_rx(aprs_pack, keep_text=own) not in ('same', 'stale'):
                    self._bulletin_alarm(aprs_pack)
                    self._aprs_msg_sys_new_bn(aprs_pack)
        elif 'response' in aprs_pack:
            self._handle_response(pack=aprs_pack)

    def srv_msg_rx(self, aprs_pack: dict) -> bool:
        """ PRIO 74: a message from a program of the built-in APRS server (loopback/LAN, with server password)
        addressed to an own call goes into the message store and the GUI - nothing else. SECURITY>APRS-1 MUSS-2:
        no ack, no reply-ack, no spooler reset, no callbacks (the CLI chat would pass it on over AX.25). """
        if aprs_pack.get('format', '') != 'message' or 'message_text' not in aprs_pack:
            return False
        if aprs_pack.get('addresse', '') not in POPT_CFG.get_stat_CFG_keys():
            return False
        if aprs_pack.get('msgNo', None) is None:
            aprs_pack['message_text'], aprs_pack['msgNo'], _reply = split_msg_no(aprs_pack['message_text'])
        if self._is_rx_duplicate(aprs_pack):
            return False
        self._pool_add('message', aprs_pack)
        self._update_msg_gui(dict(aprs_pack))
        return True

    _REPLY_ACK_PEERS_MAX = 500

    def _note_reply_ack_peer(self, pack: dict):
        """ replyacks.txt #5: the station's message number becomes the reply-ack of our next message to it """
        key = (pack.get('addresse', ''), pack.get('from', ''))
        with self._spool_lock:
            self._reply_ack_peers.pop(key, None)
            self._reply_ack_peers[key] = str(pack.get('msgNo', ''))
            while len(self._reply_ack_peers) > self._REPLY_ACK_PEERS_MAX:
                self._reply_ack_peers.pop(next(iter(self._reply_ack_peers)))

    def _tx_raw(self, pack: dict, reply_ack: bool) -> str:
        """ raw text of a spooled message at the instant of sending (replyacks.txt #1/#6): '{MM}AA' to a
        station that uses reply-acks (AA = its newest message number), else '{MM}' as before """
        head = f":{pack['addresse'].ljust(9)}:{pack['message_text']}{{{pack['msgNo']}"
        if not reply_ack:
            return head
        peer_no = self._reply_ack_peers.get((pack.get('from', ''), pack.get('addresse', '')))
        return head if peer_no is None else f"{head}}}{peer_no}"

    def _handle_response(self, pack):
        """ ack / rej for one of our messages. E2: a rej no longer counts as ack - the message leaves the
        spooler (as before) and is marked 'rej' """
        if not pack.get('msgNo', False):
            return
        state = 'rej' if pack.get('response', '') == 'rej' else 'ack'
        self._del_fm_spooler(pack)
        msg = self._set_ack_state(pack, state)
        if state == 'rej':
            logger.info(f"APRS-SMS: message {pack.get('msgNo')} to {pack.get('from', '')} rejected")
        if msg is not None:
            self._update_gui_aprs_msg_win(msg)

    """
    def check_duplicate_msg(self, aprs_pack, msg_typ: str):
        check_msg_typ = self.ais_aprs_msg_pool[msg_typ]
        for f_msg in check_msg_typ:
            if aprs_pack == f_msg:
                return True
        return False
    """
    # ============================================
    def _update_gui_aprs_msg_win(self, aprs_pack):
        self._ui_publish('aprs_msg', pack=aprs_pack)

    def _ui_publish(self, kind: str, **fields):
        """ S1 U7: UI event instead of a window call (core/ui_port) """
        ev = getattr(self._port_handler, 'ui_events', None)
        if ev is not None:
            ev.publish(kind, **fields)

    def _update_msg_gui(self, aprs_pack: dict):
        if self._port_handler is None:
            return
        # ALARM / NOTY
        if any((aprs_pack.get('addresse', '') in POPT_CFG.get_stat_CFG_keys(),
                aprs_pack.get('from', '') in POPT_CFG.get_stat_CFG_keys(),
                is_cq_call(aprs_pack.get('addresse', ''))
               )):
            if hasattr(self._port_handler.api, 'set_aprsMailAlarm_PH'):
                self._port_handler.api.set_aprsMailAlarm_PH(True)

        self._update_gui_aprs_msg_win(aprs_pack)

    def _aprs_msg_sys_new_bn(self, aprs_pack: dict):
        logger.debug(f"APRS: {aprs_pack.get('bln_id', '')} from {aprs_pack.get('from', '')} "
                     f"on port {aprs_pack.get('port_id', '')}: {aprs_pack.get('message_text', '')}")
        # T4: the bulletin list is updated as well
        self._update_gui_aprs_msg_win(aprs_pack)

    # TX-Stuff
    def send_aprs_text_msg(self, answer_pack, msg='', with_ack=False):
        if answer_pack and msg:
            to_call   = str(answer_pack.get('addresse', ''))
            from_call = str(answer_pack.get('from', ''))
            via_call  = str(answer_pack.get('via', ''))
            path      = list(answer_pack.get('path', []))
            if from_call == to_call:
                return False
            port_id = answer_pack.get('port_id', '')
            if not has_port(port_id):           # R69 F1: port 0 is a port
                return False
            aprs_str = f"{from_call}>{APRS_SW_ID}"
            new_path = []
            for el in path:
                el: str
                el = el.replace('*', '')
                aprs_str += f",{el}"
                new_path.append(el)
            aprs_str += f"::{to_call.ljust(9)}:dummy"
            out_pack = parse_aprs_fm_aprsframe(aprs_str)
            if out_pack:
                out_pack['from']        = from_call
                out_pack['path']        = new_path
                out_pack['address']     = to_call
                out_pack['addresse']    = to_call
                out_pack['port_id']     = port_id
                out_pack['rx_time']     = datetime.now()
                out_pack['is_ack']      = answer_pack.get('is_ack', False)
                if via_call:
                    out_pack['via'] = via_call
                #print(f"old Path:  {path}")
                #print(f"new Path:  {new_path}")
                #print(f"APRS:  {aprs_str}")
                #print(f"In:    {answer_pack}")
                #print(f"Out:   {out_pack}")
                return self.send_pn_msg(out_pack, msg, with_ack)
            return False
        return False

    def send_pn_msg(self, pack, msg, with_ack=False, digi=False, marked_via=''):
        """ marked_via: a call put in front of the cleaned path with the H-bit set ('MD1XYZ-1*'): the station a
            user is connected to (aprs_bulletins.md 3.3 / 12.2; clean_tx_path removes every '*') """
        if with_ack and is_special_addressee(pack.get('addresse', '')):
            # aprs_bulletins.md 12.1 (MUSS): a bulletin/announcement/NWS addressee never gets a message number
            logger.warning(f"APRS-SMS: message to {str(pack.get('addresse', ''))[:9]!r} with ack refused "
                           f"(bulletin or service addressee)")
            return False
        pack['path'] = clean_tx_path(pack.get('path', []))
        marked = str(marked_via or '').strip().upper().replace('*', '')
        if marked:
            pack['path'] = [f'{marked}*'] + pack['path']
        msg = convert_umlaute_to_ascii(msg)
        msg = zeilenumbruch_lines(msg, max_zeichen=67)
        msg_list = msg.split('\n')

        all_sent = True
        for el in msg_list:
            if not el or el == '\n':
                continue
            pack['digi'] = digi
            pack.pop('ack_state', None)
            if with_ack:
                pack['message_text'] = f"{el}"
                pack['raw_message_text'] = f":{pack['addresse'].ljust(9)}:{el}" + "{" + f"{int(self._ack_counter)}"
                pack = self._add_to_spooler(pack)
                pack['ack_state'], pack['tries'] = 'queued', 0      # M2: status per message
            else:
                pack['message_text'] = f"{el}"
                pack['raw_message_text'] = f":{pack['addresse'].ljust(9)}:{el}"
                if not self._aprs_main.send_it(dict(pack)):
                    # Fehlerjagd r42: a message without ack that did not go out is marked, not lost silently
                    pack['ack_state'] = 'unsent'
                    all_sent = False
                    logger.warning(f"APRS-SMS: message to {pack.get('addresse', '')} not sent "
                                   f"(port {pack.get('port_id', '')} not ready)")
            self._update_gui_aprs_msg_win(pack)
            if not pack.get('is_ack', False):
                self._pool_add('message', dict(pack))
                self._aprs_msg_sys_new_msg(dict(pack))
        if with_ack:
            self._save_counter_now()
        return all_sent

    def _save_counter_now(self):
        """ KOORDINATION (Fehlerjagd r42 b): the message number counter and the pool are written as soon as a
        number is given out, not only at the next runtime sync (300 s). A crash in between set the counter back:
        the next message got a number already used - the receiver takes it for a duplicate. Book-keeping only,
        nothing is sent differently. The file is written atomically in a short thread (the GUI does not wait);
        the store keeps an older state from replacing a newer one. """
        self.save_runtime()
        store = aprs_store()

        def write():
            try:
                store.save_now()
            except Exception as ex:     # the next runtime sync tries again (the data stays 'changed')
                logger.error(f"APRS-SMS: message counter not saved: {ex!r}")
        threading.Thread(target=write, name='aprs_msgno_save', daemon=True).start()

    def _add_to_spooler(self, pack):
        with self._spool_lock:
            pack['N']           = 0
            pack['send_timer']  = 0
            pack['msgNo']       = str(self._ack_counter)
            pack['address_str'] = f"{pack.get('from', '')}:{pack.get('addresse', '')}"
            self._spooler_buffer[str(self._ack_counter)] = dict(pack)
            self._ack_counter   = (self._ack_counter + 1) % 99999
        return pack

    def _del_fm_spooler(self, pack):
        msg_no = pack.get('msgNo', '')
        with self._spool_lock:
            ack_pack = self._spooler_buffer.get(msg_no, {})
            if ack_pack.get('address_str', '') != f"{pack.get('addresse', '')}:{pack.get('from', '')}":
                return False
            del self._spooler_buffer[msg_no]
            self._reset_address_in_spooler(pack)
        return True

    def _reset_address_in_spooler(self, pack):
        add_str = f"{pack.get('addresse', '')}:{pack.get('from', '')}"
        with self._spool_lock:
            for entry in self._spooler_buffer.values():
                if entry['address_str'] == add_str:
                    entry['N'] = 0
                    entry['send_timer'] = 0

    def reset_spooler(self):
        with self._spool_lock:
            for entry in self._spooler_buffer.values():
                entry['N'] = 0
                entry['send_timer'] = 0

    def del_spooler(self):
        self._del_spooler_tr = True

    def _flush_spooler_buff(self):
        with self._spool_lock:
            self._spooler_buffer = {}

    def _spooler_task(self):
        """ M2 (user decision Q2): one message per address and port at a time; tries after
        retry_interval() (30, 60, 120, 240, 480 s), after the last try and its wait the message is given
        up ('timeout') and leaves the spooler - the next message to that station goes on (before: the
        entry stayed for ever and blocked the address). Packets are sent outside the lock. """
        first, cap, max_tries = retry_params()
        reply_ack = reply_ack_on()
        now = time.time()
        to_send, given_up, busy = [], [], set()
        with self._spool_lock:
            for msg_no, pack in list(self._spooler_buffer.items()):
                slot = (pack['address_str'], pack['port_id'])
                if slot in busy:
                    continue
                if pack['send_timer'] > now:
                    busy.add(slot)
                    continue
                if pack['N'] >= max_tries:
                    del self._spooler_buffer[msg_no]
                    given_up.append(dict(pack))
                    continue
                busy.add(slot)
                pack['N'] += 1
                pack['send_timer'] = now + retry_interval(pack['N'], first, cap)
                to_send.append(dict(pack, raw_message_text=self._tx_raw(pack, reply_ack)))
        for pack in given_up:
            # Fehlerjagd r42: no try went out at all -> 'unsent', not 'timeout' (no ack is no proof here)
            state = 'timeout' if pack.get('tx_ok', 0) else 'unsent'
            logger.info(f"APRS-SMS: message {pack.get('msgNo')} to {pack.get('addresse', '')} given up "
                        f"after {pack.get('N')} tries ({pack.get('tx_ok', 0)} sent)")
            msg = self._set_ack_state({'addresse': pack.get('from', ''), 'from': pack.get('addresse', ''),
                                       'msgNo': pack.get('msgNo', '')}, state)
            self._update_gui_aprs_msg_win(msg if msg is not None else pack)
        for pack in to_send:
            # the tries and their times stay as they were (send behaviour unchanged); only the result counts
            sent = bool(self._aprs_main.send_it(pack))
            if sent:
                with self._spool_lock:
                    entry = self._spooler_buffer.get(str(pack.get('msgNo', '')))
                    if entry is not None:
                        entry['tx_ok'] = entry.get('tx_ok', 0) + 1
                if not pack.get('tx_ok', 0):
                    self._count('msg:tx')       # a message, not every try: its first try that went out
            else:
                logger.debug(f"APRS-SMS: try {pack.get('N')} of message {pack.get('msgNo')} not sent")
            msg = self._note_try(pack, now, sent)
            self._update_gui_aprs_msg_win(msg if msg is not None else pack)

    def _note_try(self, pack: dict, now: float, sent: bool = True):
        """ M2: the pool message of a spooler entry gets 'sent' and the number of tries (a final state
        that came in meanwhile stays) -> copy of the message or None. A try that did not go out
        (sent False) leaves the state ('queued' until one went out) and is counted in 'tx_fail'. """
        own, dest, msg_no = pack.get('from', ''), pack.get('addresse', ''), str(pack.get('msgNo', ''))
        with self._pool_lock:
            for msg in reversed(self.aprs_msg_pool['message']):
                if msg.get('from', '') == own and msg.get('addresse', '') == dest \
                        and str(msg.get('msgNo', '')) == msg_no:
                    if sent and msg.get('ack_state', '') not in MSG_FINAL_STATES:
                        msg['ack_state'] = 'sent'
                    if not sent:
                        msg['tx_fail'] = int(msg.get('tx_fail', 0) or 0) + 1
                    msg['tries'] = int(pack.get('N', 0))
                    msg['last_tx'] = now
                    return dict(msg)
        return None

    def resend_msg(self, own: str, dest: str, msg_no: str) -> bool:
        """ M2 Neu-Senden (user decision Q2: given up -> resend by button): a rejected or given-up message
        goes into the spooler again as a NEW message (new number, tries from 0, same port and path); the old
        one is marked 'resent'. Only on a user action, never automatically. """
        with self._pool_lock:
            old = None
            for msg in reversed(self.aprs_msg_pool['message']):
                if msg.get('from', '') == own and msg.get('addresse', '') == dest \
                        and str(msg.get('msgNo', '')) == str(msg_no):
                    old = msg
                    break
            if old is None or not can_resend(old) or not has_port(old.get('port_id')):
                return False
            old['ack_state'] = 'resent'
            pack = {k: old[k] for k in ('from', 'addresse', 'address', 'port_id', 'via', 'format', 'to')
                    if k in old}
            pack['path'] = list(old.get('path', []))
            text = str(old.get('message_text', ''))
        pack.setdefault('address', dest)
        pack['rx_time'] = datetime.now()
        logger.info(f"APRS-SMS: message {msg_no} to {dest} sent again (user)")
        self.send_pn_msg(pack, text, with_ack=True)
        self._count('msg:resent')
        with self._pool_lock:
            old['resent_as'] = str(pack.get('msgNo', ''))
            old_copy = dict(old)
        self._update_gui_aprs_msg_win(old_copy)
        return True

    def _send_ack(self, pack_to_resp):
        msg_no = pack_to_resp.get('msgNo', False)
        if msg_no:
            pack        = dict(pack_to_resp)
            from_call   = pack.get('addresse', '')
            to_call     = pack.get('from', '')
            # Q3 (user decision): our own default path of the port, not the reversed receive path (S4)
            path        = msg_default_path(pack.get('port_id', ''))
            pack['is_ack']      = True
            pack['address']     = to_call
            pack['addresse']    = to_call
            pack['from']        = from_call
            pack['path']        = path
            # Q4 (replyacks.txt #4): to a station that uses reply-acks the ack is the exact copy 'ackMM}AA'
            field = reply_ack_field(pack_to_resp.get('raw', '')) if reply_ack_on() else None
            self.send_aprs_text_msg(pack, f"ack{field or msg_no}", False)

    """
    def send_rej(self, pack_to_resp):
        pass
    """
    def get_spooler_buffer(self):
        """ copy (T1: the GUI iterates it while RX and tasker change the spooler) """
        with self._spool_lock:
            return {msg_no: dict(pack) for msg_no, pack in self._spooler_buffer.items()}

    def get_pn_msg_for_call(self, call: str):
        ret = []
        for arps_msg in list(self.aprs_msg_pool['message']):
            if arps_msg.get('addresse', '') == call:
                ret.append(arps_msg)
        return ret

    def del_pn_msgs_of(self, call: str):
        """ CLI //ACLEAR: drop the messages from and to <call> """
        with self._pool_lock:
            self.aprs_msg_pool['message'] = [m for m in self.aprs_msg_pool['message']
                                             if m.get('addresse') != call and m.get('from') != call]

    def del_pn_msg_pool(self):
        with self._pool_lock:
            self.aprs_msg_pool['message'] = []

    # ====================
    # E6 (R42 §5.1, spec ch. 14 'Alerts'): a new or replaced line alarms and is re-sounded until it is read
    def _bulletin_alarm(self, pack: dict, now: float = None):
        if not pack.get('unread'):
            return              # own line, same text or a group not wanted (E7)
        on, interval, on_is = bln_alarm_params()
        if not on or self._port_handler is None:
            return
        if str(pack.get('port_id', '')) in INET_PORT_IDS and not on_is:
            return              # heard over APRS-IS: shown as unread, no alarm unless switched on
        pack['bln_alarm'] = True
        api = getattr(self._port_handler, 'api', None)
        if hasattr(api, 'set_aprsMailAlarm_PH'):
            api.set_aprsMailAlarm_PH(True)
        self._bln_realarm_at = ((time.time() if now is None else now) + interval) if interval else 0.0

    def _bulletin_realarm(self, now: float):
        """ tasker: sound again (GUI only: no new notification, no automation event) while a line is unread """
        if not self._bln_realarm_at or now < self._bln_realarm_at:
            return
        on, interval, _on_is = bln_alarm_params()
        if not on or not interval or not self.bulletin_unread_count(alarmed=True):
            self._bln_realarm_at = 0.0
            return
        self._bln_realarm_at = now + interval
        self._ui_publish('alarm', name='aprs_mail', on=True)

    def bulletin_unread_count(self, alarmed: bool = False) -> int:
        """ unread lines; alarmed: only those that raised the alarm """
        with self._pool_lock:
            return sum(1 for b in self.aprs_msg_pool['bulletin']
                       if b.get('unread') and (not alarmed or b.get('bln_alarm')))

    def bulletins_mark_read(self) -> int:
        """ the user saw the board: no line is unread, the re-sound stops; -> lines marked """
        n = 0
        with self._pool_lock:
            for b in self.aprs_msg_pool['bulletin']:
                if b.get('unread'):
                    b['unread'] = False
                    n += 1
        self._bln_realarm_at = 0.0
        return n

    def del_bl_msg_pool(self):
        with self._pool_lock:
            self.aprs_msg_pool['bulletin'] = []

    # ==================================================
    # Callbacks
    def _aprs_msg_sys_new_msg(self, aprs_pack: dict):
        self._update_msg_gui(aprs_pack)
        self._notify_callbacks(aprs_pack)

    def register_callback(self, callback):
        """Callback registrieren (callable)"""
        if callable(callback) and callback not in self._callbacks:
            self._callbacks.append(callback)

    def unregister_callback(self, callback):
        """Callback entfernen"""
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def _notify_callbacks(self, msg: dict):
        """Interne Methode — wird nach Empfang einer neuen Nachricht aufgerufen"""
        for cb in self._callbacks[:]:  # Kopie, falls sich Liste während Aufruf ändert
            try:
                cb(msg)
            except Exception as e:
                logger.error(f"APRS Callback Error: {e}")

