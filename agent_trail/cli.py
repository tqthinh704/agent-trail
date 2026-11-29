"""Command-line entry points for ingest, read-only queries, reporting, and export."""

import argparse
import json
from pathlib import Path
import sys

import relate

from .export import export
from .graph import connect, ingest
from .ingest_git import read_history, repo_root
from .ingest_tests import read_reports
from .mcp import serve
from .queries import QUERIES, query_arguments, run_query
from .report import build_report, render_markdown


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "trail.rl"
DEMO_REPO = ROOT / "demo" / "sample-repo"
LOCAL_DB = ROOT / "data" / "local.rl"


def parser():
    cli = argparse.ArgumentParser(prog="python -m agent_trail", description=__doc__)
    cli.add_argument("--db", type=Path, help="single-file store (defaults to data/trail.rl for demo reads)")
    commands = cli.add_subparsers(dest="command", required=True)

    load = commands.add_parser("ingest", help="ingest HEAD ancestry and test reports")
    load.add_argument("repo", type=Path)
    load.add_argument("--reports", type=Path, action="append", metavar="PATH",
                      help="report file or directory (repeatable, defaults to .agent-trail/reports)")
    load.add_argument("--report-commit", help="tested commit for reports without commit metadata")

    ask = commands.add_parser("ask", help="run a named query")
    ask.add_argument("query", choices=QUERIES)
    ask.add_argument("--database", type=Path, help="single-file store")
    ask.add_argument("--file", help="repository-relative path")
    ask.add_argument("--task", help="task ID for the handoff query")
    ask.add_argument("--hops", type=int, default=3, help="blast radius graph hops, 1 to 4 (default 3)")
    ask.add_argument("--mcp", action="store_true", help="print read_cypher arguments to stdout")

    brief = commands.add_parser("brief", help="print the handoff JSON for a task")
    brief.add_argument("task")

    report = commands.add_parser("report", help="summarize agent changes for CI")
    report.add_argument("--database", type=Path, help="single-file store")
    report.add_argument("--format", choices=("markdown", "json"), default="markdown")
    report.add_argument("--fail-on-unverified", action="store_true", help="exit 3 if changes lack passing evidence")
    report.add_argument("--since-commits", type=int, default=10, metavar="N",
                        help="rank blast radius for files changed in the last N commits (default 10)")

    mcp = commands.add_parser("mcp", help="serve read-only MCP tools over stdio")
    mcp.add_argument("--database", type=Path, help="single-file store")

    dump = commands.add_parser("export", help="export graph and precomputed answers")
    dump.add_argument("--output", type=Path, help="destination JSON")
    dump.add_argument("--file", help="default file for the blast-radius and who-to-ask questions")
    dump.add_argument("--task", help="default task for the handoff question")
    return cli


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    db_path = (getattr(args, "database", None) or args.db or DEFAULT_DB).resolve()
    try:
        if args.command == "ingest":
            root = repo_root(args.repo.resolve())
            is_demo = root == DEMO_REPO.resolve()
            if args.db is None and not is_demo:
                db_path = LOCAL_DB.resolve()
            if db_path == DEFAULT_DB.resolve() and not is_demo:
                raise ValueError("The bundled demo store is reserved for demo/sample-repo. Use --db for local data.")
            commits = read_history(root)
            reports = read_reports(root, args.reports, args.report_commit)
            ingest(db_path, root, commits, reports)
            print(f"Ingested {len(commits)} commits and {len(reports)} test reports into {db_path}")
        elif args.command in {"ask", "brief"}:
            name = args.query if args.command == "ask" else "handoff"
            payload = query_arguments(
                name, file=getattr(args, "file", None), task=args.task, hops=getattr(args, "hops", 3),
            )
            if getattr(args, "mcp", False):
                print(json.dumps(payload, ensure_ascii=True))
                return 0
            print(payload["statement"], file=sys.stderr)
            print(json.dumps(payload["parameters"], ensure_ascii=True), file=sys.stderr)
            with connect(db_path, read_only=True) as db:
                rows = run_query(db, payload)
            if args.command == "brief":
                print(json.dumps(rows[0] if rows else None, separators=(",", ":"), ensure_ascii=True))
                return 0 if rows else 1
            print(json.dumps(rows, indent=2, ensure_ascii=True))
        elif args.command == "report":
            if args.since_commits < 1:
                raise ValueError("--since-commits must be positive")
            with connect(db_path, read_only=True) as db:
                summary = build_report(db, args.since_commits)
            print(render_markdown(summary) if args.format == "markdown" else json.dumps(summary, indent=2))
            if args.fail_on_unverified and summary["unverified_changes"]:
                return 3
        elif args.command == "mcp":
            with connect(db_path, read_only=True) as db:
                serve(db, sys.stdin.buffer, sys.stdout.buffer)
        else:
            demo = db_path == DEFAULT_DB.resolve()
            output = (args.output or ROOT / ("viewer/graph.json" if demo else "data/local-graph.json")).resolve()
            if output.suffix != ".json":
                raise ValueError("Export destination must end in .json")
            if not demo and output == (ROOT / "viewer" / "graph.json").resolve():
                raise ValueError("The bundled viewer data is reserved for the demo. Choose another export path.")
            with connect(db_path, read_only=True) as db:
                nodes, edges = export(db, output, file=args.file, task=args.task, demo=demo)
            print(f"Exported {nodes} nodes and {edges} relationships to {output}")
    except (OSError, ValueError, relate.Error) as exc:
        cli.exit(2, f"{cli.prog}: {exc}\n")
    return 0
