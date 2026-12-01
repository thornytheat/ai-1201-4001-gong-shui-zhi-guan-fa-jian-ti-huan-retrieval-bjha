from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from valvebench.domain import DepotOperator, ValveCatalogView, ValveEdition, canonical
from valvebench.engine import ValveDesk, fixture_at, sample_actor
from valvebench.plate_alias.service import prepare
from valvebench.water_catalog.service import resolve
from valvebench.valve_terms.service import retrieve
from valvebench.coupling_gate.service import filter_records
from valvebench.pressure_order.service import rank


class CaseData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).resolve().parents[1] / 'sample_data' / 'valve_cards.json'
        cls.demo = fixture_at(fixture)

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'ops.sqlite'
        self.desk = ValveDesk(self.path, lambda:self.demo['clock'])
        self.desk.seed(self.demo)
        self.actor = sample_actor(self.demo)
        self.request = deepcopy(self.demo['request'])
        self.frame, _ = self.desk.store.frame(self.demo['clock'])
        self.query = prepare(self.request,self.actor,self.frame,self.demo['clock'])
        self.source = resolve(self.frame,self.query)
        self.admitted, self.denials = filter_records(self.query,self.source,self.frame)
        self.offers = retrieve(self.query,self.source,self.admitted,self.frame)
        self.choice = rank(self.query,self.offers,self.source,self.frame)

    def with_state(self, **settings):
        original = self.frame
        state = deepcopy(original.data)
        state.update(settings)
        return ValveCatalogView(ValveEdition(original.catalog_revision.cursor,original.catalog_revision.generation,original.catalog_revision.digest),state)

    def public_json(self, value):
        return canonical(value)
