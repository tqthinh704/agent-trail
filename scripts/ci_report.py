"""Ingest a checkout and publish its report as a GitHub Actions step summary."""

from glob import glob
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    repo = Path(os.environ["TRAIL_REPO"]).resolve()
    pattern = os.environ["TRAIL_REPORTS"]
    report_paths = []
    if pattern:
        report_paths = sorted({
            path for match in glob(pattern, root_dir=repo, recursive=True)
            if (path := repo / match).suffix.lower() in {".json", ".xml"} and path.is_file()
        })
        if not report_paths:
            raise SystemExit(f"No test report files matched {pattern!r} in {repo}")

    with TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as work:
        database = Path(work) / "trail.rl"
        cli = [sys.executable, "-X", "utf8", "-m", "agent_trail", "--db", str(database)]
        ingest = cli + ["ingest", str(repo)]
        for path in report_paths:
            ingest.extend(["--reports", str(path)])
        result = subprocess.run(ingest, cwd=work)
        if result.returncode:
            return result.returncode

        report = cli + ["report", "--format", "markdown"]
        if os.environ["TRAIL_FAIL_ON_UNVERIFIED"].lower() == "true":
            report.append("--fail-on-unverified")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "ab") as summary:
            return subprocess.run(report, cwd=work, stdout=summary).returncode


if __name__ == "__main__":
    raise SystemExit(main())
