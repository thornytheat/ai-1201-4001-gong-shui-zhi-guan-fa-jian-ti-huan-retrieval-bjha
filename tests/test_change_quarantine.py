from copy import deepcopy
from dataclasses import replace

from valvebench.domain import ValveCatalogView, ValveEdition
from valvebench.water_catalog.service import (assemble, change_quarantine,
                                              quarantined_change,
                                              quarantine_summary, resolve)
from valvebench.water_catalog.selection import (MALFORMED_CHANGE,
                                                STALE_CHANGE,
                                                UNKNOWN_WITHDRAW_TARGET,
                                                UNSEARCHABLE_ABBREVIATION)
from tests.runtime_data import CaseData


def _at(query, moment):
    return replace(query, at=moment)


def valid_card(key, at, label='gate valve DN50 blue tag', on_hand=12):
    return {
        'id': key,
        'label': label,
        'group': 'gate',
        'text': label,
        'tags': ['water shutoff'],
        'roles': [],
        'begin': at,
        'until': 21600,
        'updated': at,
        'meta': {
            'profiles': ['flange-50'],
            'range': [1, 16],
            'pressure_bar': 16,
            'part_no': f'WF-{key}',
            'shelf': 'C04',
            'on_hand': on_hand,
            'seals': ['EPDM'],
            'quality': 0.92,
            'checks': 16,
            'zone': 'river-east',
        },
    }


class TestChangeIsolation(CaseData):
    def apply(self, state, changes, effective=None):
        effective = self.query.at if effective is None else effective
        amended = assemble(state, {'changes': changes}, effective)
        view = ValveCatalogView(
            ValveEdition(self.frame.catalog_revision.cursor,
                         self.frame.catalog_revision.generation,
                         self.frame.catalog_revision.digest), amended)
        return view, amended

    def ids(self, frame, at=None):
        query = self.query if at is None else _at(self.query, at)
        return {item.key for item in resolve(frame, query).records}

    def test_missing_abbreviation_is_isolated_while_siblings_go_live(self):
        # One change order carries both a healthy emergency withdrawal and a new
        # part whose abbreviation carries no retrievable word (punctuation only).
        # Only the valid change may take effect; the order is not rejected wholesale.
        replacement = valid_card('new-part', self.query.at, label='--- ？？？')
        order = [
            {'id': 'v-52', 'at': self.query.at, 'action': 'withdraw'},
            {'id': 'new-part', 'at': self.query.at, 'action': 'upsert',
             'record': replacement},
        ]
        frame, amended = self.apply(self.frame.data, order)
        self.assertNotIn('v-52', self.ids(frame))
        self.assertNotIn('new-part', self.ids(frame))

        ledger = change_quarantine(frame)
        self.assertEqual(len(ledger), 1)
        entry = ledger[0]
        self.assertEqual(entry['id'], 'new-part')
        self.assertEqual(entry['reason'], UNSEARCHABLE_ABBREVIATION)
        self.assertTrue(entry['recoverable'])
        # The ledger must reconcile against the original change entry.
        self.assertEqual(entry['event']['record']['id'], 'new-part')
        self.assertEqual(quarantine_summary(frame)['change_reasons'],
                         {UNSEARCHABLE_ABBREVIATION: 1})
        # The healthy sibling withdrawal still applied.
        self.assertIn('v-17', self.ids(frame))
        self.assertEqual(amended['issues'], [])

    def test_blank_label_is_rejected_as_malformed_with_payload_retained(self):
        broken = {'id': 'bad-part', 'action': 'upsert', 'at': self.query.at,
                  'record': valid_card('bad-part', self.query.at, label='')}
        frame, _ = self.apply(self.frame.data, [broken])
        entry = quarantined_change(frame, 'bad-part')
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry[0]['reason'], MALFORMED_CHANGE)
        self.assertEqual(entry[0]['event'], broken)
        self.assertNotIn('bad-part', self.ids(frame))

    def test_withdraw_of_unknown_entry_is_quarantined_not_silently_accepted(self):
        frame, _ = self.apply(self.frame.data, [
            {'id': 'ghost-valve', 'at': self.query.at, 'action': 'withdraw'}])
        entry = quarantined_change(frame, 'ghost-valve')
        self.assertEqual(entry[0]['reason'], UNKNOWN_WITHDRAW_TARGET)
        self.assertTrue(entry[0]['recoverable'])
        # Existing entries are untouched.
        self.assertIn('v-17', self.ids(frame))

    def test_valid_order_has_clean_ledger(self):
        frame, _ = self.apply(self.frame.data, [
            {'id': 'v-52', 'at': self.query.at, 'action': 'withdraw'}])
        self.assertEqual(change_quarantine(frame), ())
        self.assertEqual(quarantine_summary(frame)['quarantined_changes'], 0)

    def test_resend_restores_stock_and_label_retrieval(self):
        # Withdraw a live valve, then resend a corrected upsert (same id, later clock).
        withdrawn, _ = self.apply(self.frame.data, [
            {'id': 'v-17', 'at': self.query.at, 'action': 'withdraw'}])
        self.assertNotIn('v-17', self.ids(withdrawn))

        later = self.query.at + 1
        restored_card = valid_card('v-17', later, on_hand=9)
        restored, _ = self.apply(withdrawn.data, [
            {'id': 'v-17', 'at': later, 'action': 'upsert',
             'record': restored_card}], effective=later)
        cards = {item.key: item for item in
                 resolve(restored, _at(self.query, later)).records}
        self.assertIn('v-17', cards)
        # In-stock state comes back with the resent card.
        self.assertEqual(cards['v-17'].fitting_specs['on_hand'], 9)
        # Retrieval terms derived from the original label abbreviation are materialized again.
        label_terms = cards['v-17'].fitting_specs['_published_terms'][0]
        self.assertIn('dn50', label_terms)
        self.assertIn('gate', label_terms)

    def test_rollback_restores_stock_and_label_retrieval(self):
        revision = self.desk.publish({
            'expected_cursor': 1, 'effective': self.query.at,
            'patch': {'changes': [
                {'id': 'v-17', 'at': self.query.at, 'action': 'withdraw'}]}})
        after, _ = self.desk.store.frame(self.query.at)
        self.assertNotIn('v-17', {item.key for item in resolve(after, self.query).records})

        self.desk.rollback({'expected_cursor': revision['cursor'],
                            'effective': self.query.at + 1, 'generation': 1})
        frame, _ = self.desk.store.frame(self.query.at + 1)
        cards = {item.key: item for item in
                 resolve(frame, _at(self.query, self.query.at + 1)).records}
        self.assertIn('v-17', cards)
        # In-stock state and the original abbreviation index return together.
        self.assertEqual(cards['v-17'].fitting_specs['on_hand'], 14)
        self.assertIn('dn50', cards['v-17'].fitting_specs['_published_terms'][0])

    def test_late_change_cannot_overwrite_newer_state(self):
        # A newer upsert lands first; an older event for the same id arrives later.
        newer_at = self.query.at + 2
        newer = valid_card('v-17', newer_at, label='new blue tag valve', on_hand=5)
        frame, _ = self.apply(self.frame.data, [
            {'id': 'v-17', 'at': newer_at, 'action': 'upsert',
             'record': newer}], effective=newer_at)
        late = valid_card('v-17', self.query.at + 1, label='stale old valve',
                          on_hand=99)
        frame, _ = self.apply(frame.data, [
            {'id': 'v-17', 'at': self.query.at + 1, 'action': 'upsert',
             'record': late}], effective=self.query.at + 3)

        entry = quarantined_change(frame, 'v-17')
        self.assertEqual(entry[-1]['reason'], STALE_CHANGE)
        cards = {item.key: item for item in
                 resolve(frame, _at(self.query, self.query.at + 3)).records}
        # The newer effective state is unchanged by the late event.
        self.assertEqual(cards['v-17'].fitting_specs['on_hand'], 5)
        self.assertEqual(cards['v-17'].label, 'new blue tag valve')

    def test_repeated_change_is_isolated_without_touching_state(self):
        event = {'id': 'v-52', 'at': self.query.at, 'action': 'withdraw'}
        frame, _ = self.apply(self.frame.data, [event])
        frame, _ = self.apply(frame.data, [deepcopy(event)])
        reasons = [item['reason'] for item in quarantined_change(frame, 'v-52')]
        self.assertEqual(reasons, [STALE_CHANGE])
        self.assertNotIn('v-52', self.ids(frame))

    def test_event_recorded_after_activation_stays_out_of_quarantine_and_state(self):
        # Timing-rejected events are reported as issues and never reach the catalog.
        target = 'v-17'
        amendment = {'changes': [
            {'id': target, 'at': self.query.at + 3, 'action': 'withdraw'}]}
        amended = assemble(self.frame.data, amendment, self.query.at - 2)
        self.assertEqual(len(amended['issues']), 1)
        frame = ValveCatalogView(self.frame.catalog_revision, amended)
        self.assertEqual(quarantined_change(frame, target), ())
        self.assertIn(target, self.ids(frame))

    def test_publish_receipt_reports_isolated_changes(self):
        order = [
            {'id': 'ghost-valve', 'at': self.query.at, 'action': 'withdraw'},
            {'id': 'v-52', 'at': self.query.at, 'action': 'withdraw'},
        ]
        receipt = self.desk.publish({
            'expected_cursor': 1, 'effective': self.query.at,
            'patch': {'changes': order}})
        self.assertEqual(receipt['quarantined']['quarantined_changes'], 1)
        self.assertEqual(receipt['quarantined']['change_reasons'],
                         {UNKNOWN_WITHDRAW_TARGET: 1})
        frame, _ = self.desk.store.frame(self.query.at)
        self.assertNotIn('v-52', {item.key for item in resolve(frame, self.query).records})

    def test_full_replacement_resets_change_quarantine(self):
        frame, _ = self.apply(self.frame.data, [
            {'id': 'ghost-valve', 'at': self.query.at, 'action': 'withdraw'}])
        self.assertEqual(len(change_quarantine(frame)), 1)
        amended = assemble(frame.data,
                           {'records': [valid_card('fresh', self.query.at)]},
                           self.query.at)
        replaced = ValveCatalogView(self.frame.catalog_revision, amended)
        self.assertEqual(change_quarantine(replaced), ())
        self.assertIn('fresh', self.ids(replaced))
