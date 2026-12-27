"""
KOORDINATION (live log 2.127.88): an auto-mail task held msg_conf.header = b'' (GET_MSG_STRUC). The facade takes only
plain data, so bbs.cfg_apply refused EVERY save of the BBS settings ("not plain data: builtins.bytes") and the window
said "no connection to the core".

- a new task is plain data and has no header; the real facade check (Command.check_args) takes the settings with it
- a stored task of an older version is made plain when the config is loaded (POPT_CFG._update_BBS_automail_CFGs),
  nothing lost: bytes become text (errors='replace')
- the auto-mail tab and the settings window send plain tasks
- the mail is still built with every field: send_scheduled_mail starts from GET_MSG_STRUC
- a refused command shows its reason in the window, not "no connection to the core"
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.cfg_apply)
from bbs import bbs_constant as am
from bbs.bbs_constant import GET_MSG_STRUC
from cfg.default_config import getNew_AUTOMAIL_task, getNew_BBS_cfg
from core.ui_port.commands import COMMANDS, CommandRefused


def old_task(header=b'', msg=''):
    """ a task as older versions stored it: msg_conf from GET_MSG_STRUC() with header bytes """
    task = getNew_AUTOMAIL_task()
    conf = GET_MSG_STRUC()
    conf.update(subject='Weekly', raw_msg='hello', receiver='MD8USR', msg=msg, header=header)
    task['msg_conf'] = conf
    return task


def bbs_cfg_with(*tasks):
    cfg = getNew_BBS_cfg()
    cfg['auto_mail_tasks'] = list(tasks)
    return cfg


def facade_check(cfg):
    """ the check of the real facade path (commands.check_args, origin local as in the GUI) """
    return COMMANDS['bbs.cfg_apply'].check_args({'cfg': cfg})


class TestNewTask(unittest.TestCase):
    def test_a_new_task_is_plain_without_header(self):
        task = getNew_AUTOMAIL_task()
        self.assertNotIn('header', task['msg_conf'])
        self.assertEqual(task['msg_conf']['msg'], '')
        self.assertEqual(am.automail_tasks([task]), ([task], False))

    def test_the_facade_takes_the_settings_with_a_new_task(self):
        facade_check(bbs_cfg_with(getNew_AUTOMAIL_task()))      # no CommandRefused


class TestOldTask(unittest.TestCase):
    def test_the_bug_the_facade_refuses_bytes(self):
        """ what the live log shows: one old task and every save is refused """
        with self.assertRaises(CommandRefused) as ctx:
            facade_check(bbs_cfg_with(old_task()))
        self.assertIn('not plain data', str(ctx.exception))

    def test_made_plain_the_facade_takes_it(self):
        tasks, changed = am.automail_tasks([old_task(), getNew_AUTOMAIL_task()])
        self.assertTrue(changed)
        self.assertNotIn('header', tasks[0]['msg_conf'])
        facade_check(bbs_cfg_with(*tasks))

    def test_nothing_lost(self):
        task = old_task(header=b'R:261227/0600Z @:MD2BBS', msg=b'line \xff')
        task['scheduler_cfg']['note'] = b'x'
        (plain,), changed = am.automail_tasks([task])
        self.assertTrue(changed)
        self.assertEqual(plain['msg_conf']['msg'], 'line �')         # errors='replace'
        self.assertEqual(plain['scheduler_cfg']['note'], 'x')
        for key in ('subject', 'raw_msg', 'receiver'):
            self.assertEqual(plain['msg_conf'][key], task['msg_conf'][key], key)
        self.assertEqual(plain['task_typ'], task['task_typ'])
        self.assertEqual(task['msg_conf']['header'], b'R:261227/0600Z @:MD2BBS')     # the input stays as it was

    def test_pure_for_the_gui(self):
        """ the helpers sit in bbs.bbs_constant (allowed for pure settings modules by its name, test_settings_r61) """
        import cfg.default_config as dc
        self.assertIs(dc.automail_msg_conf, am.automail_msg_conf)

    def test_no_list_left_alone(self):
        self.assertEqual(am.automail_tasks(None), (None, False))
        self.assertEqual(am.automail_tasks(['x']), (['x'], False))


class TestLoad(unittest.TestCase):
    """ stored configs of a station save again without handwork: made plain when POPT_CFG loads them """

    def cfg_obj(self, bbs_main):
        from cfg.popt_config import Main_CFG
        obj = object.__new__(Main_CFG)
        obj._config = {'bbs_main': bbs_main}
        return obj

    def test_old_tasks_made_plain_at_load(self):
        obj = self.cfg_obj(bbs_cfg_with(old_task(), getNew_AUTOMAIL_task()))
        with self.assertLogs('PoPT', 'INFO') as logs:
            obj._update_BBS_automail_CFGs()
        self.assertTrue(any('plain data' in line for line in logs.output), logs.output)
        facade_check(obj._config['bbs_main'])

    def test_plain_tasks_unchanged_and_quiet(self):
        from log_assert import assert_no_logs
        from cfg.logger_config import logger
        cfg = bbs_cfg_with(getNew_AUTOMAIL_task())
        obj = self.cfg_obj(cfg)
        with assert_no_logs(self, logger, logging.INFO):
            obj._update_BBS_automail_CFGs()
        self.assertIs(obj._config['bbs_main'], cfg)
        obj = self.cfg_obj('broken')
        obj._update_BBS_automail_CFGs()                 # no dict: left to the type check
        self.assertEqual(obj._config['bbs_main'], 'broken')

    def test_called_by_the_config_update(self):
        import inspect
        from cfg.popt_config import Main_CFG
        self.assertIn('self._update_BBS_automail_CFGs()', inspect.getsource(Main_CFG._update_old_CFGs))


class TestSend(unittest.TestCase):
    """ the stored task has no header: the mail is built from GET_MSG_STRUC as before """

    def test_mail_with_every_field(self):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        b._logTag = 't: '
        b._port_handler = MagicMock()
        b.new_msg = MagicMock(return_value=17)
        b.add_local_msg_to_fwd_by_id = MagicMock()
        task = getNew_AUTOMAIL_task()
        task['msg_conf'].update(subject='Weekly', raw_msg='hello', receiver='MD8USR')
        self.assertEqual(b.send_scheduled_mail(task), 17)
        struc = b.new_msg.call_args[0][0]
        self.assertEqual(set(GET_MSG_STRUC()) - set(struc), set())
        self.assertEqual(struc['header'], b'')
        self.assertIsInstance(struc['msg'], bytes)
        self.assertNotIn('header', task['msg_conf'])                # the task itself is not changed


class TestAutoMailTab(unittest.TestCase):
    def test_save_config_writes_plain_tasks(self):
        from gui.bbs_gui.bbs_settings.guiBBS_AutoMail_Settings import BBSAutoMailSettings
        tab = object.__new__(BBSAutoMailSettings)
        tab._logTag = 't: '
        tab._autoMail_tasks = [old_task()]
        tab._gui_vars = {}                      # BS0 F2: a task without its form is kept as it is
        root_cfg = {}
        tab._root_win = SimpleNamespace(get_root_pms_cfg=lambda: root_cfg)
        with self.assertLogs('PoPT', 'ERROR'):
            tab.save_config()
        self.assertNotIn('header', root_cfg['auto_mail_tasks'][0]['msg_conf'])
        facade_check(bbs_cfg_with(*root_cfg['auto_mail_tasks']))


class TestRefusalReason(unittest.TestCase):
    """ the window shows the core's reason, not 'no connection to the core' """

    def test_reason_of_the_check(self):
        from gui.bbs_gui.bbs_settings import bbs_link
        self.assertIn('not plain data', bbs_link._args_refused('bbs.cfg_apply', {'cfg': {'x': b''}}))
        self.assertEqual(bbs_link._args_refused('bbs.cfg_apply', {'cfg': {'x': ''}}), '')
        self.assertEqual(bbs_link._args_refused('no.such.command', {'x': b''}), '')

    def test_request_finishes_with_the_reason(self):
        from gui.bbs_gui.bbs_settings import bbs_link
        link = object.__new__(bbs_link.BbsLink)
        link._owner = object()
        req = bbs_link.Request()
        link._call_result('bbs.cfg_apply', req, cfg=bbs_cfg_with(old_task()))
        state, text = req.poll()
        self.assertEqual(state, 'err')
        self.assertIn('not plain data', text)
        self.assertNotIn(bbs_link.NO_CORE, text)


if __name__ == '__main__':
    unittest.main()
