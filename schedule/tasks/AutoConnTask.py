import re
import threading
import time
import traceback

from cfg.constant import SERVICE_CH_START, TASK_TYP_FWD
from cfg.logger_config import logger, BBS_LOG
from cfg.popt_config import POPT_CFG
from cli import NoneCLI
from fnc.line_end import to_cr


# KOORDINATION>BBS-84: answers of a node that say a connect script step will not come off. The TNN/BPQ forms are
# fwd_connect.is_end_answer (spec WEITER_CONNECT 2.2); the PoPT node's own ones are below (ax25Connection N2
# failure, cliMain 'Link Busy', l4_session 'Disconnected fm'), plus TNN's bare '*** DISCONNECTED'.
_OWN_FAIL = re.compile(rb'^\s*(?:\*\*\*\s*|[A-Za-z0-9#_\-]{1,9}(?::[A-Za-z0-9#_\-]{1,9})?\}\s*)?'
                       rb'(?:failed\s+to\s+connect|link\s+busy|disconnected(?:\s+fm\b|\s*$))', re.I)
SCRIPT_LINE_MAX = 512
SCRIPT_NOTE_MAX = 80        # R83-1 C4: received text in the log of a step that ran out


def is_script_fail(line: bytes) -> bool:
    """ one line of the node: a connect failure answer (no monitor line) """
    from ax25.ax25_l3.fwd_connect import is_end_answer, is_monitor_line
    line = bytes(line or b'').strip(b'\r\n')
    if not line or is_monitor_line(line):
        return False
    return bool(_OWN_FAIL.match(line)) or is_end_answer(line)


class ScriptCLI(NoneCLI):
    """ NoneCLI that also reads the node's answers while a connect script step waits (KOORDINATION>BBS-84). Only
        whole lines count, the buffer is bounded; the task asks fail_line and clears it before each step. """
    def init(self):
        super().init()
        self.watch = False
        self.fail_line = b''
        self._script_buf = b''
        self.last_text = b''

    def cli_exec(self, inp=b''):
        if getattr(self, 'watch', False):
            # R83-1 B2 / C4: what came last during the step, for the log of a step that runs out
            self.last_text = (getattr(self, 'last_text', b'') + bytes(inp or b''))[-SCRIPT_LINE_MAX:]
        if getattr(self, 'watch', False) and not getattr(self, 'fail_line', b''):
            self._script_watch(bytes(inp or b''))
        return super().cli_exec(inp)

    def _script_watch(self, data: bytes):
        buf = to_cr(getattr(self, '_script_buf', b'') + data)
        *lines, rest = buf.split(b'\r')
        self._script_buf = rest[-SCRIPT_LINE_MAX:]
        for line in lines + ([rest] if is_script_fail(rest) else []):
            if is_script_fail(line[:SCRIPT_LINE_MAX]):
                self.fail_line = line[:SCRIPT_LINE_MAX]
                self._script_buf = b''
                return

    def start_watch(self):
        self.watch, self.fail_line, self._script_buf, self.last_text = True, b'', b'', b''

    def stop_watch(self):
        self.watch, self._script_buf = False, b''


def via_node_script(dest_call: str, port_id=None, via_calls=None) -> list:
    """ the default connect script of a forward over the own node: the node connects the partner.
        KOORDINATION>BBS-84: with the partner's port (port_id >= 0) 'C <dest> [<vias>] <port>' (PoPT node syntax,
        port at the end as in TNN), so the node does not pick the port by MH/route itself (live: AXIP instead of
        the radio port the partner is heard on). Without a port as before: 'C <dest>'. """
    dest = str(dest_call or '').strip().upper()
    if not dest:
        return []
    words = [dest]
    try:
        port = int(port_id)
    except (TypeError, ValueError):
        port = -1
    step = {'cmd': f'C {dest}', 'dest_call': dest.split('-')[0], 'wait': 0}
    if port >= 0:
        words += [str(v).strip().upper() for v in (via_calls or []) if str(v or '').strip()]
        words.append(str(port))
        # fwd_connect.command_target reads no trailing port, so the exact call (SSID) is announced by the step
        step.update(cmd='C ' + ' '.join(words), expect=dest)
    return [step]


def _last_text_note(cli) -> str:
    """ R83-1 C4: the text received last during the step that ran out, short and printable only (a challenge or
        other secret of the peer never in full: at most the last SCRIPT_NOTE_MAX characters) """
    raw = bytes(getattr(cli, 'last_text', b'') or b'')
    text = ''.join(ch if 32 <= ord(ch) < 127 else ' ' for ch in raw.decode('latin-1'))
    text = ' '.join(text.split())[-SCRIPT_NOTE_MAX:]
    return f", last received: '{text}'" if text else ', nothing received'


class AutoConnTask:
    def __init__(self, port_handler, conf: dict):
        """
        self._conf = {
            'task_typ': 'PMS',
            'port_id': 0,
            'own_call': 'MD2SAW',
            'dest_call': 'DBO527',
            'via_calls': ['DNX527-1'],
            'axip_add': ('192.168.178.160', 8093),
        }
        """
        #conf['conn_script'] = [
        #    {'cmd': 'c celle', 'dest_call': 'CEN0DE', 'wait': 0},
        #    {'cmd': 'm', 'dest_call': 'CE0BBS', 'wait': 0}
        #]
        self._conf          = conf
        self._port_handler  = port_handler

        if self._conf.get('via_node'):
            # R48 (BBS-74 c): over the own node, as under TNN: local link box -> node, then the script ('C P')
            if not self._conf.get('conn_script'):
                # the partner's port goes to the node only with fwd_node_port (KOORDINATION>BBS-84, default off)
                port = self._conf.get('port_id', -1) if self._conf.get('node_port') else -1
                self._conf = dict(self._conf, conn_script=via_node_script(
                    self._conf.get('dest_call', ''), port, self._conf.get('via_calls')))
            connection = self._via_node_connect()
        else:
            if not self._conf.get('conn_script', {}):
                dest_call = self._conf.get('dest_call')
                via_calls = self._conf.get('via_calls')
            else:
                # the script starts at the first via call; without one there is nothing to connect (H48F-BBS-3)
                dest_call = (list(self._conf.get('via_calls') or []) or [None])[0]
                via_calls = []
            if not dest_call:
                connection = (False, f"connect script of {self._conf.get('dest_call', '')} without a via call "
                                     f"and not over the own node")
            else:
                connection = self._outgoing(port_handler, dest_call, via_calls)


        self._conn_script_i       = 0
        self._conn_script_w_state = False
        self._conn_script_w_timer = 0
        self._connection        = None
        self.e                  = False
        self._state_exec        = None
        self.state_id           = 1
        self._state_tab = {
            TASK_TYP_FWD: {
                0: self._end_connection,
                1: self._conn_script,
                2: self._PMS_fwd_init,
                4: self._PMS_wait_rev_fwd_ended,
            }
        }.get(self._conf.get('task_typ', ''), {})
        if not self._state_tab:
            self.e = True
            logger.error(f"Error ConnTask no state_tab Typ: {self._conf}")
            self._set_state_exec(0)
        if not connection[0]:
            self.e = True
            logger.error(f"Error ConnTask connection: {connection[1]}")
            self._set_state_exec(0)
        else:
            self._connection            = connection[0]
            self._connection.cli        = ScriptCLI(self._connection)
            self._connection.cli_type   = f"Task: {self._conf.get('task_typ', '-')}"
            self._get_call              = lambda : self._connection.to_call_str.split('-')[0]
            # If task_typ == : ...... or dict for getting Param
            # the partner key is the base call, dest_call may carry the SSID (H48F-BBS-4)
            dest = str(self._conf.get('dest_call') or '')
            fwd_cfg = POPT_CFG.get_BBS_FWD_cfg(dest) or POPT_CFG.get_BBS_FWD_cfg(dest.split('-')[0])
            # KOORDINATION>BBS-84: a script step waits t_o_script (default 5 min), no longer t_o_dead_conn (live 28 min)
            from bbs.bbs_cfg_check import script_step_minutes
            self._fwd_key               = dest.split('-')[0]
            self._conn_script_to_param  = script_step_minutes(fwd_cfg.get('t_o_script')) * 60
            self._conn_script_to        = time.monotonic() + self._conn_script_to_param
            logger.debug("ConnTask connection: Start")
            if self._conf.get('conn_script', []):
                self._set_state_exec(1)
            else:
                self._set_state_exec(2)

            self._exec_state_tab()

    def _outgoing(self, port_handler, dest_call, via_calls) -> tuple:
        return port_handler.connection_manager.new_outgoing_connection(
            dest_call=  dest_call,
            own_call=   self._conf.get('own_call'),
            via_calls=  via_calls,                            # Auto lookup in MH if not exclusive Mode
            port_id=    self._conf.get('port_id', -1),        # -1 Auto lookup in MH list
            axip_add=   self._conf.get('axip_add', ('', 0)),  # AXIP Adress
            exclusive=  True,                                 # True = no lookup in MH list
            link_conn=  None,                                 # Linked Connection AX25Conn
            channel=    SERVICE_CH_START,                     # GUI Channel
        )

    def _via_node_connect(self) -> tuple:
        """ -> (session, text) like new_outgoing_connection; (False, text) without a node """
        get_engine = getattr(self._port_handler, 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if engine is None or not getattr(engine, 'node_call', ''):
            return False, 'Error: no node in this PoPT (forward over the own node)'
        from core.routing.local_link import connect_outgoing
        session, text = connect_outgoing(engine, self._conf.get('own_call', ''), channel=SERVICE_CH_START,
                                         port_id=int(self._conf.get('port_id', -1)))
        if session is None:
            return False, text or 'Error: local link to the node refused'
        return session, ''

    def crone(self):
        try:
            if self.e:
                self._ConnTask_ende()
            if not self._is_connected():
                self._reach_note(False)         # PRIO 158: the try ended without reaching the forward
                self._ConnTask_ende()
                return False
            self._exec_state_tab()
            return True
        except Exception as ex:
            logger.error(
                f"Fehler in AutoConnTask crone: {ex}, Thread: {threading.current_thread().name}")
            traceback.print_exc()
            raise ex

    def _set_state_exec(self, state_id):
        if self._state_tab:
            logger.debug(f"AutoConn State change: {self.state_id} > {state_id}")
            self.state_id    = state_id
            self._state_exec = self._state_tab[self.state_id]

    def _exec_state_tab(self):
        if self._state_exec:
            self._state_exec()

    def _is_connected(self):
        if self.e:
            return False
        if not self._connection:
            self.e = True
            return False
        state_index = self._connection.l3_state_id
        if not state_index:
            self.e = True
            return False
        if state_index in [1, 3, 4]:
            return False
        return True

    def _ConnTask_ende(self):
        # print(f"ConnTask {self._conf.get('task_typ', '')} END")
        if self.state_id:
            self._set_state_exec(0)
        bbs = self._port_handler.get_bbs()
        fwd_connections = bbs.get_fwd_connections()
        if not fwd_connections:
            self._port_handler.api.set_pmsFwdAlarm(False)

    def _end_connection(self):
        # 0
        if not self._connection:
            return
        if not self._connection.is_tx_buff_empty:
            return
        self._connection.conn_disco()

    ###############################################
    def _conn_script(self):
        # 1
        try:
            step: dict = self._conf.get('conn_script', [])[self._conn_script_i]
        except Exception as ex:
            logger.error(f"Connect Script       : {ex}")
            logger.error(f"  conn_script conf   : {self._conf.get('conn_script', [])}")
            logger.error(f"  conn_script_i      : {self._conn_script_i}")
            logger.error(f"  conn_script_w_state: {self._conn_script_w_state}")
            logger.error(f"  conn_script_w_timer: {self._conn_script_w_timer}")
            self.e = True
            self._set_state_exec(0)
        else:
            cmd         = step.get('cmd', '')
            dest_call   = step.get('dest_call', '')
            wait        = step.get('wait', 0)

            if self._is_connected():
                state_index = self._connection.l3_state_id
                if state_index != 5:
                    return
                if not self._conn_script_w_state:
                    cmd += '\r'
                    cmd = cmd.encode('UTF-8', 'ignore')
                    expect_call = step.get('expect') or dest_call
                    if expect_call:
                        # AX25-34: the node's 'connected to' line counts only when expected. A step without 'C'
                        # (a bare alias like 'BOX') announces its target here; a 'C <call>' line is noted by
                        # send_data itself and then wins.
                        expect = getattr(self._connection, 'expect_onward_connect', None)
                        if callable(expect):
                            expect(expect_call)
                    watch = getattr(self._connection.cli, 'start_watch', None)
                    if callable(watch):
                        watch()                         # only the answers to this step count
                    self._connection.send_data(cmd)
                    self._conn_script_w_state        = True
                    self._conn_script_to             = time.monotonic() + self._conn_script_to_param
                    if wait:
                        self._conn_script_w_timer = time.monotonic() + wait
                else:
                    fail_line = getattr(self._connection.cli, 'fail_line', b'')
                    if fail_line:
                        self._script_failed(f"node answered: {bytes(fail_line).decode('ASCII', 'replace')[:80]}")
                        return
                    if time.monotonic() < self._conn_script_w_timer:
                        return
                    conn_dest_call = self._get_call()
                    if self._at_call(dest_call) or wait:
                        self._conn_script_to      = time.monotonic() + self._conn_script_to_param
                        self._conn_script_i      += 1
                        self._conn_script_w_state = False
                        stop = getattr(self._connection.cli, 'stop_watch', None)
                        if callable(stop):
                            stop()
                        if self._conn_script_i == len(self._conf.get('conn_script', [])):
                            if not self._at_call(self._conf.get('dest_call')):
                                # KOORDINATION>BBS-243 c (live 2.127.97): the script ended elsewhere (e.g. still at
                                # the own node) - no forward with that station, a failed try like a node answer
                                self._script_failed(f"script ended at {conn_dest_call}, not at the partner")
                                return
                            # BBS-FWD Init
                            self._set_state_exec(2)
                        return

            if time.monotonic() > self._conn_script_to:
                self._script_failed(f"no answer within {int(self._conn_script_to_param // 60)} min (t_o_script)"
                                    + _last_text_note(getattr(self._connection, 'cli', None)))

    def _at_call(self, dest_call) -> bool:
        """ R83-1 B2: the link is at the step's destination. With an SSID ('MD5BBS-7') the call exactly, without
            one the base call (any SSID). Before: the base call of the link against the step's call as written - a
            step with SSID never matched, the script waited until t_o_script and failed """
        want = str(dest_call or '').strip().upper()
        if not want:
            return False
        full = str(getattr(self._connection, 'to_call_str', '') or '').upper()
        base, _, ssid = want.partition('-')
        if ssid and ssid != '0':
            return full == want
        return full.split('-')[0] == base

    def _script_failed(self, why: str):
        """ KOORDINATION>BBS-84: a script step did not come off (node failure answer or step timeout): disconnect
            at once, count connect_fail and note the error of the partner (BBS log, status) """
        dest = self._conf.get('dest_call')
        key = getattr(self, '_fwd_key', '') or str(dest or '').split('-')[0]
        # R63 b: one line per try, WARNING until the ERROR_AFTER-th failure in a row; the next try waits longer
        from bbs.bbs_fwd_backoff import BACKOFF
        fails, wait, is_error = BACKOFF.failed(key)
        log = BBS_LOG.error if is_error else BBS_LOG.warning
        log(f"Connect Script failed: {dest}, step {self._conn_script_i + 1}: {why} (at {self._get_call()}, "
            f"disconnecting; failure {fails} in a row"
            + (f", next try not before {int(wait // 60)} min)" if wait else ")"))
        stop = getattr(self._connection.cli, 'stop_watch', None)
        if callable(stop):
            stop()
        try:
            bbs = self._port_handler.get_bbs()
            key = getattr(self, '_fwd_key', '') or str(dest or '').split('-')[0]
            if hasattr(bbs, 'note_fwd_error'):
                bbs.note_fwd_error(key, f'connect script: {why}')
            if hasattr(bbs, 'count_opt_statistic'):
                bbs.count_opt_statistic(key, 'connect_fail')
        except Exception as ex:             # the count must never keep the link open
            logger.warning(f"Connect Script failed: error note for {dest}: {ex!r}")
        self._set_state_exec(4)
        self._exec_state_tab()

    ###############################################
    # PMS
    def _PMS_fwd_init(self):
        # 2
        if self._connection.bbsFwd_init():
            from bbs.bbs_fwd_backoff import BACKOFF
            BACKOFF.ok(getattr(self, '_fwd_key', ''))       # R63 b: the partner answered, tries as planned
            self._reach_note(True)
            if self._conf.get('conn_script', []):
                self._connection.bbs_connection.connection_rx(self._connection.rx_buf_rawData)
            self._set_state_exec(4)
        else:
            logger.error("_PMS_fwd_init > bbsFwd_init")
            self._set_state_exec(0)

    def _reach_way(self) -> str:
        if self._conf.get('via_node'):
            return 'n'
        host = (self._conf.get('axip_add') or ('', 0))[0] if isinstance(self._conf.get('axip_add'), (tuple, list)) \
            else ''
        return 'a' if host else 'r'

    def _reach_note(self, ok: bool):
        """ PRIO 158: once per task - reached (the forward started) or failed (the try ended before). A task whose
            connection never went out (no port, no node) is no try on air and is not noted. """
        if self.__dict__.get('_reach_done') or not self.__dict__.get('_connection'):
            return
        self._reach_done = True
        try:
            bbs = self._port_handler.get_bbs()
            note = getattr(bbs, 'note_fwd_reach', None)
            if callable(note):
                note(self._conf.get('dest_call', ''), ok, self._reach_way())
        except Exception as ex:         # noqa: BLE001 - the profile must never stop the task
            logger.debug(f"AutoConnTask: reach note: {ex!r}")

    def _PMS_wait_rev_fwd_ended(self):
        # 4
        if not hasattr(self._connection, 'bbs_connection') or\
            not hasattr(self._connection, 'get_tx_buff_len'):
            self._ConnTask_ende()
            return
        if self._connection.bbs_connection:
            return
        if self._connection.get_tx_buff_len:
            return
        if self._connection:
            self._end_connection()
        else:
            self._ConnTask_ende()

    ##########################################
    #
