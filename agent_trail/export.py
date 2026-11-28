"""Export graph entities, relationships, and query results for the static viewer."""

import json
from pathlib import Path

from .queries import query_arguments, run_query


QUESTIONS = (
    ("unverified", "Unverified changes", None),
    ("blast-radius", "Blast radius", "file"),
    ("who-to-ask", "Who to ask", "file"),
    ("handoff", "Handoff brief", "task"),
    ("trust", "Agent trust", None),
)


def export(db, output: Path, *, file: str | None, task: str | None, demo: bool):
    nodes = []
    ids = {}
    for row in db.execute("MATCH (n) RETURN n").fetchall():
        node = row.to_dict()["n"]
        props = node["properties"]
        kind = next(label for label in node["labels"] if label != "Actor")
        key = props["key"]
        node_id = f"{kind}:{key}"
        ids[node["element_id"]] = node_id
        nodes.append({"id": node_id, "key": key, "kind": kind, "props": props})
    edges = []
    for row in db.execute("MATCH ()-[r]->() RETURN r").fetchall():
        rel = row.to_dict()["r"]
        edges.append({
            "source": ids[rel["start_node_element_id"]], "target": ids[rel["end_node_element_id"]],
            "kind": rel["type"], "props": rel["properties"],
        })
    nodes.sort(key=lambda node: node["id"])
    edges.sort(key=lambda edge: (edge["source"], edge["kind"], edge["target"]))

    questions = []
    defaults = {}
    for scope, requested, sample in (("file", file, "checkout/cart.py"), ("task", task, "TRAIL-303")):
        options = [node["key"] for node in nodes if node["kind"].lower() == scope]
        if requested:
            name = "who-to-ask" if scope == "file" else "handoff"
            defaults[scope] = query_arguments(name, **{scope: requested})["parameters"][scope]
        else:
            defaults[scope] = sample if demo and sample in options else next(iter(options), None)
    for name, title, scope in QUESTIONS:
        if scope is None:
            keys = [""]
        elif demo:
            keys = [node["key"] for node in nodes if node["kind"].lower() == scope]
            if defaults[scope] and defaults[scope] not in keys:
                keys.append(defaults[scope])
        else:
            keys = [defaults[scope]] if defaults[scope] else []
        examples = {}
        for key in keys:
            args = query_arguments(name, **({scope: key} if scope else {}))
            rows = run_query(db, args)
            examples[key] = {
                **args, "answer": (rows[0] if rows else None) if name == "handoff" else rows,
            }
        questions.append({"id": name, "title": title, "scope": scope, "examples": examples})
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({
        "version": 1, "demo": demo, "nodes": nodes, "edges": edges,
        "defaults": defaults, "questions": questions,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return len(nodes), len(edges)
