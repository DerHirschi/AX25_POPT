"""
TESTWACHE-208 hooks of tests/test_station_data_states_tw.py, run inside the server instance S of
tests/cli_states_harness.py (setup hook fn(cfg), run hook fn(core, **args)). Invented data only: MD calls,
made-up QTH and locator, loopback.

  setup_sysop(cfg)     a SYSOP station SYS_CALL (User CLI, prefix '//') on port 0 of S, own name SYS_NAME, own QTH and
                       locator (Einstellungen > Station > Allgemein), a C text that shows $destName
  udb(core, call)      the user DB fields of call at S (Name, QTH, LOC, Encoding, Distance, Software, TYP)
"""
import os

SYS_CALL = 'MD2TSY'
SYS_NAME = 'Otto'
SYS_QTH = 'Musterstadt'
SYS_LOC = 'JO40AA12'
CTEXT = 'HELLO $destName CTX-END\r'
FIELDS = ('Name', 'QTH', 'LOC', 'ZIP', 'Encoding', 'Distance', 'Software', 'TYP', 'software_str')


def setup_sysop(cfg):
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_station_cfg
    from cfg.constant import CLI_TYP_SYSOP, CFG_data_path, CFG_usertxt_path
    st = getNew_station_cfg()
    st.update(stat_parm_Call=SYS_CALL, stat_parm_cli=CLI_TYP_SYSOP, stat_parm_Name=SYS_NAME)
    assert POPT_CFG.set_stat_CFG_fm_conf(st), SYS_CALL
    pc = dict(POPT_CFG.get_port_CFGs()[0])
    pc['parm_StationCalls'] = list(pc['parm_StationCalls']) + [SYS_CALL]
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)
    POPT_CFG.set_guiCFG_qth(SYS_QTH)
    POPT_CFG.set_guiCFG_locator(SYS_LOC)
    folder = CFG_data_path + CFG_usertxt_path + SYS_CALL + '/'
    os.makedirs(folder, exist_ok=True)
    with open(folder + SYS_CALL + '.ctx', 'w') as fh:
        fh.write(CTEXT)


def udb(core, call):
    from UserDB.UserDBmain import USER_DB
    ent = USER_DB.get_entry(call, add_new=False)
    if ent is None:
        return None
    return {f: getattr(ent, f, None) for f in FIELDS}
