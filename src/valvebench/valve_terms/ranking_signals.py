from collections import Counter, defaultdict
from dataclasses import dataclass
from math import fsum, log1p
from ..domain import number
from .contracts import Evidence, Lexicon


@dataclass
class Postings:
    documents: dict
    frequencies: dict
    sizes: dict
    registry: dict

    @classmethod
    def index(cls, source):
        table = defaultdict(dict)
        lengths = {}
        lookup = {}
        for record in source.records:
            count = Lexicon.build(record).counts()
            key = record.key
            lookup[key] = record
            lengths[key] = sum(count.values())
            for word, frequency in count.items():
                table[word][key] = frequency
        doc_freq = {term:len(posting) for term, posting in table.items()}
        return cls(dict(table), doc_freq, lengths, lookup)

    def find(self, query_terms, damping, norm):
        count = len(self.registry)
        if not count or not query_terms:
            return {}
        mean = fsum(self.sizes.values()) / count or 1.0
        weights = defaultdict(list)
        for token in dict.fromkeys(query_terms):
            df = self.frequencies.get(token, 0)
            if not df:
                continue
            inverse = log1p((count - df + .5) / (df + .5))
            for identity, frequency in self.documents[token].items():
                scale = damping * (1 - norm + norm * self.sizes[identity] / mean)
                weights[identity].append((token, inverse * frequency * (damping + 1) / (frequency + scale)))
        return weights


def search(query, source, config):
    index = Postings.index(source)
    saturation = number(config.get('saturation', 1.2), 'term saturation', .1, 4)
    density = number(config.get('length_norm', .65), 'length norm', 0, 1)
    hits = index.find(query.plate_terms, saturation, density)
    return [Evidence('postings', fsum(score for _, score in matches),
                     {'matched':tuple(word for word, _ in matches), 'posting_generation':source.catalog_revision.generation})
            .offer(index.registry[key]) for key, matches in hits.items()]


def inspect_recall(query, source, options):
    bundle = Postings.index(source)
    requested = tuple(dict.fromkeys(query.plate_terms))
    covered = {word:bundle.frequencies[word] for word in requested if word in bundle.frequencies}
    missing = tuple(word for word in requested if word not in covered)
    count = len(bundle.registry)
    total = fsum(bundle.sizes.values())
    top_frequency = sorted(covered.items(),key=lambda item:(-item[1],item[0]))[:10]
    return {'documents':count,'mean_document_length':total/count if count else 0,
            'term_frequency':dict(top_frequency),'unseen_terms':missing,
            'indexed_words':len(bundle.documents)}


def inspection_depth(release, sample):
    document_set = Postings.index(release)
    covered = {key for term in sample.plate_terms for key in document_set.documents.get(term,{})}
    amount = len(document_set.registry)
    return {'candidate_documents':len(covered),'candidate_density':len(covered)/amount if amount else 0,
            'weighted_document_count':sum(bool(width) for width in document_set.sizes.values())}
