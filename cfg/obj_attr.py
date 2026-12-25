"""
Plain object <-> dict of its data attributes (R62b, KOORDINATION>CONFIG-103): moved from cfg/cfg_fnc.py, which
keeps the names. Pure at import (tests/test_import_allowed_pure.py), for the GUI (gui/guiMain/guiMain_ChVars.py)
without the config file functions. Python >= 3.8.
"""


def convert_obj_to_dict(class_obj: object):
    out = {}
    for att in dir(class_obj):
        if '__' not in att and not callable(getattr(class_obj, att)):
            out[att] = getattr(class_obj, att)
    return out


def set_obj_att_fm_dict(new_obj: object, input_obj: dict):
    for att in list(input_obj.keys()):
        if hasattr(new_obj, att):
            if '__' not in att and not callable(getattr(new_obj, att)):
                setattr(new_obj, att, input_obj[att])
    return new_obj
