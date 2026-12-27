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


def release_to(call: str, name: str, target: str, upload_root: str = None, root: str = None):
    """ move the upload `name` of `call` (quarantine) into the private folder of `target`; never overwrites """
    if not share_upload.call_dir_name(target):
        return False, 'Bad target call'
    path = call_dir(target, True, root)
    if not path:
        return False, 'No private folder'
    return share_upload.release(call, name, ShareArea(path), (), upload_root)


def discard(target: str, name: str, root: str = None):
    """ delete a file of the private folder of `target` (a regular file listed there, no link) """
    return share_upload.discard(target, name, root or PRIVATE_ROOT)
