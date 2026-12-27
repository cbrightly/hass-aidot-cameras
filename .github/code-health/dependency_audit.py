"""Judge pip-audit's findings against the advisories accepted below.

    pip-audit --path SITE -f json -o audit.json
    python .github/code-health/dependency_audit.py audit.json \
        --source custom_components --source SITE/aidot_cameras

Run by the code health workflow in place of pip-audit's own verdict, which
knows two answers: no advisory, or fail. That leaves nothing to do about an
advisory that has no fixed release except ignore it by id, and an ignored id
stays ignored after the fix ships and after the code starts doing the thing
the advisory is about.

An advisory is accepted here only while all of this holds, and the run fails
the day any of it stops holding:

- it is listed in ACCEPTED, for that package, with the reason;
- no release fixes it (once one does: require it, and remove the entry);
- none of the names in its ``unused`` appears in the code given by --source.
  That is the reason made checkable: the advisory is about a part of the
  package this code does not call.

Every other advisory fails the run, as before. An entry that pip-audit no
longer reports is a warning, not a failure: remove it.

A package pip-audit could not look up is in its report with a reason in place
of a verdict. Each is printed; it fails the run unless MAY_BE_SKIPPED names
it, and so does a report in which nothing was looked up at all.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys


@dataclass(frozen=True)
class Accepted:
    """One advisory this code is not exposed to, and how that is checked."""

    advisory: str
    package: str
    added: str
    why: str
    unused: tuple[str, ...]


ACCEPTED: tuple[Accepted, ...] = (
    Accepted(
        advisory="GHSA-rr9w-vmjp-9cg9",  # CVE-2026-137940
        package="pillow",
        added="2026-12-22",
        why=(
            "ImageMath's integer divide and modulo can crash the process on a "
            "crafted image. Every Pillow release up to 13.0.0 has it and none "
            "fixes it yet. Pillow is used here, through the camera library, to "
            "encode a video frame as a JPEG; nothing calls ImageMath."
        ),
        unused=("ImageMath",),
    ),
)


#: Packages that may go without a verdict. The workflow installs everything
#: from PyPI, so everything is known there; only our own library can be newer
#: than PyPI's answer about it, in the minutes after its release.
MAY_BE_SKIPPED = frozenset({"python-aidot-cameras"})


def _ids(vuln: dict) -> set[str]:
    return {str(vuln.get("id", "")), *(str(a) for a in vuln.get("aliases") or [])}


def _accepted_for(package: str, vuln: dict) -> Accepted | None:
    for entry in ACCEPTED:
        if entry.package == package.lower() and entry.advisory in _ids(vuln):
            return entry
    return None


def uses(names: tuple[str, ...], sources: list[Path]) -> list[str]:
    """Where any of ``names`` appears in the Python files under ``sources``."""
    pattern = re.compile(r"\b(" + "|".join(re.escape(n) for n in names) + r")\b")
    found = []
    for root in sources:
        for path in sorted(root.rglob("*.py")):
            text = path.read_text(encoding="utf-8", errors="replace")
            for number, line in enumerate(text.splitlines(), 1):
                if pattern.search(line):
                    found.append(f"{path}:{number}")
    return found


def skipped(report: dict) -> list[tuple[str, str]]:
    """The packages with no verdict, each with pip-audit's reason."""
    return [
        (str(d.get("name", "?")), str(d.get("skip_reason") or "no reason given"))
        for d in report.get("dependencies") or []
        if "vulns" not in d
    ]


def judge(report: dict, sources: list[Path]) -> tuple[list[str], list[str], list[str]]:
    """Return (errors, stale, accepted) for a pip-audit JSON report."""
    errors: list[str] = []
    stale: list[str] = []
    accepted: list[str] = []
    dependencies = report.get("dependencies") or []
    if not dependencies:
        return ["pip-audit listed no packages: nothing was audited"], stale, accepted
    unaudited = skipped(report)
    if len(unaudited) == len(dependencies):
        errors.append("pip-audit skipped every package: nothing was audited")
    errors += [
        f"{name} was not audited: {reason}"
        for name, reason in unaudited
        if name.lower() not in MAY_BE_SKIPPED
    ]
    for root in sources:
        if not root.is_dir() or not any(root.rglob("*.py")):
            errors.append(f"--source {root} has no Python files to look in")
    seen: set[str] = set()
    for dependency in dependencies:
        package = str(dependency.get("name", ""))
        version = dependency.get("version", "?")
        for vuln in dependency.get("vulns") or []:
            name = "/".join(sorted(i for i in _ids(vuln) if i))
            what = f"{package} {version}: {name}"
            entry = _accepted_for(package, vuln)
            if entry is None:
                summary = " ".join(str(vuln.get("description", "")).split())[:300]
                fixed = ", ".join(vuln.get("fix_versions") or []) or "none yet"
                errors.append(f"{what} (fixed in: {fixed}). {summary}")
                continue
            seen.add(entry.advisory)
            fixes = vuln.get("fix_versions") or []
            if fixes:
                errors.append(
                    f"{what} was accepted while no release fixed it, and "
                    f"{', '.join(fixes)} now does: require a fixed release and "
                    "remove the entry from ACCEPTED"
                )
                continue
            where = uses(entry.unused, sources)
            if where:
                errors.append(
                    f"{what} was accepted because nothing here uses "
                    f"{', '.join(entry.unused)}, and now something does: "
                    f"{', '.join(where[:5])}"
                )
                continue
            accepted.append(
                f"{what} accepted since {entry.added}, no fixed release: {entry.why}"
            )
    for entry in ACCEPTED:
        if entry.advisory not in seen:
            stale.append(
                f"{entry.advisory} ({entry.package}) is accepted and pip-audit "
                "no longer reports it: remove the entry from ACCEPTED"
            )
    return errors, stale, accepted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path, help="pip-audit's JSON report")
    parser.add_argument(
        "--source",
        type=Path,
        action="append",
        required=True,
        help="a directory of the code an accepted advisory's reason is checked in",
    )
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        print(f"::error::no pip-audit report to judge at {args.report}: {err}")
        return 1
    errors, stale, accepted = judge(report, args.source)
    unaudited = skipped(report)
    audited = len(report.get("dependencies") or []) - len(unaudited)
    for name, reason in unaudited:
        print(f"::warning title=dependency audit::{name} was not audited: {reason}")
    for note in accepted:
        print(f"::notice title=dependency audit::{note}")
    for note in stale:
        print(f"::warning title=dependency audit::{note}")
    for error in errors:
        print(f"::error title=dependency audit::{error}")
    print(
        f"{audited} packages audited, {len(unaudited)} skipped: "
        f"{len(errors)} to act on, "
        f"{len(accepted)} accepted, {len(stale)} accepted for nothing"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
