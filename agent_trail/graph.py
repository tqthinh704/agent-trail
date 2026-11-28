"""Persist Git and test evidence in one Relate store."""

from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

import relate

from .ingest_git import Commit, decode, git
from .ingest_tests import Report, coverage, test_source


def connect(path: Path, *, read_only: bool = False):
    if path.suffix != ".rl" or path.is_dir():
        raise ValueError("Choose a single-file database path ending in .rl")
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    return relate.connect(str(path), read_only=read_only)


def schema(db):
    for label in ("Actor", "Commit", "File", "Task", "TestRun", "Test", "Result"):
        db.execute(
            f"CREATE CONSTRAINT {label.lower()}_key IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.key IS UNIQUE"
        )
    db.execute("CREATE INDEX commit_order IF NOT EXISTS FOR (c:Commit) ON (c.ordinal)")
    db.execute("CREATE INDEX file_path IF NOT EXISTS FOR (f:File) ON (f.path)")


@contextmanager
def transaction(db):
    db.autocommit = False
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.autocommit = True


class Evidence:
    def __init__(self):
        self.nodes = defaultdict(dict)
        self.edges = defaultdict(dict)

    def node(self, label, key, **properties):
        self.nodes[label][key] = {"key": key, "props": properties}

    def edge(self, source, left, relation, target, right, **properties):
        signature = (source, relation, target)
        self.edges[signature][(left, right)] = {"left": left, "right": right, "props": properties}

    def write(self, db):
        for label, entries in self.nodes.items():
            labels = f"Actor:{label}" if label in {"Human", "Agent"} else label
            batch_write(db, f"""
                UNWIND $rows AS row
                MERGE (n:{labels} {{key: row.key}})
                SET n += row.props
            """, entries)
        for (source, relationship, target), entries in self.edges.items():
            batch_write(db, f"""
                UNWIND $rows AS row
                MATCH (a:{source} {{key: row.left}}), (b:{target} {{key: row.right}})
                MERGE (a)-[r:{relationship}]->(b)
                SET r += row.props
            """, entries)


def batch_write(db, cypher, entries):
    rows = list(entries.values())
    for offset in range(0, len(rows), 500):
        db.execute(cypher, {"rows": rows[offset:offset + 500]})


def git_evidence(evidence: Evidence, commits: list[Commit]):
    history = {commit.sha for commit in commits}
    for ordinal, commit in enumerate(commits):
        sha = commit.sha
        evidence.node(
            "Commit", sha, sha=sha, subject=commit.subject, time=commit.time,
            ordinal=ordinal, active=True, model=commit.model, merge=len(commit.parents) > 1,
        )
        authors = defaultdict(list)
        people = {commit.author.key: commit.author}
        authors[commit.author.key].append("git-author")
        for person in commit.coauthors:
            people.setdefault(person.key, person)
            if "co-author" not in authors[person.key]:
                authors[person.key].append("co-author")
        if commit.worker:
            people.setdefault(commit.worker.key, commit.worker)
            authors[commit.worker.key].append("worker")
        for key, roles in authors.items():
            person = people[key]
            evidence.node(person.kind, person.key, name=person.name, email=person.email, kind=person.kind)
            evidence.edge("Actor", person.key, "AUTHORED", "Commit", sha, roles=roles)
        if len(commit.parents) > 1:
            person = commit.committer
            evidence.node(person.kind, person.key, name=person.name, email=person.email, kind=person.kind)
            evidence.edge("Commit", sha, "MERGED_BY", "Actor", person.key)
        for index, parent in enumerate(commit.parents, start=1):
            if parent in history:
                evidence.edge("Commit", sha, "PARENT", "Commit", parent, number=index)
        for task in commit.tasks:
            evidence.node("Task", task, name=task)
            evidence.edge("Commit", sha, "PART_OF", "Task", task)
        if commit.reverts in history:
            evidence.edge("Commit", sha, "REVERTS", "Commit", commit.reverts)
        for change in commit.changes:
            evidence.node("File", change.path, path=change.path)
            evidence.edge(
                "Commit", sha, "TOUCHES", "File", change.path, added=change.added,
                deleted=change.deleted, binary=change.added is None, old_path=change.old_path,
            )
            if change.old_path:
                evidence.node("File", change.old_path, path=change.old_path)
                evidence.edge("Commit", sha, "TOUCHES", "File", change.old_path, renamed_away=True)
                evidence.edge("File", change.path, "RENAMED_FROM", "File", change.old_path)


def report_evidence(evidence: Evidence, repo: Path, commits: list[Commit], reports: list[Report]):
    times = {commit.sha: commit.time for commit in commits}
    snapshots = {}
    methods = {}
    for report in reports:
        sha = report.commit
        if sha not in times:
            raise ValueError(f"Report {report.name} references a commit outside HEAD history: {sha}")
        if report.finished_at is not None and report.finished_at < times[sha]:
            raise ValueError(f"Report {report.name} finished before its commit timestamp")
        if sha not in snapshots:
            snapshots[sha] = {
                decode(path) for path in git(repo, "ls-tree", "-r", "--name-only", "-z", sha).split(b"\0")
                if path
            }
        paths = snapshots[sha]
        statuses = {result.status for result in report.results}
        status = "failed" if "failed" in statuses else "passed" if "passed" in statuses else "skipped"
        evidence.node(
            "TestRun", report.key, name=report.name, status=status, finished_at=report.finished_at,
        )
        evidence.edge("TestRun", report.key, "VERIFIED", "Commit", sha)
        if person := report.runner:
            evidence.node(person.kind, person.key, name=person.name, email=person.email, kind=person.kind)
            evidence.edge("TestRun", report.key, "RUN_BY", "Actor", person.key)
        for index, result in enumerate(report.results):
            source = test_source(result, paths)
            test_key = sha256(f"{source}\0{result.name}".encode()).hexdigest()[:24]
            result_key = f"{report.key}:{index}"
            evidence.node("Test", test_key, name=result.name, source=source)
            evidence.node("Result", result_key, status=result.status, message=result.message)
            evidence.edge("TestRun", report.key, "RECORDED", "Result", result_key)
            evidence.edge("Result", result_key, "OF_TEST", "Test", test_key)
            signature = (sha, source, result.name, result.covers)
            if signature not in methods:
                methods[signature] = coverage(repo, sha, result, paths)
            for path, method in methods[signature].items():
                evidence.node("File", path, path=path)
                evidence.edge("Result", result_key, "COVERS", "File", path, method=method)
                evidence.edge("Test", test_key, "COVERS", "File", path)


def ingest(path: Path, repo: Path, commits: list[Commit], reports: list[Report]):
    evidence = Evidence()
    git_evidence(evidence, commits)
    report_evidence(evidence, repo, commits, reports)
    with connect(path) as db:
        schema(db)
        with transaction(db):
            existing = db.execute("MATCH (c:Commit) WHERE c.active RETURN c.key AS key").fetchall()
            if existing and not {row["key"] for row in existing}.intersection(c.sha for c in commits):
                raise ValueError("This store contains a different Git history. Choose another --db path.")
            db.execute("MATCH (c:Commit) WHERE c.active SET c.active = false")
            evidence.write(db)
