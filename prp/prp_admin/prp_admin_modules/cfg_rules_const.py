"""
R62 (KOORDINATION>PRP-64): the rules of a remote config SET that the GUI predicts (prpAdmin_fields.lock_reason)
and the server applies (prpAdminMod_config): one copy, Tk-free and without core runtime - it loads the central
config schema (cfg/schema, cfg/cfg_schema.py: pure, proven) and stat_text_const only. prpAdminMod_config keeps
every name as the same object.
"""
import cfg.schema as cfg_schema_areas
from cfg import cfg_schema
from cfg.schema import LOCAL_FIELDS, remote_write_refused
from .stat_text_const import STAT_TEXT_SUFFIX

# PRIO 76 (SKIZZE_PRIO76 §5): PRP over UI ('ui_enabled', burst settings) is switched on locally only
_PROTECTED_PRP_PREFIX = ('admin_run_cmd', 'ui_', 'admin_shell')   # admin_shell: PRIO 104, spec D.2



def stat_text_target(key):
    """ (station call, field) if key is exactly 'stat_cfgs.<CALL>.<one of the five text fields>', else None """
    parts = str(key).split('.')
    if len(parts) != 3 or parts[0] != 'stat_cfgs' or parts[2] not in STAT_TEXT_SUFFIX:
        return None
    return parts[1], parts[2]


def protected_cfg_reason(key: str):
    """ -> None if a remote SET of key is allowed, else the reason """
    parts = str(key).split('.')
    reason = remote_write_refused(key)
    if reason:
        return reason
    if parts[0] == 'prp_cfg' and len(parts) > 1 and parts[1].startswith(_PROTECTED_PRP_PREFIX):
        return f"'{parts[1]}' is not writable remotely (RUN_COMMAND, the console and PRP over UI are set locally only)"
    return None


# R17b: fields that name local files, directories or network endpoints are set locally only: a remote
# admin could otherwise read any file over the air (pipe TX file), write any file (pipe RX file,
# filetransfer rx_dir -> ~/.ssh/authorized_keys) or open TCP servers/clients and serial devices.
# Refused as a path and inside a whole section, if the value differs from the local one.
# The shared table cfg/schema LOCAL_FIELDS (also kept from a config import) plus fields that are local only
# for the remote admin, but wanted in an import (moving ports or forward partners).
_PRP_EXTRA_LOCAL_FIELDS = {
    # port_cfgs: binding to an external program, and (decision DEV-Koordination on SECURITY>PRP-3 KANN 2)
    # everything that names the device/address or decides whether the port works at all - locked remotely,
    # also with the access port rollback (PRIO 17 P3); opening a field only after acceptance by DEV-Security
    # (SECURITY>PRP-18), network services also need the user's decision.
    # 'name*' = every field starting with name. Still remote: name, colours, T2/T3/N2, PacLen, MaxFrame, TXD.
    # CORE>KOORDINATION-31: also the backend dicts of TELNET, TNC2-EMU (TCP bind/port, pty, serial device,
    # radio port), MESHTASTIC/MESHCORE (connection type) and the peer of an INTERN port pair.
    # R37 (KOORDINATION, on PRP>KOORDINATION-62): the TNC switches of KISS serial (PRIO 45a/45b: probe, KISS exit,
    # auto KISS, consent to commands the TNC stores) - local device matters behind a question in the port tab,
    # which a remote set would skip. 'parm_tnc_*' also takes later switches of the group (not parm_tnc2emu).
    'port_cfgs': frozenset({'parm_ext_instance', 'parm_PortNr', 'parm_PortTyp', 'parm_PortParm', 'parm_baud',
                            'parm_serial_*', 'parm_kiss_*', 'parm_set_kiss_param', 'parm_full_duplex',
                            'parm_StationCalls', 'parm_telnet', 'parm_axip_*', 'parm_tnc2emu',
                            'parm_meshtastic', 'parm_meshcore', 'parm_intern_peer', 'parm_tnc_*'}),
    # SECURITY-58 L4: the connect path of a forward partner (redirects the forward and its mail);
    # web_bl_dist: the distributors web users may write bulletins to, a permission of the sysop on site
    # (SECURITY>BBS-12, like the import B-0415); guest_sp_sysop: lets a Telnet guest without login write to the
    # sysop (MUSS, DEV-Koordination 22.12.), switched on only on site; udb_get_enabled: UDB GET gives the user DB
    # out as a file (PRIO 91 S3f, KOORDINATION), changed only on site
    'bbs_main':  frozenset({'conn_script', 'web_bl_dist', 'guest_sp_sysop', 'udb_get_enabled'}),
}
_LOCAL_ONLY_FIELDS = {section: frozenset(LOCAL_FIELDS.get(section, frozenset())
                                         | _PRP_EXTRA_LOCAL_FIELDS.get(section, frozenset()))
                      for section in set(LOCAL_FIELDS) | set(_PRP_EXTRA_LOCAL_FIELDS)}


def _is_field(key, fields) -> bool:
    if key in fields:
        return True
    return isinstance(key, str) and any(f.endswith('*') and key.startswith(f[:-1]) for f in fields)


# -- Allow list (skizze SKIZZE_FREIGABELISTE_REMOTE, pilot mh_cfg): in an area of cfg/schema
# REMOTE_ALLOWLIST_AREAS only schema entries with remote=True may change; cfg_schema.check_remote_set
# (DEV-Config) decides per changed leaf, checks the values and keeps runtime keys local.
def allowlist_areas() -> frozenset:
    return frozenset(getattr(cfg_schema_areas, 'REMOTE_ALLOWLIST_AREAS', ()) or ())


def below_schema_leaf(key: str):
    """ the schema leaf a path goes below (mh_cfg.parm_alarm_ports.0 -> 'mh_cfg.parm_alarm_ports'), else None:
    a list or other leaf is set as a whole only (CONFIG>PRP-12, test matrix A11) """
    parts = str(key).split('.')
    for i in range(2, len(parts)):
        prefix = '.'.join(parts[:i])
        if cfg_schema.find(prefix) is not None:
            return prefix
    return None
