from dataclasses import replace
from ..domain import InputError, fingerprint, fresh, read_records, rows, terms
from .contracts import (Mutation, catalogue, event_action, event_identity,
                        searchable_abbreviation)


# Reason codes are part of the publication contract: the depot reconciles the
# quarantine ledger against the original change entry using these stable codes.
MALFORMED_CHANGE = 'malformed-change'
UNSEARCHABLE_ABBREVIATION = 'unsearchable-abbreviation'
UNKNOWN_WITHDRAW_TARGET = 'unknown-withdraw-target'
STALE_CHANGE = 'stale-change'


def _quarantine_entry(event, reason, detail, recoverable):
    return {'id': event_identity(event), 'action': event_action(event),
            'reason': reason, 'detail': detail, 'recoverable': bool(recoverable),
            'event': event}


def merge_state(current, patch):
    if 'records' in patch and 'changes' in patch:
        raise InputError('use replacement or delta, not both')
    rejected = []
    if 'records' in patch:
        incoming, rejected = catalogue(patch['records'])
        by_id = {}
        clocks = {}
        for row in incoming:
            key = row['id'].strip()
            clock = row.get('updated', row.get('begin', 0))
            if key in by_id:
                rejected.append(f'{key}: duplicate base id')
                if clock <= clocks[key]:
                    continue
            clocks[key] = clock
            by_id[key] = row
        # A full replacement starts a fresh edition and a fresh change ledger.
        quarantine = []
    else:
        by_id = {row['id'].strip():row for row in current.get('records', [])}
        clocks = dict(current.get('clocks', {}))
        quarantine = [dict(item) for item in current.get('change_quarantine', [])]
    for serial, raw in enumerate(rows(patch.get('changes', []), 'changes'), 1):
        update, fault = Mutation.try_decode(raw)
        if fault is not None:
            quarantine.append(_quarantine_entry(raw, MALFORMED_CHANGE,
                                                f'delta {serial}: {fault}', True))
            continue
        if update.recorded <= clocks.get(update.key, -1):
            # A late or repeated change must never overwrite a newer effective state.
            quarantine.append(_quarantine_entry(
                raw, STALE_CHANGE,
                f'{update.key}: event {update.recorded} is not newer than {clocks.get(update.key)}', False))
            continue
        if update.action == 'withdraw':
            if update.key not in by_id:
                quarantine.append(_quarantine_entry(
                    raw, UNKNOWN_WITHDRAW_TARGET,
                    f'{update.key}: withdraw targets an entry absent from the catalog', True))
                continue
            clocks[update.key] = update.recorded
            by_id.pop(update.key, None)
            continue
        if not searchable_abbreviation(update.raw):
            quarantine.append(_quarantine_entry(
                raw, UNSEARCHABLE_ABBREVIATION,
                f'{update.key}: label carries no retrievable abbreviation', True))
            continue
        clocks[update.key] = update.recorded
        by_id[update.key] = update.raw
    ledger = [by_id[key] for key in sorted(by_id)]
    previous = current.get('postings', {}) if 'records' not in patch else {}
    original = {row['id'].strip():row for row in current.get('records', [])}
    postings = {}
    for identity, row in by_id.items():
        if identity in previous and original.get(identity) == row:
            postings[identity] = previous[identity]
            continue
        fields = (row['label'], row.get('text',''), ' '.join(row.get('tags',[])))
        postings[identity] = [list(terms(text)) for text in fields]
    return {'records':ledger, 'clocks':clocks, 'postings':postings,
            'change_quarantine':quarantine}, rejected


def choose_source(frame, query):
    records, _ = read_records(frame.data.get('records', []))
    indexed = frame.data.get('postings', {})
    current = tuple(replace(rec,fitting_specs=rec.fitting_specs | {'_published_terms':indexed.get(rec.key)})
                    for rec in fresh(records, query.at))
    return current, {'materialized_index_key': fingerprint([frame.catalog_revision.digest, [item.key for item in current]])}


def release_readiness(frame, at):
    active_rows, errors = read_records(frame.data.get('records', []))
    clocks = frame.data.get('clocks', {})
    states = {'published':[], 'pending':[], 'expired':[], 'withdrawn':[]}
    for item in active_rows:
        if max(item.updated, item.begin) > at:
            state = 'pending'
        elif item.until <= at:
            state = 'expired'
        else:
            state = 'published'
        states[state].append(item.key)
    states['withdrawn'] = sorted(set(clocks) - {item.key for item in active_rows})
    return {'states':states,'inconsistent':len(errors),
            'oldest_event':min(clocks.values(), default=None),'newest_event':max(clocks.values(),default=None)}


def verify_delta_timing(effective, events):
    admitted = []
    rejected = []
    for event in events:
        item, fault = Mutation.try_decode(event)
        if fault is not None:
            # Structural validation belongs to the merge step so the broken
            # change is retained in the quarantine ledger with its raw payload.
            admitted.append(event)
            continue
        if item.recorded > effective:
            rejected.append(f'{item.key}: delta recorded after activation')
        else:
            admitted.append(event)
    return admitted, rejected
