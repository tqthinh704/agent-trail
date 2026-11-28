"""Named read-only Cypher queries, also available as MCP tool arguments."""

from textwrap import dedent


PASSING_EVIDENCE = """EXISTS {
    MATCH (run:TestRun)-[:RECORDED]->(:Result {status: 'passed'})-[:COVERS]->(file)
    MATCH (run)-[:VERIFIED]->(tested:Commit)-[:PARENT*0..]->(change)
    WHERE run.status = 'passed' AND tested.active
      AND (run.finished_at IS NULL OR run.finished_at >= change.time)
}"""

UNVERIFIED = f"""
    MATCH (change:Commit)-[touch:TOUCHES]->(file:File)
    WHERE change.active AND touch.renamed_away IS NULL AND NOT EXISTS {{
        MATCH (newer:Commit)-[:TOUCHES]->(file)
        WHERE newer.active AND newer.ordinal > change.ordinal
    }}
    MATCH (agent:Agent)-[:AUTHORED]->(change)
    WITH change, file, agent ORDER BY agent.name
    WITH change, file, collect(DISTINCT agent.name) AS agents
    WHERE NOT {PASSING_EVIDENCE}
    RETURN file.path AS file, change.sha AS commit, change.subject AS subject, agents
    ORDER BY change.ordinal DESC, file.path
"""

BLAST = """
    MATCH p=(start:File {key: $file})-[:TOUCHES|PART_OF|AUTHORED|COVERS*1..{hops}]-(end)
    WHERE start <> end
      AND NOT 'Result' IN labels(end)
      AND all(r IN relationships(p)[0..-1] WHERE type(r) = 'TOUCHES')
      AND all(n IN nodes(p) WHERE NOT 'Commit' IN labels(n) OR n.active)
    RETURN coalesce(end.kind, head(labels(end))) AS kind, end.key AS key,
           coalesce(end.path, end.name, end.subject) AS name, min(length(p)) AS hops
    ORDER BY hops, kind, name, key
"""

WHO_TO_ASK = """
    MATCH (h:Commit) WHERE h.active
    WITH max(h.ordinal) - 19 AS earliest
    MATCH (file:File {key: $file}), (person:Actor)
    OPTIONAL MATCH (person)-[:AUTHORED]->(change:Commit)-[:TOUCHES]->(file)
    WHERE change.active AND change.ordinal >= earliest
    WITH earliest, file, person, collect(DISTINCT change.sha) AS change_commits,
         max(change.ordinal) AS latestTouch
    OPTIONAL MATCH (person)<-[:RUN_BY]-(run:TestRun)-[:VERIFIED]->(tested:Commit)
    WHERE tested.active AND tested.ordinal >= earliest AND run.status = 'passed'
      AND EXISTS {
          MATCH (run)-[:RECORDED]->(:Result {status: 'passed'})-[:COVERS]->(file)
      }
    WITH person, change_commits, collect(DISTINCT run.key) AS runs, latestTouch,
         max(tested.ordinal) AS latestVerification
    WITH person, change_commits, runs, latestTouch, latestVerification,
         size(change_commits) AS touches, size(runs) AS verifications
    WHERE touches + verifications > 0
    RETURN person.name AS name, person.kind AS kind, person.key AS key,
           touches, verifications, touches + 2 * verifications AS score, change_commits, runs
    ORDER BY score DESC, coalesce(latestVerification, -1) DESC,
             coalesce(latestTouch, -1) DESC, name, key
"""

HANDOFF = """
    MATCH (task:Task {key: $task})
    WHERE EXISTS { MATCH (c:Commit)-[:PART_OF]->(task) WHERE c.active }
    CALL {
        WITH task
        MATCH (c:Commit)-[:PART_OF]->(task)
        WHERE c.active
        WITH c ORDER BY c.ordinal DESC LIMIT 8
        RETURN collect({sha: c.sha, subject: c.subject}) AS commits
    }
    CALL {
        WITH task
        MATCH (task)<-[:PART_OF]-(c:Commit)-[:TOUCHES]->(f:File)
        WHERE c.active
        WITH f, max(c.ordinal) AS latest ORDER BY latest DESC, f.path LIMIT 15
        RETURN collect(f.path) AS files
    }
    CALL {
        WITH task
        MATCH (a:Agent)-[attribution:AUTHORED]->(c:Commit)-[:PART_OF]->(task)
        WHERE c.active
        WITH a, c, CASE WHEN 'worker' IN attribution.roles THEN 0
                       WHEN 'git-author' IN attribution.roles THEN 1 ELSE 2 END AS priority
        ORDER BY c.ordinal DESC, priority, a.key LIMIT 1
        RETURN head(collect({name: a.name, key: a.key, commit: c.sha, model: c.model})) AS last_agent
    }
    CALL {
        WITH task
        MATCH (tested:Commit)<-[:VERIFIED]-(run:TestRun)-[:RECORDED]->(result:Result)-[:OF_TEST]->(test:Test)
        WHERE tested.active AND result.status = 'failed'
          AND EXISTS {
              MATCH (result)-[:COVERS]->(:File)<-[:TOUCHES]-(change:Commit)-[:PART_OF]->(task)
              WHERE change.active
          }
          AND NOT EXISTS {
              MATCH (test)<-[:OF_TEST]-(later:Result)<-[:RECORDED]-(other:TestRun)
                    -[:VERIFIED]->(snapshot:Commit)-[:PARENT*0..]->(tested)
              WHERE snapshot.active AND later.status <> 'skipped'
                AND (snapshot.ordinal > tested.ordinal OR
                     (snapshot = tested AND coalesce(other.finished_at, snapshot.time) >
                                            coalesce(run.finished_at, tested.time)))
          }
        WITH tested, run, result, test ORDER BY tested.ordinal DESC, run.finished_at DESC, test.name LIMIT 8
        RETURN collect({test: test.name, key: test.key, report: run.name,
                        commit: tested.sha, message: result.message}) AS failing_tests
    }
    RETURN task.key AS task, files, commits, failing_tests, last_agent
"""

TRUST = f"""
    MATCH (agent:Agent)-[:AUTHORED]->(change:Commit)
    WHERE change.active
    WITH agent, change,
         EXISTS {{
             MATCH (undo:Commit)-[:REVERTS]->(change) WHERE undo.active
         }} AS reverted,
         EXISTS {{
             MATCH (change)-[touch:TOUCHES]->(:File) WHERE touch.renamed_away IS NULL
         }} AND NOT EXISTS {{
             MATCH (change)-[touch:TOUCHES]->(file:File)
             WHERE touch.renamed_away IS NULL AND NOT {PASSING_EVIDENCE}
         }} AS verified
    WITH agent, count(*) AS commits,
         sum(CASE WHEN reverted THEN 1 ELSE 0 END) AS reverted,
         sum(CASE WHEN verified AND NOT reverted THEN 1 ELSE 0 END) AS verified
    RETURN agent.name AS agent, agent.key AS key, commits, verified, reverted,
           commits - verified - reverted AS unverified,
           1.0 * verified / commits AS verified_share, 1.0 * reverted / commits AS reverted_share
    ORDER BY verified_share DESC, reverted_share, agent
"""

QUERIES = {
    "unverified": UNVERIFIED,
    "blast-radius": BLAST,
    "who-to-ask": WHO_TO_ASK,
    "handoff": HANDOFF,
    "trust": TRUST,
}


def query_arguments(name: str, *, file: str | None = None, task: str | None = None, hops: int = 3) -> dict:
    """Build arguments for Relate MCP's read_cypher or the embedded connection."""
    query = QUERIES[name]
    params = {}
    if name in {"blast-radius", "who-to-ask"}:
        if not file:
            raise ValueError(f"{name} requires --file")
        params["file"] = file.replace("\\", "/").removeprefix("./")
    if name == "blast-radius":
        if type(hops) is not int or not 1 <= hops <= 4:
            raise ValueError("--hops must be an integer between 1 and 4")
        # Cypher requires a literal in the variable-length pattern bound.
        query = query.replace("{hops}", str(hops))
    if name == "handoff":
        if not task:
            raise ValueError("handoff requires --task")
        params["task"] = task.strip().upper().removeprefix("[").removesuffix("]")
    return {"statement": dedent(query).strip(), "parameters": params}


def run_query(db, payload: dict) -> list[dict]:
    return [row.data() for row in db.execute(payload["statement"], payload["parameters"]).fetchall()]


def answer(db, name: str, **options):
    rows = run_query(db, query_arguments(name, **options))
    if name == "handoff":
        return rows[0] if rows else None
    return rows
