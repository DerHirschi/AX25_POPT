import os.path


def get_bin_fm_file(filename: str):
    if not filename:
        return False
    try:
        with open(filename, 'rb') as f:
            return f.read()
    except (FileNotFoundError, EOFError, IsADirectoryError):
        return False


# Text files of PoPT (station texts, beacon files, ...) are UTF-8 on every system (P9, gap audit R42 part 3):
# open() without encoding used the locale, cp1252 on Windows - UTF-8 files read as garbage, characters outside
# cp1252 stopped the save with UnicodeEncodeError, files moved between Linux and Windows changed.
# Files that an older PoPT wrote on Windows (cp1252) stay readable: not UTF-8 -> read as LEGACY_ENCODING.
TEXT_ENCODING = 'utf-8'
LEGACY_ENCODING = 'cp1252'


def get_str_fm_file(filename: str):
    if not filename:
        return None
    try:
        try:
            with open(filename, 'r', encoding='utf-8-sig') as f:     # -sig: a BOM of a Windows editor is dropped
                return f.read()
        except UnicodeDecodeError:
            with open(filename, 'r', encoding=LEGACY_ENCODING, errors='replace') as f:
                return f.read()
    except (FileNotFoundError, EOFError, IsADirectoryError):
        return None


def save_str_to_file(filename: str, data: str):
    if not filename:
        return False
    try:
        with open(filename, 'w', encoding=TEXT_ENCODING) as f:
            return f.write(data)
    except (FileNotFoundError, EOFError, IsADirectoryError):
        return False

