#!/usr/bin/env python3
"""Dependency-free control plane for the ResearchMAP Agent Harness V1.1."""

from __future__ import annotations

import argparse
import ast
import html
import json
import re
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "harness" / "manifest.toml"
TASK_ID_PATTERN = re.compile(r"^RM-[A-Z0-9]+(?:-[A-Z0-9]+)*$")
RISK_LEVELS = {"low", "medium", "high", "critical"}
STATE_STATUSES = {
    "planned",
    "in_progress",
    "blocked",
    "verification_failed",
    "ready_for_review",
    "completed",
}
CHECK_RESULTS = {"passed", "failed", "skipped", "not_run"}
ISSUE_TYPE_LABELS = {
    "type:feature": "feature",
    "type:bug": "bug",
    "type:technical": "technical",
    "type:documentation": "documentation",
    "type:docs": "documentation",
    "type:architecture": "architecture",
    "type:experiment": "experiment",
    "type:research": "experiment",
    "type:security": "security",
}
ISSUE_REQUIRED_SECTIONS = (
    "Task ID",
    "Goal",
    "User value",
    "Modules",
    "Write scope",
    "Scope",
    "Non-goals",
    "Acceptance criteria",
    "Risk",
)
NO_RESPONSE_VALUES = {"", "_no response_", "no response", "none", "n/a", "not applicable"}
ISSUE_FEEDBACK_MARKER = "<!-- researchmap-harness-task-contract -->"
MAX_ISSUE_BODY_CHARS = 40_000
MAX_ISSUE_SECTION_CHARS = 10_000
MAX_ISSUE_LIST_ITEMS = 100
MAX_FEEDBACK_ERROR_CHARS = 500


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
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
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


def parse_issue_form_body(body: str) -> tuple[dict[str, str], list[str]]:
    """Parse the stable level-three headings emitted by GitHub issue forms."""
    sections: dict[str, str] = {}
    errors: list[str] = []
    current: str | None = None
    content: list[str] = []

    def store() -> None:
        if current is None:
            return
        value = "\n".join(content).strip()
        if current in sections:
            errors.append(f"duplicate issue-form section: {current}")
            return
        sections[current] = value

    for line in body.splitlines():
        match = re.fullmatch(r"###\s+(.+?)\s*", line)
        if match:
            store()
            current = match.group(1).strip()
            content = []
        elif current is not None:
            content.append(line)
    store()
    return sections, errors


def _section_value(sections: dict[str, str], name: str) -> str:
    value = sections.get(name, "").strip()
    return "" if value.casefold() in NO_RESPONSE_VALUES else value


def _section_list(sections: dict[str, str], name: str) -> list[str]:
    value = _section_value(sections, name)
    if not value:
        return []
    items: list[str] = []
    for raw_line in value.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("```"):
            continue
        line = re.sub(r"^[-*+]\s+(?:\[[ xX]\]\s*)?", "", line)
        line = re.sub(r"^\d+[.)]\s+", "", line).strip()
        if line and line.casefold() not in NO_RESPONSE_VALUES:
            items.append(line)
    if name == "Modules" and len(items) == 1 and "," in items[0]:
        items = [item.strip() for item in items[0].split(",") if item.strip()]
    return items


def _issue_type(issue: dict[str, Any]) -> tuple[str, list[str]]:
    labels: list[str] = []
    raw_labels = issue.get("labels", [])
    if not isinstance(raw_labels, list):
        return "", ["GitHub issue labels must be a list"]
    for item in raw_labels:
        if isinstance(item, str):
            labels.append(item)
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            labels.append(item["name"])
    matches = sorted({ISSUE_TYPE_LABELS[label] for label in labels if label in ISSUE_TYPE_LABELS})
    if not matches:
        return "", [
            "issue must have exactly one supported type label: "
            + ", ".join(sorted(ISSUE_TYPE_LABELS))
        ]
    if len(matches) > 1:
        return "", [f"issue has multiple supported type labels: {', '.join(matches)}"]
    return matches[0], []


def _human_gates(risk: str) -> list[str]:
    if risk == "high":
        return ["before_implementation", "before_merge"]
    if risk == "critical":
        return ["before_execution", "before_merge"]
    return ["before_merge"]


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def task_from_issue_event(
    event: dict[str, Any],
    manifest: dict[str, Any],
    context_map: dict[str, Any],
    root: Path = ROOT,
) -> tuple[dict[str, Any], list[str]]:
    """Create an untrusted draft task from a GitHub issues event."""
    errors: list[str] = []
    issue = event.get("issue")
    if not isinstance(issue, dict):
        return {}, ["GitHub event does not contain an issue object"]

    body = issue.get("body") if isinstance(issue.get("body"), str) else ""
    if len(body) > MAX_ISSUE_BODY_CHARS:
        errors.append(f"issue body exceeds {MAX_ISSUE_BODY_CHARS} characters")
    sections, section_errors = parse_issue_form_body(body)
    errors.extend(section_errors)
    for name, value in sections.items():
        if len(value) > MAX_ISSUE_SECTION_CHARS:
            errors.append(f"issue-form section exceeds {MAX_ISSUE_SECTION_CHARS} characters: {name}")
    for name in ISSUE_REQUIRED_SECTIONS:
        if not _section_value(sections, name):
            errors.append(f"missing issue-form section: {name}")

    task_type, type_errors = _issue_type(issue)
    errors.extend(type_errors)
    title = issue.get("title") if isinstance(issue.get("title"), str) else ""
    title = re.sub(r"^\[[^]]+\]\s*", "", title).strip()
    risk = _section_value(sections, "Risk").casefold()
    verification = [str(manifest.get("verification_command", "")).strip()]
    verification.extend(_section_list(sections, "Additional verification"))
    verification = _unique([item for item in verification if item])

    task: dict[str, Any] = {
        "version": 1,
        "id": _section_value(sections, "Task ID"),
        "title": title,
        "source_issue": str(issue.get("html_url", "")).strip(),
        "type": task_type,
        "goal": _section_value(sections, "Goal"),
        "user_value": _section_value(sections, "User value"),
        "modules": _section_list(sections, "Modules"),
        "write_scope": _section_list(sections, "Write scope"),
        "scope": _section_list(sections, "Scope"),
        "non_goals": _section_list(sections, "Non-goals"),
        "acceptance": _section_list(sections, "Acceptance criteria"),
        "risk": risk,
        "human_gates": _human_gates(risk),
        "skills": list(manifest.get("skills", [])),
        "verification": verification,
        "dependencies": _section_list(sections, "Dependencies"),
        "open_decisions": _section_list(sections, "Open decisions"),
        "context": {"required": _section_list(sections, "Additional context")},
    }
    for field in (
        "modules",
        "write_scope",
        "scope",
        "non_goals",
        "acceptance",
        "verification",
        "dependencies",
        "open_decisions",
    ):
        if len(task[field]) > MAX_ISSUE_LIST_ITEMS:
            errors.append(f"generated task field exceeds {MAX_ISSUE_LIST_ITEMS} items: {field}")
    errors.extend(validate_task_data(task, manifest, context_map, root))
    return task, _unique(errors)


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _render_toml_array(name: str, values: list[str]) -> list[str]:
    if not values:
        return [f"{name} = []"]
    lines = [f"{name} = ["]
    lines.extend(f"  {_toml_string(value)}," for value in values)
    lines.append("]")
    return lines


def render_task_toml(task: dict[str, Any]) -> str:
    """Render a task using a fixed order so generated drafts are reproducible."""
    lines = ["version = 1"]
    for field in ("id", "title", "source_issue", "type", "goal", "user_value"):
        value = task.get(field)
        if field == "source_issue" and not value:
            continue
        lines.append(f"{field} = {_toml_string(str(value or ''))}")
    for field in ("modules", "write_scope", "scope", "non_goals", "acceptance"):
        lines.extend(_render_toml_array(field, list(task.get(field, []))))
    lines.append(f"risk = {_toml_string(str(task.get('risk', '')))}")
    for field in (
        "human_gates",
        "skills",
        "verification",
        "dependencies",
        "open_decisions",
    ):
        lines.extend(_render_toml_array(field, list(task.get(field, []))))
    lines.extend(["", "[context]"])
    lines.extend(_render_toml_array("required", list(task.get("context", {}).get("required", []))))
    return "\n".join(lines) + "\n"


def render_issue_feedback(task: dict[str, Any], errors: list[str]) -> str:
    lines = [ISSUE_FEEDBACK_MARKER]
    if errors:
        lines.extend(
            [
                "## Harness task-contract validation: needs input",
                "",
                "Edit the structured issue fields below. No task contract was accepted or committed.",
                "",
                "### Required corrections",
                "",
            ]
        )
        lines.extend(
            f"- <code>{html.escape(error[:MAX_FEEDBACK_ERROR_CHARS])}</code>"
            for error in errors
        )
    else:
        lines.extend(
            [
                "## Harness task-contract validation: draft ready",
                "",
                "The issue produced a valid draft. Review it before deliberately "
                "adding it to `.agents/tasks/`.",
                "",
                "<pre><code>",
                html.escape(render_task_toml(task).rstrip()),
                "</code></pre>",
            ]
        )
    return "\n".join(lines) + "\n"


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
    """Enforce public cross-module import surfaces for the Python modular monolith."""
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


def _require_string(data: dict[str, Any], field: str, errors: list[str], prefix: str) -> None:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{prefix}.{field} must be a non-empty string")


def _require_list(
    data: dict[str, Any],
    field: str,
    errors: list[str],
    prefix: str,
    *,
    allow_empty: bool = False,
) -> None:
    value = data.get(field)
    if not isinstance(value, list) or (not value and not allow_empty):
        qualifier = "a list" if allow_empty else "a non-empty list"
        errors.append(f"{prefix}.{field} must be {qualifier}")
        return
    if any(not isinstance(item, str) or not item.strip() for item in value):
        errors.append(f"{prefix}.{field} must contain only non-empty strings")


def validate_task_data(
    task: dict[str, Any],
    manifest: dict[str, Any],
    context_map: dict[str, Any],
    root: Path = ROOT,
) -> list[str]:
    errors: list[str] = []
    prefix = "task"
    if task.get("version") != 1:
        errors.append("task.version must equal 1")

    for field in ("id", "title", "type", "goal", "user_value", "risk"):
        _require_string(task, field, errors, prefix)
    for field in (
        "modules",
        "write_scope",
        "scope",
        "non_goals",
        "acceptance",
        "human_gates",
        "skills",
        "verification",
    ):
        _require_list(task, field, errors, prefix)
    for field in ("dependencies", "open_decisions"):
        _require_list(task, field, errors, prefix, allow_empty=True)

    task_id = task.get("id")
    if isinstance(task_id, str) and not TASK_ID_PATTERN.fullmatch(task_id):
        errors.append("task.id must use an uppercase RM-... identifier")

    task_types = context_map.get("task_types", {})
    task_type = task.get("type")
    if isinstance(task_type, str) and task_type not in task_types:
        errors.append(f"task.type is not routed by harness/context-map.toml: {task_type}")

    known_modules = context_map.get("modules", {})
    for module in task.get("modules", []) if isinstance(task.get("modules"), list) else []:
        if module not in known_modules:
            errors.append(f"task.modules contains an unknown context route: {module}")

    risk = task.get("risk")
    if isinstance(risk, str) and risk not in RISK_LEVELS:
        errors.append(f"task.risk must be one of: {', '.join(sorted(RISK_LEVELS))}")

    gates = set(task.get("human_gates", [])) if isinstance(task.get("human_gates"), list) else set()
    if risk in {"medium", "high", "critical"} and "before_merge" not in gates:
        errors.append(f"{risk}-risk tasks require the before_merge human gate")
    if risk == "high" and "before_implementation" not in gates:
        errors.append("high-risk tasks require the before_implementation human gate")
    if risk == "critical" and "before_execution" not in gates:
        errors.append("critical-risk tasks require the before_execution human gate")

    known_skills = set(manifest.get("skills", []))
    for skill in task.get("skills", []) if isinstance(task.get("skills"), list) else []:
        if skill not in known_skills:
            errors.append(f"task.skills contains an unknown canonical skill: {skill}")

    context = task.get("context")
    if not isinstance(context, dict):
        errors.append("task.context must be a table")
    else:
        required = context.get("required")
        if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
            errors.append("task.context.required must be a list of repository paths")
        else:
            for item in required:
                try:
                    path = repository_path(item, root)
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
                if not path.exists():
                    errors.append(f"task.context.required path does not exist: {item}")

    for item in task.get("write_scope", []) if isinstance(task.get("write_scope"), list) else []:
        if Path(item).is_absolute() or ".." in Path(item).parts:
            errors.append(f"task.write_scope must remain repository-relative: {item}")

    return errors


def validate_state_data(state: dict[str, Any], root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    if state.get("version") != 1:
        errors.append("state.version must equal 1")
    for field in ("task_id", "task_contract", "status", "owner", "branch", "updated_at"):
        _require_string(state, field, errors, "state")
    for field in (
        "completed_acceptance",
        "changed_files",
        "decisions",
        "risks",
        "blockers",
        "human_decisions_required",
        "next_actions",
    ):
        _require_list(state, field, errors, "state", allow_empty=True)

    task_id = state.get("task_id")
    if isinstance(task_id, str) and not TASK_ID_PATTERN.fullmatch(task_id):
        errors.append("state.task_id must use an uppercase RM-... identifier")
    task_contract = state.get("task_contract")
    if isinstance(task_contract, str):
        try:
            contract_path = repository_path(task_contract, root)
            if not contract_path.is_file():
                errors.append(f"state.task_contract does not exist: {task_contract}")
        except ValueError as exc:
            errors.append(str(exc))
    status = state.get("status")
    if isinstance(status, str) and status not in STATE_STATUSES:
        errors.append(f"state.status must be one of: {', '.join(sorted(STATE_STATUSES))}")

    timestamp = state.get("updated_at")
    if isinstance(timestamp, str):
        try:
            datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            errors.append("state.updated_at must be an ISO-8601 timestamp")

    checks = state.get("checks")
    if not isinstance(checks, list):
        errors.append("state.checks must be an array of tables")
        checks = []
    for index, check in enumerate(checks):
        if not isinstance(check, dict):
            errors.append(f"state.checks[{index}] must be a table")
            continue
        for field in ("command", "result", "evidence"):
            _require_string(check, field, errors, f"state.checks[{index}]")
        result = check.get("result")
        if isinstance(result, str) and result not in CHECK_RESULTS:
            errors.append(
                f"state.checks[{index}].result must be one of: {', '.join(sorted(CHECK_RESULTS))}"
            )

    if status in {"ready_for_review", "completed"}:
        if not checks:
            errors.append(f"state.status={status} requires verification evidence")
        if any(check.get("result") in {"failed", "not_run"} for check in checks if isinstance(check, dict)):
            errors.append(f"state.status={status} cannot contain failed or not_run checks")
    if status == "completed":
        if state.get("blockers"):
            errors.append("completed state cannot contain blockers")
        if state.get("human_decisions_required"):
            errors.append("completed state cannot contain unresolved human decisions")

    return errors


def validate_context_map(context_map: dict[str, Any], root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    if context_map.get("version") != 1:
        errors.append("context-map.version must equal 1")
    for group_name in ("task_types", "modules"):
        group = context_map.get(group_name)
        if not isinstance(group, dict) or not group:
            errors.append(f"context-map.{group_name} must be a non-empty table")
            continue
        for route_name, route in group.items():
            paths = route.get("paths") if isinstance(route, dict) else None
            if not isinstance(paths, list) or not paths:
                errors.append(f"context-map.{group_name}.{route_name}.paths must be a non-empty list")
                continue
            for item in paths:
                if not isinstance(item, str):
                    errors.append(f"context-map.{group_name}.{route_name} contains a non-string path")
                    continue
                try:
                    path = repository_path(item, root)
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
                if not path.is_file():
                    errors.append(f"context route path does not exist: {item}")
    return errors


def validate_issue_forms(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    forms_root = root / ".github" / "ISSUE_TEMPLATE"
    forms = sorted(path for path in forms_root.glob("*.yml") if path.name != "config.yml")
    if not forms:
        return ["no structured GitHub issue forms were found"]
    for form in forms:
        text = form.read_text(encoding="utf-8")
        location = form.relative_to(root).as_posix()
        for section in ISSUE_REQUIRED_SECTIONS:
            if not re.search(rf"^\s+label:\s+{re.escape(section)}\s*$", text, re.MULTILINE):
                errors.append(f"{location} is missing contract section: {section}")
        if not any(label in text for label in ISSUE_TYPE_LABELS):
            errors.append(f"{location} is missing a supported type label")
    return errors


def validate_harness(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    errors.extend(validate_issue_forms(root))
    try:
        manifest = load_toml(root / "harness" / "manifest.toml")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [f"cannot load harness/manifest.toml: {exc}"]

    if manifest.get("version") != 1:
        errors.append("manifest.version must equal 1")
    required_manifest_fields = (
        "canonical_agent_instructions",
        "canonical_skill_root",
        "claude_skill_root",
        "context_map",
        "import_boundaries",
        "task_contract",
        "state_contract",
        "governance",
        "verification_command",
    )
    for field in required_manifest_fields:
        _require_string(manifest, field, errors, "manifest")

    for field in required_manifest_fields[:-1]:
        value = manifest.get(field)
        if isinstance(value, str):
            try:
                path = repository_path(value, root)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if not path.exists():
                errors.append(f"manifest path does not exist: {value}")

    global_context = manifest.get("global_context")
    if not isinstance(global_context, list) or not global_context:
        errors.append("manifest.global_context must be a non-empty list")
    else:
        for item in global_context:
            try:
                path = repository_path(item, root)
            except (TypeError, ValueError) as exc:
                errors.append(str(exc))
                continue
            if not path.is_file():
                errors.append(f"global context path does not exist: {item}")

    context_map_path = manifest.get("context_map")
    context_map: dict[str, Any] = {}
    if isinstance(context_map_path, str):
        try:
            context_map = load_toml(repository_path(context_map_path, root))
            errors.extend(validate_context_map(context_map, root))
        except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"cannot load context map: {exc}")

    skills = manifest.get("skills")
    if not isinstance(skills, list) or not skills:
        errors.append("manifest.skills must be a non-empty list")
        skills = []
    elif len(skills) != len(set(skills)):
        errors.append("manifest.skills contains duplicate names")

    canonical_root = root / str(manifest.get("canonical_skill_root", ".agents/skills"))
    claude_root = root / str(manifest.get("claude_skill_root", ".claude/skills"))
    for skill in skills:
        if not isinstance(skill, str):
            errors.append("manifest.skills must contain strings")
            continue
        canonical = canonical_root / skill / "SKILL.md"
        adapter = claude_root / skill / "SKILL.md"
        for label, path in (("canonical", canonical), ("Claude adapter", adapter)):
            if not path.is_file():
                errors.append(f"missing {label} skill: {relative_path(path, root)}")
                continue
            try:
                metadata, body = parse_frontmatter(path)
            except ValueError as exc:
                errors.append(f"{relative_path(path, root)}: {exc}")
                continue
            if metadata.get("name") != skill:
                errors.append(f"{relative_path(path, root)} has name {metadata.get('name')!r}, expected {skill!r}")
            if not metadata.get("description"):
                errors.append(f"{relative_path(path, root)} is missing a description")
            if not body:
                errors.append(f"{relative_path(path, root)} has an empty instruction body")
        if adapter.is_file():
            expected_reference = f".agents/skills/{skill}/SKILL.md"
            if expected_reference not in adapter.read_text(encoding="utf-8"):
                errors.append(f"Claude adapter does not reference its canonical skill: {skill}")

    claude_md = root / "CLAUDE.md"
    if not claude_md.is_file() or "@AGENTS.md" not in claude_md.read_text(encoding="utf-8"):
        errors.append("CLAUDE.md must import the canonical AGENTS.md")

    if context_map:
        try:
            task = load_toml(root / "harness" / "examples" / "task.toml")
            errors.extend(validate_task_data(task, manifest, context_map, root))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"cannot load harness example task: {exc}")
    try:
        state = load_toml(root / "harness" / "examples" / "state.toml")
        errors.extend(validate_state_data(state, root))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        errors.append(f"cannot load harness example state: {exc}")

    tasks_root = root / ".agents" / "tasks"
    if tasks_root.is_dir() and context_map:
        for task_path in sorted(tasks_root.glob("*/task.toml")):
            state_path = task_path.with_name("state.toml")
            try:
                task = load_toml(task_path)
                task_errors = validate_task_data(task, manifest, context_map, root)
                errors.extend(f"{relative_path(task_path, root)}: {error}" for error in task_errors)
            except (OSError, tomllib.TOMLDecodeError) as exc:
                errors.append(f"cannot load {relative_path(task_path, root)}: {exc}")
                continue
            if not state_path.is_file():
                errors.append(f"tracked task is missing state.toml: {relative_path(task_path.parent, root)}")
                continue
            try:
                state = load_toml(state_path)
                state_errors = validate_state_data(state, root)
                errors.extend(f"{relative_path(state_path, root)}: {error}" for error in state_errors)
                if state.get("task_id") != task.get("id"):
                    errors.append(
                        f"{relative_path(state_path, root)} task_id does not match its task contract"
                    )
            except (OSError, tomllib.TOMLDecodeError) as exc:
                errors.append(f"cannot load {relative_path(state_path, root)}: {exc}")

    return errors


def validate_repository(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    try:
        manifest = load_toml(root / "harness" / "manifest.toml")
        repository = manifest["repository"]
    except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        return [f"cannot load repository contract from harness/manifest.toml: {exc}"]

    for item in repository.get("required_paths", []):
        try:
            path = repository_path(item, root)
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
            continue
        if not path.exists():
            errors.append(f"repository contract is missing required path: {item}")

    baseline = list((root / "docs" / "baseline").glob("*.md"))
    baseline_minimum = repository.get("baseline_minimum")
    if not isinstance(baseline_minimum, int) or len(baseline) < baseline_minimum:
        errors.append(
            f"expected at least {baseline_minimum} baseline Markdown files; found {len(baseline)}"
        )

    adrs = sorted((root / "docs" / "adr").glob("[0-9][0-9][0-9]-*.md"))
    expected_adrs = repository.get("accepted_adr_count")
    if len(adrs) != expected_adrs:
        errors.append(f"expected {expected_adrs} accepted ADRs; found {len(adrs)}")
    for adr in adrs:
        if "- Status: Accepted" not in adr.read_text(encoding="utf-8"):
            errors.append(f"baseline ADR is not recorded as Accepted: {relative_path(adr, root)}")

    import_boundaries = manifest.get("import_boundaries")
    if isinstance(import_boundaries, str):
        try:
            boundary_config = load_toml(repository_path(import_boundaries, root))
            errors.extend(validate_import_boundaries(root, boundary_config))
        except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"cannot load import-boundary contract: {exc}")
    else:
        errors.append("manifest.import_boundaries must be a repository path")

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


def load_task(path: str | Path, root: Path = ROOT) -> tuple[dict[str, Any], Path]:
    task_path = repository_path(path, root)
    if not task_path.is_file():
        raise ValueError(f"task contract does not exist: {path}")
    try:
        return load_toml(task_path), task_path
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"task contract is not valid TOML: {exc}") from exc


def resolve_context(
    task: dict[str, Any],
    manifest: dict[str, Any],
    context_map: dict[str, Any],
) -> list[dict[str, str]]:
    candidates: list[tuple[str, str]] = []
    candidates.extend((path, "global invariant") for path in manifest.get("global_context", []))

    task_type = task.get("type")
    if task_type in context_map.get("task_types", {}):
        candidates.extend(
            (path, f"task type: {task_type}")
            for path in context_map["task_types"][task_type].get("paths", [])
        )
    for module in task.get("modules", []):
        if module in context_map.get("modules", {}):
            candidates.extend(
                (path, f"module: {module}")
                for path in context_map["modules"][module].get("paths", [])
            )
    candidates.extend(
        (path, "task-required context") for path in task.get("context", {}).get("required", [])
    )

    resolved: list[dict[str, str]] = []
    seen: set[str] = set()
    for path, reason in candidates:
        if path not in seen:
            seen.add(path)
            resolved.append({"path": path, "reason": reason})
    return resolved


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

    if args.task:
        try:
            manifest = load_toml(MANIFEST_PATH)
            context_map = load_toml(repository_path(manifest["context_map"]))
            task, _ = load_task(args.task)
            errors.extend(validate_task_data(task, manifest, context_map, ROOT))
        except (KeyError, OSError, ValueError, tomllib.TOMLDecodeError) as exc:
            errors.append(str(exc))
    if args.state:
        try:
            state = load_toml(repository_path(args.state))
            errors.extend(validate_state_data(state, ROOT))
        except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
            errors.append(str(exc))

    if errors:
        print_errors("Validation", errors)
        return 1
    print(f"ResearchMAP {args.target} validation passed.")
    return 0


def command_context(args: argparse.Namespace) -> int:
    try:
        manifest = load_toml(MANIFEST_PATH)
        context_map = load_toml(repository_path(manifest["context_map"]))
        task, task_path = load_task(args.task)
    except (KeyError, OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print_errors("Context routing", [str(exc)])
        return 1

    errors = validate_task_data(task, manifest, context_map, ROOT)
    if errors:
        print_errors("Task contract validation", errors)
        return 1

    route = resolve_context(task, manifest, context_map)
    for item in route:
        if not repository_path(item["path"]).is_file():
            errors.append(f"resolved context path does not exist: {item['path']}")
    if errors:
        print_errors("Context routing", errors)
        return 1

    payload = {
        "task": task["id"],
        "contract": relative_path(task_path),
        "context": route,
        "skills": task["skills"],
        "risk": task["risk"],
        "human_gates": task["human_gates"],
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Context route for {task['id']} ({task['title']}):")
        for item in route:
            print(f"- {item['path']} [{item['reason']}]")
        print("Canonical skills:")
        for skill in task["skills"]:
            print(f"- .agents/skills/{skill}/SKILL.md")
        print(f"Risk: {task['risk']}; human gates: {', '.join(task['human_gates'])}")
        if task.get("open_decisions"):
            print("Warning: open decisions remain; affected implementation must stop.", file=sys.stderr)
    return 0


def command_draft_task(args: argparse.Namespace) -> int:
    try:
        event_path = Path(args.event).resolve()
        with event_path.open("r", encoding="utf-8") as handle:
            event = json.load(handle)
        manifest = load_toml(MANIFEST_PATH)
        context_map = load_toml(repository_path(manifest["context_map"]))
        task, errors = task_from_issue_event(event, manifest, context_map, ROOT)
    except (KeyError, OSError, ValueError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        task, errors = {}, [f"cannot generate task draft: {exc}"]

    feedback = render_issue_feedback(task, errors)
    if args.feedback:
        Path(args.feedback).write_text(feedback, encoding="utf-8")
    if errors:
        print_errors("Issue task-contract generation", errors)
        if not args.feedback:
            print(feedback, end="")
        return 1

    rendered = render_task_toml(task)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


def run_harness_tests() -> int:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests/harness",
            "-p",
            "test_*.py",
            "-v",
        ],
        cwd=ROOT,
        check=False,
    )
    return completed.returncode


def command_verify(args: argparse.Namespace) -> int:
    errors: list[str] = []
    if args.scope in {"harness", "all"}:
        print("[verify] Harness contracts and adapters")
        errors.extend(validate_harness(ROOT))
        if not errors:
            print("[verify] Harness unit tests")
            if run_harness_tests() != 0:
                errors.append("Harness unit tests failed")
    if args.scope in {"repository", "all"}:
        print("[verify] Repository contract")
        errors.extend(validate_repository(ROOT))

    if errors:
        print_errors("Verification", errors)
        return 1
    print(f"ResearchMAP {args.scope} verification passed.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    validate = commands.add_parser("validate", help="validate harness or repository contracts")
    validate.add_argument("--target", choices=("harness", "repository", "all"), default="all")
    validate.add_argument("--task", help="additional task TOML contract to validate")
    validate.add_argument("--state", help="additional task-state TOML record to validate")
    validate.set_defaults(handler=command_validate)

    context = commands.add_parser("context", help="resolve minimum safe context for a task")
    context.add_argument("--task", required=True, help="task TOML contract inside the repository")
    context.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    context.set_defaults(handler=command_context)

    draft_task = commands.add_parser(
        "draft-task",
        help="generate and validate a draft task contract from a GitHub issue event",
    )
    draft_task.add_argument("--event", required=True, help="GitHub issues event JSON")
    draft_task.add_argument("--output", help="write valid draft TOML to this path")
    draft_task.add_argument("--feedback", help="write issue feedback Markdown to this path")
    draft_task.set_defaults(handler=command_draft_task)

    verify = commands.add_parser("verify", help="run deterministic verification")
    verify.add_argument("--scope", choices=("harness", "repository", "all"), default="all")
    verify.set_defaults(handler=command_verify)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
