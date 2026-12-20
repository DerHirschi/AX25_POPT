"""
Copies of the configuration files before they are changed in bulk
(config import cfg/cfg_transfer.py, schema migration cfg/cfg_migrate.py).

    data/backup/<YYYYmmdd-HHMMSS>[-<tag>][-<n>]/
        popt_cfg.popt, <name>_runtime.popt (Autosave V2), port<N>.popt,
        userdata/<CALL>/stat<CALL>.popt + station texts

Tk-free, no PoPT state: works on the files in the current data/ directory.
"""
import datetime
import os
import shutil

from cfg.constant import CFG_data_path, CFG_MAIN_data_file, CFG_usertxt_path, MAX_PORTS

BACKUP_DIR = 'backup/'
# Station text files (data/userdata/<CALL>/<CALL><suffix>), see cli/cli_main/cliMain.py
STATION_TEXT_SUFFIXES = ('.ctx', '.btx', '.itx', '.litx', '.atx')


def _runtime_filenames():
    from cfg.runtime_store import RUNTIME_FILES     # late: runtime_store is loaded after this module
    return sorted(spec.filename for spec in RUNTIME_FILES.values())


def make_backup(now=None, tag: str = '') -> str:
    """ Copies the config files to data/backup/<timestamp>[-tag]/; returns that directory. """
    now = now or datetime.datetime.now()
    name = now.strftime('%Y%m%d-%H%M%S') + ('-' + tag if tag else '')
    base = os.path.join(CFG_data_path, BACKUP_DIR, name)
    target = base
    n = 1
    while os.path.exists(target):
        target = '{}-{}'.format(base, n)
        n += 1
    os.makedirs(target)
    main_file = os.path.join(CFG_data_path, CFG_MAIN_data_file)
    if os.path.isfile(main_file):
        shutil.copy2(main_file, os.path.join(target, CFG_MAIN_data_file))
    for filename in _runtime_filenames():      # Autosave V2: data/<name>_runtime.popt
        runtime_file = os.path.join(CFG_data_path, filename)
        if os.path.isfile(runtime_file):
            shutil.copy2(runtime_file, os.path.join(target, filename))
    for port_id in range(MAX_PORTS):
        port_file = os.path.join(CFG_data_path, 'port{}.popt'.format(port_id))
        if os.path.isfile(port_file):
            shutil.copy2(port_file, os.path.join(target, os.path.basename(port_file)))
    user_dir = os.path.join(CFG_data_path, CFG_usertxt_path)
    if os.path.isdir(user_dir):
        for call in sorted(os.listdir(user_dir)):
            src_dir = os.path.join(user_dir, call)
            if not os.path.isdir(src_dir):
                continue
            files = [f for f in os.listdir(src_dir)
                     if f == 'stat{}.popt'.format(call)
                     or (f.startswith(call) and f.endswith(STATION_TEXT_SUFFIXES))]
            if not files:
                continue
            dst_dir = os.path.join(target, CFG_usertxt_path, call)
            os.makedirs(dst_dir, exist_ok=True)
            for f in files:
                shutil.copy2(os.path.join(src_dir, f), os.path.join(dst_dir, f))
    return target
