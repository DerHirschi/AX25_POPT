"""
Notifications without GUI (Headless S6): set up Telegram, switch on/off, send a test.

    python3 PoPT.py --notify-telegram 123456789          # asks for the bot token (no echo)
    python3 PoPT.py --notify-telegram 123,456 --password-stdin   # token from the first stdin line
    python3 PoPT.py --notify on|off                      # master switch
    python3 PoPT.py --notify-test                        # test message to every enabled target

The bot token is a secret: never on the command line or in the environment, never in the
log. It is stored in the main config (data/popt_cfg.popt) under the key 'token', which an
export leaves out unless --with-secrets is given.

Runs instead of the start and exits; stop PoPT first. No Tk dependency, stdlib only.
"""
import getpass
import sys
import time

from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch

EXIT_OK    = 0
EXIT_ERROR = 2
TEST_WAIT_S = 20


def read_token(from_stdin=False, stdin=None, getpass_fnc=getpass.getpass, out=print):
    stream = stdin or sys.stdin
    if from_stdin:
        line = stream.readline()
        return line.strip() if line else None
    if not (hasattr(stream, 'isatty') and stream.isatty()):
        out("No terminal: give the bot token with --password-stdin")
        return None
    try:
        return getpass_fnc('Bot token (from @BotFather): ').strip()
    except (EOFError, KeyboardInterrupt):
        return None


def _save(cfg, notify_cfg) -> str:
    """ '' = stored and written """
    error = check_writable()
    if error:
        return error
    main_file = CFG_data_path + CFG_MAIN_data_file
    watch = FileWatch([main_file])
    cfg.set_notify_cfg(notify_cfg)
    cfg.save_MAIN_CFG_to_file()
    if watch.not_written():
        return f'{main_file} not written (see log)'
    return ''


def setup_telegram(cfg, chat_ids_text: str, token: str) -> str:
    """ Stores the Telegram target and switches notifications on. '' = ok, else an error text """
    from core.notify.telegram import valid_token, parse_chat_ids
    chat_ids = parse_chat_ids(chat_ids_text)
    if not chat_ids:
        return f"no valid chat id in '{chat_ids_text}' (numbers, comma separated)"
    if not valid_token(token):
        return 'not a bot token (format 123456789:ABC..., from @BotFather)'
    notify_cfg = cfg.get_notify_cfg()
    tcfg = dict(notify_cfg['targets'].get('telegram') or {})
    tcfg.update(enabled=True, token=token, chat_ids=chat_ids)
    tcfg.setdefault('commands', True)
    notify_cfg['targets']['telegram'] = tcfg
    notify_cfg['enabled'] = True
    return _save(cfg, notify_cfg)


def run_notify_telegram(cfg, chat_ids_text, from_stdin=False, out=print, **read_kw) -> int:
    token = read_token(from_stdin=from_stdin, out=out, **read_kw)
    if not token:
        out("Telegram not set up")
        return EXIT_ERROR
    error = setup_telegram(cfg, chat_ids_text, token)
    if error:
        out(f"Telegram not set up: {error}")
        logger.error(f"Console-Notify: telegram not set up: {error}")
        return EXIT_ERROR
    out("Telegram set up, notifications on. Test: PoPT.py --notify-test")
    logger.info("Console-Notify: telegram target set up (console)")
    return EXIT_OK


def run_notify_switch(cfg, value: str, out=print) -> int:
    value = str(value or '').strip().lower()
    if value not in ('on', 'off'):
        out("--notify: on or off")
        return EXIT_ERROR
    notify_cfg = cfg.get_notify_cfg()
    notify_cfg['enabled'] = value == 'on'
    error = _save(cfg, notify_cfg)
    if error:
        out(f"Not changed: {error}")
        return EXIT_ERROR
    targets = [n for n, t in notify_cfg['targets'].items() if t.get('enabled')]
    out(f"Notifications {value} (targets: {', '.join(targets) or 'none'})")
    logger.info(f"Console-Notify: notifications {value} (console)")
    return EXIT_OK


def run_notify_test(cfg, out=print, wait_s=TEST_WAIT_S, hub_factory=None) -> int:
    """ Sends a test message to every enabled target, waits for the result """
    from core.notify import lang, station_call
    from core.notify.hub import NotifyHub
    notify_cfg = cfg.get_notify_cfg()
    targets = [n for n, t in notify_cfg['targets'].items() if t.get('enabled')]
    if not targets:
        out("No notification target enabled")
        return EXIT_ERROR
    if not notify_cfg.get('enabled'):
        out("Note: notifications are off (--notify on); the test is sent anyway")
    hub = (hub_factory or NotifyHub)(cfg.get_notify_cfg, lang=lang, station_call=station_call)
    hub.process()
    hub.send_test()
    deadline = time.monotonic() + wait_s
    while True:
        hub.process()
        st = hub.status()
        if not st['queued'] or time.monotonic() >= deadline or st['failed'] or st['problems']:
            break
        time.sleep(0.5)
    hub.stop_targets()
    for name, problem in sorted(st['problems'].items()):
        out(f"Target {name}: {problem}")
    if st['queued'] or st['failed'] or st['sent'] < len(targets):
        out(f"Test: {st['sent']} of {len(targets)} target(s) reached; see the log (targets: {', '.join(targets)})")
        return EXIT_ERROR
    out(f"Test sent to: {', '.join(targets)}")
    return EXIT_OK
