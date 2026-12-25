"""The dependency audit's verdict (.github/code-health/dependency_audit.py).

pip-audit fails on any advisory. The verdict script lets one through only by
name, only while no release fixes it, and only while the code does not use
what it is about; these pin each of those, and that everything else fails.
"""

from __future__ import annotations

import datetime
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "code-health" / "dependency_audit.py"
WORKFLOW = ROOT / ".github" / "workflows" / "code-health.yml"


@pytest.fixture(scope="module")
def audit():
    spec = importlib.util.spec_from_file_location("dependency_audit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules[spec.name]


@pytest.fixture
def source(tmp_path):
    """A source tree that encodes a JPEG and never touches ImageMath."""
    root = tmp_path / "code"
    root.mkdir()
    (root / "snapshot.py").write_text(
        "from PIL import Image\n\n"
        "def jpeg(array, out):\n"
        "    Image.fromarray(array).save(out, 'JPEG')\n",
        encoding="utf-8",
    )
    return root


def _pillow(
    fix_versions=(), vuln_id="CVE-2026-137940", aliases=("GHSA-rr9w-vmjp-9cg9",)
):
    return {
        "name": "pillow",
        "version": "13.0.0",
        "vulns": [
            {
                "id": vuln_id,
                "fix_versions": list(fix_versions),
                "aliases": list(aliases),
                "description": "ImageMath integer divide can crash the process.",
            }
        ],
    }


def _report(*dependencies):
    clean = {"name": "aiohttp", "version": "3.14.5", "vulns": []}
    return {"dependencies": [clean, *dependencies], "fixes": []}


def test_nothing_found_passes(audit, source):
    errors, stale, accepted = audit.judge(_report(), [source])
    assert errors == []
    assert accepted == []
    # The accepted advisory was not reported: said, and not a failure.
    assert len(stale) == len(audit.ACCEPTED)


def test_the_accepted_advisory_passes_and_is_named(audit, source):
    errors, stale, accepted = audit.judge(_report(_pillow()), [source])
    assert errors == []
    assert stale == []
    assert len(accepted) == 1
    assert "pillow 13.0.0" in accepted[0]
    assert "GHSA-rr9w-vmjp-9cg9" in accepted[0]


def test_it_is_matched_by_either_of_its_names(audit, source):
    report = _report(
        _pillow(vuln_id="GHSA-rr9w-vmjp-9cg9", aliases=("CVE-2026-137940",))
    )
    errors, _, accepted = audit.judge(report, [source])
    assert errors == []
    assert len(accepted) == 1


def test_it_fails_once_a_release_fixes_it(audit, source):
    errors, _, accepted = audit.judge(
        _report(_pillow(fix_versions=["13.0.1"])), [source]
    )
    assert accepted == []
    assert len(errors) == 1
    assert "13.0.1" in errors[0]
    assert "remove the entry" in errors[0]


def test_it_fails_once_the_code_uses_what_it_is_about(audit, source):
    (source / "math.py").write_text(
        "from PIL import ImageMath\n\nImageMath.lambda_eval(lambda a: a)\n",
        encoding="utf-8",
    )
    errors, _, accepted = audit.judge(_report(_pillow()), [source])
    assert accepted == []
    assert len(errors) == 1
    assert "math.py:1" in errors[0]


def test_a_longer_name_is_not_a_use(audit, source):
    (source / "other.py").write_text("ImageMathematics = 1\n", encoding="utf-8")
    errors, _, accepted = audit.judge(_report(_pillow()), [source])
    assert errors == []
    assert len(accepted) == 1


def test_the_same_advisory_against_another_package_fails(audit, source):
    other = _pillow()
    other["name"] = "pillow-simd"
    errors, _, accepted = audit.judge(_report(other), [source])
    assert accepted == []
    assert len(errors) == 1
    assert errors[0].startswith("pillow-simd 13.0.0")


def test_any_other_advisory_fails_and_says_what_fixes_it(audit, source):
    other = {
        "name": "aiohttp",
        "version": "3.9.0",
        "vulns": [
            {
                "id": "GHSA-xxxx-yyyy-zzzz",
                "fix_versions": ["3.9.4"],
                "aliases": [],
                "description": "Request smuggling.",
            }
        ],
    }
    errors, _, accepted = audit.judge(_report(other, _pillow()), [source])
    assert len(accepted) == 1
    assert len(errors) == 1
    assert "aiohttp 3.9.0" in errors[0]
    assert "3.9.4" in errors[0]


def test_an_audit_of_no_packages_fails(audit, source):
    errors, _, _ = audit.judge({"dependencies": [], "fixes": []}, [source])
    assert errors == ["pip-audit listed no packages: nothing was audited"]


def _skipped(name):
    return {"name": name, "skip_reason": "Dependency not found on PyPI"}


def test_a_package_that_could_not_be_audited_fails(audit, source):
    errors, _, _ = audit.judge(_report(_skipped("aiortc")), [source])
    assert errors == ["aiortc was not audited: Dependency not found on PyPI"]


def test_our_library_may_be_newer_than_the_advisory_feed(
    audit, source, tmp_path, capsys
):
    report = tmp_path / "audit.json"
    report.write_text(json.dumps(_report(_skipped("python-aidot-cameras"))))
    assert audit.main([str(report), "--source", str(source)]) == 0
    # Passed, and not in silence.
    out = capsys.readouterr().out
    assert "::warning title=dependency audit::python-aidot-cameras was not" in out
    assert "1 packages audited, 1 skipped: 0 to act on" in out


def test_an_audit_that_skipped_everything_fails(audit, source):
    report = {"dependencies": [_skipped("python-aidot-cameras")], "fixes": []}
    errors, _, _ = audit.judge(report, [source])
    assert errors == ["pip-audit skipped every package: nothing was audited"]


def test_a_source_with_nothing_to_look_in_fails(audit, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    for missing in (empty, tmp_path / "absent"):
        errors, _, _ = audit.judge(_report(_pillow()), [missing])
        assert any("no Python files" in e for e in errors)


def test_main_exits_by_the_verdict(audit, source, tmp_path, capsys):
    report = tmp_path / "audit.json"
    report.write_text(json.dumps(_report(_pillow())), encoding="utf-8")
    assert audit.main([str(report), "--source", str(source)]) == 0
    assert "::notice title=dependency audit::pillow 13.0.0" in capsys.readouterr().out

    report.write_text(
        json.dumps(_report(_pillow(fix_versions=["13.0.1"]))), encoding="utf-8"
    )
    assert audit.main([str(report), "--source", str(source)]) == 1
    assert "::error title=dependency audit::" in capsys.readouterr().out


def test_main_fails_with_no_report(audit, source, tmp_path, capsys):
    assert audit.main([str(tmp_path / "none.json"), "--source", str(source)]) == 1
    assert "no pip-audit report" in capsys.readouterr().out
    broken = tmp_path / "broken.json"
    broken.write_text("Traceback", encoding="utf-8")
    assert audit.main([str(broken), "--source", str(source)]) == 1


def test_every_accepted_entry_says_why_and_how_it_is_checked(audit):
    seen = set()
    for entry in audit.ACCEPTED:
        assert entry.advisory.startswith(("GHSA-", "CVE-", "PYSEC-"))
        assert entry.advisory not in seen
        seen.add(entry.advisory)
        assert entry.package == entry.package.lower()
        datetime.date.fromisoformat(entry.added)
        assert len(entry.why) > 60
        assert entry.unused, "an entry with nothing to check is an ignore"


def test_this_integration_does_not_use_what_an_accepted_advisory_is_about(audit):
    for entry in audit.ACCEPTED:
        assert audit.uses(entry.unused, [ROOT / "custom_components"]) == []


def test_the_workflow_takes_its_verdict_from_the_script():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "python .github/code-health/dependency_audit.py" in text
    assert "--source custom_components" in text
    assert '--source "$site/aidot_cameras"' in text
    # No advisory is waved through in the workflow itself.
    assert "--ignore-vuln" not in text
