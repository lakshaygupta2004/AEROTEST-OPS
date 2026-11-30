"""Append-only identity versions, scoped to one output root and story.

An unlabelled source edit is not evidence that two obligations are identical.
Only exact source text, explicit source labels and generator-owned behavior
keys establish continuity; presentation order never does.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from agent_platform.guardrails.input_validation import validate_run_id, validate_story_id


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def explicit_labels(lines):
    """Source-authored AC/BR identifiers, not inferred list numbers."""
    labels = {}
    seen = {}
    for line in lines:
        match = re.fullmatch(r"\s*(?:[-*]\s+)?(AC|BR)\s*(\d+)\s*[:.)-]\s*(.+?)\s*", line, re.I)
        if match:
            kind, number, text = match.groups()
            label = (kind.upper(), int(number))
            if seen.setdefault(label, text) != text or labels.setdefault((label[0], text), label) != label:
                raise ValueError(f"Ambiguous source label {kind}{number}")
    return labels


class StoryVersion:
    def __init__(self, story, run, row):
        self.story = story
        self.run = run
        self.version = row[0] + 1 if row else 1
        self.baseline = row[1] if row else None
        previous = json.loads(row[2]) if row else {}
        self.previous = previous.get("entities", {})
        self.counters = previous.get("counters", {})
        self.entities = {}
        self.claims = {}

    def assign(self, group, proposed, *keys):
        """Resolve all available evidence together; collisions fail the transaction."""
        prefix, sep, suffix = proposed.rpartition("-")
        if not sep or not prefix.startswith(self.story + "-") or not suffix.isdecimal():
            raise ValueError(f"Invalid proposed identity: {proposed}")
        keys = {_json(key) for key in keys if key is not None}
        prior = self.previous.get(group, {})
        matches = [uid for uid, record in prior.items() if keys.intersection(record["keys"])]
        claimed = self.claims.setdefault(group, set())
        current = self.entities.setdefault(group, {})
        if not keys or len(matches) > 1 or claimed.intersection(keys) or (matches and matches[0] in current):
            raise ValueError(f"Ambiguous {group} identity for {proposed}")
        if matches:
            uid = matches[0]
        elif self.baseline is None:
            uid = proposed
            self.counters[prefix] = max(int(suffix), self.counters.get(prefix, 0))
        else:
            self.counters[prefix] = self.counters.get(prefix, 0) + 1
            uid = f"{prefix}-{self.counters[prefix]:03d}"
        if uid in current:
            raise ValueError(f"Duplicate {group} identity: {uid}")
        claimed.update(keys)
        current[uid] = {"keys": sorted(keys)}
        return uid

    def requirements(self, items, labels):
        for item in items:
            kind, text = item["requirement_type"], item["description"]
            uid = self.assign("requirements", item["id"], ("text", kind, text),
                              labels.get((kind, text)), ("story", kind) if item["source"] == "Story" else None)
            item["id"] = uid
            self.entities["requirements"][uid]["digest"] = _digest([
                text, item.get("status"), item.get("clarification"), item.get("classification"),
            ])

    def scenarios(self, items, behavior_keys):
        for item in items:
            uid = self.assign("scenarios", item["id"],
                              ("behavior", behavior_keys[item["id"]]) if item["id"] in behavior_keys else None,
                              ("source", sorted(item["requirement_ids"]), item["name"]))
            item["id"] = uid
            self.entities["scenarios"][uid]["digest"] = _digest({
                key: value for key, value in item.items() if key != "ambiguity_ids"
            })

    def cases(self, items):
        for item in items:
            scenario = item["scenario_id"]
            uid = self.assign("cases", item["id"], ("scenario", scenario))
            item["id"] = uid
            self.entities["cases"][uid].update(
                scenario_id=scenario,
                digest=_digest([item, self.entities["scenarios"][scenario]["digest"],
                                [self.entities["requirements"][rid]["digest"] for rid in item["requirement_ids"]]]),
            )

    def manifest(self):
        old, new = self.previous.get("cases", {}), self.entities.get("cases", {})
        cases = []
        for uid in dict.fromkeys([*new, *old]):
            status = ("RETIRED" if uid not in new else "ADDED" if uid not in old else
                      "UNCHANGED" if old[uid]["digest"] == new[uid]["digest"] else "MODIFIED")
            cases.append({"case_id": uid, "status": status, "scenario_id": (new.get(uid) or old[uid])["scenario_id"]})
        requirement_old = self.previous.get("requirements", {})
        requirement_new = self.entities.get("requirements", {})
        requirement_records = []
        for uid in dict.fromkeys([*requirement_new, *requirement_old]):
            status = (
                "RETIRED" if uid not in requirement_new
                else "ADDED" if uid not in requirement_old
                else "UNCHANGED" if requirement_old[uid].get("digest") == requirement_new[uid].get("digest")
                else "MODIFIED"
            )
            requirement_records.append({"requirement_id": uid, "status": status})
        return {
            "schema_version": 1,
            "story_id": self.story,
            "run_id": self.run,
            "version": self.version,
            "baseline_run_id": self.baseline,
            "requirements": requirement_records,
            "impacted_requirement_ids": [
                item["requirement_id"] for item in requirement_records
                if item["status"] in {"ADDED", "MODIFIED"}
            ],
            "reused_requirements_without_reprocessing": [
                item["requirement_id"] for item in requirement_records
                if item["status"] == "UNCHANGED"
            ],
            "cases": cases,
            "impacted_test_case_ids": [
                item["case_id"] for item in cases if item["status"] in {"ADDED", "MODIFIED"}
            ],
            "regression_dependency_ids": [],
            "reused_without_execution": [
                item["case_id"] for item in cases if item["status"] == "UNCHANGED"
            ],
        }


@contextmanager
def identity_version(output_root: Path, story: str, run: str):
    story, run = validate_story_id(story), validate_run_id(run)
    directory = output_root / ".identity"
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / f"{story}.sqlite3", timeout=60)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS versions "
                   "(version INTEGER PRIMARY KEY, run_id TEXT UNIQUE NOT NULL, snapshot TEXT NOT NULL)")
        if db.execute("SELECT 1 FROM versions WHERE run_id=?", (run,)).fetchone():
            raise FileExistsError(f"Identity version already exists for {run}")
        prior = db.execute("SELECT version,run_id,snapshot FROM versions ORDER BY version DESC LIMIT 1").fetchone()
        version = StoryVersion(story, run, prior)
        yield version
        db.execute("INSERT INTO versions VALUES (?,?,?)", (
            version.version, run, _json({"entities": version.entities, "counters": version.counters}),
        ))
