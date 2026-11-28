"""Load reports and infer file coverage from the tested Git snapshot."""

import ast
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from xml.etree import ElementTree

from .ingest_git import Actor, actor, decode, git


@dataclass(frozen=True)
class Result:
    name: str
    source: str
    status: str
    message: str
    covers: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    key: str
    name: str
    commit: str
    finished_at: int | None
    results: tuple[Result, ...]
    runner: Actor | None = None


def timestamp(value) -> int | None:
    if value is None or value == "":
        return None
    if type(value) is int:
        return value
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("Report timestamps must include a timezone")
    return int(date.timestamp())


def read_junit(raw: bytes) -> tuple[dict, list[Result]]:
    root = ElementTree.fromstring(raw)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError("Expected a JUnit testsuite or testsuites element")
    properties = {}
    for suite in (node for node in root.iter() if node.tag in {"testsuite", "testsuites"}):
        for item in suite.findall("./properties/property"):
            key = item.get("name")
            if key in {"commit", "finished_at", "runner_name", "runner_email"}:
                value = item.get("value", item.text)
                if key in properties and properties[key] != value:
                    raise ValueError(f"JUnit report contains conflicting {key} values")
                properties[key] = value
    results = []
    for case in root.iter("testcase"):
        name = "::".join(part for part in (case.get("classname"), case.attrib["name"]) if part)
        failure = case.find("failure")
        error = case.find("error")
        if failure is None:
            failure = error
        status = "failed" if failure is not None else "passed"
        if status == "passed" and case.find("skipped") is not None:
            status = "skipped"
        covers = tuple(
            path.strip() for path in re.split(r"[,\n]", case.get("covers", "")) if path.strip()
        )
        message = "" if failure is None else failure.get("message", failure.text or "")
        results.append(Result(name, case.get("file", ""), status, message[:400], covers))
    return properties, results


def read_json(raw: bytes) -> tuple[dict, list[Result]]:
    report = json.loads(raw)
    results = []
    for case in report["tests"]:
        status = case["status"]
        if status == "error":
            status = "failed"
        if status not in {"passed", "failed", "skipped"}:
            raise ValueError(f"Unknown test status {status!r}")
        covers = case.get("covers", [])
        if not isinstance(covers, list) or any(not isinstance(path, str) for path in covers):
            raise ValueError("Test covers must be an array of repository paths")
        results.append(Result(
            case["name"], case.get("file", ""), status, case.get("message", "")[:400], tuple(covers),
        ))
    return report, results


def read_reports(repo: Path, locations: list[Path] | None, fallback_commit: str | None) -> list[Report]:
    reports = {}
    for location in locations if locations is not None else [repo / ".agent-trail" / "reports"]:
        if not location.exists() and locations is None:
            continue
        files = sorted(
            file for file in location.rglob("*") if file.suffix.lower() in {".xml", ".json"}
        ) if location.is_dir() else [location]
        for file in files:
            try:
                raw = file.read_bytes()
                if file.suffix.lower() == ".xml":
                    meta, results = read_junit(raw)
                elif file.suffix.lower() == ".json":
                    meta, results = read_json(raw)
                else:
                    raise ValueError("Expected a .xml or .json report")
                commit = meta.get("commit") or fallback_commit
                if not commit:
                    raise ValueError("Supply report commit metadata or --report-commit")
                resolved = decode(git(
                    repo, "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}",
                )).strip()
                key = sha256(resolved.encode() + b"\0" + raw).hexdigest()[:24]
                reports[key] = Report(
                    key, meta.get("name", file.stem), resolved, timestamp(meta.get("finished_at")),
                    tuple(results),
                    actor(meta["runner_name"], meta.get("runner_email", "")) if meta.get("runner_name") else None,
                )
            except (OSError, TypeError, ValueError, AttributeError, KeyError, ElementTree.ParseError) as exc:
                raise ValueError(f"{file}: {exc}") from exc
    return list(reports.values())


def test_source(result: Result, paths: set[str]) -> str:
    explicit = result.source.replace("\\", "/").removeprefix("./")
    if explicit:
        return explicit
    parts = result.name.split("::", 1)[0].split(".")
    while parts:
        module = "/".join(parts) + ".py"
        matches = [path for path in paths if path == module or path.endswith(f"/{module}")]
        if matches:
            return matches[0] if len(matches) == 1 else ""
        parts.pop()
    return ""


def coverage(repo: Path, sha: str, result: Result, paths: set[str]) -> dict[str, str]:
    if result.covers:
        explicit = {path.replace("\\", "/").removeprefix("./") for path in result.covers}
        if unknown := explicit - paths:
            raise ValueError(f"Coverage for {result.name} names paths absent at {sha[:8]}: {sorted(unknown)}")
        return dict.fromkeys(sorted(explicit), "reported")

    source = test_source(result, paths)
    imports = set()
    if source in paths and source.endswith(".py"):
        try:
            tree = ast.parse(git(repo, "show", f"{sha}:{source}"))
        except (SyntaxError, ValueError):
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    imports.add(node.module)
                    imports.update(f"{node.module}.{alias.name}" for alias in node.names)

    stem = PurePosixPath(source).stem if source else result.name.split("::")[-1]
    module_name = re.sub(r"^test_|_test$|\.test$|\.spec$", "", stem)
    module_paths = {
        candidate.replace(".", "/") + suffix
        for candidate in imports for suffix in (".py", "/__init__.py")
    }
    outputs = {}
    for path in sorted(paths):
        parts = PurePosixPath(path).parts
        if path == source or any(part.lower() in {"test", "tests", "__tests__"} for part in parts):
            continue
        if path.endswith(".py") and any(path == item or path.endswith("/" + item) for item in module_paths):
            outputs[path] = "import"
        elif module_name != stem and PurePosixPath(path).stem == module_name:
            outputs[path] = "name"
    return outputs
