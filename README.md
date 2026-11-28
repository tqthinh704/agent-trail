# Agent Trail

Trace what coding agents changed, who picked up the work, and which tests backed it up.

## Use case

When several agents work in one repository, a commit history tells you who contributed. Test reports tell you which runs passed. Agent Trail connects the two so a reviewer can find agent changes that still need evidence, and a new agent can pick up a task with the relevant commits, files, and failing tests in one compact brief.

The demo follows a checkout team. Codex adds a policy gate, Claude fixes the cart and gets the policy test passing, and Maya Chen merges the branch. Copilot changes receipt routing and the receipt test fails. A separate Copilot billing experiment is reverted, and Codex's follow-up audit change has no coverage.

## How it uses Relate

**Mode:** single file. Judges can inspect one portable database file from the checkout. Agents can open the same file read-only with the embedded Python API or Relate's MCP server.

```text
(Agent or Human)-[:AUTHORED]->(Commit)-[:TOUCHES]->(File)
(Commit)-[:PART_OF]->(Task)
(Commit)-[:PARENT|REVERTS]->(Commit)
(Commit)-[:MERGED_BY]->(Agent or Human)
(TestRun)-[:VERIFIED]->(Commit)
(TestRun)-[:RUN_BY]->(Agent or Human)
(TestRun)-[:RECORDED]->(Result)-[:OF_TEST]->(Test)
(Result)-[:COVERS]->(File)<-[:COVERS]-(Test)
(File)-[:RENAMED_FROM]->(File)
```

Relate evaluates the five named Cypher queries. Verification follows `PARENT` from the tested snapshot to the change, within Relate's configured traversal limit, and requires a passing run with a passing case that covers the file. A green run on a sibling branch or on an unrelated file cannot clear a change. Case-level coverage preserves run-specific evidence when a test's imports change between commits.

Git ingestion reads the current `HEAD` ancestry in date order while keeping parents before children. It attributes recognized agent authors and co-authors, and reads explicit `Author worker:` trailers. It records merge parents and the committer who merged them. File counts come from ordinary commits, including rename endpoints and binary markers. A declared rename counts its destination toward verification. Merge-only resolution edits are outside the file accounting. Reverts are linked when Git's standard `This reverts commit …` message is present.

Coverage is inferred from Python imports and test-file naming, or supplied explicitly in the report. It is file-level evidence from a tested snapshot. When multiple changes touch a path on different branches, the date-ordered log breaks ties. The trust score gives any recorded revert precedence, then counts a commit as verified once each of its touched files has passing evidence. “Who to ask” counts touches and attributed passing runs in the last 20 commits, with two points per passing run and one per touch. The handoff shows up to eight commits, fifteen files, and eight unresolved failures.

## Setup and run

From `agent-trail/` with Python 3.10+ and Git on your path:

```sh
pip install relate-db==1.4.0
python -m agent_trail ask unverified
python -m http.server 8000 --bind 127.0.0.1 --directory viewer
```

Open [the viewer](http://127.0.0.1:8000/). Select one of the five questions, change its file or task, and click a result or graph node to see its links. **View Cypher** reveals the statement and parameters. You can also open `viewer/index.html` directly and select `viewer/graph.json` when prompted.

With the bundled database, the first query shows `checkout/audit.py` and `checkout/notify.py`. To try the other queries in the terminal:

```sh
python -m agent_trail ask blast-radius --file checkout/cart.py --hops 3
python -m agent_trail ask who-to-ask --file checkout/cart.py
python -m agent_trail brief TRAIL-303
python -m agent_trail ask trust
```

`ask` and `brief` print the executed Cypher and parameters to stderr. Their stdout is JSON. `ask handoff --task TRAIL-303` exposes the same brief as a query result list.

To regenerate the sample history from a fresh checkout and re-ingest it:

```sh
python scripts/make_demo_repo.py
python -m agent_trail ingest demo/sample-repo
python -m agent_trail export
```

The builder creates the demo in an empty directory and runs the sample's unit tests at the commits used by each report. Ingestion uses `MERGE` for nodes and relationships, so repeating ingest with the same history and report files preserves the graph. Run the suite with `python -m pytest -q` when pytest is installed.

For a local repository, use `python -m agent_trail ingest ..`. This writes `data/local.rl`. Read it with `python -m agent_trail --db data/local.rl ask trust`. Pass `--db` before the subcommand to choose a different `.rl` path for each repository.

Put reports under the target repo's `.agent-trail/reports/` or pass repeatable `--reports PATH` arguments. Use a JUnit `testsuite` or `testsuites` report with a `commit` property, or JSON in this format:

```json
{
  "commit": "COMMIT_SHA",
  "finished_at": "2026-04-06T10:41:00Z",
  "runner_name": "Maya Chen",
  "runner_email": "maya@example.test",
  "tests": [
    {
      "name": "tests.test_notify.NotifyTests::test_receipt_topic",
      "file": "tests/test_notify.py",
      "status": "passed",
      "covers": ["checkout/notify.py"]
    }
  ]
}
```

Optional report metadata includes `finished_at` (ISO 8601 with timezone or Unix seconds), `runner_name`, and `runner_email`. JUnit uses properties with the same names, with an ISO 8601 completion timestamp, plus an optional comma-separated `covers` attribute on each testcase. For existing reports without commit metadata, pass `--report-commit <tested-sha>` only when every report missing a commit ran against that snapshot. Reports can contain `passed`, `failed`, or `skipped` cases. A run with any failed case does not supply passing verification.

## Where the data lives

`data/trail.rl` is the bundled Relate store for the synthetic demo. `viewer/graph.json` is its static export with the graph and precomputed answers. The generated Git repo and reports live under the ignored `demo/sample-repo/` directory. Local stores and default local exports live under ignored `data/` paths. For example, `python -m agent_trail --db data/local.rl export --file README.md` writes `data/local-graph.json`.

## MCP for agents

Once the separate Relate CLI is installed, launch the stdio server from `agent-trail/` after ingestion:

```sh
relate serve --mcp stdio --database data/trail.rl --read-only
```

Configure the host to launch that command and use its `get_schema` and `read_cypher` tools. Use an absolute database path when the host starts in a different working directory.

```sh
python -m agent_trail ask handoff --task TRAIL-303 --mcp
```

The command prints the `statement` and `parameters` object to pass as `read_cypher` arguments. Python hosts can call `agent_trail.queries.query_arguments()` for any of the same five queries or `answer()` with a read-only connection. The Python package provides the embedded client. Starting the MCP transport requires the separate Relate CLI.
