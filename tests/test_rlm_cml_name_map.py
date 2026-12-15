#!/usr/bin/env python3
"""
Offline invariants for CMLBaseTask.resolve_name_map batching.

    python tests/test_rlm_cml_name_map.py

No org and no CumulusCI install required.

Why this file exists
--------------------
``resolve_name_map`` used to send every name in one ``WHERE Name IN (...)`` query.
``soql_query`` sends the SOQL in the GET URL, so a CML model with 478 product
types produced a request the server rejected with HTTP 431 (request header too
large), and ``import_cml`` could not resolve its products. The names are now
queried in batches of 100; these tests drive the real method against a stub
``soql_query`` and assert on the queries it issued and the map it returned.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tasks.rlm_cml import CMLBaseTask  # noqa: E402

from _harness import Harness  # noqa: E402  (tests/ is on sys.path when run directly)

_IN_RE = re.compile(r"WHERE Name IN \((.*)\)$")


class _StubOrg:
    """Records each SOQL string and answers with a record per quoted name it contains."""

    def __init__(self, missing=()):
        self.queries = []
        self.missing = set(missing)

    def soql_query(self, soql):
        self.queries.append(soql)
        names = re.findall(r"'((?:[^'\\]|\\.)*)'", _IN_RE.search(soql).group(1))
        names = [n.replace("\\'", "'").replace("\\\\", "\\") for n in names]
        return [{"Id": f"01t{n}", "Name": n} for n in names if n not in self.missing]


def _resolve(stub, obj, names):
    return CMLBaseTask.resolve_name_map(stub, obj, names)


def _names_in(soql):
    return len(re.findall(r"'(?:[^'\\]|\\.)*'", _IN_RE.search(soql).group(1)))


def test_empty_set_issues_no_query():
    stub = _StubOrg()
    assert _resolve(stub, "Product2", set()) == {}
    assert stub.queries == []


def test_small_set_is_one_query():
    stub = _StubOrg()
    got = _resolve(stub, "Product2", {"A", "B", "C"})
    assert len(stub.queries) == 1, stub.queries
    assert stub.queries[0].startswith("SELECT Id, Name FROM Product2 WHERE Name IN (")
    assert got == {"A": "01tA", "B": "01tB", "C": "01tC"}


def test_478_names_are_batched_at_100():
    # The size that hit HTTP 431 in a single GET.
    names = {f"Product {i:03d}" for i in range(478)}
    stub = _StubOrg()
    got = _resolve(stub, "Product2", names)
    sizes = [_names_in(q) for q in stub.queries]
    assert sizes == [100, 100, 100, 100, 78], sizes
    assert got == {n: f"01t{n}" for n in names}


def test_exact_multiple_has_no_empty_batch():
    names = {f"N{i:03d}" for i in range(200)}
    stub = _StubOrg()
    _resolve(stub, "Product2", names)
    assert [_names_in(q) for q in stub.queries] == [100, 100]


def test_batches_do_not_overlap_and_cover_every_name():
    names = {f"N{i:03d}" for i in range(250)}
    stub = _StubOrg()
    _resolve(stub, "ProductClassification", names)
    seen = []
    for q in stub.queries:
        assert " FROM ProductClassification " in q, q
        seen.extend(re.findall(r"'([^']*)'", _IN_RE.search(q).group(1)))
    assert len(seen) == len(set(seen)) == 250
    assert set(seen) == names


def test_missing_names_are_left_out_of_the_map():
    names = {f"N{i:03d}" for i in range(150)}
    stub = _StubOrg(missing={"N007", "N140"})
    got = _resolve(stub, "Product2", names)
    assert set(got) == names - {"N007", "N140"}


def test_quotes_in_names_are_escaped():
    stub = _StubOrg()
    got = _resolve(stub, "Product2", {"O'Brien Feed"})
    assert "'O\\'Brien Feed'" in stub.queries[0], stub.queries[0]
    assert got == {"O'Brien Feed": "01tO'Brien Feed"}


if __name__ == "__main__":
    sys.exit(Harness("rlm cml name map").run_tests(globals()))
