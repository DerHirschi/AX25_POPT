"""
R65 L7 (gap audit, KOORDINATION): the mail footer (PRIO 90, doc/protokolle/bbs_mail_fusszeile.md 6.1) in the BBS
settings - switch and sysop line, with the grey preview of the block. Tk-free.

    form_from_cfg(cfg)          -> {'on': bool, 'full_version': bool, 'extra': str} of the config area pms_footer
    collect(cfg, form)          -> (new_cfg, errors); new_cfg keeps every other key (bl, auto, ...) as it was;
                                   errors [(field, string_tab_key, value)] as general_model's
    preview(cfg, form, info)    -> the block as a mail of type P gets it ('\n' lines), '' when switched off;
                                   info is the answer of the query bbs.footer_info (ver, f, cs) - version and
                                   features are the core's, never guessed here
The area is saved by the window through cfg.set_many (ui_access.cfg_areas_set); the core normalizes it again.
"""
from collections.abc import Mapping

from bbs.bbs_mail_footer import CR, LINE_MAX, build_block, check_extra
from cfg.pms_footer_cfg import KEY, normalize

FIELDS = ('on', 'full_version', 'extra')
QUERY = 'bbs.footer_info'


def form_from_cfg(cfg) -> dict:
    cfg = normalize(dict(cfg) if isinstance(cfg, Mapping) else cfg)
    return {'on': bool(cfg['on']), 'full_version': bool(cfg['full_version']), 'extra': str(cfg['extra'])}


def collect(cfg, form: dict) -> tuple:
    new = normalize(dict(cfg) if isinstance(cfg, Mapping) else cfg)
    errors = []
    new['on'] = bool(form.get('on'))
    if 'full_version' in form:          # R65 (SECURITY>BBS-61 KANN 1): the dialog's switch
        new['full_version'] = bool(form['full_version'])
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


__all__ = ['FIELDS', 'KEY', 'QUERY', 'collect', 'form_from_cfg', 'preview']
