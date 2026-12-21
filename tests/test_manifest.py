"""Unit tests for core.manifest Schema v1 validation and lexical path safety."""

from __future__ import annotations

import copy
import unittest

from arch_harness.core.manifest import (
    parse_manifest,
    protected_path_matches,
    validate_protected_path_pattern,
    validate_relative_path,
    validate_unit_root,
)


def valid_single() -> dict:
    return {
        "schemaVersion": 1,
        "repoShape": "single",
        "blueprint": "contract-core",
        "languages": ["py"],
        "unitRoots": ["."],
        "protectedPaths": ["CONSTRAINTS.md"],
        "units": [{"path": ".", "capabilities": ["python-cli"], "ruleKey": "app"}],
        "gates": {
            "test": {"status": "enabled", "command": ["python3", "-m", "unittest"]},
            "perf": {"status": "deferred", "enableAtModule": "m2"},
        },
        "exemptions": [],
    }


def valid_workspace() -> dict:
    return {
        "schemaVersion": 1,
        "repoShape": "workspace",
        "blueprint": "slgh",
        "languages": ["ts", "php"],
        "unitRoots": ["packages/*", "apps/*"],
        "protectedPaths": ["CONSTRAINTS.md"],
        "units": [
            {"path": "packages/utils", "capabilities": ["pure-ts"], "ruleKey": "utils"},
            {"path": "apps/api", "capabilities": ["php-cli"], "ruleKey": "api"},
        ],
        "gates": {
            "lint": {"status": "enabled", "command": "echo ok"},
        },
        "exemptions": [
            {
                "id": "EX-001",
                "rule": "max-lines",
                "path": "apps/api/legacy.php",
                "targetMax": 300,
                "expires": "2027-06-01",
                "reason": "Scheduled split",
            }
        ],
    }


class ManifestTests(unittest.TestCase):
    def test_valid_single_and_workspace(self) -> None:
        manifest, errors = parse_manifest(valid_single())
        self.assertEqual(errors, [])
        self.assertIsNotNone(manifest)
        assert manifest is not None
        self.assertEqual(manifest.repo_shape, "single")
        self.assertEqual(manifest.gates["test"].command, ("python3", "-m", "unittest"))

        ws, ws_errors = parse_manifest(valid_workspace())
        self.assertEqual(ws_errors, [])
        self.assertIsNotNone(ws)
        assert ws is not None
        self.assertEqual(ws.gates["lint"].command, "echo ok")

    def test_accepts_go_language(self) -> None:
        data = valid_single()
        data["languages"] = ["go"]
        data["units"][0]["capabilities"] = ["go-core"]
        manifest, errors = parse_manifest(data)
        self.assertEqual(errors, [])
        self.assertIsNotNone(manifest)
        assert manifest is not None
        self.assertEqual(manifest.languages, ("go",))

    def test_rejects_missing_required_and_unknown_key(self) -> None:
        data = valid_single()
        del data["languages"]
        data["extraField"] = True
        manifest, errors = parse_manifest(data)
        self.assertIsNone(manifest)
        codes = {err.code for err in errors}
        self.assertIn("PROTO_MANIFEST_INVALID", codes)
        self.assertTrue(any("extraField" in err.message for err in errors))
        self.assertTrue(any("languages" in err.message for err in errors))

    def test_schema_version_strict_int(self) -> None:
        for bad_version, expected_code in [(2, "PROTO_SCHEMA_UNSUPPORTED"), (True, "PROTO_MANIFEST_INVALID")]:
            data = valid_single()
            data["schemaVersion"] = bad_version
            manifest, errors = parse_manifest(data)
            self.assertIsNone(manifest)
            self.assertEqual(errors[0].code, expected_code)

    def test_unknown_blueprint_code(self) -> None:
        data = valid_single()
        data["blueprint"] = "frame-loop"
        manifest, errors = parse_manifest(data)
        self.assertIsNone(manifest)
        self.assertEqual([err.code for err in errors], ["PROTO_BLUEPRINT_UNKNOWN"])

    def test_rejects_duplicate_paths_rule_keys_and_exemption_ids(self) -> None:
        data = valid_workspace()
        data["units"].append({"path": "packages/utils", "capabilities": ["pure-ts"], "ruleKey": "utils"})
        data["exemptions"].append(copy.deepcopy(data["exemptions"][0]))
        manifest, errors = parse_manifest(data)
        self.assertIsNone(manifest)
        msgs = " | ".join(err.message for err in errors)
        self.assertIn("Duplicate unit path", msgs)
        self.assertIn("Duplicate ruleKey", msgs)
        self.assertIn("Duplicate exemption id", msgs)

    def test_rejects_path_traversal_and_absolute_paths(self) -> None:
        for bad in ["../secret", "/etc/passwd", "a//b", "a/./b", "a/b/", "a\\b", "C:/foo", ""]:
            clean, err = validate_relative_path(bad, allow_dot=False)
            self.assertIsNone(clean, msg=bad)
            self.assertIsNotNone(err, msg=bad)

    def test_rejects_unsafe_unit_roots_and_single_mismatch(self) -> None:
        for bad_root in ["packages/**", "packages/*/src", "packages/a?b", "../x/*", "/abs/*"]:
            clean, err = validate_unit_root(bad_root)
            self.assertIsNone(clean, msg=bad_root)
            self.assertIsNotNone(err, msg=bad_root)

        data = valid_single()
        data["unitRoots"] = ["packages/*"]
        manifest, errors = parse_manifest(data)
        self.assertIsNone(manifest)
        self.assertTrue(any("unitRoots" in err.message for err in errors))

    def test_enabled_gate_without_command_is_protocol_error(self) -> None:
        data = valid_single()
        data["gates"]["missing_cmd"] = {"status": "enabled"}
        manifest, errors = parse_manifest(data)
        self.assertIsNone(manifest)
        self.assertEqual([err.code for err in errors], ["PROTO_MANIFEST_INVALID"])

    def test_unknown_exemption_rule_passes_schema_for_structure_fail_closed(self) -> None:
        data = valid_workspace()
        data["exemptions"].append(
            {
                "id": "EX-999",
                "rule": "custom-complexity",
                "path": "apps/api/legacy.php",
                "expires": "2027-06-01",
                "reason": "Future rule",
            }
        )
        manifest, errors = parse_manifest(data)
        self.assertEqual(errors, [])
        self.assertIsNotNone(manifest)

    def test_rejects_unhashable_enum_values(self) -> None:
        data = valid_single()
        data["repoShape"] = ["single"]
        data["gates"]["test"]["status"] = {"bad": True}
        manifest, errors = parse_manifest(data)
        self.assertIsNone(manifest)
        self.assertEqual([err.code for err in errors], ["PROTO_MANIFEST_INVALID", "PROTO_MANIFEST_INVALID"])

    def test_bool_target_max_and_invalid_date_rejected(self) -> None:
        data = valid_workspace()
        data["exemptions"][0]["targetMax"] = True
        data["exemptions"][0]["expires"] = "2027-02-30"
        manifest, errors = parse_manifest(data)
        self.assertIsNone(manifest)
        msgs = " | ".join(err.message for err in errors)
        self.assertIn("targetMax", msgs)
        self.assertIn("expires", msgs)

    def test_gate_stage_defaults_and_validation(self) -> None:
        data = valid_single()
        data["gates"]["integration"] = {
            "status": "enabled",
            "stage": "milestone",
            "command": ["echo", "ms"],
        }
        data["gates"]["e2e"] = {
            "status": "deferred",
            "stage": "final",
        }
        manifest, errors = parse_manifest(data)
        self.assertEqual(errors, [])
        assert manifest is not None
        self.assertEqual(manifest.gates["test"].stage, "module")
        self.assertEqual(manifest.gates["integration"].stage, "milestone")
        self.assertEqual(manifest.gates["e2e"].stage, "final")

        bad = valid_single()
        bad["gates"]["test"]["stage"] = "weekly"
        bad_manifest, bad_errors = parse_manifest(bad)
        self.assertIsNone(bad_manifest)
        self.assertEqual([e.code for e in bad_errors], ["PROTO_MANIFEST_INVALID"])
        self.assertIn("stage", bad_errors[0].message)


    def test_protected_path_patterns_valid_and_invalid(self) -> None:
        for good in ["CONSTRAINTS.md", ".github/workflows/", "scripts/check-*.mjs", "check-*.sh", "a/b-*-c.py"]:
            clean, err = validate_protected_path_pattern(good)
            self.assertEqual(clean, good, msg=good)
            self.assertIsNone(err, msg=good)

        for bad in ["", "../x", "/abs/", "a//b", "a/*/b", "scripts/**", "scripts/a?b.mjs", "*", "scripts/*", "a/[bc].py", "a/{x,y}.py", "a\\b/"]:
            clean, err = validate_protected_path_pattern(bad)
            self.assertIsNone(clean, msg=bad)
            self.assertIsNotNone(err, msg=bad)

        self.assertTrue(protected_path_matches(".github/workflows/ci.yml", ".github/workflows/"))
        self.assertTrue(protected_path_matches(".github/workflows/sub/a.yml", ".github/workflows/"))
        self.assertFalse(protected_path_matches(".github/dependabot.yml", ".github/workflows/"))
        self.assertTrue(protected_path_matches("scripts/check-floor.mjs", "scripts/check-*.mjs"))
        self.assertFalse(protected_path_matches("scripts/sub/check-floor.mjs", "scripts/check-*.mjs"))
        self.assertFalse(protected_path_matches("scripts/helper.mjs", "scripts/check-*.mjs"))
        self.assertFalse(protected_path_matches("CONSTRAINTS.md.bak", "CONSTRAINTS.md"))


if __name__ == "__main__":
    unittest.main()
