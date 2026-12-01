from dataclasses import replace
from math import isfinite
from valvebench.domain import InputError, ValveEdition
from valvebench.valve_terms.service import compare_recall, diagnose, index_identity, retrieve
from tests.runtime_data import CaseData


class TestCandidate(CaseData):
    def test_empty_corpus_remains_defined(self):  # TRAP-43
        result = retrieve(self.query,self.source,[],self.frame)
        diagnostic = compare_recall(self.query,result)
        self.assertEqual(result,())
        self.assertEqual(diagnostic['recall_count'],0)
        self.assertEqual(diagnostic['term_coverage']['coverage'],0.0)

    def test_scores_are_finite_and_order_is_stable(self):
        reversed_order = retrieve(self.query,self.source,reversed(self.admitted),self.frame)
        self.assertEqual(self.offers,reversed_order)
        self.assertTrue(all(isfinite(hit.score) and hit.score > 0 for hit in self.offers))

    def test_inaccessible_entries_are_not_in_search_statistics(self):
        restricted = diagnose(self.query,self.source,[],self.frame)
        permitted = diagnose(self.query,self.source,self.admitted,self.frame)
        self.assertLess(restricted['searchable_records'],permitted['searchable_records'])
        self.assertNotEqual(index_identity(self.source,[]),index_identity(self.source,self.admitted))

    def test_revision_mismatch_fails_fast(self):
        changed = replace(self.source,catalog_revision=ValveEdition(4,4,'foreign-release'))
        with self.assertRaisesRegex(InputError,'different release'):
            retrieve(self.query,changed,self.admitted,self.frame)

    def test_primary_candidate_has_explainable_recall(self):
        by_key = {result.record.key:result for result in self.offers}
        hit = by_key[self.demo['expected']['first']]
        self.assertTrue(hit.match_channels)
        self.assertTrue(hit.certification_basis)
        self.assertGreater(compare_recall(self.query,self.offers)['term_coverage']['distinct_routes'],0)

    def test_large_candidate_limit_is_rejected(self):
        bad = self.with_state(config={'retrieval':{'budget':200}})
        with self.assertRaisesRegex(InputError,'recall budget'):
            retrieve(self.query,self.source,self.admitted,bad)


from math import isclose, log1p
from valvebench.valve_terms.ranking_signals import Postings


class TestBm25Reference(CaseData):
    def test_smoothed_inverse_frequency_matches_scalar_reference(self):
        model = Postings.index(self.source)
        head = next(word for word in self.query.plate_terms if word in model.documents)
        charged = model.find([head], 1.2, .0)
        for identity, row in charged.items():
            frequency = model.documents[head][identity]
            chroma = len(model.registry) - model.frequencies[head]
            expected = log1p((chroma+.5)/(model.frequencies[head]+.5))*frequency*2.2/(frequency+1.2)
            self.assertTrue(isclose(row[0][1], expected, rel_tol=1e-12))
