#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate the cinematic typography case library with the Python standard library only.

Read-only. Confirms that the case registry (cases/index.json), the case files,
the poster images, the style index, the SKILL.md case table and the review files
agree with each other, and that none of the registered content changed by accident.

Usage:
  python scripts/validate_package.py [--root SKILL_DIR] [--zip PACKAGE.zip] [--source ORIGINAL.txt]

Examples:
  python scripts/validate_package.py
  python scripts/validate_package.py --zip ../电影感字体skill.zip

Exit codes:
  0 = all checks passed
  1 = validation failed (see stderr)
  2 = invalid command line
  3 = a given path does not exist
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath

REGISTRY = "cases/index.json"
REVIEW_FILES = ("aesthetics.md", "critique.md", "composition.md", "chinese-typography.md", "layout.md", "color-quality.md")
TEXT_SUFFIXES = {".md", ".json", ".py"}
CASE_IDS = [f"C{i:03d}" for i in range(1, 18) if i != 12]
STYLE_IDS = ["S001-A", "S001-B", "S001-C", "S002", "S003-A", "S003-B", "S004", "S005", "S006", "S007", "S008"]
# A case ID is "C" plus three digits not glued to other ASCII letters or digits, so it
# is also found directly after Chinese text.
CASE_ID_RE = re.compile(r"(?<![A-Za-z0-9])C\d{3}(?![0-9])")
REMOVED_DIRECTIVE_RE = re.compile(r"2\s*版|3\s*[:：]\s*4|摄影|胶片|失焦|FRAGMENTS OF POETRY|MIDSUMMER CHAPTER|篆刻印章")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_digest(path: Path) -> str:
    """Hash UTF-8 text with LF line endings so the value does not depend on checkout settings."""
    return digest(path.read_text(encoding="utf-8").encode("utf-8"))


def excerpt_body(text: str) -> str:
    return text.split("<!-- EXCERPT START -->\n", 1)[1].split("\n<!-- EXCERPT END -->", 1)[0]


def validate(root: Path, archive: Path | None = None, source: Path | None = None) -> dict:
    checks: list[str] = []

    def check(ok: bool, message: str) -> None:
        if not ok:
            raise ValueError(message)
        checks.append(message)

    root = root.resolve()
    registry = json.loads((root / REGISTRY).read_text(encoding="utf-8"))
    actual = [case["id"] for case in registry["cases"]]
    check(registry["case_count"] == 16 and actual == CASE_IDS, "16 unique cases with original numbering")
    check(sorted(p.name for p in (root / "cases").iterdir() if p.is_dir()) == CASE_IDS, "Case directories match registry")
    check(sorted(p.name for p in (root / "assets").iterdir()) == [f"{cid}.jpg" for cid in CASE_IDS], "16 images match case registry")

    bodies = []
    source_text = source.read_text(encoding="utf-8") if source else None
    for case in registry["cases"]:
        cid = case["id"]
        for field in ("prompt", "audit", "image"):
            path = (root / case[field]).resolve()
            check(root in path.parents and path.is_file(), f"{cid} {field} exists")
        case_dir = (root / "cases" / cid).resolve()
        check(sorted(p.name for p in case_dir.iterdir()) == ["extraction.json", "original-prompt.md"],
              f"{cid} directory holds only its excerpt and audit record")
        text = (root / case["prompt"]).read_text(encoding="utf-8")
        body = excerpt_body(text)
        audit = json.loads((root / case["audit"]).read_text(encoding="utf-8"))
        check(digest(body.encode()) == case["excerpt_sha256"] == audit["excerpt_sha256"]
              and len(body) == case["excerpt_characters"], f"{cid} excerpt hash matches")
        check(digest((root / case["image"]).read_bytes()) == case["image_sha256"], f"{cid} image bytes match")
        cursor = 0
        previous_end = -1
        for index, segment in enumerate(audit["segments"]):
            separator = "" if index == 0 else segment["separator_before"]
            check(body[cursor:cursor + len(separator)] == separator, f"{cid} segment separator {index}")
            cursor += len(separator)
            size = segment["end"] - segment["start"]
            retained = body[cursor:cursor + size]
            check(segment["start"] >= previous_end and size > 0 and digest(retained.encode()) == segment["sha256"],
                  f"{cid} retained segment {index} intact and ordered")
            if source_text is not None:
                check(retained == source_text[segment["start"]:segment["end"]], f"{cid} source segment {index} verbatim")
            previous_end = segment["end"]
            cursor += size
        check(cursor == len(body), f"{cid} all excerpt characters accounted for")
        if source_text is not None:
            check(digest(source_text.encode()) == audit["source_sha256"], f"{cid} complete source hash matches")
        check(not REMOVED_DIRECTIVE_RE.search(body), f"{cid} removed non-typography directives absent")
        bodies.append(body)
    check(len(set(bodies)) == 16, "16 distinct typography excerpts")

    styles = registry["styles"]
    check(registry["style_count"] == 11 and [style["id"] for style in styles] == STYLE_IDS, "11 style IDs preserved")
    pairs = [(cid, style["id"]) for style in styles for cid in style["cases"]]
    check(collections.Counter(cid for cid, _ in pairs) == collections.Counter(CASE_IDS),
          "All cases assigned exactly once in primary style index")
    check(dict(pairs) == {case["id"]: case["style"] for case in registry["cases"]}, "Style and case machine indices agree")

    skill_text = (root / "SKILL.md").read_text(encoding="utf-8")
    style_text = (root / "references/styles.md").read_text(encoding="utf-8")
    case_rows = re.findall(r"^\| (C\d{3}) \|", skill_text, re.M)
    style_rows = re.findall(r"^\| (S\d{3}(?:-[A-Z])?) \|", style_text, re.M)
    check(case_rows == CASE_IDS and style_rows == STYLE_IDS, "Human indices agree with machine indices")
    for case in registry["cases"]:
        row = next(line for line in skill_text.splitlines() if line.startswith("| " + case["id"] + " |"))
        check(f'| {case["style"]} |' in row and case["prompt"] in row and case["image"] in row,
              f'{case["id"]} SKILL.md case row agrees')
    for style in styles:
        row = next(line for line in style_text.splitlines() if line.startswith("| " + style["id"] + " |"))
        check(re.findall(r"\[(C\d{3})\]", row) == style["cases"], f'{style["id"]} style index row agrees')

    for path in root.rglob("*"):
        check(not path.is_symlink(), "No symlink: " + path.relative_to(root).as_posix())
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8")
        check(not (set(CASE_ID_RE.findall(text)) - set(CASE_IDS)),
              "Only active case IDs in " + path.relative_to(root).as_posix())
        if path.suffix == ".md":
            for target in re.findall(r"\]\(([^)]+)\)", text):
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("#"):
                    continue
                target = target.split("#", 1)[0]
                resolved = (path.parent / target).resolve()
                check((root == resolved or root in resolved.parents) and resolved.exists(),
                      f"Local link resolves: {path.relative_to(root).as_posix()} -> {target}")

    for name, expected in registry["review_files_sha256"].items():
        check(name in REVIEW_FILES and text_digest(root / "references" / name) == expected,
              f"Review file intact: {name}")

    result = {"status": "passed", "case_count": 16, "image_count": 16, "style_count": 11,
              "checks_passed": len(checks), "source_verbatim_checked": source_text is not None,
              "image_generation_tested": False}
    if archive:
        check(archive.stat().st_size < 20_000_000, "ZIP strictly below 20 MB decimal")
        with zipfile.ZipFile(archive) as bundle:
            check(bundle.testzip() is None, "ZIP CRC integrity passed")
            names = bundle.namelist()
            check(len(names) == len(set(names)), "ZIP contains no duplicate member names")
            prefix = "" if "SKILL.md" in names else root.name + "/"
            expected_names = sorted(prefix + p.relative_to(root).as_posix()
                                    for p in root.rglob("*") if p.is_file())
            check(sorted(names) == expected_names, "ZIP contains exactly release files")
            for name in names:
                member = PurePosixPath(name)
                check(not member.is_absolute() and ".." not in member.parts, "ZIP member path safe: " + name)
                rel = member if not prefix else member.relative_to(root.name)
                if member.suffix in TEXT_SUFFIXES:
                    matched = (bundle.read(name).decode("utf-8").replace("\r\n", "\n")
                               == (root / str(rel)).read_text(encoding="utf-8"))
                else:
                    matched = bundle.read(name) == (root / str(rel)).read_bytes()
                check(matched, "ZIP content matches: " + name)
        result.update(zip_bytes=archive.stat().st_size, zip_sha256=digest(archive.read_bytes()),
                      zip_members=len(names), checks_passed=len(checks))
    return result


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="skill directory to validate (default: the parent directory of this script)")
    parser.add_argument("--zip", type=Path, dest="archive",
                        help="optional ZIP release of the skill; also checks size, CRC, layout and content equality with --root")
    parser.add_argument("--source", type=Path,
                        help="optional original source text; also compares every retained excerpt segment verbatim")
    args = parser.parse_args()
    for label, path in (("--root", args.root), ("--zip", args.archive), ("--source", args.source)):
        if path is not None and not path.exists():
            print(f"{label} path does not exist: {path}", file=sys.stderr)
            return 3
    try:
        print(json.dumps(validate(args.root, args.archive, args.source), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, IndexError, OSError, zipfile.BadZipFile) as exc:
        print(f"Validation failed: {exc}", file=sys.stderr)
        print("Restore the reported file with git, or update cases/index.json when the change is intentional, then rerun.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
