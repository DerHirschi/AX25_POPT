"""
Automation rules in the planner (PRIO 69, step S3, with DEV-Scheduler). Tk-free, Python 3.8.

Rules with a time trigger ('time', 'window') are shown in the planner list as observe entries:

    eid       rule:<rule id>           (schedule.plan_ids.rule_eid)
    kind      RULE, mode observe       (no buttons: the RuleEngine keeps its own time logic)
    rule      DailyRule (time) / WindowRule (window) of schedule/plan_rules.py: next date only
    enabled   the rule's 'enabled'

Results come from RuleEngine.on_result when a rule becomes active ('on'):
    ok                       the actions ran
    skipped, 'send_brake'    a radio action was held back by the SendBrake
    skipped, 'not_sent'      a radio action sent nothing (port down, beacon off, DX mode quiet, ...)
    error, '<action>: <exception type>'

Rules with other triggers (GPIO, alarm, sensor, cli, mqtt) have no date and are not shown.
The provider never changes what a rule does; without a planner it does nothing.
"""
import logging
from typing import Callable, List, Optional

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from schedule.plan_ids import SOURCE_AUTOMATION, rule_eid
from schedule.plan_rules import DailyRule, WindowRule
from schedule.planner import ERROR, KIND_RULE, MODE_OBSERVE, OK, SKIPPED

TIME_TRIGGERS = ('time', 'window')
_RESULTS = (OK, SKIPPED, ERROR)


def _days(part: dict) -> list:
    days = part.get('days') or []
    return [d for d in days if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6]


def plan_rule(rule: dict, clock: Callable[[], float]):
    """ rule dict -> DailyRule / WindowRule of its trigger, or None (no time trigger) """
    trig = rule.get('trigger') if isinstance(rule, dict) else None
    kind = trig.get('type') if isinstance(trig, dict) else None
    if kind == 'time':
        return DailyRule(str(trig.get('at', '')), days=_days(trig), clock=clock)
    if kind == 'window':
        return WindowRule(str(trig.get('from', '')), str(trig.get('to', '')), days=_days(trig), clock=clock)
    return None


class RuleProvider:
    """ planner provider 'automation'. get_rules() -> the rules the engine runs (RuleEngine.rules()) """

    source = SOURCE_AUTOMATION

    def __init__(self, get_rules: Callable[[], list], clock: Callable[[], float]):
        self._get_rules = get_rules
        self._clock = clock
        self._planner = None
        self._sig = None
        self._eids = set()

    # ------------------------------------------------------------ planner side
    def entries(self) -> List[dict]:
        out = []
        for rule in self._timed():
            plan = plan_rule(rule, self._clock)
            if plan is None:
                continue
            out.append(dict(eid=rule_eid(rule['id']), kind=KIND_RULE, title=str(rule.get('name') or rule['id']),
                            target='', port_ids=(), rule=plan, mode=MODE_OBSERVE,
                            enabled=bool(rule.get('enabled', True))))
        self._eids = {e['eid'] for e in out}
        return out

    def _timed(self) -> list:
        try:
            rules = list(self._get_rules() or [])
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'plan_provider_rules', f"Automation: planner rules: {ex!r}")
            return []
        return [r for r in rules if isinstance(r, dict) and r.get('id')
                and isinstance(r.get('trigger'), dict) and r['trigger'].get('type') in TIME_TRIGGERS]

    @staticmethod
    def _signature(rules: list) -> tuple:
        return tuple((str(r['id']), str(r.get('name') or ''), bool(r.get('enabled', True)),
                      repr(sorted(r['trigger'].items()))) for r in rules)

    # ------------------------------------------------------------ automation side
    def attach(self, planner) -> bool:
        """ register at the planner (once); True when registered """
        if self._planner is planner:
            return True
        if not callable(getattr(planner, 'register', None)) or planner.register(self) is not True:
            return False                            # not a planner (e.g. a mock port handler in tests)
        self._planner = planner
        self._sig = self._signature(self._timed())
        return True

    def sync(self):
        """ after the engine got new rules: the planner reads the entries again if a timed rule changed """
        planner = self._planner
        if planner is None:
            return
        sig = self._signature(self._timed())
        if sig != self._sig:
            self._sig = sig
            planner.refresh(self.source)

    def on_result(self, rule: dict, result: str, reason: str = ''):
        """ RuleEngine.on_result: the result of a timed rule goes into the planner history """
        planner = self._planner
        if planner is None or not isinstance(rule, dict):
            return
        eid = rule_eid(rule.get('id'))
        if eid not in self._eids:
            return                                  # no time trigger: not in the planner
        planner.report(eid, result if result in _RESULTS else ERROR, str(reason or ''))

    @property
    def planner(self) -> Optional[object]:
        return self._planner
