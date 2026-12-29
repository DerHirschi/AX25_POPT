"""
R82 (KOORDINATION>DIREWOLF-56/57): the air time Dire Wolf adds with its own FEC transmit.

With FX25TX 16 / 32 / 64 Dire Wolf sends each AX.25 frame (bit stuffed, with its flags and FCS) inside an FX.25
block: an 8 byte correlation tag and a Reed-Solomon code block of fixed size, the data part filled up to the block.
PoPT and the peer's node never see these bytes, so every air time PoPT computed from parm_baud x bytes was short
(T1 start, T2, the EAX block, the port group, DAMA, the timing advice). Users lowered parm_baud by hand to make up for
it; that is right for one frame size only (an RR grows by a factor 3 to 7, a long I frame by 1.2 to 1.7).

    port_fec(port_cfg, ext_cfgs, read_conf)   -> the FEC transmit of a Dire Wolf port: FX25_16/32/64, OFF, UNKNOWN
    own_fec(...)                              -> {fx25tx, il2ptx, source} as ext.rx_own_fec gives it
    extra_s(nbytes, baud, fec)                -> seconds on air on top of plain AX.25 for one frame of nbytes

Only fixed check bytes are corrected: the block for a frame length is then known (the FX.25 tag table). FX25TX 1
(Dire Wolf picks the check bytes itself), other values and IL2P are UNKNOWN: no correction, the timing advice shows
a hint (no IL2P number without a measurement, KOORDINATION>DIREWOLF-57). A frame too long for the blocks goes out
as plain AX.25 (Dire Wolf's 'too large' line, rx_quality 'fx25_too_long'): no correction either.

Pure: no I/O of its own (read_conf is the caller's), no Tk. Python >= 3.8, stdlib only.
"""
import math
from typing import Callable, Optional, Tuple, Union

TAG_BYTES = 8               # FX.25 correlation tag
STUFFING = 1.03             # bit stuffing of the AX.25 bits inside the block, estimate for mixed data
FRAME_ADD = 4               # FCS 2 + opening and closing flag, inside the data part

# check bytes -> ((block bytes, data bytes), ...) of the FX.25 correlation tags, smallest first
FX25_BLOCKS = {
    16: ((48, 32), (80, 64), (144, 128), (255, 239)),
    32: ((64, 32), (96, 64), (160, 128), (255, 223)),
    64: ((128, 64), (192, 128), (255, 191)),
}

OFF = 'off'
UNKNOWN = 'unknown'
FX25_16 = ('fx25', 16)
FX25_32 = ('fx25', 32)
FX25_64 = ('fx25', 64)

Fec = Union[None, str, Tuple[str, int]]


def data_bytes(nbytes: int) -> int:
    """ bytes of the data part one AX.25 frame of nbytes (without FCS) takes: FCS, flags, bit stuffing """
    return int(math.ceil((max(0, int(nbytes)) + FRAME_ADD) * STUFFING))


def fx25_block(nbytes: int, check: int) -> Optional[int]:
    """ bytes of the smallest block that holds the frame, None: too long for FX.25 (sent plain).
        The block is chosen by the size with the stuffing estimate (a larger block is the safe side for the timers);
        a frame that only fits without stuffing is taken as sent in the largest block: Dire Wolf decides on the
        real bits (measured on ws2, Dire Wolf 1.6, -X 32: a frame of 216 bytes with little stuffing went in the
        223 block) """
    blocks = FX25_BLOCKS.get(int(check), ())
    need = data_bytes(nbytes)
    for block, data in blocks:
        if data >= need:
            return block
    if blocks and blocks[-1][1] >= max(0, int(nbytes)) + FRAME_ADD:
        return blocks[-1][0]
    return None


def extra_s(nbytes: int, baud, fec: Fec) -> float:
    """ seconds on air one frame of nbytes takes on top of plain AX.25 (its bytes, FCS, flags, stuffing).
        0.0 for OFF, UNKNOWN, None, an unknown check value and a frame too long for FX.25.
        It takes off 3 % stuffing (STUFFING) while port_group.estimate_airtime adds 10 % for plain AX.25: the
        sum comes out a little long - the safe side for the timers (DEV-Core KANN 3) """
    if not isinstance(fec, tuple) or len(fec) != 2 or fec[0] != 'fx25':
        return 0.0
    block = fx25_block(nbytes, fec[1])
    if block is None:
        return 0.0
    try:
        baud = max(1, int(baud))
    except (TypeError, ValueError):
        baud = 1200
    plain = (max(0, int(nbytes)) + FRAME_ADD) * STUFFING
    return max(0.0, (TAG_BYTES + block - plain) * 8.0 / baud)


def factor(nbytes: int, baud, fec: Fec) -> float:
    """ air time with FEC / without, for one frame (1.0 without a correction) """
    try:
        baud = max(1, int(baud))
    except (TypeError, ValueError):
        baud = 1200
    plain = (max(0, int(nbytes)) + FRAME_ADD) * STUFFING * 8.0 / baud
    return 1.0 + extra_s(nbytes, baud, fec) / plain


def mode(own: dict) -> Fec:
    """ {fx25tx, il2ptx, source} (own_fec) -> FX25_16/32/64, OFF, UNKNOWN; None: not a Dire Wolf port PoPT knows """
    if not isinstance(own, dict) or own.get('source') is None:
        return None
    fx, il = own.get('fx25tx'), own.get('il2ptx')
    if isinstance(il, int) and not isinstance(il, bool) and il >= 0:
        return UNKNOWN                  # IL2P: not measured, no number (KOORDINATION>DIREWOLF-57)
    if fx is None or fx == 0:
        return OFF
    if isinstance(fx, int) and not isinstance(fx, bool) and fx in FX25_BLOCKS:
        return ('fx25', fx)
    return UNKNOWN                      # FX25TX 1 (Dire Wolf picks), a tag number, anything else


def fec_args(argv) -> dict:
    """ FEC transmit switched on in the extra arguments (man direwolf: -X n FX.25, -I n / -i n IL2P); they win
        over the conf. {} when none is given """
    args = [str(a) for a in (argv or ())] if isinstance(argv, (list, tuple)) else []
    out = {}
    for i, a in enumerate(args):
        opt, val = a[:2], a[2:] or (args[i + 1] if i + 1 < len(args) else '')
        if opt in ('-X', '-I', '-i') and val.isdigit():
            out['fx25tx' if opt == '-X' else 'il2ptx'] = int(val)
    return out


def own_fec(port_cfg: dict, ext_cfgs, read_conf: Callable[[str], Optional[str]], version_of=None) -> dict:
    """ own FEC transmit of a Dire Wolf port: {fx25tx, il2ptx, source}. fx25tx 0 = off, il2ptx -1 = off, None = not
        known; source 'gen' (conf written by PoPT, its FX.25 goes as -X), 'conf' (own conf) or None (no instance,
        conf unreadable). read_conf(path) -> text or None. version_of(name) -> (major, minor) or None
        (dw_version.of): under Dire Wolf 1.6 the FX25TX / IL2PTX lines of an own conf do nothing, only -X / -I
        of the extra arguments count (R82, measured on ws2) """
    from core.ext_process.direwolf_gen import CONF_FEC_MIN, parse_conf     # late: the gen module is larger
    pcfg = port_cfg if isinstance(port_cfg, dict) else {}
    name = pcfg.get('parm_ext_instance') or ''
    inst = next((c for c in (ext_cfgs or []) if isinstance(c, dict) and c.get('name') == name), None)
    if not name or inst is None:
        return {'fx25tx': None, 'il2ptx': None, 'source': None}
    if inst.get('conf_mode') == 'popt' and isinstance(inst.get('gen'), dict):
        g = inst['gen']
        res = {'fx25tx': g.get('fx25tx'), 'il2ptx': g.get('il2ptx'), 'source': 'gen'}
    else:
        path = inst.get('conf') or ''
        text = read_conf(path) if path else None
        if text is None:
            return {'fx25tx': None, 'il2ptx': None, 'source': None}
        info = parse_conf(text)
        try:
            ch = int(pcfg.get('parm_kiss_channel', 0) or 0)
        except (TypeError, ValueError):
            ch = 0
        res = {'fx25tx': info.fx25tx.get(ch, 0), 'il2ptx': info.il2ptx.get(ch, -1), 'source': 'conf'}
        version = version_of(name) if callable(version_of) else None
        if version is not None and tuple(version) < CONF_FEC_MIN:
            res['fx25tx'], res['il2ptx'] = 0, -1        # Dire Wolf 1.6: the lines are ignored
    res.update(fec_args(inst.get('extra_args')))
    return res


def port_fec(port_cfg: dict, ext_cfgs, read_conf: Callable[[str], Optional[str]], version_of=None) -> Fec:
    """ the FEC transmit of a port for the air time: FX25_16/32/64, OFF, UNKNOWN or None (no Dire Wolf of PoPT) """
    return mode(own_fec(port_cfg, ext_cfgs, read_conf, version_of))
