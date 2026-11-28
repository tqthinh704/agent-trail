"""Generate the sample Git history and capture test outcomes at selected commits."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from textwrap import dedent
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 4, 6, 9, tzinfo=timezone.utc)
HUMAN = ("Maya Chen", "maya@example.test")
CLAUDE = ("Claude", "claude@anthropic.com")
COPILOT = ("GitHub Copilot", "copilot@example.test")
POLICY = ("tests.test_policy.PolicyTests.test_checkout_policy", "tests/test_policy.py")
BILLING = ("tests.test_billing.BillingTests.test_total", "tests/test_billing.py")
NOTIFY = ("tests.test_notify.NotifyTests.test_receipt_topic", "tests/test_notify.py")


class Demo:
    def __init__(self, path: Path):
        self.path = path
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("GIT_") and key != "PYTHONPATH"
        }
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, PYTHONDONTWRITEBYTECODE="1")
        self.tick = 0

    def git(self, *args, person=HUMAN):
        date = (START + timedelta(minutes=self.tick)).isoformat()
        process = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false",
             "-c", "init.defaultObjectFormat=sha1", *args],
            cwd=self.path, capture_output=True, check=True,
            env={
                **self.env, "GIT_AUTHOR_NAME": person[0], "GIT_AUTHOR_EMAIL": person[1],
                "GIT_COMMITTER_NAME": HUMAN[0], "GIT_COMMITTER_EMAIL": HUMAN[1],
                "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date,
            },
        )
        return process.stdout.decode().strip()

    def write(self, path, content):
        destination = self.path / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(dedent(content).lstrip("\n"), encoding="utf-8", newline="\n")

    def commit(self, subject, person=HUMAN, body=""):
        self.tick += 10
        self.git("add", "-A")
        self.git("commit", "-m", subject, "-m", body, person=person)

    def report(self, label, *cases, use_json=False, runner=HUMAN):
        sha = self.git("rev-parse", "HEAD")
        finished = (START + timedelta(minutes=self.tick + 1)).isoformat()
        outcomes = []
        for identifier, path in cases:
            process = subprocess.run(
                [sys.executable, "-m", "unittest", identifier], cwd=self.path,
                capture_output=True, text=True, env=self.env,
            )
            message = next((line for line in process.stderr.splitlines() if "AssertionError" in line), "")
            if process.returncode and not message:
                raise RuntimeError(process.stderr)
            classname, name = identifier.rsplit(".", 1)
            outcomes.append((classname, name, path, message))
        if use_json:
            output = {
                "name": label, "commit": sha, "finished_at": finished,
                "runner_name": runner[0], "runner_email": runner[1],
                "tests": [
                    {
                        "name": f"{classname}::{name}", "file": path,
                        "status": "failed" if message else "passed", "message": message,
                    }
                    for classname, name, path, message in outcomes
                ],
            }
            content = json.dumps(output, indent=2) + "\n"
            extension = "json"
        else:
            suite = ElementTree.Element("testsuite", name=label, tests=str(len(outcomes)))
            props = ElementTree.SubElement(suite, "properties")
            ElementTree.SubElement(props, "property", name="commit", value=sha)
            ElementTree.SubElement(props, "property", name="finished_at", value=finished)
            ElementTree.SubElement(props, "property", name="runner_name", value=runner[0])
            ElementTree.SubElement(props, "property", name="runner_email", value=runner[1])
            for classname, name, path, message in outcomes:
                case = ElementTree.SubElement(suite, "testcase", classname=classname, name=name, file=path)
                if message:
                    ElementTree.SubElement(case, "failure", message=message)
            ElementTree.indent(suite)
            content = ElementTree.tostring(suite, encoding="unicode") + "\n"
            extension = "xml"
        self.write(f".agent-trail/reports/{label}.{extension}", content)

    def build(self):
        self.git("init", "-b", "main", "--template=")
        self.write(".gitignore", ".agent-trail/\n__pycache__/\n")
        self.write("checkout/__init__.py", "")
        self.write("tests/__init__.py", "")
        self.write("checkout/policy.py", "def can_checkout(account):\n    return bool(account)\n")
        self.write("checkout/cart.py", "def ready(account):\n    return bool(account)\n")
        self.write("tests/test_policy.py", """
            from unittest import TestCase
            from checkout.cart import ready
            from checkout.policy import can_checkout

            class PolicyTests(TestCase):
                def test_checkout_policy(self):
                    self.assertTrue(ready("active"))
                    self.assertFalse(ready("locked"))
                    self.assertFalse(can_checkout("locked"))
        """)
        self.commit("[TRAIL-100] Seed checkout service")
        self.write("checkout/billing.py", "def total(subtotal):\n    return subtotal\n")
        self.write("tests/test_billing.py", """
            from unittest import TestCase
            from checkout.billing import total

            class BillingTests(TestCase):
                def test_total(self):
                    self.assertEqual(total(10), 10)
        """)
        self.commit("[TRAIL-100] Seed billing")
        self.write("checkout/notify.py", "def receipt_topic():\n    return 'receipt'\n")
        self.write("tests/test_notify.py", """
            from unittest import TestCase
            from checkout.notify import receipt_topic

            class NotifyTests(TestCase):
                def test_receipt_topic(self):
                    self.assertEqual(receipt_topic(), "receipt")
        """)
        self.commit("[TRAIL-100] Seed receipts")
        self.git("checkout", "-b", "policy")
        self.write("checkout/policy.py", "def can_checkout(account):\n    return account != 'locked'\n")
        self.write("checkout/cart.py", "def ready(account):\n    return bool(account)\n\n# Policy gate follows.\n")
        self.commit("[TRAIL-201] Add account policy gate", body="Author worker: codex (gpt-6.2-sol)")
        self.report("01-policy-failed", POLICY)
        self.write("checkout/cart.py", "from checkout.policy import can_checkout\n\ndef ready(account):\n    return can_checkout(account)\n")
        self.commit("[TRAIL-201] Wire cart to the policy gate", CLAUDE)
        self.report("02-policy-passed", POLICY, runner=CLAUDE)

        self.git("checkout", "main")
        self.write("checkout/notify.py", "def receipt_topic():\n    return 'receipt.v2'\n")
        self.commit("[TRAIL-303] Route receipts to the new topic", COPILOT)
        self.report("03-receipt-failed", NOTIFY, use_json=True, runner=COPILOT)
        self.write("checkout/billing.py", "def total(subtotal):\n    return 0\n")
        self.commit(
            "[TRAIL-404] Experiment with deferred billing",
            body="Co-Authored-By: GitHub Copilot <copilot@example.test>",
        )
        self.tick += 10
        self.git("revert", "--no-edit", "HEAD")
        self.report("04-billing-restored", BILLING, use_json=True)
        self.tick += 10
        self.git("merge", "--no-ff", "policy", "-m", "[TRAIL-201] Merge checkout policy")
        self.report("05-merge-smoke", POLICY, BILLING)
        self.write("checkout/audit.py", 'def event(account):\n    return {"account": account, "event": "checkout"}\n')
        self.commit("[TRAIL-201] Add checkout audit event", body="Author worker: codex (gpt-6.2-sol)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, nargs="?", default=ROOT / "demo" / "sample-repo")
    args = parser.parse_args()
    if args.destination.exists() and any(args.destination.iterdir()):
        parser.error("Destination must be empty. Choose another directory to regenerate the demo.")
    args.destination.mkdir(parents=True, exist_ok=True)
    Demo(args.destination.resolve()).build()
    print(f"Demo Git repo created at {args.destination}")


if __name__ == "__main__":
    main()
