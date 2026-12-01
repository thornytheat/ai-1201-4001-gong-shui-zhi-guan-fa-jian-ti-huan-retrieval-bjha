from decimal import Decimal
from dataclasses import dataclass
from ..domain import InputError, number, string_set, wording
from .contracts import Instruction, identifier, integral, percentage


@dataclass(frozen=True)
class CounterSlip:
    fitting: str
    aisle: str
    certified: float
    available: int
    gaskets: tuple[str, ...]

    @classmethod
    def read(cls, record):
        fitting = identifier(record, 'part_no')
        aisle = identifier(record, 'shelf')
        rating = number(record.fitting_specs.get('pressure_bar', 0), 'certified pressure', 0, 200)
        stock = integral(record, 'on_hand', 0)
        seal = tuple(sorted(string_set(record.fitting_specs.get('seals', []), 'gasket families')))
        if not fitting or not aisle or rating <= 0:
            raise InputError('incomplete spare-part card')
        return cls(fitting, aisle, rating, stock, seal)


def issue(query, selection):
    required = number(query.repair_specs.get('pressure_bar', 0), 'requested pressure', 0, 200)
    seal = wording(query.repair_specs.get('seal', ''), 'gasket family', 80)
    blocked = []
    choices = []
    for offer in selection.approved_parts:
        try:
            card = CounterSlip.read(offer.record)
        except InputError:
            blocked.append('missing-depot-card')
            continue
        if card.certified < required or not card.available:
            blocked.append('no-certified-stock')
            continue
        if seal and seal not in card.gaskets:
            blocked.append('gasket-needs-check')
            continue
        choices.append({'id':offer.record.key, 'part_no':card.fitting, 'shelf':card.aisle,
                        'rated_bar':card.certified,'stock':card.available, 'fit':offer.record.fitting_specs['verified_profile'],
                        'capacity_margin':round(card.certified-required, 3), 'evidence':offer.certification_basis})
    if not choices:
        return Instruction.manual('contact-depot', reasons=sorted(set(blocked)))
    return Instruction('issue-spare', tuple(choices), ('check-thread-and-seal-before-fitting',),
                       details={'pressure_utilization':percentage(required, choices[0]['rated_bar']),
                                'blocked':len(blocked)})


def checks_for(instruction):
    if not instruction.items:
        return {'by_shelf':{},'minimum_margin':None,'certified_stock':0}
    distribution = {}
    margins = []
    units = 0
    for part in instruction.items:
        shelf = part['shelf']
        distribution.setdefault(shelf,[]).append(part['part_no'])
        margins.append(part['capacity_margin'])
        units += part['stock']
    return {'by_shelf':distribution,'minimum_margin':min(margins),'certified_stock':units}




def ops_check(brief, items):
    pressure = Decimal(str(brief.get('pressure_bar',0)))
    quantity = brief.get('minimum_stock',1)
    manifests = {}
    for spare in items:
        cabinet = spare['shelf']
        usable = min(quantity,spare['stock'])
        projected = manifests.setdefault(cabinet,{'collect_parts':0,'verified_codes':[],'narrowest_bar':None})
        projected['collect_parts'] += usable
        projected['verified_codes'].append(spare['part_no'])
        head = Decimal(str(spare['rated_bar'])) - pressure
        prior = projected['narrowest_bar']
        projected['narrowest_bar'] = float(head) if prior is None else min(float(head),prior)
    return {'collection_by_cabinet':manifests,'requested_units':quantity}
