"""
Private files of the file area (PRIO 109, DEV-FileTransfer; sketch berichte/SKIZZE_PRIO109_FS_FREIGABE.md,
SECURITY>FILETRANSFER-23): files only one station sees.

Rules:
- one folder per base call below a fixed root, PRIVATE_ROOT/<BASECALL>/ (no SSID; created by PoPT with 0700,
  never a link, always a direct child of the root). The public area data/ft_share/ is not touched.
- "lies in the folder of MD1ABC" is the only truth: no rights file next to the files. What is not there is not
  private visible (fail closed).
- only the sysop puts files there: by hand, with FS RELEASE <call> <file> TO <target call> (an upload of the
  quarantine) or the facade ft.private_release. Nobody uploads into a private folder.
- the CLI shows a folder only to its proven call (cli_cmd_share.private_call: ft_cfg share_private_enabled,
  SYS login, call proven, no remote lock, no login brake), as the fixed name PRIVATE_DIR, never over YAPP RI.
- names are only compared with listings (ShareArea on the folder: no links, no hidden or partial names).
- private does not mean confidential: every transfer on the air can be read by anyone.

    area(call)                       -> ShareArea of the folder ('' root if it does not exist)
    files(call)                      -> [Entry] files of the folder (no sub folders)
    list_all()                       -> [(call, Entry)]
    release_to(call, name, target)   -> (True, stored name) / (False, reason)   upload -> private folder
    discard(target, name)            -> (True, '') / (False, reason)
"""
import os

from ax25.ax25_ft import share_upload
from ax25.ax25_ft.share_area import ShareArea
from cfg.constant import CFG_data_path

PRIVATE_ROOT = os.path.join(CFG_data_path, 'ft_share_private')
PRIVATE_DIR = 'PRIVAT'          # fixed name in the CLI (not translated: the commands are the same in every language)


def call_dir(call: str, create: bool = False, root: str = None) -> str:
    """ real path of the folder of a call ('' if none or no plain call); never anything but a direct child """
    return share_upload.call_dir(call, create, root or PRIVATE_ROOT)


def area(call: str, root: str = None) -> ShareArea:
    """ the folder of a call as a ShareArea; a missing folder gives an area that is not available """
    return ShareArea(call_dir(call, False, root))     # '' -> root() '' (lstat fails): not available


def files(call: str, root: str = None) -> list:
    """ files of the folder of a call, listed names only; sub folders are not offered """
    return [e for e in (area(call, root).listdir(()) or []) if not e.is_dir]


def list_all(root: str = None) -> list:
    """ [(call, Entry)] the files of all private folders """
    return share_upload.list_uploads(None, root or PRIVATE_ROOT)


AUDIT_NAME_MAX = 64


def release_to(call: str, name: str, target: str, upload_root: str = None, root: str = None, by: str = '',
               ip: str = ''):
    """ move the upload `name` of `call` (quarantine) into the private folder of `target`; never overwrites.
        `by`: who released it (the file sysop's call, 'local sysop') - one security audit line on success """
    if not share_upload.call_dir_name(target):
        return False, 'Bad target call'
    path = call_dir(target, True, root)
    if not path:
        return False, 'No private folder'
    ok, text = share_upload.release(call, name, ShareArea(path), (), upload_root)
    if ok:
        _audit('private_release', by, ip, owner=share_upload.call_dir_name(call), name=_name(name),
               target=share_upload.call_dir_name(target), stored=_name(text))
    return ok, text


def discard(target: str, name: str, root: str = None, by: str = '', ip: str = ''):
    """ delete a file of the private folder of `target` (a regular file listed there, no link); `by`: who deleted
        it (the owner, the file sysop, 'local sysop') - one security audit line on success """
    ok, text = share_upload.discard(target, name, root or PRIVATE_ROOT)
    if ok:
        _audit('private_discard', by, ip, target=share_upload.call_dir_name(target), name=_name(name))
    return ok, text


def _name(name) -> str:
    from cfg.log_helpers import safe_text
    return safe_text(str(name or ''))[:AUDIT_NAME_MAX]


def _audit(action: str, by: str, ip: str, **detail):
    """ one line in the security audit (KOORDINATION after SECURITY>FILETRANSFER-26): names only, never the
        content; never raises - the audit documents, it does not block """
    try:
        from core.security import get_security
        get_security().audit('ft', action, call=str(by or ''), ip=str(ip or ''), by=str(by or ''), **detail)
    except Exception as ex:     # noqa: BLE001 - an audit error must not undo a done move or delete
        from cfg.logger_config import logger
        logger.warning(f"FT-SHARE: audit not written ({type(ex).__name__})")
