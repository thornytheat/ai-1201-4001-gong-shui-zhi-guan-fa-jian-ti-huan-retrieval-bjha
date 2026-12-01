from collections import Counter
from ..domain import InputError, CertifiedParts, is_visible, object_value, rows
from .contracts import patch_options
from .selection import (choose_source, merge_state, release_readiness,
                        verify_delta_timing)


class Proposal:
    allowed = ('records','changes','config','rules','holds','signals','exposures','campaigns')

    def __init__(self, active, amendment, effective):
        values = object_value(amendment,'release proposal')
        if not values or any(part not in self.allowed for part in values):
            raise InputError('invalid publication fields')
        self.previous = active
        self.values = values.copy()
        self.skipped = ()
        if 'changes' in values and effective is not None:
            incoming = rows(values['changes'],'event list')
            self.values['changes'], self.skipped = verify_delta_timing(effective,incoming)

    def compose(self):
        snapshot, refused = merge_state(self.previous,self.values)
        options = patch_options(self.previous,self.values)
        return {**snapshot,**options,'issues':list(self.skipped)+refused}


def assemble(current, change, effective=None):
    return Proposal(current,change,effective).compose()


def resolve(frame, query):
    rows_available, lens = choose_source(frame,query)
    return CertifiedParts(frame.catalog_revision,tuple(filter(lambda row:is_visible(row,query.actor),rows_available)),
                  lens,tuple(frame.data.get('issues',[])))


def inventory(frame, query):
    view = resolve(frame,query)
    report = {'details':release_readiness(frame,query.at),
              'quarantined':len(view.ingest_findings),
              'quarantined_changes':len(change_quarantine(frame))}
    report.update(generation=view.catalog_revision.generation,eligible_records=len(view.records))
    return report


def change_quarantine(frame):
    """Structured ledger of changes isolated at release time.

    Each entry keeps the original event payload so it can be reconciled against
    the source change order and resent or rolled back as a unit.
    """
    return tuple(frame.data.get('change_quarantine', []))


def quarantined_change(frame, key):
    """All isolated ledger rows referencing the original catalog entry id."""
    return tuple(item for item in change_quarantine(frame) if item.get('id') == key)


def quarantine_summary(frame):
    problems = frame.data.get('issues',[])
    by_domain = Counter(line.split(':')[-1].strip() for line in problems)
    changes = Counter(item.get('reason', 'unknown') for item in change_quarantine(frame))
    return {'reasons':dict(by_domain.most_common()),'total':len(problems),
            'change_reasons':dict(changes.most_common()),
            'quarantined_changes':len(change_quarantine(frame))}
