#!/usr/bin/env python3
"""Portable, dependency-free repository checks for Lean Agent Harness V2."""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PROJECT_PATH = ROOT / "harness" / "project.toml"
RISK_GATES = {
    "low": {"plan_approval": False, "execution_approval": False, "review_before_merge": True},
    "medium": {"plan_approval": False, "execution_approval": False, "review_before_merge": True},
    "high": {"plan_approval": True, "execution_approval": False, "review_before_merge": True},
    "critical": {"plan_approval": True, "execution_approval": True, "review_before_merge": True},
}


def load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def repository_path(raw_path: str | Path, root: Path = ROOT) -> Path:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"path escapes the repository: {raw_path}") from exc
    return resolved


def relative_path(path: Path, root: Path = ROOT) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def parse_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("missing opening YAML frontmatter delimiter")
    try:
        closing = next(index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    except StopIteration as exc:
        raise ValueError("missing closing YAML frontmatter delimiter") from exc

    metadata: dict[str, str] = {}
    for line in lines[1:closing]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition(":")
        if not separator:
            raise ValueError(f"invalid frontmatter line: {line}")
        metadata[key.strip()] = value.strip().strip('"').strip("'")
    return metadata, "\n".join(lines[closing + 1 :]).strip()


def risk_gates(risk: str) -> dict[str, bool]:
    try:
        return dict(RISK_GATES[risk])
    except KeyError as exc:
        raise ValueError(f"unsupported risk level: {risk}") from exc


def _import_target_parts(
    node: ast.Import | ast.ImportFrom,
    source: Path,
    source_root: Path,
) -> list[tuple[list[str], int]]:
    if isinstance(node, ast.Import):
        return [(alias.name.split("."), node.lineno) for alias in node.names]
    if node.level == 0:
        base = (node.module or "").split(".")
        if node.module in {"app", "backend.app"}:
            return [(base + alias.name.split("."), node.lineno) for alias in node.names]
        return [(base, node.lineno)]
    relative = source.relative_to(source_root).with_suffix("")
    package = ["app", *relative.parts[:-1]]
    keep = len(package) - (node.level - 1)
    base = package[: max(keep, 0)]
    if node.module:
        return [(base + node.module.split("."), node.lineno)]
    return [(base + alias.name.split("."), node.lineno) for alias in node.names]


def _target_module(
    parts: list[str],
    prefixes: list[str],
    modules: set[str],
) -> tuple[str, list[str]] | None:
    for raw_prefix in sorted(prefixes, key=lambda value: len(value.split(".")), reverse=True):
        prefix = raw_prefix.split(".")
        if parts[: len(prefix)] != prefix or len(parts) <= len(prefix):
            continue
        module = parts[len(prefix)]
        if module in modules:
            return module, parts[len(prefix) + 1 :]
    return None


def validate_import_boundaries(root: Path, config: dict[str, Any]) -> list[str]:
    """Enforce configured public cross-module Python import surfaces."""
    errors: list[str] = []
    if config.get("version") != 1:
        errors.append("import-boundaries.version must equal 1")
    backend_root = config.get("backend_root")
    prefixes = config.get("package_prefixes")
    module_values = config.get("modules")
    public_values = config.get("public_surfaces")
    for name, value in (
        ("package_prefixes", prefixes),
        ("modules", module_values),
        ("public_surfaces", public_values),
    ):
        if not isinstance(value, list) or not value or any(not isinstance(item, str) for item in value):
            errors.append(f"import-boundaries.{name} must be a non-empty string list")
    if not isinstance(backend_root, str) or not backend_root:
        errors.append("import-boundaries.backend_root must be a non-empty string")
    if errors:
        return errors

    source_root = root / backend_root
    if not source_root.exists():
        return []
    modules = set(module_values)
    public_surfaces = set(public_values)
    for source in sorted(source_root.rglob("*.py")):
        relative = source.relative_to(source_root)
        if not relative.parts or relative.parts[0] not in modules:
            continue
        source_module = relative.parts[0]
        try:
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        except (OSError, SyntaxError) as exc:
            location = source.relative_to(root).as_posix()
            errors.append(f"{location}: cannot parse Python for import-boundary validation: {exc}")
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for parts, line in _import_target_parts(node, source, source_root):
                target = _target_module(parts, list(prefixes), modules)
                if target is None:
                    continue
                target_module, remainder = target
                if target_module == source_module:
                    continue
                if remainder and remainder[0] in public_surfaces:
                    continue
                target_name = ".".join([target_module, *remainder])
                allowed = ", ".join(sorted(public_surfaces))
                location = source.relative_to(root).as_posix()
                errors.append(
                    f"{location}:{line}: {source_module} cannot import {target_name}; "
                    f"cross-module imports must use one of: {allowed}"
                )
    return errors


def validate_skills(project: dict[str, Any], root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    canonical_root = root / str(project.get("canonical_skill_root", ".agents/skills"))
    adapter_root = root / str(project.get("claude_skill_root", ".claude/skills"))
    canonical_files = sorted(canonical_root.glob("*/SKILL.md"))
    if not canonical_files:
        return [f"no canonical skills found under {relative_path(canonical_root, root)}"]

    for canonical in canonical_files:
        skill = canonical.parent.name
        try:
            metadata, body = parse_frontmatter(canonical)
        except ValueError as exc:
            errors.append(f"{relative_path(canonical, root)}: {exc}")
            continue
        if set(metadata) != {"name", "description"}:
            errors.append(f"{relative_path(canonical, root)} frontmatter must contain only name and description")
        if metadata.get("name") != skill:
            errors.append(f"{relative_path(canonical, root)} has name {metadata.get('name')!r}, expected {skill!r}")
        if not metadata.get("description"):
            errors.append(f"{relative_path(canonical, root)} is missing a description")
        if not body:
            errors.append(f"{relative_path(canonical, root)} has an empty instruction body")

        adapter = adapter_root / skill / "SKILL.md"
        if adapter_root.exists():
            if not adapter.is_file():
                errors.append(f"missing Claude adapter skill: {relative_path(adapter, root)}")
            elif f".agents/skills/{skill}/SKILL.md" not in adapter.read_text(encoding="utf-8"):
                errors.append(f"Claude adapter does not reference its canonical skill: {skill}")
    return errors


def validate_harness(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    try:
        project = load_toml(root / "harness" / "project.toml")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [f"cannot load harness/project.toml: {exc}"]

    if project.get("version") != 2:
        errors.append("project.version must equal 2")
    for field in ("name", "minimum_python", "verification_command"):
        if not isinstance(project.get(field), str) or not project[field].strip():
            errors.append(f"project.{field} must be a non-empty string")
    instructions = project.get("instructions")
    if not isinstance(instructions, list) or not instructions:
        errors.append("project.instructions must be a non-empty list")
    else:
        for item in instructions:
            try:
                path = repository_path(item, root)
            except (TypeError, ValueError) as exc:
                errors.append(str(exc))
                continue
            if not path.is_file():
                errors.append(f"instruction path does not exist: {item}")
    errors.extend(validate_skills(project, root))

    claude_md = root / "CLAUDE.md"
    if claude_md.exists() and "@AGENTS.md" not in claude_md.read_text(encoding="utf-8"):
        errors.append("CLAUDE.md must import AGENTS.md")
    return errors


def validate_repository(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    try:
        project = load_toml(root / "harness" / "project.toml")
        repository = project["repository"]
    except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        return [f"cannot load repository rules from harness/project.toml: {exc}"]

    required_paths = repository.get("required_paths")
    if not isinstance(required_paths, list):
        errors.append("repository.required_paths must be a list")
    else:
        for item in required_paths:
            try:
                path = repository_path(item, root)
            except (TypeError, ValueError) as exc:
                errors.append(str(exc))
                continue
            if not path.exists():
                errors.append(f"repository is missing required path: {item}")

    rules = repository.get("rules", [])
    if not isinstance(rules, list):
        errors.append("repository.rules must be a list")
    else:
        for rule in rules:
            if not isinstance(rule, dict) or not isinstance(rule.get("glob"), str):
                errors.append("each repository rule must define a glob")
                continue
            matches = sorted(root.glob(rule["glob"]))
            description = str(rule.get("description", rule["glob"]))
            minimum = rule.get("minimum")
            exact = rule.get("exact")
            if isinstance(minimum, int) and len(matches) < minimum:
                errors.append(f"{description}: expected at least {minimum} files; found {len(matches)}")
            if isinstance(exact, int) and len(matches) != exact:
                errors.append(f"{description}: expected {exact} files; found {len(matches)}")
            marker = rule.get("contains")
            if isinstance(marker, str):
                for path in matches:
                    if marker not in path.read_text(encoding="utf-8"):
                        errors.append(f"{description}: required text is missing from {relative_path(path, root)}")

    checks = project.get("checks", {})
    import_boundaries = checks.get("import_boundaries") if isinstance(checks, dict) else None
    if isinstance(import_boundaries, str):
        try:
            config = load_toml(repository_path(import_boundaries, root))
            errors.extend(validate_import_boundaries(root, config))
        except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"cannot load import-boundary rules: {exc}")

    git_check = subprocess.run(
        ["git", "diff", "--check", "HEAD"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if git_check.returncode != 0:
        detail = (git_check.stdout + git_check.stderr).strip()
        errors.append(f"git diff --check reported whitespace errors: {detail}")
    return errors


def run_harness_tests(root: Path = ROOT) -> int:
    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests/harness", "-p", "test_*.py", "-v"],
        cwd=root,
        check=False,
    )
    return completed.returncode


def print_errors(title: str, errors: list[str]) -> None:
    print(f"{title} failed with {len(errors)} error(s):", file=sys.stderr)
    for error in errors:
        print(f"- {error}", file=sys.stderr)


def command_validate(args: argparse.Namespace) -> int:
    errors: list[str] = []
    if args.target in {"harness", "all"}:
        errors.extend(validate_harness(ROOT))
    if args.target in {"repository", "all"}:
        errors.extend(validate_repository(ROOT))
    if errors:
        print_errors("Validation", errors)
        return 1
    print(f"{args.target.capitalize()} validation passed.")
    return 0


def command_preflight(args: argparse.Namespace) -> int:
    gates = risk_gates(args.risk)
    result = {"risk": args.risk, **gates}
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    print(f"Risk: {args.risk}")
    print(f"Plan approval before implementation: {'required' if gates['plan_approval'] else 'not required'}")
    print(f"Explicit approval before execution: {'required' if gates['execution_approval'] else 'not required'}")
    print("Human review before merge: required")
    return 0


def command_verify(args: argparse.Namespace) -> int:
    errors: list[str] = []
    if args.scope in {"harness", "all"}:
        print("[verify] Lean harness configuration and skills")
        errors.extend(validate_harness(ROOT))
        if not errors:
            print("[verify] Harness unit tests")
            if run_harness_tests(ROOT) != 0:
                errors.append("Harness unit tests failed")
    if args.scope in {"repository", "all"}:
        print("[verify] Repository rules and architecture boundaries")
        errors.extend(validate_repository(ROOT))
    if errors:
        print_errors("Verification", errors)
        return 1
    project = load_toml(PROJECT_PATH)
    print(f"{project['name']} {args.scope} verification passed.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    validate = commands.add_parser("validate", help="validate lean harness or repository rules")
    validate.add_argument("--target", choices=("harness", "repository", "all"), default="all")
    validate.set_defaults(handler=command_validate)

    preflight = commands.add_parser("preflight", help="show risk-based human gates without blocking normal work")
    preflight.add_argument("--risk", choices=tuple(RISK_GATES), default="medium")
    preflight.add_argument("--json", action="store_true")
    preflight.set_defaults(handler=command_preflight)

    verify = commands.add_parser("verify", help="run deterministic harness and repository verification")
    verify.add_argument("--scope", choices=("harness", "repository", "all"), default="all")
    verify.set_defaults(handler=command_verify)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
