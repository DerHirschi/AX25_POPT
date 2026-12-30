"""Icons for link and Converse connections (KOORDINATION>GUI-91, user 21.12.).

* Link = a NET/ROM L4 session or a local link (an object with ``circuit``, see ax25/ax25_netrom/l4_session.py):
  APRS icon 0-82 (radio mast).
* Converse = the local Converse CLI ('CONV') and a Converse host link ('Task: CONV'): APRS icon 0-04 (telephone).
* Router link = the L2 connection of a node interlink (NET/ROM, INP, FlexNet: an AX25Conn with ``l3_link``,
  PRIO 118, user 28.12.): APRS icon 0-39 (grid), in the history tables and (KOORDINATION>GUI-314, PRIO 118 b)
  in the connects table - snapshot field 'router'. A forward session (BOX / FWD) keeps its own icon.

The connects table (16x16 column, 35 px wide) shows the APRS icon itself. The connection history tables
(32x16) show a composite made at run time: the arrow half of an existing history icon (conn/disco, in/out/inter)
on the left, the APRS icon on the right - no new image files.
History entries name their icon in ``image_typ`` (core/connection_manager.py): 'LINK-', 'ROUTER-', 'CONV-...';
old entries keep the icon they had ('DIGI-...', 'USER-...'), old 'Task: CONV-...' entries get the Converse one.

Tk-free: compose() returns a PIL image; gui/guiMain/guiMain_Icons.py makes PhotoImages of them.
"""
import os

from cfg.constant import CLI_TYP_CONVERSE, CLI_TYP_BOX, CLI_TYP_TASK_FWD, CLI_TYP_PIPE, CLI_TYP_DIGI

LINK = 'LINK'
CONV = CLI_TYP_CONVERSE              # 'CONV', as the Converse CLI and the old history keys
CONV_LINK = 'Task: CONV'             # cli_type of a Converse host link (cli/cli_frontends/cliConvLink.py)
LINK_ICON = '0-82.png'
ROUTER = 'ROUTER'
ROUTER_ICON = '0-39.png'
CONV_ICON = '0-04.png'
# history key suffix -> history image whose left half is the arrow (link: digi arrows, conv: conv arrows)
SUFFIXES = ('CONN-IN', 'CONN-OUT', 'DISCO-IN', 'DISCO-OUT', 'CONN-INTER', 'DISCO-INTER')
_INTER_SRC = {'CONN-INTER': 'conv_conn_inter.png', 'DISCO-INTER': 'conv_disco_inter.png'}
SIZE = (32, 16)


def is_link(conn) -> bool:
    """ NET/ROM L4 session or local link (both carry a circuit attribute; AX25Conn has none) """
    return hasattr(conn, 'circuit')


def is_router(conn) -> bool:
    """ the L2 connection of a node interlink (an AX25Conn the routing engine claimed: l3_link), no L4 circuit """
    return getattr(conn, 'l3_link', None) is not None and not is_link(conn)


def side_icon_key(typ: str, conn, router=None) -> str:
    """ Key in GuiIcons.conn_typ_icons for a row of the connects table; typ as the table shows it. conn: the
        connection, or its 'link' flag (snapshot connections, GUI-177); router: the snapshot's 'router' flag
        (GUI-314), None = asked of conn """
    if typ in (CONV, CONV_LINK):
        return CONV
    own = typ in (CLI_TYP_BOX, CLI_TYP_TASK_FWD, CLI_TYP_PIPE)
    if (conn if isinstance(conn, bool) else is_link(conn)) and not own:
        return LINK
    if router is None:
        router = not isinstance(conn, bool) and is_router(conn)
    if router and not own and typ != CLI_TYP_DIGI:
        return ROUTER
    return typ


def arrow_file(kind: str, suffix: str) -> str:
    """ file name (in the conn_hist folder) whose left half is the arrow for kind/suffix """
    if suffix in _INTER_SRC:
        return _INTER_SRC[suffix]
    base = 'conv' if kind == CONV else 'digi'
    conn, direction = suffix.lower().split('-')
    return f'{base}_{conn}_{direction}.png'


def compose(arrow_path: str, icon_path: str, size=SIZE):
    """ PIL image size: left half the arrow half of arrow_path, right half icon_path; None when a file is
    missing or unreadable (the caller then shows no icon). """
    from PIL import Image
    if not (os.path.isfile(arrow_path) and os.path.isfile(icon_path)):
        return None
    w, h = size
    half = w // 2
    try:
        with Image.open(arrow_path) as arrow_img, Image.open(icon_path) as icon_img:
            arrow = arrow_img.convert('RGBA').resize(size, Image.LANCZOS).crop((0, 0, half, h))
            icon = icon_img.convert('RGBA').resize((min(half, h), min(half, h)), Image.LANCZOS)
    except (OSError, ValueError):
        return None
    out = Image.new('RGBA', size, (0, 0, 0, 0))
    out.paste(arrow, (0, 0), arrow)
    out.paste(icon, (half + (half - icon.width) // 2, (h - icon.height) // 2), icon)
    return out


def history_images(hist_dir: str, aprs_dir: str) -> dict:
    """ {image_typ key: PIL image} for LINK-*, ROUTER-*, CONV-* and the old 'Task: CONV-*' keys """
    ret = {}
    for kind, icon in ((LINK, LINK_ICON), (ROUTER, ROUTER_ICON), (CONV, CONV_ICON)):
        for suffix in SUFFIXES:
            img = compose(os.path.join(hist_dir, arrow_file(kind, suffix)), os.path.join(aprs_dir, icon))
            if img is None:
                continue
            ret[f'{kind}-{suffix}'] = img
            if kind == CONV:
                ret[f'{CONV_LINK}-{suffix}'] = img
    return ret


def rx_tx_images(rx_path: str, tx_path: str, aprs_dir: str) -> dict:
    """ {'rx-link', 'tx-link', 'rx-conv', 'tx-conv': PIL image} like 'rx-node' (arrow + type) """
    ret = {}
    for name, icon in (('link', LINK_ICON), ('conv', CONV_ICON)):
        for way, arrow in (('rx', rx_path), ('tx', tx_path)):
            img = _arrow_and_icon(arrow, os.path.join(aprs_dir, icon))
            if img is not None:
                ret[f'{way}-{name}'] = img
    return ret


def _arrow_and_icon(arrow_path: str, icon_path: str, size=SIZE):
    """ a 16x16 arrow image on the left (whole image, not half), the icon on the right """
    from PIL import Image
    if not (os.path.isfile(arrow_path) and os.path.isfile(icon_path)):
        return None
    w, h = size
    half = w // 2
    try:
        with Image.open(arrow_path) as a, Image.open(icon_path) as i:
            arrow = a.convert('RGBA').resize((half, h), Image.LANCZOS)
            icon = i.convert('RGBA').resize((half, h), Image.LANCZOS)
    except (OSError, ValueError):
        return None
    out = Image.new('RGBA', size, (0, 0, 0, 0))
    out.paste(arrow, (0, 0), arrow)
    out.paste(icon, (half, 0), icon)
    return out
