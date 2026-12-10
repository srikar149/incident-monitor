import pytest

from app.rules import Rule, load_rules


def write(tmp_path, text):
    p = tmp_path / "rules.yaml"
    p.write_text(text)
    return p


def test_loads_project_rules(ruleset):
    ids = [r.id for r in ruleset.rules]
    assert ids == ["database_errors", "server_error_rate", "slow_responses", "auth_failures", "client_error_rate"]
    assert ruleset.window_minutes == 5
    assert ruleset.incident_grouping_minutes == 30
    client = ruleset.rules[-1]
    assert client.exclude_statuses == (401, 429)
    auth = ruleset.rules[3]
    assert auth.statuses == (401, 429)
    assert auth.matches_status(429) and not auth.matches_status(403)
    assert auth.status_label == "401/429"
    assert client.suppressed_by == ("auth_failures",)


@pytest.mark.parametrize("kwargs, message", [
    (dict(severity="P9", metric="status_count", status_min=1, status_max=2), "severity"),
    (dict(severity="P1", metric="nope"), "metric"),
    (dict(severity="P1", metric="category_count"), "category"),
    (dict(severity="P1", metric="status_rate"), "status_min"),
])
def test_invalid_rules_are_rejected(kwargs, message):
    with pytest.raises(ValueError, match=message):
        Rule(id="r", title="t", threshold=1, **kwargs)


def test_duplicate_ids_rejected(tmp_path):
    text = """
rules:
  - {id: a, title: A, severity: P1, metric: category_count, category: DATABASE, threshold: 1}
  - {id: a, title: B, severity: P2, metric: category_count, category: DATABASE, threshold: 1}
"""
    with pytest.raises(ValueError, match="unique"):
        load_rules(write(tmp_path, text))


def test_unknown_suppressor_rejected(tmp_path):
    text = """
rules:
  - {id: a, title: A, severity: P1, metric: category_count, category: DATABASE, threshold: 1, suppressed_by: [ghost]}
"""
    with pytest.raises(ValueError, match="ghost"):
        load_rules(write(tmp_path, text))


def test_window_must_be_positive(tmp_path):
    with pytest.raises(ValueError, match="window_minutes"):
        load_rules(write(tmp_path, "window_minutes: 0\nrules: []\n"))
