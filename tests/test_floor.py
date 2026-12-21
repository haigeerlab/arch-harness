"""Unit tests for core.floor_rules: 6 languages, secret masking, Tier-A and manifest field guards."""

from __future__ import annotations

import copy
import unittest

from arch_harness.core.floor_rules import (
    AddedLine,
    DiffData,
    evaluate_floor,
    evaluate_manifest_change,
    redact_text_secrets,
)
from arch_harness.core.manifest import MANIFEST_REL_PATH, parse_manifest


def _base_manifest_dict() -> dict:
    return {
        "schemaVersion": 1,
        "repoShape": "workspace",
        "blueprint": "slgh",
        "languages": ["ts", "js", "py", "php", "rs", "cs", "gd"],
        "unitRoots": ["packages/*"],
        "protectedPaths": ["CONSTRAINTS.md"],
        "units": [{"path": "packages/a", "capabilities": ["pure-ts"], "ruleKey": "a"}],
        "gates": {
            "lint": {"status": "enabled", "command": ["echo", "ok"]},
            "e2e": {"status": "deferred", "enableAtModule": "m2"},
        },
        "exemptions": [
            {
                "id": "EX-001",
                "rule": "max-lines",
                "path": "packages/a/old.ts",
                "targetMax": 200,
                "expires": "2027-01-10",
                "reason": "Legacy file",
            }
        ],
    }


def _make_manifest():
    manifest, errors = parse_manifest(_base_manifest_dict())
    assert manifest is not None and not errors
    return manifest


class FloorRulesTests(unittest.TestCase):
    def test_six_language_suppressions_detected(self) -> None:
        manifest = _make_manifest()
        # Concatenate tokens so this test file itself does not trigger self-dogfooding floor checks.
        py_sup = "val = 1  # " + "no" + "qa"
        py_type = "x = 1  # " + "type: " + "ignore"
        ts_sup = "// " + "@ts-" + "ignore"
        php_sup = "// " + "@phpstan-" + "ignore-next-line"
        rs_sup = "#[" + "allow(" + "dead_code)]"
        cs_sup = "#pragma " + "warning " + "disable CS0168"
        gd_sup = "@warning_" + "ignore(" + '"unused_signal")'

        diff = DiffData(
            touched_paths=("a.ts", "b.py", "c.php", "d.rs", "e.cs", "f.gd"),
            added_lines=(
                AddedLine("a.ts", 1, ts_sup),
                AddedLine("b.py", 2, py_sup),
                AddedLine("b.py", 3, py_type),
                AddedLine("c.php", 4, php_sup),
                AddedLine("d.rs", 5, rs_sup),
                AddedLine("e.cs", 6, cs_sup),
                AddedLine("f.gd", 7, gd_sup),
            ),
        )
        findings = evaluate_floor(manifest, diff)
        files = [f.file for f in findings if f.code == "FLR_SUPPRESSION_ADDED"]
        self.assertEqual(files, ["a.ts", "b.py", "b.py", "c.php", "d.rs", "e.cs", "f.gd"])

    def test_go_nolint_suppression_detected_without_false_positive(self) -> None:
        manifest = _make_manifest()
        go_line = "val := 1 // " + "no" + "lint"
        go_rule = "val := 2 // " + "no" + "lint:errcheck"
        go_block = "/* " + "no" + "lint */"
        go_clean = "// lint check ok, do not disable"
        diff = DiffData(
            touched_paths=("main.go",),
            added_lines=(
                AddedLine("main.go", 1, go_line),
                AddedLine("main.go", 2, go_rule),
                AddedLine("main.go", 3, go_block),
                AddedLine("main.go", 4, go_clean),
            ),
        )
        findings = evaluate_floor(manifest, diff)
        sup = [f for f in findings if f.code == "FLR_SUPPRESSION_ADDED"]
        self.assertEqual([(f.file, f.line) for f in sup], [("main.go", 1), ("main.go", 2), ("main.go", 3)])

    def test_secret_detection_masks_plaintext(self) -> None:
        manifest = _make_manifest()
        fake_aws = "AKIA" + "1234567890ABCDEF"
        fake_token = "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWxYz1234"
        diff = DiffData(
            touched_paths=("config.py",),
            added_lines=(
                AddedLine("config.py", 10, f'AWS_ID = "{fake_aws}"'),
                AddedLine("config.py", 11, f'TOKEN = "{fake_token}"'),
                AddedLine("config.py", 12, 'api_key = "your_placeholder_example_key"'),
            ),
        )
        findings = evaluate_floor(manifest, diff)
        secrets = [f for f in findings if f.code == "FLR_SECRET_SUSPECT"]
        self.assertEqual(len(secrets), 2)
        for item in secrets:
            self.assertNotIn(fake_aws, item.message)
            self.assertNotIn(fake_token, item.message)
            self.assertIn("***", item.message)

    def test_protected_path_blocked(self) -> None:
        manifest = _make_manifest()
        diff = DiffData(touched_paths=("CONSTRAINTS.md",), added_lines=())
        findings = evaluate_floor(manifest, diff)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].code, "FLR_PROTECTED_PATH_TOUCHED")
        self.assertEqual(findings[0].tier, "A")
        self.assertEqual(findings[0].action, "STOP_AND_ASK_HUMAN")

    def test_new_protected_path_allowed_but_secrets_still_blocked(self) -> None:
        manifest = _make_manifest()
        clean_diff = DiffData(
            touched_paths=("CONSTRAINTS.md",),
            added_lines=(AddedLine("CONSTRAINTS.md", 1, "# CONSTRAINTS\n"),),
            created_paths=("CONSTRAINTS.md",),
        )
        self.assertEqual(evaluate_floor(manifest, clean_diff), [])

        fake_aws = "AKIA" + "1234567890ABCDEF"
        secret_diff = DiffData(
            touched_paths=("CONSTRAINTS.md",),
            added_lines=(AddedLine("CONSTRAINTS.md", 2, f'AWS_KEY = "{fake_aws}"'),),
            created_paths=("CONSTRAINTS.md",),
        )
        findings = evaluate_floor(manifest, secret_diff)
        self.assertEqual([f.code for f in findings], ["FLR_SECRET_SUSPECT"])
        self.assertNotIn(fake_aws, findings[0].message)

    def test_protected_path_rename_or_delete_not_treated_as_created(self) -> None:
        manifest = _make_manifest()
        rename_diff = DiffData(
            touched_paths=("notes.md", "CONSTRAINTS.md"),
            added_lines=(),
            created_paths=(),
        )
        findings = evaluate_floor(manifest, rename_diff)
        self.assertEqual([f.code for f in findings], ["FLR_PROTECTED_PATH_TOUCHED"])
        self.assertEqual(findings[0].action, "STOP_AND_ASK_HUMAN")

    def test_manifest_field_level_tier_b_allowed(self) -> None:
        base = _base_manifest_dict()
        curr = copy.deepcopy(base)
        curr["units"].append({"path": "packages/b", "capabilities": ["pure-ts"], "ruleKey": "b"})
        curr["gates"]["e2e"] = {"status": "enabled", "command": ["echo", "e2e"]}
        curr["gates"]["new_gate"] = {"status": "deferred"}
        curr["exemptions"] = []  # Removing stale exemption is Tier B
        self.assertEqual(evaluate_manifest_change(base, curr), [])

    def test_manifest_field_level_tier_a_blocked(self) -> None:
        base = _base_manifest_dict()
        cases = []

        c1 = copy.deepcopy(base)
        c1["schemaVersion"] = 2
        cases.append(("schemaVersion", c1))

        c2 = copy.deepcopy(base)
        c2["protectedPaths"] = []
        cases.append(("protectedPaths", c2))

        c3 = copy.deepcopy(base)
        del c3["gates"]["lint"]
        cases.append(("deleted gate", c3))

        c4 = copy.deepcopy(base)
        c4["gates"]["lint"] = {"status": "deferred"}
        cases.append(("downgraded gate", c4))

        c5 = copy.deepcopy(base)
        c5["exemptions"].append(
            {
                "id": "EX-002",
                "rule": "max-lines",
                "path": "packages/a/new.ts",
                "targetMax": 500,
                "expires": "2027-02-01",
                "reason": "Too big",
            }
        )
        cases.append(("new exemption", c5))

        c6 = copy.deepcopy(base)
        c6["exemptions"][0]["expires"] = "2027-02-01"
        cases.append(("extended expires", c6))

        c7 = copy.deepcopy(base)
        c7["exemptions"][0]["targetMax"] = 250
        cases.append(("widened targetMax", c7))

        c8 = copy.deepcopy(base)
        c8["gates"]["lint"]["command"] = ["echo", "weakened"]
        cases.append(("modified enabled gate command", c8))

        c9 = copy.deepcopy(base)
        c9["gates"]["lint"]["stage"] = "milestone"
        cases.append(("widened implicit module gate to milestone", c9))

        c10 = copy.deepcopy(base)
        c10["gates"]["e2e"] = {"status": "enabled", "stage": "final", "command": ["echo", "e2e"]}
        cases.append(("widened deferred gate stage during promotion", c10))

        c11 = copy.deepcopy(base)
        c11["gates"]["lint"]["stage"] = "invalid-stage"
        cases.append(("invalid gate stage", c11))

        for label, curr in cases:
            with self.subTest(label=label):
                findings = evaluate_manifest_change(base, curr)
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0].file, MANIFEST_REL_PATH)
                self.assertEqual(findings[0].action, "STOP_AND_ASK_HUMAN")

    def test_manifest_gate_stage_tightening_allowed(self) -> None:
        base = _base_manifest_dict()
        base["gates"]["e2e"]["stage"] = "final"
        curr = copy.deepcopy(base)
        curr["gates"]["e2e"] = {"status": "enabled", "stage": "milestone", "command": ["echo", "e2e"]}
        self.assertEqual(evaluate_manifest_change(base, curr), [])

        curr2 = copy.deepcopy(base)
        curr2["gates"]["e2e"] = {"status": "enabled", "stage": "module", "command": ["echo", "e2e"]}
        self.assertEqual(evaluate_manifest_change(base, curr2), [])

    def test_heuristics_are_warn_only_and_clean_code_zero_findings(self) -> None:
        manifest = _make_manifest()
        warn_todo = "// " + "TO" + "DO: revisit later"
        warn_catch = "try { run(); } " + "catch (e) {}"
        diff = DiffData(
            touched_paths=("app.ts",),
            added_lines=(
                AddedLine("app.ts", 1, "const total = a + b;"),
                AddedLine("app.ts", 2, warn_todo),
                AddedLine("app.ts", 3, warn_catch),
            ),
        )
        findings = evaluate_floor(manifest, diff)
        self.assertEqual({f.code for f in findings}, {"FLR_TODO_ADDED", "FLR_EMPTY_BLOCK_SUSPECT"})
        self.assertTrue(all(f.severity == "warn" for f in findings))

    def test_empty_block_heuristic_skips_markdown_docs(self) -> None:
        manifest = _make_manifest()
        doc_sample = "Avoid empty `" + "catch" + " {}` in handlers."
        py_sample = "except " + "ValueError: " + "pass"
        diff = DiffData(
            touched_paths=("docs/RULES.md", "docs/notes.txt", "handler.py"),
            added_lines=(
                AddedLine("docs/RULES.md", 1, doc_sample),
                AddedLine("docs/notes.txt", 1, doc_sample),
                AddedLine("handler.py", 1, py_sample),
            ),
        )
        findings = evaluate_floor(manifest, diff)
        self.assertEqual([(f.code, f.file) for f in findings], [("FLR_EMPTY_BLOCK_SUSPECT", "handler.py")])


    def test_protected_dir_prefix_and_glob_block_new_and_modified_files(self) -> None:
        raw = _base_manifest_dict()
        raw["protectedPaths"] = ["CONSTRAINTS.md", ".github/workflows/", "scripts/check-*.mjs"]
        manifest, errors = parse_manifest(raw)
        self.assertEqual(errors, [])
        assert manifest is not None

        diff = DiffData(
            touched_paths=(
                ".github/workflows/new.yml",
                "scripts/check-evil.mjs",
                "scripts/sub/check-ok.mjs",
                "scripts/helper.mjs",
            ),
            added_lines=(),
            created_paths=(".github/workflows/new.yml", "scripts/check-evil.mjs"),
        )
        findings = evaluate_floor(manifest, diff)
        blocked = [f.file for f in findings if f.code == "FLR_PROTECTED_PATH_TOUCHED"]
        self.assertEqual(blocked, [".github/workflows/new.yml", "scripts/check-evil.mjs"])

    def test_redact_text_secrets_masks_tokens_and_preserves_placeholders(self) -> None:
        fake_gh = "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWxYz1234"
        fake_sk = "sk-" + "1234567890abcdefghijklmnop"
        pem_hdr = "-----BEGIN " + "RSA PRIVATE KEY-----"
        pem_body = "MIIEpAIBAAKCAQEA" + "testbodyline123456"
        pem_end = "-----END " + "RSA PRIVATE KEY-----"
        text = (
            f"token={fake_gh}\n"
            f"openai={fake_sk}\n"
            'api_key = "your_placeholder_example_key"\n'
            f"{pem_hdr}\n{pem_body}\n{pem_end}\n"
            f"{pem_hdr}\n{pem_body}_unterminated\n"
        )
        redacted = redact_text_secrets(text)
        self.assertNotIn(fake_gh, redacted)
        self.assertNotIn(fake_sk, redacted)
        self.assertNotIn(pem_body, redacted)
        self.assertIn("[REDACTED PRIVATE KEY]", redacted)
        self.assertIn("***", redacted)
        self.assertIn("your_placeholder_example_key", redacted)


if __name__ == "__main__":
    unittest.main()
