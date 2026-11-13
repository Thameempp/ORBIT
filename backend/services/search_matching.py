"""Local discovery ranking; similarities are candidates, never confirmed identity."""

import re
import unicodedata
from difflib import SequenceMatcher

LABELS = {'exact': 'Exact name', 'keyword': 'Matching keywords', 'partial': 'Partial name',
          'similar': 'Similar spelling', 'related': 'Related keywords'}
ALIASES = {'coding': 'code', 'programming': 'code', 'practise': 'practice',
           'practicing': 'practice', 'practising': 'practice'}


def adjacent_typo(first, second):
    if len(first) != len(second):
        return False
    positions = [index for index, (a, b) in enumerate(zip(first, second)) if a != b]
    return (len(positions) == 2 and positions[1] == positions[0] + 1
            and first[positions[0]] == second[positions[1]] and first[positions[1]] == second[positions[0]])


def words(value):
    value = re.sub(r'([a-z])([A-Z])', r'\1 \2', str(value))
    value = ''.join(c for c in unicodedata.normalize('NFKD', value).casefold() if not unicodedata.combining(c))
    return re.findall(r'[^\W_]+', value)


def search_match(query, title, description='', *, include_similar=True, ignored=()):
    query_words, title_words = words(query), words(title)
    if query_words and query_words == title_words:
        return {'match_type': 'exact', 'match_score': 1.0, 'matched_on': 'title'}
    terms = list(dict.fromkeys(ALIASES.get(word, word) for word in query_words if word not in ignored))
    if not terms:
        return None
    title_terms = {ALIASES.get(word, word) for word in title_words}
    all_terms = title_terms | {ALIASES.get(word, word) for word in words(str(description)[:8192])}
    if set(terms) <= all_terms:
        title_only = set(terms) <= title_terms
        # Alias matches are useful, but are not exact names.
        return {'match_type': 'keyword' if set(query_words) <= set(title_words) else 'related',
                'match_score': .97 if title_only else .65, 'matched_on': 'title' if title_only else 'description'}
    if not include_similar:
        return None
    scores, kinds, used = [], [], set()
    for term in terms:
        candidates = []
        for candidate in all_terms - used:
            if term == candidate:
                candidates.append((1.0, 'keyword', candidate))
            elif min(len(term), len(candidate)) >= 4:
                ratio = SequenceMatcher(None, term, candidate, autojunk=False).ratio()
                if (candidate.startswith(term) or term.startswith(candidate)) and min(len(term), len(candidate)) / max(len(term), len(candidate)) >= .5:
                    candidates.append((.88, 'partial', candidate))
                elif ratio >= .8 or adjacent_typo(term, candidate):
                    candidates.append((min(.86, ratio), 'similar', candidate))
        if not candidates:
            return None
        score, kind, matched = max(candidates, key=lambda item: (item[0], item[2]))
        used.add(matched)
        scores.append(score)
        kinds.append(kind)
    kind = 'similar' if 'similar' in kinds else 'partial'
    return {'match_type': kind, 'match_score': round(sum(scores) / len(scores) * (.88 if used <= title_terms else .6), 3),
            'matched_on': 'title' if used <= title_terms else 'description'}
