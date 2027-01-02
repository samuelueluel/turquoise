"""Regression checks for the manual-only Gufo wrapper; never invoke real Podman."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

WRAPPER = Path(os.environ.get("GUFO_TEST_WRAPPER", str(Path.home() / ".local/bin/gufo")))

FAKE_PODMAN = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps(args) + "\n")
state = os.environ.get("FAKE_STATE", "")
if args[0] == "inspect":
    if args[-1] != "gufo" or not state:
        sys.exit(1)
    fmt = args[args.index("--format") + 1]
    print(state if ".State.Status" in fmt else "qwen4" if "variant" in fmt
          else os.environ.get("FAKE_CONTEXT", "400000") if "context" in fmt else "dflash2")
elif args[:2] != ["image", "exists"] and args[0] not in ("run", "stop", "rm", "logs"):
    sys.exit("unexpected podman command: " + repr(args))
'''


class ManualLifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name, text in (("podman", FAKE_PODMAN), ("curl", '#!/bin/sh\necho \'{"status":"ready"}\'\n'),
                           ("awk", "#!/bin/sh\necho 125829120\n")):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        self.log = root / "calls.jsonl"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("BASH_FUNC_", "GUFO_"))}
        self.env.update(PATH=f"{bin_dir}:{os.environ['PATH']}", FAKE_LOG=str(self.log),
                        GUFO_HOME=str(root / "gufo"), GUFO_EVICT_LEMONADE="0")

    def calls(self, *args, state="", ok=True):
        self.log.unlink(missing_ok=True)
        self.env["FAKE_STATE"] = state
        result = subprocess.run(["bash", str(WRAPPER), *args], env=self.env, input="",
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_start_is_manual_only_loopback_and_read_only(self):
        for variant, drafter in (("qwen4", "dflash2"), ("qwen4-q8", "dflash2"), ("nemo", "mtp")):
            with self.subTest(variant=variant):
                (run,) = [c for c in self.calls("start", variant) if c[0] == "run"]
                self.assertIn("--restart=no", run)
                self.assertIn("127.0.0.1:8732:8080", run)
                self.assertIn("--no-download", run)
                self.assertEqual(run[run.index("--speculative") + 1], drafter)
                mounts = [run[i + 1] for i, a in enumerate(run) if a == "--volume"]
                self.assertTrue(mounts and all(m.endswith(":ro") for m in mounts))

    def test_same_model_is_reused(self):
        calls = self.calls("ensure", "qwen4-35b-a3b", state="running")
        self.assertFalse(any(c[0] in ("run", "stop", "rm") for c in calls))

    def test_server_with_another_context_is_replaced(self):
        self.env["FAKE_CONTEXT"] = "262144"
        verbs = [c[0] for c in self.calls("ensure", "qwen4", state="running")]
        self.assertEqual([v for v in verbs if v in ("stop", "rm", "run")], ["stop", "rm", "run"])

    def test_context_matches_pi(self):
        pi = json.loads((Path.home() / ".pi/agent/models.json").read_text())
        windows = {m["id"]: m["contextWindow"] for m in pi["providers"]["gufo"]["models"]}
        for variant, model in (("nemo", "nemochonk-nano"), ("qwen4", "qwen4-35b-a3b"),
                               ("qwen4-q8", "qwen4-35b-a3b-q8")):
            with self.subTest(variant=variant):
                (run,) = [c for c in self.calls("start", variant) if c[0] == "run"]
                self.assertEqual(int(run[run.index("--context") + 1]), windows[model])

    def test_other_model_replaces_running_one(self):
        verbs = [c[0] for c in self.calls("start", "nemo", state="running") if c[0] != "inspect"]
        self.assertEqual([v for v in verbs if v in ("stop", "rm", "run")], ["stop", "rm", "run"])

    def test_bad_requests_leave_running_server_alone(self):
        for args in (("start", "nemo", "dflash2"), ("start", "nosuch"), ("start", "flash")):
            with self.subTest(args=args):  # flash fails because its files are missing here
                calls = self.calls(*args, state="running", ok=False)
                self.assertFalse(any(c[0] in ("run", "stop", "rm") for c in calls))

    def test_status_and_stop_never_start(self):
        for command in ("status", "stop"):
            with self.subTest(command=command):
                self.assertFalse(any(c[0] == "run" for c in self.calls(command, state="running")))


if __name__ == "__main__":
    unittest.main()
