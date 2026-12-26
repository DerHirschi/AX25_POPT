"""
R65 L7 (gap audit, KOORDINATION): the mail footer (PRIO 90, doc/protokolle/bbs_mail_fusszeile.md 6.1) in the BBS
settings - switch and sysop line, with the grey preview of the block. Tk-free.

    form_from_cfg(cfg)          -> {'on', 'full_version', 'machine', 'bl', 'auto': bool, 'extra': str} of the config
                                   area pms_footer (R66 gap audit: machine, bl, auto are switches of the dialog too)
    collect(cfg, form)          -> (new_cfg, errors); a switch missing in form and every other key keep their value;
                                   errors [(field, string_tab_key, value)] as general_model's
    preview(cfg, form, info)    -> the block as a mail of type P gets it ('\n' lines), '' when switched off;
                                   info is the answer of the query bbs.footer_info (ver, f, cs) - version and
                                   features are the core's, never guessed here
The area is saved by the window through cfg.set_many (ui_access.cfg_areas_set); the core normalizes it again.
"""
from collections.abc import Mapping

from bbs.bbs_mail_footer import CR, LINE_MAX, build_block, check_extra
from cfg.pms_footer_cfg import KEY, normalize

SWITCHES = ('full_version', 'machine', 'bl', 'auto')      # set only when the form has them
FIELDS = ('on',) + SWITCHES + ('extra',)
QUERY = 'bbs.footer_info'


def form_from_cfg(cfg) -> dict:
    cfg = normalize(dict(cfg) if isinstance(cfg, Mapping) else cfg)
    form = {key: bool(cfg[key]) for key in ('on',) + SWITCHES}
    form['extra'] = str(cfg['extra'])
    return form


def collect(cfg, form: dict) -> tuple:
    new = normalize(dict(cfg) if isinstance(cfg, Mapping) else cfg)
    errors = []
    new['on'] = bool(form.get('on'))
    for key in SWITCHES:                # full_version: R65 (SECURITY>BBS-61 KANN 1); machine, bl, auto: R66
        if key in form:
            new[key] = bool(form[key])
    extra = str(form.get('extra') or '').strip()
    if extra and not check_extra(extra):
        key = 'bbs_err_footer_long' if len(extra) > LINE_MAX else 'bbs_err_footer_extra'
        errors.append(('footer_extra', key, (LINE_MAX,) if len(extra) > LINE_MAX else ()))
    else:
        new['extra'] = extra
    return new, errors


def preview(cfg, form: dict, info) -> str:
    """ '' while switched off, the line is wrong or the core has not answered (no version to show) """
    if not isinstance(info, Mapping) or not form.get('on'):
        return ''
    new, errors = collect(cfg, form)
    if errors:
        return ''
    cs, ver = info.get('cs'), str(info.get('ver') or '')
    if not ver:
        return ''
    block = build_block(cfg=new, ver=ver, cs=cs if isinstance(cs, int) else 4,
                        feats=str(info.get('f') or ''))
    return block.replace(CR, '\n').rstrip('\n')


__all__ = ['FIELDS', 'SWITCHES', 'KEY', 'QUERY', 'collect', 'form_from_cfg', 'preview']
