import json
import subprocess
import sys

import pytest

from agent_trail.cli import DEFAULT_DB, ROOT, main
from agent_trail.export import export
from agent_trail.graph import connect, ingest
from agent_trail.ingest_git import read_history
from agent_trail.ingest_tests import Report, Result, read_junit, read_reports, test_source as locate_test
from agent_trail.queries import answer, query_arguments
from agent_trail.report import markdown_cell


@pytest.fixture(scope="session")
def sample(tmp_path_factory):
    repo = tmp_path_factory.mktemp("repo")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_demo_repo.py"), str(repo)], check=True)
    return repo, read_history(repo), read_reports(repo, None, None)


@pytest.fixture
def demo():
    with connect(DEFAULT_DB, read_only=True) as db:
        yield db


def test_ingest_idempotent_and_merge_committer(sample, tmp_path):
    repo, commits, reports = sample
    db_path = tmp_path / "trail.rl"
    assert len(commits) == 10
    assert len(reports) == 5
    counts = []
    for _ in range(2):
        ingest(db_path, repo, commits, reports)
        with connect(db_path, read_only=True) as db:
            counts.append((
                db.execute("MATCH (n) RETURN count(n) AS n").single()["n"],
                db.execute("MATCH ()-[r]->() RETURN count(r) AS n").single()["n"],
            ))
            merge = db.execute("""
                MATCH (c:Commit)-[:MERGED_BY]->(a:Human), (c)-[:PARENT]->(p:Commit)
                RETURN a.name AS name, count(p) AS parents
            """).single()
            assert dict(merge) == {"name": "Maya Chen", "parents": 2}
            assert db.execute("""
                MATCH (a:Agent)-[r:AUTHORED]->(c:Commit) WHERE c.subject CONTAINS 'Experiment'
                RETURN a.name AS name, r.roles AS roles
            """).single().data() == {"name": "Copilot", "roles": ["co-author"]}
    assert counts == [(43, 87), (43, 87)]


def test_unverified(demo):
    rows = answer(demo, "unverified")
    assert {row["file"]: row["agents"] for row in rows} == {
        "checkout/audit.py": ["Codex"], "checkout/notify.py": ["Copilot"],
    }


def test_blast_radius(demo):
    rows = answer(demo, "blast-radius", file="checkout/cart.py", hops=2)
    distances = {(row["kind"], row["name"]): row["hops"] for row in rows}
    assert distances["File", "checkout/policy.py"] == 2
    assert distances["Task", "TRAIL-201"] == 2
    assert distances["Agent", "Claude"] == 2
    assert distances["Test", "tests.test_policy.PolicyTests::test_checkout_policy"] == 1
    assert ("File", "checkout/notify.py") not in distances
    assert not any(row["kind"] == "File" for row in answer(demo, "blast-radius", file="checkout/cart.py", hops=1))


def test_who_to_ask(demo):
    rows = answer(demo, "who-to-ask", file="checkout/cart.py")
    assert [(row["name"], row["touches"], row["verifications"], row["score"]) for row in rows] == [
        ("Maya Chen", 2, 1, 4), ("Claude", 1, 1, 3), ("Codex", 1, 0, 1),
    ]


def test_handoff(demo):
    receipt = answer(demo, "handoff", task="[trail-303]")
    assert receipt["last_agent"]["name"] == "Copilot"
    assert receipt["files"] == ["checkout/notify.py"]
    assert "receipt.v2" in receipt["failing_tests"][0]["message"]
    policy = answer(demo, "handoff", task="TRAIL-201")
    assert policy["last_agent"]["name"] == "Codex"
    assert policy["commits"][0]["sha"] == policy["last_agent"]["commit"]
    assert policy["failing_tests"] == []
    assert answer(demo, "handoff", task="MISSING") is None


def test_trust(demo):
    rows = answer(demo, "trust")
    assert [
        (row["agent"], row["verified"], row["reverted"], row["unverified"],
         row["verified_share"], row["reverted_share"])
        for row in rows
    ] == [
        ("Claude", 1, 0, 0, 1.0, 0.0),
        ("Codex", 1, 0, 1, 0.5, 0.0),
        ("Copilot", 0, 1, 1, 0.0, 0.5),
    ]


def test_report_markdown(demo, capsys):
    assert main(["report", "--database", str(DEFAULT_DB)]) == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert output.out.startswith("## Agent Trail\n\n### Unverified agent changes (2)\n")
    assert "| File | Commit | Agent(s) | Subject |" in output.out
    for row in answer(demo, "unverified"):
        assert f'| {row["file"]} | {row["commit"][:8]} | {row["agents"][0]} |' in output.out
    assert "### Agent trust" in output.out
    assert "| Claude | 1 | 1 | 0 | 0 | 100% |" in output.out
    assert "### Top blast-radius files (last 10 commits)" in output.out
    assert "| checkout/cart.py | 5 |" in output.out


def test_report_markdown_escapes_table_cells():
    assert markdown_cell("path|name\n<script>") == "path&#124;name &lt;script&gt;"
    assert markdown_cell("[link](url) @user") == "&#91;link&#93;(url) &#64;user"


def test_report_gate_exit_code_and_recent_window(demo):
    result = subprocess.run(
        [sys.executable, "-m", "agent_trail", "--db", str(DEFAULT_DB), "report", "--format", "json",
         "--since-commits", "1", "--fail-on-unverified"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 3
    assert result.stderr == ""
    report = json.loads(result.stdout)
    assert report["unverified_changes"] == answer(demo, "unverified")
    assert report["agent_trust"] == answer(demo, "trust")
    assert report["since_commits"] == 1
    assert report["blast_radius"] == [{"file": "checkout/audit.py", "related_files": 0}]


def test_report_gate_passes_without_unverified_changes(sample, tmp_path, capsys):
    repo, commits, _ = sample
    database = tmp_path / "human-only.rl"
    ingest(database, repo, commits[:1], [])
    assert main(["--db", str(database), "report", "--fail-on-unverified"]) == 0
    output = capsys.readouterr()
    assert "No unverified agent changes." in output.out
    assert "No agent commits." in output.out
    assert output.err == ""


def test_passing_sibling_run_cannot_verify_a_change(sample, tmp_path):
    repo, commits, reports = sample
    sibling = next(report for report in reports if report.name == "04-billing-restored")
    failed = next(report for report in reports if report.name == "01-policy-failed")
    report = Report(
        "sibling", "sibling", sibling.commit, sibling.finished_at,
        (Result(failed.results[0].name, failed.results[0].source, "passed", "",
                ("checkout/cart.py", "checkout/policy.py")),),
    )
    db_path = tmp_path / "sibling.rl"
    ingest(db_path, repo, commits, [failed, report])
    with connect(db_path, read_only=True) as db:
        assert "checkout/cart.py" in {row["file"] for row in answer(db, "unverified")}
        assert all(row["verified"] == 0 for row in answer(db, "trust"))
        assert answer(db, "handoff", task="TRAIL-201")["failing_tests"][0]["report"] == failed.name


def test_coverage_from_a_new_failure_cannot_credit_an_older_pass(sample, tmp_path):
    repo, commits, reports = sample
    policy = next(report for report in reports if report.name == "02-policy-passed")
    merge = next(report for report in reports if report.name == "05-merge-smoke")
    run_passed = Report("pass", "policy-only", policy.commit, policy.finished_at, (
        Result("test_behavior", "tests/test_policy.py", "passed", "", ("checkout/policy.py",)),
    ))
    run_failed = Report("fail", "cart-failure", merge.commit, merge.finished_at, (
        Result("test_behavior", "tests/test_policy.py", "failed", "regression", ("checkout/cart.py",)),
    ))
    db_path = tmp_path / "changed-coverage.rl"
    ingest(db_path, repo, commits, [run_passed, run_failed])
    with connect(db_path, read_only=True) as db:
        flagged = {row["file"] for row in answer(db, "unverified")}
        assert "checkout/cart.py" in flagged
        assert "checkout/policy.py" not in flagged
        task = answer(db, "handoff", task="TRAIL-201")
        assert task["failing_tests"][0]["message"] == "regression"


def test_junit_namespaces_skips_and_source_fallback():
    metadata, results = read_junit(b"""
        <testsuites xmlns="urn:junit">
          <testsuite>
            <properties><property name="commit" value="abc"/></properties>
            <testcase classname="tests.test_cart.CartTests" name="test_checkout">
              <error message="dependency failed"/>
            </testcase>
            <testcase name="test_next"><skipped/></testcase>
          </testsuite>
        </testsuites>
    """)
    assert metadata["commit"] == "abc"
    assert [result.status for result in results] == ["failed", "skipped"]
    assert results[0].message == "dependency failed"
    assert locate_test(results[0], {"tests/test_cart.py"}) == "tests/test_cart.py"


def test_mcp_payload_and_compact_brief(demo, capsys):
    assert main(["ask", "blast-radius", "--file", "checkout/cart.py", "--hops", "2", "--mcp"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["parameters"] == {"file": "checkout/cart.py"}
    assert set(payload) == {"statement", "parameters"}
    assert "*1..2]" in payload["statement"]
    plan = demo.execute("EXPLAIN " + payload["statement"], payload["parameters"]).consume()
    assert plan.query_type == "r"
    assert main(["brief", "TRAIL-303"]) == 0
    brief = capsys.readouterr()
    assert len(brief.out.splitlines()) == 1
    assert json.loads(brief.out)["task"] == "TRAIL-303"
    assert query_arguments("handoff", task="TRAIL-303")["statement"] in brief.err
    with pytest.raises(ValueError):
        query_arguments("blast-radius", file="checkout/cart.py", hops=100)


def test_export_matches_bundled_viewer(demo, sample, tmp_path):
    output = tmp_path / "graph.json"
    assert export(demo, output, file=None, task=None, demo=True) == (43, 87)
    graph = json.loads(output.read_text(encoding="utf-8"))
    assert graph == json.loads((ROOT / "viewer" / "graph.json").read_text(encoding="utf-8"))
    nodes = {node["id"] for node in graph["nodes"]}
    assert {node["key"] for node in graph["nodes"] if node["kind"] == "Commit"} == {
        commit.sha for commit in sample[1]
    }
    assert all(edge["source"] in nodes and edge["target"] in nodes for edge in graph["edges"])
    assert len(graph["questions"]) == 5
