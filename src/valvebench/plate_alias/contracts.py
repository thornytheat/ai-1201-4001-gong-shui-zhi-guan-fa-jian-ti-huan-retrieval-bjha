from dataclasses import dataclass
from ..domain import InputError, integer, rows, terms, wording


@dataclass(frozen=True)
class Expansion:
    words: tuple[str, ...]
    plate_diagnostics: tuple[str, ...]

    @classmethod
    def keep(cls, original, *messages):
        return cls(terms(original), messages)

    def extend(self, *words):
        return Expansion(tuple(dict.fromkeys((*self.words, *words))), self.plate_diagnostics)


@dataclass(frozen=True)
class Window:
    start: int
    stop: int

    @classmethod
    def parse(cls, values, label):
        pair = rows(values, label, 2)
        if len(pair) != 2:
            raise InputError(f'{label}: expected two endpoints')
        left, right = (integer(value, label) for value in pair)
        if left >= right:
            raise InputError(f'{label}: start precedes stop')
        return cls(left, right)

    def intersects(self, other):
        return self.start < other.stop and other.start < self.stop

    def overlap(self, other):
        return max(0, min(self.stop, other.stop) - max(self.start, other.start))


def configured(frame, key):
    value = frame.data.get('config', {}).get(key, {})
    if not isinstance(value, dict):
        raise InputError(f'{key}: expected configuration mapping')
    return value


def cleaned_words(items, label):
    return tuple(word for item in rows(items, label, 24) for word in terms(wording(item, label, 100)))


@dataclass(frozen=True)
class QueryBudget:
    text_tokens: int
    expanded_tokens: int
    cross_zone: bool

    @classmethod
    def for_search(cls, frame):
        raw = configured(frame, 'query_budget')
        return cls(integer(raw.get('text_tokens', 100), 'max raw terms', 1, 200),
                   integer(raw.get('expanded_tokens', 180), 'max rewritten terms', 1, 400),
                   raw.get('cross_zone', True) is True)

    def enforce(self, query, expansion, original_count):
        if original_count > self.text_tokens:
            raise InputError('query has too many source terms')
        if len(expansion.words) > self.expanded_tokens:
            raise InputError('rewritten search exceeds term budget')
        zone = query.repair_specs.get('zone','')
        if not self.cross_zone and zone and f'zone:{zone}' not in query.actor.roles:
            raise InputError('request zone is outside actor scope')


from ..domain import bounded_range, classified_labels, number, working_window


def operating_context(submitted):
    checked = dict(submitted)
    if 'fit' in submitted:
        fit = submitted['fit']
        checked['fit'] = wording(fit, 'fit', 80)
    if 'pressure_bar' in submitted:
        pressure_bar = submitted['pressure_bar']
        checked['pressure_bar'] = number(pressure_bar, 'pressure bar', 0, 200)
    if 'seal' in submitted:
        seal = submitted['seal']
        checked['seal'] = wording(seal, 'seal', 80)
    if 'zone' in submitted:
        zone = submitted['zone']
        checked['zone'] = wording(zone, 'zone', 64)
    if 'range' in submitted:
        range = submitted['range']
        checked['range'] = bounded_range(range, 'range', -10, 200)
    if 'minimum_stock' in submitted:
        minimum_stock = submitted['minimum_stock']
        checked['minimum_stock'] = integer(minimum_stock, 'minimum stock', 1, 1000)
    if 'max_pressure_margin' in submitted:
        max_pressure_margin = submitted['max_pressure_margin']
        checked['max_pressure_margin'] = number(max_pressure_margin, 'max pressure margin', 0, 200)
    return checked
