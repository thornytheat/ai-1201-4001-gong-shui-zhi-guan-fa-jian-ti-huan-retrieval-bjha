from dataclasses import replace
from ..domain import InputError, integer, number
from .contracts import Selection


def corroboration(record, query):
    quality = number(record.fitting_specs.get('quality', .5), 'inspection quality', 0, 1)
    count = integer(record.fitting_specs.get('checks', 0), 'independent checks', 0, 2000)
    failures = integer(record.fitting_specs.get('failures', 0), 'failed checks', 0, count)
    reliability = (quality*4 + count-failures)/(count+4)
    agrees = record.fitting_specs.get('zone') == query.repair_specs.get('zone') and bool(query.repair_specs.get('zone'))
    return reliability, bool(agrees), count


def choose(query, offers, source, tune, config):
    reliability_min = number(config.get('reliability_floor', .18), 'reliability floor', 0, 1)
    ranked = []
    rejected = 0
    for hit in offers:
        try:
            probability, local, checks = corroboration(hit.record, query)
        except InputError:
            rejected += 1
            continue
        if probability < reliability_min:
            rejected += 1
            continue
        recall, recent = tune.values(hit, query)
        utility = .59*(recall/(recall+.5)) + .28*probability + .1*recent + .03*local
        certification_basis = hit.certification_basis | {'inspection_support':round(probability, 5), 'checks':checks, 'freshness':round(recent, 5)}
        ranked.append(replace(hit, score=utility, certification_basis=certification_basis))
    if not ranked:
        return Selection.absent('no-inspection-support', rejected=rejected)
    ranked.sort(key=lambda hit:(-hit.score, hit.record.key))
    return Selection(tuple(ranked[:query.limit]), {'rejected':rejected})


def decision_metrics(query, selected, tuning):
    results = []
    for offer in selected.approved_parts:
        metadata = offer.certification_basis
        reliability = metadata.get('inspection_support')
        tests = metadata.get('checks',0)
        if reliability is None:
            continue
        interval = 1.96 * ((reliability*(1-reliability)/(tests+4))**.5)
        results.append({'record':offer.record.key,'evidence_floor':round(max(0,reliability-interval),5),
                        'evidence_ceiling':round(min(1,reliability+interval),5), 'checks':tests})
    return {'inspection_intervals':results,'without_clearance':selected.issue_summary.get('rejected',0)}




def final_policy(query, chosen):
    from dataclasses import replace
    from ..domain import number

    required = query.repair_specs.get('pressure_bar', 0)
    expected_seal = query.repair_specs.get('seal')
    shelf_options = {}
    expanded = []
    for placement in chosen.approved_parts:
        fitting = placement.record.fitting_specs
        supported = fitting.get('pressure_bar',0)
        units = fitting.get('on_hand',0)
        certification_basis = placement.certification_basis
        margin = supported-required
        use = required/supported if supported else None
        can_draw = bool(units and margin >= 0 and (not expected_seal or expected_seal in fitting.get('seals',[])))
        info = {'pressure_margin_bar':round(margin,3), 'hydraulic_utilization':round(use,4) if use is not None else None,
                'draw_from_stock':can_draw,'rack':fitting.get('shelf','')}
        shelf = info['rack']
        if can_draw and shelf:
            shelf_options[shelf] = shelf_options.get(shelf,0)+units
        expanded.append(replace(placement,certification_basis=certification_basis | {'depot_validation':info}))
    return replace(chosen,approved_parts=tuple(expanded),issue_summary=chosen.issue_summary | {'stock_by_rack':shelf_options})
