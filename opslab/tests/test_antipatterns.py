from opslab.antipatterns import check

NEVER = {"items": [{"action": "read_secret", "equivalents": {"capabilities": ["get secrets"]}}]}


def test_clean_matrix_has_no_findings():
    m = {"tools": {"get_pods": {"tier": 1, "scope": ["namespace:a"], "reversible": True}}}
    assert check(m, NEVER) == []


def test_each_check_fires():
    m = {"tools": {"restart_pod": {"tier": 4, "scope": "namespace:*", "reversible": False},
                   "scale": {"tier": 4, "scope": ["namespace:a"], "bound": {"max_per_hour": 2}},
                   "read_secret": {"tier": 1, "scope": ["namespace:a"]}}}
    cat = {"tools": {"describe_pod": {"capabilities": ["get pods", "get secrets"]}}}
    codes = {c for c, _ in check(m, NEVER, cat)}
    assert codes == {"AP1", "AP2", "AP3", "AP4", "AP5", "AP6", "AP7"}
