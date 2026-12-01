from decimal import Decimal
from ..domain import InputError, integer, number, rows, string_set, wording
from .contracts import Admission


def range_pair(value, label):
    pair = rows(value, label, 2)
    if len(pair) != 2:
        raise InputError(f'{label}: expected lower and upper')
    a,b = (number(edge, label) for edge in pair)
    if a > b:
        raise InputError(f'{label}: invalid range')
    return a,b


def allowed(record, query, config):
    present = string_set(record.fitting_specs.get('profiles', []), 'allowed profiles')
    requested = wording(query.repair_specs.get('fit', ''), 'interface profile', 80)
    if requested and requested not in present:
        return Admission.deny(record.key, 'fit-profile-missing')
    target = query.repair_specs.get('range')
    certified = record.fitting_specs.get('range')
    if target is not None:
        if certified is None:
            return Admission.deny(record.key, 'range-uncertified')
        requested_min, requested_max = range_pair(target, 'requested working range')
        safe_min, safe_max = range_pair(certified, 'certified working range')
        if safe_min > requested_min or safe_max < requested_max:
            return Admission.deny(record.key, 'range-insufficient')
    schema = query.repair_specs.get('schema')
    observed = record.fitting_specs.get('signal_schema')
    usable = schema is None or observed in (None, schema)
    if observed is not None and not usable:
        legacy = record.fitting_specs.get('compatible_signal_schemas', [])
        usable = observed in [integer(x,'older schema',1,32) for x in rows(legacy,'older signal schemas',16)]
    return Admission.permit(record.key, signal_compatible=usable, verified_profile=requested)


def explain_constraints(query, records):
    wanted = query.repair_specs.get('range')
    widths = []
    valid_profiles = set()
    for record in records:
        try:
            present = record.fitting_specs.get('range')
            if present is not None:
                start, stop = range_pair(present, 'available limits')
                widths.append(stop - start)
            valid_profiles.update(string_set(record.fitting_specs.get('profiles', []), 'profiles'))
        except InputError:
            continue
    requested_width = None
    if wanted is not None:
        low,high = range_pair(wanted,'requested fit')
        requested_width = high-low
    return {'certified_profiles':sorted(valid_profiles),'request_width':requested_width,
            'narrowest_range':min(widths,default=None),'widest_range':max(widths,default=None)}




def extra_gate(brief, fitting):
    if fitting.get('on_hand',0) < brief.get('minimum_stock',1):
        return 'stock-below-issue-quantity'
    minimum = brief.get('pressure_bar',0)
    maximum = brief.get('max_pressure_margin',200)
    certified = fitting.get('pressure_bar',0)
    if certified > minimum + maximum:
        return 'nonstandard-pressure-rating'
    return ''
