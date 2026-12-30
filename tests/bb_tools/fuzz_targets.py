"""
Fuzz targets of the PoPT parsers (TESTWACHE R83). Each target: func(bytes) -> None, small synthetic seeds (calls
MD<n>xxx only), the allowed exceptions with their reason (taken from the callers in the product code). More seeds
from the folder in POPT_FUNK_BB_SEEDS (fuzz.seeds_from_env; corpus and captures never in the repo).

    TARGETS = {name: FuzzTarget}; ref of a target: 'tests.bb_tools.fuzz_targets:<NAME>'

Targets and entry points:
    ax25_frame   AX25Frame.decode_ax25frame (modulo 8 and 128), get_frame_conf, encode_ax25frame (digi path),
                 decode_xid_info/describe_xid, decode_frmr_info. Allowed: AX25DecodingERROR (the only thing
                 AX25Port rx (ax25Port.py ~1971) catches), AX25EncodingERROR on the re-encode (digi path catches it).
    kiss_stream  KissDeframer.feed in pieces + pop_text, Kiss.decode_tnc_multi_ch (fcs off/on/auto, smack auto/on),
                 Kiss.de_kiss_ax25kernel, Kiss.unknown_kiss_frame. Allowed: none (ax25Port_KISS._kiss_next_rx
                 catches nothing).
    netrom       codec.decode_l3 + monitor NetRom_decode_I_mon, decode_nodes_broadcast + NetRom_decode_UI_mon,
                 decode_RIF/decode_RIP (INP3 RIF), parse_l3, parse_l3rtt_text, is_nrr/decode_nrr/format_nrr.
                 Allowed: NetRomDecodingERROR (raised by the codec for "not NET/ROM", caught by
                 AX25Frame._decode_netrom and NetRom_decode_I). Note: AX25Frame._decode_netrom catches every other
                 exception too (logs it) - so a NET/ROM fault is only visible here, not in ax25_frame.
                 The L4 circuit (l4.NetRomL4) and NRR (nrr.NetRomNRR) are state machines with a node behind them,
                 no pure parser: not a target.
    fbb_lines    per line: parse_forward_header (FA/FB), parse_fs_line/fs_answer (FS), sid_features (SID),
                 parse_send_cmd/parse_response/is_prompt/is_rev_fwd (MBL/RLI text forward, 'F>'), parse_r_line,
                 parse_path_line, is_stamp (R: lines); whole text: split_fwd_message, r_hops, parse_fwd_paths.
                 Allowed: none (all of them return None/''/{} for garbage by their contract).
                 'F>' has no parser of its own (a compare in bbs_fwd_connection / is_rev_fwd).
    fbb_bin      decode_fa_header (allowed ValueError, IndexError: both callers - decode_passive_bin and
                 decode_bin_mail - catch them), decode_passive_bin (allowed none: catches itself).
    lzhuf        LZHUF_Comp.decode(max_out=MAX_OUT_MAIL, max_s=MAX_S_MAIL). Allowed: LzhufError (ValueError) and
                 IndexError - decode_bin_mail catches (LzhufError, IndexError, ValueError).
    wp           bbs_wp.parse / parse_answer (White Pages update lines and answers). Allowed: none (pure, "skipped").
    aprs         aprs_dec.parse_aprs_fm_ax25frame, format_aprs_f_monitor, aprs_is_override.parse. Needs aprslib;
                 without it the target is skipped with the reason. Allowed: none for the first two (they catch
                 aprslib's errors), aprslib.ParseError/UnknownFormat for aprs_is_override.parse ("raises like
                 aprslib.parse").
    telnet       TelnetDecoder.feed_parts (in pieces, with/without binary), LineEditor.feed, encode_output,
                 decode_text. Allowed: none ("never raises"). Oracle: a stream without 0xFF comes out unchanged, a
                 stream with every 0xFF doubled (IAC IAC) comes out as the original (RFC 854).
    ansi         AnsiStrip.feed in pieces + flush (utf8 off/on), strip_ansi_bytes. Allowed: none. Oracle: no ESC in
                 the output; with utf8 no C1 control as UTF-8 (C2 80..9F) in the output (SECURITY>CORE-184).
    remote_gui   Fern-GUI wire: wire.loads (bytes and str), client _error_text, assemble.check_meta / _decode on what
                 came out. Allowed: ValueError (loads: "ValueError for anything that is not wire data"; Broken is a
                 ValueError). Oracle: loads(dumps(v)) == v (TypeError of dumps allowed: a dict whose only key is
                 '__int_keys__' cannot travel by design). The transport itself is HTTP (http.server of the standard
                 library, web/server.py WebHandler) - no own frame parser to fuzz without a socket.
"""
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.bb_tools.fuzz import FuzzTarget  # noqa: E402

CALL_A, CALL_B, CALL_C, CALL_D = 'MD1ABC', 'MD2BBB', 'MD3CCC', 'MD4DDD'
NOW = datetime.datetime(2026, 12, 30, 12, 0, 0)


class OracleError(AssertionError):
    """ a target's own check failed (never on an allowed list) """


def _prepare():
    """ import order of PoPT (circular imports): cli first, like the unit tests do """
    import cli  # noqa: F401


# ======================================================================================================== helpers
def ax_addr(call, ssid=0, last=False, c_bit=False):
    """ 7 byte shifted AX.25 address field """
    call = call.ljust(6)[:6]
    out = bytes((ord(ch) << 1) & 0xFE for ch in call)
    return out + bytes([0x60 | ((ssid & 0x0F) << 1) | (0x80 if c_bit else 0) | (0x01 if last else 0)])


def ax_head(to=CALL_B, frm=CALL_A, vias=(), cmd=True):
    out = ax_addr(to, c_bit=cmd) + ax_addr(frm, last=not vias, c_bit=not cmd)
    for i, (via, h_bit) in enumerate(vias):
        out += ax_addr(via, last=i == len(vias) - 1, c_bit=h_bit)
    return out


def nr_call(call, ssid=0):
    """ NET/ROM address (7 bytes, shifted, no EOA) """
    return ax_addr(call, ssid)[:6] + bytes([((ssid & 0x0F) << 1) | 0x60])


def nr_alias(alias):
    return alias.ljust(6)[:6].encode('ascii')


# ======================================================================================================== AX.25
def _ax25_seeds():
    h = ax_head()
    h2 = ax_head(vias=((CALL_C, True), (CALL_D, False)))
    xid = b'\x82\x80\x00\x0a\x02\x02\x00\x21\x03\x03\x00\x02\x02\x08\x01\x07'
    l3 = nr_call(CALL_A) + nr_call(CALL_B, 1) + b'\x07' + b'\x01\x02\x00\x00\x05' + b'hello'
    nodes = b'\xff' + nr_alias('TSTA') + nr_call(CALL_C) + nr_alias('TSTC') + nr_call(CALL_B) + b'\xc0'
    return [
        h + b'\x03\xf0' + b'Hello MD2BBB',                      # UI text
        h2 + b'\x03\xf0' + b'=5200.00N/01100.00E-test',         # UI over two digis (one repeated)
        h + b'\x3f',                                             # SABM P
        h + b'\x6f',                                             # SABME P
        h + b'\x53',                                             # DISC P
        ax_head(cmd=False) + b'\x73',                            # UA F
        ax_head(cmd=False) + b'\x1f',                            # DM F
        h + b'\x31', h + b'\x25', h + b'\x49',                   # RR, RNR, REJ
        h + b'\x22\xf0' + b'data I frame',                       # I ns 1 nr 1
        h + b'\x02\x03\xf0' + b'mod128 I',                       # I modulo 128 (two control octets)
        h + b'\x01\x05',                                         # RR modulo 128
        ax_head(cmd=False) + b'\x87' + b'\x22\x44\x01',          # FRMR 3 octets
        ax_head(cmd=False) + b'\x87' + b'\x22\x00\x44\x00\x01',  # FRMR 5 octets
        h + b'\xaf' + xid,                                       # XID
        h + b'\x00\xcf' + l3,                                    # NET/ROM I
        h + b'\x03\xcf' + nodes,                                 # NODES UI
    ]


def _ax25_allowed():
    _prepare()
    from ax25.ax25Error import AX25DecodingERROR, AX25EncodingERROR
    return (AX25DecodingERROR, AX25EncodingERROR)


def fuzz_ax25_frame(data):
    _prepare()
    from ax25.ax25_l2.ax25dec_enc import AX25Frame, decode_frmr_info
    from ax25.ax25_l2.ax25_xid import decode_xid_info, describe_xid
    from ax25.ax25Error import AX25DecodingERROR
    for mod in (8, 128):
        frame = AX25Frame()
        try:
            frame.decode_ax25frame(bytes(data), modulo=mod)
        except AX25DecodingERROR:
            continue
        conf = frame.get_frame_conf()
        if conf.get('ctl_flag') == 'XID' or frame.ctl_byte.flag == 'XID':
            describe_xid(bytes(frame.payload))
        if frame.ctl_byte.flag == 'FRMR':
            decode_frmr_info(bytes(frame.payload), mod)
        frame.encode_ax25frame()             # digi path: a received frame goes out again
    describe_xid(bytes(data))
    decode_xid_info(bytes(data))


# ======================================================================================================== KISS
def _kiss_seeds():
    _prepare()
    from ax25.ax25_l2.ax25Kiss import crc16_smack
    frame = ax_head() + b'\x03\xf0' + b'kiss \xc0 \xdb data'
    esc = frame.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc')
    smack_block = b'\x80' + frame
    smack = smack_block + crc16_smack(smack_block).to_bytes(2, 'little')
    smack = smack.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc')
    return [
        b'\xc0\x00' + esc + b'\xc0',
        b'\xc0\xc0\x10' + esc + b'\xc0\xc0\x00' + esc + b'\xc0',          # two frames, channel 1 and 0
        b'TNC banner\r\ncmd:\xc0\x00' + esc + b'\xc0',                    # text before the first FEND
        b'\xc0\x01\x32\xc0\xc0\x02\x3f\xc0\xc0\xff\xc0',                  # TXD, P, return from KISS
        b'\xc0' + smack + b'\xc0',                                        # SMACK with CRC
        b'\xc0\x0c\x01' + esc + b'\xc0\xc0\x0e\x01\xc0',                  # BPQ multi-drop ack / poll
        b'\x00' + frame,                                                  # kernel form (no FEND)
    ]


def fuzz_kiss_stream(data):
    _prepare()
    from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    from ax25.ax25Error import AX25DecodingERROR
    data = bytes(data)
    step = (len(data) % 7) + 1
    kisses = [Kiss({'parm_kiss_fcs_mode': mode, 'parm_kiss_smack': smack, 'parm_PortNr': 0})
              for mode, smack in (('off', 'auto'), ('on', 'auto'), ('auto', 'on'))]
    deframer = KissDeframer()
    frames = []
    for i in range(0, len(data), step):
        frames.extend(deframer.feed(data[i:i + step]))
    deframer.pop_text()
    frames.extend(KissDeframer().feed(data))
    for kiss in kisses:
        for kiss_frame in frames:
            raw, channel = kiss.decode_tnc_multi_ch(kiss_frame)
            if raw is None:
                kiss.unknown_kiss_frame(kiss_frame)
                continue
            int(channel)
            try:
                AX25Frame().decode_ax25frame(bytes(raw))
            except AX25DecodingERROR:
                pass
        kiss.decode_tnc_multi_ch(data)
        kiss.de_kiss_ax25kernel(data)
        kiss.unknown_kiss_frame(data)


# ======================================================================================================== NET/ROM
def _netrom_seeds():
    l4_conreq = b'\x01\x02\x00\x00\x01' + b'\x04' + nr_call(CALL_C) + nr_call(CALL_A)
    l3 = nr_call(CALL_A) + nr_call(CALL_B, 1) + b'\x07'
    rtt_dest = nr_call('L3RTT')                                       # codec.L3RTT_CALL (protocol constant)
    rip = nr_call(CALL_C) + b'\x02' + b'\x00\x64' + b'\x06\x00' + b'TSTC' + b'\x07\x01' + bytes([10, 0, 0, 1, 32])
    rip += b'\x00'
    nrr_entries = nr_call(CALL_A) + b'\x05' + nr_call(CALL_B) + b'\x84'
    return [
        l3 + b'\x01\x02\x00\x00\x05' + b'info text',                  # INFO
        l3 + l4_conreq,                                               # CONREQ
        l3 + l4_conreq + nr_call(CALL_D) + nr_call(CALL_B),          # CONREQ with uplink and via
        l3 + b'\x01\x02\x03\x04\x02' + b'\x04',                       # CONACK
        l3 + b'\x01\x02\x00\x00\x03', l3 + b'\x01\x02\x00\x00\x04',  # DISC REQ / ACK
        l3 + b'\x01\x02\x00\x03\x06',                                 # INFO ACK
        l3 + b'\x01\x02\x00\xf0\x07',                                 # PID change
        nr_call(CALL_A) + rtt_dest + b'\x02' + b'\x00\x00\x00\x00\x05'
        + b'L3RTT: 12 34 56 78 TSTA LEVEL3_V2.1 PoPT $M60 $N',
        nr_call(CALL_A) + rtt_dest + b'\x02' + b'\x00\x00\x00\x00\x05' + b'BROAD' + nr_call(CALL_C) + nr_alias('TSTC')
        + nr_call(CALL_B) + b'\x80',
        b'\xff' + nr_alias('TSTA') + nr_call(CALL_C) + nr_alias('TSTC') + nr_call(CALL_B) + b'\xc0',   # NODES
        b'\xff' + rip + rip,                                          # INP3 RIF
        l3 + b'\x00\x01\x12\x34\x00' + nrr_entries,                   # NRR
        l3 + b'\x0c\x0c\x00\x00\x00' + b'\x45\x00\x00\x14' + b'\x00' * 16,   # IP over NET/ROM
    ]


def _netrom_allowed():
    from ax25.ax25_netrom.codec import NetRomDecodingERROR
    return (NetRomDecodingERROR,)


def fuzz_netrom(data):
    _prepare()
    from ax25.ax25_netrom import codec, monitor
    data = bytes(data)
    try:
        dec = codec.decode_l3(data, CALL_A)
    except codec.NetRomDecodingERROR:
        dec = None
    if dec:
        monitor.NetRom_decode_I_mon(dec)
    codec.NetRom_decode_I(data)
    try:
        nodes = codec.decode_nodes_broadcast(data, CALL_A)
    except codec.NetRomDecodingERROR:
        nodes = None
    if nodes:
        monitor.NetRom_decode_UI_mon(nodes)
    rif = codec.decode_RIF(data)
    if rif:
        monitor.NetRom_decode_RIF_mon({'rif_data': rif, 'is_rif': True})
    codec.decode_RIP(data)
    codec.parse_l3(data)
    codec.parse_l3rtt_text(data)
    codec.decode_nodes_entries(data)
    if codec.is_nrr(data):
        nrr = codec.decode_nrr(data)
        codec.format_nrr(nrr['entries'], data[14], CALL_A)


# ======================================================================================================== FBB
def _fbb_line_seeds():
    return [
        b'[FBB-7.0.10-AB1FHMRX$]\rFA P MD1ABC MD2BBB.#SAW.SAA.DEU.EU MD3CCC 123_MD2BBB 456\r'
        b'FB B MD1ABC EU TEST 4711-MD2BBB 5\rF> 3F\r',
        b'FS +-=H!120A5R\rFF\rFQ\r',
        b'SP MD3CCC @ MD2BBB < MD1ABC $123_MD2BBB\rOK\r>\rNO\rF>\r',
        b'Title of the mail\rR:261230/1200Z @:MD2BBB.#SAW.SAA.DEU.EU #:18122 [Town] $:2620_MD2BBB\r'
        b'R:261229/1112Z 2620@MD4DDD.#KEH.BAY.DEU.EU BPQK6.0.23\r\rFrom: MD1ABC\rTo: MD3CCC\r\rtext\r/EX\r',
        b'title\rextra title line\rR:261230/1200Z @:MD2BBB.#SAW.SAA.DEU.EU\r\rbody',
    ]


def fuzz_fbb_lines(data):
    _prepare()
    import re
    from bbs import bbs_fnc
    from bbs.bbs_net_data import parse_r_line, hops_from_lines
    from bbs.bbs_passive_fwd import sid_features
    from bbs.bbs_fwd_w0rli import parse_send_cmd, parse_response, is_prompt, is_rev_fwd
    from bbs.bbs_path import is_stamp, parse_path_line
    data = bytes(data)
    text = data.decode('latin-1')
    lines = re.split('\r\n|\r|\n', text)[:200]
    for line in lines:
        bbs_fnc.parse_forward_header(line)
        bbs_fnc.parse_fs_line(line)
        bbs_fnc.fs_answer(line, False)
        sid_features(line)
        parse_send_cmd(line, CALL_A)
        parse_response(line)
        is_prompt(line)
        is_rev_fwd(line)
        parse_r_line(line)
        raw = line.encode('latin-1')
        is_stamp(raw)
        parse_path_line(raw)
    raw_lines = [ln.encode('latin-1') for ln in lines]
    bbs_fnc.r_hops(raw_lines)
    bbs_fnc.parse_fwd_paths(raw_lines)
    bbs_fnc.get_pathlist_fm_header(raw_lines)
    hops_from_lines(raw_lines)
    for eol in (b'\r', b'\r\n'):
        bbs_fnc.split_fwd_message(data, eol)


def _fbb_bin_seeds():
    _prepare()
    from bbs.bbs_fnc import encode_fa_header, FBB_LZHUF
    text = b'Hello from MD1ABC\r' * 8
    out = []
    try:
        out.append(bytes(encode_fa_header(text, 'Test title')))
    except Exception:                    # noqa: BLE001 - the seed builder must not stop the target
        pass
    head = b'\x01\x0dTest title\x000\x00'
    comp = bytes(FBB_LZHUF().encode(text)) if hasattr(FBB_LZHUF, 'encode') else b'\x10\x00\x00\x00abc'
    chk = (-sum(comp)) & 0xFF
    out.append(head + b'\x02' + bytes([len(comp) & 0xFF]) + comp + b'\x04' + bytes([chk]))
    out.append(b'\x01\x05a\x000\x00\x02\x03abc\x04\x00')
    return out


def _fbb_bin_allowed():
    return (ValueError, IndexError)


def fuzz_fbb_bin(data):
    _prepare()
    from bbs.bbs_fnc import decode_fa_header
    from bbs.bbs_passive_fwd import decode_passive_bin
    data = bytes(data)
    decode_passive_bin(data, False)
    decode_passive_bin(data, True)
    decode_fa_header(bytearray(data))


def _lzhuf_seeds():
    _prepare()
    from fnc.lzhuf import LZHUF_Comp
    out = []
    for text in (b'Hello MD1ABC ' * 20, bytes(range(256)), b'a'):
        try:
            out.append(bytes(LZHUF_Comp().encode(text)))
        except Exception:                # noqa: BLE001
            pass
    return out or [b'\x0d\x00\x00\x00abcdef']


def _lzhuf_allowed():
    _prepare()
    from fnc.lzhuf import LzhufError
    return (LzhufError, ValueError, IndexError)


def fuzz_lzhuf(data):
    _prepare()
    from fnc.lzhuf import LZHUF_Comp, MAX_OUT_MAIL
    LZHUF_Comp().decode(bytes(data), max_out=MAX_OUT_MAIL, max_s=1.0)


# ======================================================================================================== WP
def _wp_seeds():
    return [
        b'On 261230 MD1ABC/U @ MD2BBB.#SAW.SAA.DEU.EU zip 12345 Name Town\r'
        b'On 261229 MD3CCC @ MD2BBB zip ? ? ?\rMD4DDD ?\r',
        b'On 261230 MD1ABC @ MD2BBB.#SAW.SAA.DEU.EU zip D-123 Name Town\r[ From WP @ MD2BBB ]\r'
        b'***  MD3CCC not found.\r',
    ]


def fuzz_wp(data):
    _prepare()
    from bbs import bbs_wp
    data = bytes(data)
    bbs_wp.parse(data, NOW)
    bbs_wp.parse_answer(data, NOW)
    bbs_wp.parse(data.decode('latin-1'), NOW.date())


# ======================================================================================================== APRS
def _aprs_skip():
    try:
        import aprslib  # noqa: F401
    except ImportError as ex:
        return 'aprslib not importable here (%s)' % ex
    return ''


def _aprs_seeds():
    return [
        b'!5200.00N/01100.00E-PoPT test',
        b'=5200.00N/01100.00E_090/005g010t050r000p000P000h50b10132',
        b':MD2BBB   :Hello{12',
        b'>status text',
        b'@301200z5200.00N/01100.00E>090/010/A=000100',
        b'T#001,100,200,300,400,500,00000000',
        b'}MD3CCC>MD2BBB,TCPIP,MD1ABC*::MD4DDD   :inner{1',
        b';OBJECT   *301200z5200.00N/01100.00E-obj',
        b'<IGATE,MSG_CNT=1,LOC_CNT=2',
    ]


def _aprs_allowed():
    import aprslib
    return (aprslib.ParseError, aprslib.UnknownFormat)


def fuzz_aprs(data):
    _prepare()
    from ax25aprs import aprs_dec, aprs_is_override
    data = bytes(data)
    conf = {'from_call_str': CALL_A, 'to_call_str': CALL_B, 'via_calls_str_c_bit': [(CALL_C, True)],
            'payload': data, 'ctl_flag': 'UI'}
    aprs_dec.parse_aprs_fm_ax25frame(conf)
    aprs_dec.format_aprs_f_monitor(ax25frame_conf=conf, own_locator='JO52AA')
    line = '%s>%s,%s*:%s' % (CALL_A, CALL_B, CALL_C, data.decode('latin-1'))
    aprs_is_override.parse(line)


# ======================================================================================================== telnet / ANSI
def _telnet_seeds():
    return [
        b'\xff\xfd\x01\xff\xfd\x03\xff\xfb\x18MD1ABC\r\n',              # DO ECHO, DO SGA, WILL TTYPE
        b'\xff\xfa\x18\x00VT100\xff\xf0pass\r\x00',                     # SB TTYPE IS ... SE
        b'\xff\xfb\x00\xff\xfd\x00binary \xff\xff data\xff\xfc\x00\r',   # WILL/DO BINARY, IAC IAC, WONT
        b'line one\x08\x7f\x15again\r\nline\ntwo\r',
        b'\xff\xf6\xff\xf6\xff\xf8\xff\xf7\xff\xf4\xff\xf1',             # AYT, EL, EC, IP, NOP
    ]


def fuzz_telnet(data):
    _prepare()
    from ax25.ax25_ports.telnet import telnet_proto as tp
    data = bytes(data)
    step = (len(data) % 5) + 1
    for binary_ok in (False, True):
        dec = tp.TelnetDecoder(clock=lambda: 0.0)
        dec.offer(tp.OPT_ECHO, True)
        dec.allow_binary(binary_ok)
        ed = tp.LineEditor(max_len=64)
        for i in range(0, len(data), step):
            parts, _answer = dec.feed_parts(data[i:i + step])
            for _binary, part in parts:
                ed.feed(part)
        ed.take_cut()
        ed.pending       # noqa: B018 - a property
        tp.encode_output(data, binary_ok)
        tp.decode_text(data)
    # oracles (RFC 854): no IAC -> unchanged; every IAC doubled -> the original
    plain = data.replace(b'\xff', b'')
    clean, answer = tp.TelnetDecoder(clock=lambda: 0.0).feed(plain)
    if clean != plain or answer:
        raise OracleError('telnet: stream without IAC changed (%d -> %d bytes, answer %r)'
                          % (len(plain), len(clean), answer[:16]))
    clean, _answer = tp.TelnetDecoder(clock=lambda: 0.0).feed(data.replace(b'\xff', b'\xff\xff'))
    if clean != data:
        raise OracleError('telnet: IAC IAC not the data byte 0xFF (%d -> %d bytes)' % (len(data), len(clean)))


def _ansi_seeds():
    return [
        b'\x1b[1;31mred\x1b[0m text \x1b]0;title\x07 more \x1bP dcs \x1b\\ end',
        b'utf8 \xc2\x9b31m c1 \xc2\xa0 nbsp \xc3\xa4',
        b'\x1b[?25l\x1b(B\x1b=\x1b>plain\r\n',
    ]


def fuzz_ansi(data):
    _prepare()
    from fnc.ansi_strip import AnsiStrip, strip_ansi_bytes
    data = bytes(data)
    step = (len(data) % 6) + 1
    for utf8 in (False, True):
        st = AnsiStrip(utf8=utf8)
        out = bytearray()
        for i in range(0, len(data), step):
            out += st.feed(data[i:i + step])
        out += st.flush()
        whole = strip_ansi_bytes(data, utf8)
        for name, got in (('feed', bytes(out)), ('strip_ansi_bytes', bytes(whole))):
            if b'\x1b' in got:
                raise OracleError('ansi utf8=%s %s: ESC in the output at %d' % (utf8, name, got.index(b'\x1b')))
            if utf8:
                for j in range(len(got) - 1):
                    if got[j] == 0xC2 and 0x80 <= got[j + 1] <= 0x9F:
                        raise OracleError('ansi utf8=True %s: C1 control C2 %02X in the output at %d'
                                          % (name, got[j + 1], j))


# ======================================================================================================== Fern-GUI
def _remote_seeds():
    return [
        b'{"v": 1, "name": "mh.list", "args": {"port": 0}}',
        b'{"__int_keys__": [[0, {"call": "MD1ABC"}], [1, [1, 2.5, null, true]]]}',
        b'{"error": "QueryRefused", "msg": "no"}',
        b'{"id": "0123456789abcdef0123", "parts": 2, "bytes": 5000, "sha256": "' + b'a' * 64 + b'", "secret": false}',
        b'{"n": 0, "data": "aGVsbG8=", "transfer": "0123456789abcdef0123", "of": 1}',
        b'[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[1]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]',
    ]


def _remote_allowed():
    return (ValueError,)


def fuzz_remote_gui(data):
    _prepare()
    from core.ui_port import wire
    from core.ui_port.net import assemble
    data = bytes(data)
    values = []
    try:
        values.append(wire.loads(data))
    except ValueError:
        pass
    try:
        values.append(wire.loads(data.decode('latin-1')))
    except ValueError:
        pass
    for value in values:
        try:
            text = wire.dumps(value)
        except TypeError:
            text = None
        if text is not None and wire.loads(text) != value:
            raise OracleError('wire: loads(dumps(v)) != v for %r' % (str(value)[:80],))
        if isinstance(value, dict):
            if 'error' in value:
                # the product path of an answer with an error (core/ui_port/net/client.py: every answer goes
                # through _error_text); wire.error_from_wire is used by tests only (lang1 30.12.: not fuzzed)
                from core.ui_port.net.client import _error_text
                text = _error_text(value.get('error') or 'QueryRefused', value.get('msg'))
                if not isinstance(text, str):
                    raise OracleError('client _error_text gave %r, not a text' % (type(text).__name__,))
            try:
                assemble.check_meta(value, 4096, assemble.CLIENT_LIMIT)
            except assemble.Broken:
                pass
            try:
                assemble._decode(value.get('data'), 5)
            except assemble.Broken:
                pass


# ======================================================================================================== registry
AX25_FRAME = FuzzTarget('ax25_frame', fuzz_ax25_frame, _ax25_seeds, _ax25_allowed,
                        why='AX25Port rx catches only AX25DecodingERROR; digi re-encode AX25EncodingERROR')
KISS_STREAM = FuzzTarget('kiss_stream', fuzz_kiss_stream, _kiss_seeds,
                         why='ax25Port_KISS._kiss_next_rx catches nothing')
NETROM = FuzzTarget('netrom', fuzz_netrom, _netrom_seeds, _netrom_allowed,
                    why='codec raises NetRomDecodingERROR for "not NET/ROM"')
FBB_LINES = FuzzTarget('fbb_lines', fuzz_fbb_lines, _fbb_line_seeds,
                       why='line parsers return None/{} for garbage')
FBB_BIN = FuzzTarget('fbb_bin', fuzz_fbb_bin, _fbb_bin_seeds, _fbb_bin_allowed,
                     why='decode_passive_bin and decode_bin_mail catch ValueError/IndexError of decode_fa_header')
LZHUF = FuzzTarget('lzhuf', fuzz_lzhuf, _lzhuf_seeds, _lzhuf_allowed,
                   why='decode_bin_mail catches LzhufError, IndexError, ValueError')
WP = FuzzTarget('wp', fuzz_wp, _wp_seeds, why='pure parser, garbage is "skipped"')
APRS = FuzzTarget('aprs', fuzz_aprs, _aprs_seeds, _aprs_allowed, skip=_aprs_skip,
                  why='parse_aprs_fm_ax25frame catches aprslib errors; aprs_is_override.parse raises them')
TELNET = FuzzTarget('telnet', fuzz_telnet, _telnet_seeds, why='TelnetDecoder "never raises"')
ANSI = FuzzTarget('ansi', fuzz_ansi, _ansi_seeds, why='send filter, never raises')
REMOTE_GUI = FuzzTarget('remote_gui', fuzz_remote_gui, _remote_seeds, _remote_allowed,
                        why='wire.loads: ValueError for anything that is not wire data')

TARGETS = {t.name: t for t in (AX25_FRAME, KISS_STREAM, NETROM, FBB_LINES, FBB_BIN, LZHUF, WP, APRS, TELNET,
                               ANSI, REMOTE_GUI)}


def ref(name):
    for attr, value in globals().items():
        if isinstance(value, FuzzTarget) and value.name == name and attr.isupper():
            return '%s:%s' % (__name__, attr)
    raise KeyError(name)
