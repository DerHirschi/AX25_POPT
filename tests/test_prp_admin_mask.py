"""
PRIO 17 P1b (R37): the local port settings form in the PRP admin window - Tk-free parts.
Config source (gui/settings/cfg_source.py), mask changes (port_settings/model.mask_changes) and the check
of the changes before they go into the editor (prpAdmin_fields.mask_paths).
"""
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.default_config import getNew_port_cfg
from gui.settings.cfg_source import LocalCfgSource, RemoteCfgSource
from gui.settings.port_settings import model
from prp.prp_admin import prpAdmin_fields as fields


def _axip(pid=0):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=pid, parm_PortName=f'P{pid}', parm_PortTyp='AXIP',
               parm_PortParm=('192.0.2.10', 10093), parm_StationCalls=['MD1ABC'])
    return cfg


def test_remote_source_keeps_its_snapshot():
    snap = {'0': _axip(0), '3': _axip(3), 'x': {'a': 1}, '4': 'kein dict'}
    src = RemoteCfgSource(snap, {'MD1ABC': {}}, language=2)
    assert src.remote is True and src.language() == 2
    assert sorted(src.port_cfgs()) == [0, 3]                      # int keys, junk dropped
    got = src.port_cfg('3')
    got['parm_T2'] = 99999
    src.port_cfgs()[0]['parm_T2'] = 99999
    assert src.port_cfg(3)['parm_T2'] != 99999                     # copies only
    snap['0']['parm_PortName'] = 'geändert'
    assert src.port_cfg(0)['parm_PortName'] == 'P0'                # copied at the start
    assert src.port_obj(0) is None and src.port_manager is None and src.mcast_port() is None
    assert src.dual_primary_of(0) is None and src.stat_cfgs() == {'MD1ABC': {}}


def test_remote_source_multi_channel_masters_from_the_configs():
    from cfg.constant import MULTI_CH_TNC_DEV
    typ = sorted(MULTI_CH_TNC_DEV)[0]
    master = dict(_axip(1), parm_PortTyp=typ, parm_kiss_multi_master=-1)
    slave = dict(_axip(2), parm_PortTyp=typ, parm_kiss_multi_master=1)
    src = RemoteCfgSource({'0': _axip(0), '1': master, '2': slave})
    assert src.multi_ch_master_ids() == [1]


def test_local_source_without_handler_is_harmless():
    src = LocalCfgSource(None)
    assert src.remote is False and src.port_manager is None and src.port_obj(0) is None
    assert src.multi_ch_master_ids() == [] and src.dual_primary_of(0) is None


def _wire(cfg):
    """ the config as the admin window gets it (GET_CONFIG over the air; bytes are lossy there) """
    import json
    from gui.prp.admin.tab_editor import decode_typed
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import _cfg_encode
    return decode_typed(json.loads(json.dumps(_cfg_encode(cfg))))


def test_mask_changes_ignores_what_collect_fills_in():
    for cfg in (_axip(0), _wire(_axip(0))):
        base, errors = model.collect(cfg, model.form_from_cfg(cfg, 'linux', ['MD1ABC']), None, ['MD1ABC'])
        assert errors == []
        again, _e = model.collect(cfg, model.form_from_cfg(cfg, 'linux', ['MD1ABC']), None, ['MD1ABC'])
        assert model.mask_changes(base, again) == {}
        form = model.form_from_cfg(cfg, 'linux', ['MD1ABC'])
        form['t2'] = '2700'
        form['paclen'] = '200'
        new, _e = model.collect(cfg, form, None, ['MD1ABC'])
        assert model.mask_changes(base, new) == {'parm_T2': 2700, 'parm_PacLen': 200}
    # tuple and list are the same value
    assert model.mask_changes({'a': (1, [2, 3])}, {'a': [1, (2, 3)]}) == {}
    assert model.mask_changes({'a': 1}, {'a': 1, 'b': 2}) == {'b': 2}


def test_mask_paths_takes_allowed_and_refuses_locked_secret_invalid():
    original = {'port_cfgs.0.parm_T2': 1500, 'port_cfgs.0.parm_PacLen': 128}
    paths, refused = fields.mask_paths('port_cfgs', '0', {'parm_T2': 2700}, original.get, 0)
    assert paths == {'port_cfgs.0.parm_T2': 2700} and refused == []
    # address, type, stations: set at the station only
    paths, refused = fields.mask_paths('port_cfgs', '0', {'parm_PortParm': ('192.0.2.11', 10094),
                                                          'parm_PortTyp': 'KISSTCP',
                                                          'parm_StationCalls': ['MD2ABC'],
                                                          'parm_T2': 2700}, original.get, 0)
    assert sorted(p for p, _r in refused) == ['port_cfgs.0.parm_PortParm', 'port_cfgs.0.parm_PortTyp',
                                             'port_cfgs.0.parm_StationCalls']
    assert all(r == fields.LOCK_LOCAL for _p, r in refused)
    # a secret never goes from a form (it is shown masked there)
    with mock.patch.object(fields.cfg_schema, 'is_secret', side_effect=lambda p: p.endswith('parm_T2')):
        paths, refused = fields.mask_paths('port_cfgs', '0', {'parm_T2': 2700}, original.get, 0)
    assert paths == {} and refused == [('port_cfgs.0.parm_T2', 'secret')]
    # the schema check of the editor applies, too
    paths, refused = fields.mask_paths('port_cfgs', '0', {'parm_PacLen': 9999}, original.get, 0)
    assert paths == {} and refused and refused[0][0] == 'port_cfgs.0.parm_PacLen'


def test_snapshot_with_changes_and_port_item():
    from gui.prp.admin.port_mask import port_item_of, snapshot_with_changes
    assert port_item_of('port_cfgs.3') == '3' and port_item_of('port_cfgs.3.parm_T2') == '3'
    assert port_item_of('port_cfgs') is None and port_item_of('stat_cfgs.MD1ABC') is None
    assert port_item_of('port_cfgs.x') is None and port_item_of(None) is None
    ports = {'0': {'parm_T2': 1500}}
    snap = snapshot_with_changes(ports, {'port_cfgs.0.parm_T2': 2700, 'port_cfgs.9.parm_T2': 1,
                                         'beacon.x': 1})
    assert snap == {'0': {'parm_T2': 2700}} and ports == {'0': {'parm_T2': 1500}}


def test_keys_of_hidden_groups_and_deny():
    """ R37 (45a): the TNC probe and other local device fields never go out of the remote form """
    from gui.settings.port_settings import device_model, agw_model
    keys = model.keys_of_groups({device_model.GROUP_TNC})
    # every switch of the TNC group (45a probe, 45b auto KISS and consent, later ones too)
    assert keys == {key for _f, key, group in device_model._BOOL_FIELDS if group == device_model.GROUP_TNC}
    assert {'parm_tnc_probe', 'parm_tnc_probe_kiss_exit', 'parm_tnc_auto_kiss', 'parm_tnc_store_ok'} <= keys
    assert 'parm_dev_backoff_max' in model.keys_of_groups({device_model.GROUP_DEVICE})
    assert set(agw_model.DEFAULTS) <= model.keys_of_groups({agw_model.GROUP})
    assert model.keys_of_groups({'ax25', 'colors'}) == set()
    original = {}.get
    # two layers: locked on the server too (R37, R17b) ...
    paths, refused = fields.mask_paths('port_cfgs', '0', {'parm_tnc_probe': True}, original, 0)
    assert paths == {} and refused == [('port_cfgs.0.parm_tnc_probe', fields.LOCK_LOCAL)]
    # ... and refused from the form when the group is hidden (a key of the group the server does not lock)
    paths, refused = fields.mask_paths('port_cfgs', '0', {'parm_T2': 2700}, original, 0, deny={'parm_T2'})
    assert refused == [('port_cfgs.0.parm_T2', fields.LOCK_LOCAL)]
    paths, refused = fields.mask_paths('port_cfgs', '0', {'parm_tnc_probe': True, 'parm_T2': 2700}, original, 0,
                                       deny=keys)
    assert refused == [('port_cfgs.0.parm_tnc_probe', fields.LOCK_LOCAL)]


def test_section_helpers_and_mask_check():
    from gui.prp.admin.section_mask import area_of, apply_changes
    assert area_of('digi_cfg') == 'digi_cfg' and area_of('digi_cfg.MD1ABC.max_n2') == 'digi_cfg'
    from gui.prp.admin.section_mask import sections_of
    assert area_of('guestbook') == 'guestbook' and 'unit_cfg' in sections_of('guestbook')
    assert sections_of('digi_cfg') == ('digi_cfg',) and sections_of('port_cfgs') == ()
    assert area_of('port_cfgs') is None and area_of('stat_cfgs') is None and area_of(None) is None
    digi = {'MD1ABC': {'max_n2': 4, 'digi_enabled': False}}
    got = apply_changes('digi_cfg', digi, {'digi_cfg.MD1ABC.max_n2': 7, 'digi_cfg.MD9ABC.max_n2': 1,
                                           'beacon_tasks.0.x': 1})
    assert got == {'MD1ABC': {'max_n2': 7, 'digi_enabled': False}} and digi['MD1ABC']['max_n2'] == 4
    beacons = [{'text': 'a', 'cmd_poll': (False, True)}, {'text': 'b'}]
    got = apply_changes('beacon_tasks', beacons, {'beacon_tasks.1.text': 'c', 'beacon_tasks.5.text': 'x'})
    assert got == [{'text': 'a', 'cmd_poll': (False, True)}, {'text': 'c'}] and beacons[1]['text'] == 'b'
    assert fields.lock_reason('beacon_tasks.0.text_filename') == fields.LOCK_LOCAL
    original = {'digi_cfg.MD1ABC.max_n2': 4}.get
    paths, refused = fields.mask_check({'digi_cfg.MD1ABC.max_n2': 7}, original, 0)
    assert paths == {'digi_cfg.MD1ABC.max_n2': 7} and refused == []
    paths, refused = fields.mask_check({'digi_cfg.MD1ABC.max_n2': 7, 'stat_cfgs.MD1ABC.stat_parm_Name': 'x'},
                                       original, 0)
    assert refused                      # all or nothing: the dialog takes nothing when refused is not empty
    assert ('stat_cfgs.MD1ABC.stat_parm_Name', fields.LOCK_LOCAL) in refused
    paths, refused = fields.mask_check({'digi_cfg.MD1ABC.max_n2': 7}, original, 0, deny={'digi_cfg.MD1ABC.max_n2'})
    assert paths == {} and refused == [('digi_cfg.MD1ABC.max_n2', fields.LOCK_LOCAL)]


def test_remote_source_sections_are_copies():
    src = RemoteCfgSource(language=1, sections={'digi_cfg': {'MD1ABC': {'max_n2': 4}}})
    got = src.section('digi_cfg')
    got['MD1ABC']['max_n2'] = 9
    assert src.section('digi_cfg') == {'MD1ABC': {'max_n2': 4}} and src.section('beacon_tasks') is None


def test_list_entries_checked_before_sending():
    """ GUI>PRP-7: a beacon changed by index is sent only when the entry over there is still the same """
    from gui.prp.admin.section_mask import list_tops, moved_paths
    old = [{'own_call': 'MD1ABC', 'port_id': 1}, {'own_call': 'MD2ABC', 'port_id': 1}]
    changes = {'beacon_tasks.1.text': 'x', 'digi_cfg.MD1ABC.max_n2': 3}
    assert list_tops(changes) == {'beacon_tasks'} and list_tops({'digi_cfg.MD1ABC.max_n2': 3}) == set()
    assert moved_paths('beacon_tasks', old, [dict(e, text='t') for e in old], changes) == []
    assert moved_paths('beacon_tasks', old, old[1:], changes) == ['beacon_tasks.1.text']           # one deleted
    assert moved_paths('beacon_tasks', old, [old[1], old[0]], changes) == ['beacon_tasks.1.text']  # reordered
    assert moved_paths('beacon_tasks', old, None, changes) == ['beacon_tasks.1.text']              # unreadable
    assert moved_paths('beacon_tasks', old, ['x', 'y'], changes) == ['beacon_tasks.1.text']
    # GUI>PRP-8 KANN: same call and port, told apart by destination and kind
    old = [{'own_call': 'MD1ABC', 'port_id': 1, 'dest_call': 'BEACON', 'typ': 'Text'},
           {'own_call': 'MD1ABC', 'port_id': 1, 'dest_call': 'MAIL', 'typ': 'Text'},
           {'own_call': 'MD1ABC', 'port_id': 1, 'dest_call': 'MAIL', 'typ': 'File'}]
    changes = {'beacon_tasks.1.text': 'x', 'beacon_tasks.2.dest_call': 'NEU'}
    assert moved_paths('beacon_tasks', old, [dict(e) for e in old], changes) == []      # own change: no move
    assert moved_paths('beacon_tasks', old, [old[0], old[2], old[1]], changes) == [
        'beacon_tasks.1.text', 'beacon_tasks.2.dest_call']                              # swapped over there
    assert moved_paths('beacon_tasks', old, [old[1], old[0], old[2]], changes) == ['beacon_tasks.1.text']


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
