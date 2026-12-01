from dataclasses import dataclass
from ..domain import InputError, FittingCard, integer, object_value, rows, terms, wording


@dataclass(frozen=True)
class Mutation:
    key: str
    action: str
    recorded: int
    raw: dict

    @classmethod
    def decode(cls, entry):
        item = object_value(entry, 'delta event')
        kind = wording(item.get('action', ''), 'action', 16)
        body = object_value(item.get('record', {}), 'delta record')
        key = wording(item.get('id', body.get('id', '')), 'id', 80)
        if kind not in ('upsert', 'withdraw') or not key:
            raise InputError('delta requires id and upsert or withdraw')
        when = integer(item.get('at', body.get('updated', 0)), 'event time')
        if kind == 'upsert':
            if body.get('id', key) != key:
                raise InputError('event id does not match record id')
            body = body | {'id':key,'updated':when}
            body = validated_record(body)
        return cls(key, kind, when, body)

    @classmethod
    def try_decode(cls, entry):
        """Return (mutation, None) or (None, reason) without raising.

        A publication must still go live for its healthy siblings, so a broken
        change is classified here instead of aborting the whole edition.
        """
        try:
            return cls.decode(entry), None
        except InputError as exc:
            return None, str(exc)


def event_identity(entry):
    """Best-effort id used to reconcile a (possibly malformed) event with its ledger row."""
    if not isinstance(entry, dict):
        return ''
    candidate = entry.get('id')
    if not candidate and isinstance(entry.get('record'), dict):
        candidate = entry['record'].get('id')
    try:
        return wording(candidate if candidate is not None else '', 'id', 80)
    except InputError:
        return ''


def event_action(entry):
    if not isinstance(entry, dict):
        return ''
    try:
        return wording(entry.get('action', ''), 'action', 16)
    except InputError:
        return ''


def searchable_abbreviation(record):
    """A new/renamed card must keep at least one retrievable word in its label,
    otherwise the depot search index could never surface the replacement part."""
    return bool(terms(record.get('label', '')))


def catalogue(raw):
    display = []
    errors = []
    for position, item in enumerate(rows(raw, 'source records')):
        try:
            normalized = validated_record(item)
        except InputError as issue:
            errors.append(f'row {position + 1}: {issue}')
        else:
            display.append(normalized)
    return display, errors


def patch_options(current, payload):
    config = object_value(payload.get('config', current.get('config', {})), 'config')
    settings = {'config':config}
    for key in ('rules', 'holds','signals','exposures','campaigns'):
        settings[key] = rows(payload.get(key, current.get(key, [])), key)
    return settings


from ..domain import bounded_range, classified_labels, number, working_window


def catalogue_metadata(submitted):
    checked = {key:value for key,value in submitted.items() if not key.startswith('_')}
    if 'profiles' in submitted:
        profiles = submitted['profiles']
        checked['profiles'] = classified_labels(profiles, 'profiles', 32)
    if 'range' in submitted:
        range = submitted['range']
        checked['range'] = bounded_range(range, 'range', -100, 200)
    if 'pressure_bar' in submitted:
        pressure_bar = submitted['pressure_bar']
        checked['pressure_bar'] = number(pressure_bar, 'pressure bar', 0, 200)
    if 'part_no' in submitted:
        part_no = submitted['part_no']
        checked['part_no'] = wording(part_no, 'part no', 120)
    if 'shelf' in submitted:
        shelf = submitted['shelf']
        checked['shelf'] = wording(shelf, 'shelf', 120)
    if 'on_hand' in submitted:
        on_hand = submitted['on_hand']
        checked['on_hand'] = integer(on_hand, 'on hand', 0, 100000)
    if 'seals' in submitted:
        seals = submitted['seals']
        checked['seals'] = classified_labels(seals, 'seals', 24)
    if 'checks' in submitted:
        checks = submitted['checks']
        checked['checks'] = integer(checks, 'checks', 0, 2000)
    if 'quality' in submitted:
        quality = submitted['quality']
        checked['quality'] = number(quality, 'quality', 0, 1)
    if 'failures' in submitted:
        failures = submitted['failures']
        checked['failures'] = integer(failures, 'failures', 0, 2000)
    if 'zone' in submitted:
        zone = submitted['zone']
        checked['zone'] = wording(zone, 'zone', 64)
    if 'lot_ref' in submitted:
        lot_ref = submitted['lot_ref']
        checked['lot_ref'] = wording(lot_ref, 'lot ref', 80)
    return checked


def validated_record(raw):
    parsed = FittingCard.parse(raw)
    return dict(raw, **{'meta':catalogue_metadata(parsed.fitting_specs)})
