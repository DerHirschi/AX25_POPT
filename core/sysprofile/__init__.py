"""
System profiles of foreign software (PRIO 62). Loader and catalogs: DEV-CLI (SP0). Recognition and the
binding to a station: UserDB/sysprofile_detect.py (DEV-UserDB, SP1).

    from core.sysprofile import load_profiles, by_id
"""
from core.sysprofile.loader import GENERIC_ID, Profile, by_id, load_profiles

__all__ = ['GENERIC_ID', 'Profile', 'by_id', 'load_profiles']
