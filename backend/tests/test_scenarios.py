"""Check evaluation references independently of any generated answers."""

import json
from pathlib import Path

from synapse.connectors.fixtures import recordings

ROOT = Path(__file__).resolve().parents[2]


def test_scenarios_are_answerable_with_the_specified_permissions():
    scenarios = json.loads((ROOT / "evaluations/development.json").read_text())
    organizations = json.loads((ROOT / "datasets/foundation.json").read_text())
    by_id = {org["id"]: org for org in organizations}
    for case in scenarios:
        tenant, user = case["viewer"].split(":")
        org = by_id[tenant]
        assert user in {member[0] for member in org["members"]}
        records = {
            event.key: event.readers
            for feed in recordings()
            if feed.org == tenant
            for event in (
                feed.normalize(json.loads(line))
                for line in feed.history.read_text().splitlines()
            )
        }
        for key in case["required"]:
            assert user in records[key], case["question"]
        for key in case.get("forbidden", []):
            assert user not in records[key], case["question"]
