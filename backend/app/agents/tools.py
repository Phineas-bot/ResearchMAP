"""MCP tools built from the catalogue and the API's own schema (RM-098, ADR-016).

Each tool's input is its API operation's path and query parameters, plus the JSON body as
`body`. Uploads take base64 content instead. The input schema comes from the OpenAPI
document, so it can never drift from what the API accepts, and results are the API's own
responses. Who may use a tool comes from the route's declared capabilities.
"""

import base64
import binascii
import json
import secrets
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import quote

import mcp_types as types
from fastapi import FastAPI
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from app.agents.catalogue import OPERATIONS, Kind, Operation
from app.agents.dispatch import ApiResponse

_REF_PREFIX = "#/components/schemas/"
_IDEMPOTENCY_SCHEMA: dict[str, Any] = {
    "type": "string",
    "minLength": 8,
    "maxLength": 100,
    "pattern": "^[!-~]+$",
    "description": "Reuse the same key to retry safely. One is generated if you leave it out.",
}
# Fields never echoed back to the agent or shown on the confirmation screen.
SECRET_FIELDS = frozenset({"temporary_password", "password", "new_password", "csrf_token"})


class ToolInputError(Exception):
    """Arguments the API would refuse; reported to the agent without a request."""


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    operation: Operation
    input_schema: dict[str, Any]
    # The capabilities the route declares, if any: one of them is needed to use it.
    capabilities: frozenset[str] | None
    path_params: tuple[str, ...]
    query_params: tuple[str, ...]
    has_body: bool
    validator: Draft202012Validator

    @property
    def name(self) -> str:
        return self.operation.name

    def available_to(self, capabilities: Iterable[str], *, can_write: bool) -> bool:
        if self.operation.kind is not Kind.READ and not can_write:
            return False
        return self.capabilities is None or bool(self.capabilities & set(capabilities))

    def as_tool(self, *, kind: Kind) -> types.Tool:
        """The tool as listed; `kind` is the operation's kind for this connection."""
        description = self.operation.description
        if kind is Kind.CONFIRM:
            description += (
                " This is a decision: it is only prepared, and runs when the user confirms it "
                "in ResearchMAP. The result gives the link to send them."
            )
        return types.Tool(
            name=self.name,
            description=description,
            input_schema=self.input_schema,
            annotations=types.ToolAnnotations(
                read_only_hint=kind is Kind.READ,
                destructive_hint=self.operation.method == "DELETE",
                idempotent_hint=kind is Kind.READ,
                open_world_hint=False,
            ),
        )


@dataclass(frozen=True, slots=True)
class PreparedRequest:
    method: str
    path: str
    query: tuple[tuple[str, str], ...]
    headers: dict[str, str]
    body: bytes
    json_body: Any
    idempotency_key: str | None


def _walk_routes(routes: Iterable[Any], prefix: str = "") -> Iterator[tuple[str, APIRoute]]:
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
            continue
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _walk_routes(inner.routes, prefix + route.include_context.prefix)


def _declared_capabilities(dependant: Any) -> set[str]:
    """Capabilities a route requires through `require_capability` or its any-of form."""
    found: set[str] = set()
    for dependency in dependant.dependencies:
        call: Callable[..., Any] | None = dependency.call
        name = getattr(call, "__qualname__", "")
        if name.startswith(("require_capability.", "require_any_capability.")):
            for cell in getattr(call, "__closure__", None) or ():
                value: object = cell.cell_contents
                items: tuple[object, ...] = (
                    cast(tuple[object, ...], value) if isinstance(value, tuple) else (value,)
                )
                found.update(str(item) for item in items)
        found |= _declared_capabilities(dependency)
    return found


def route_capabilities(app: FastAPI) -> dict[tuple[str, str], frozenset[str] | None]:
    result: dict[tuple[str, str], frozenset[str] | None] = {}
    for path, route in _walk_routes(app.router.routes):
        declared = _declared_capabilities(route.dependant)
        for method in route.methods or ():
            result[(method, path)] = frozenset(declared) if declared else None
    return result


def _rewrite_refs(value: Any, wanted: set[str]) -> Any:
    if isinstance(value, dict):
        rewritten: dict[str, Any] = {}
        for key, item in value.items():
            if key == "$ref" and isinstance(item, str) and item.startswith(_REF_PREFIX):
                name = item[len(_REF_PREFIX) :]
                wanted.add(name)
                rewritten[key] = "#/$defs/" + name
            else:
                rewritten[key] = _rewrite_refs(item, wanted)
        return rewritten
    if isinstance(value, list):
        return [_rewrite_refs(item, wanted) for item in value]
    return value


def _definitions(names: set[str], components: Mapping[str, Any]) -> dict[str, Any]:
    """The named component schemas and everything they reference, as `$defs`."""
    done: dict[str, Any] = {}
    pending = set(names)
    while pending:
        name = pending.pop()
        if name in done:
            continue
        found: set[str] = set()
        done[name] = _rewrite_refs(components[name], found)
        pending |= found - done.keys()
    return done


def _build_tool(
    operation: Operation,
    spec: Mapping[str, Any],
    capabilities: frozenset[str] | None,
) -> ToolDefinition:
    try:
        api = spec["paths"][operation.path][operation.method.lower()]
    except KeyError as error:
        raise LookupError(
            f"{operation.name}: no API operation {operation.method} {operation.path}"
        ) from error
    components = spec.get("components", {}).get("schemas", {})
    wanted: set[str] = set()
    properties: dict[str, Any] = {}
    required: list[str] = []
    path_params: list[str] = []
    query_params: list[str] = []
    for parameter in api.get("parameters", []):
        where = parameter.get("in")
        if where not in {"path", "query"}:
            continue
        name = parameter["name"]
        schema = _rewrite_refs(dict(parameter.get("schema", {})), wanted)
        if parameter.get("description"):
            schema["description"] = parameter["description"]
        properties[name] = schema
        if parameter.get("required"):
            required.append(name)
        (path_params if where == "path" else query_params).append(name)
    has_body = False
    if operation.upload:
        properties["file_name"] = {"type": "string", "minLength": 1, "maxLength": 255}
        properties["media_type"] = {
            "type": "string",
            "description": "For example application/pdf.",
        }
        properties["content_base64"] = {
            "type": "string",
            "contentEncoding": "base64",
            "description": "The file's bytes, base64-encoded.",
        }
        properties["sha256"] = {"type": "string", "pattern": "^[0-9a-fA-F]{64}$"}
        required += ["file_name", "content_base64"]
    else:
        content = (api.get("requestBody") or {}).get("content", {})
        body_schema = (content.get("application/json") or {}).get("schema")
        if body_schema is not None:
            has_body = True
            properties["body"] = _rewrite_refs(dict(cast(Mapping[str, Any], body_schema)), wanted)
            if api["requestBody"].get("required"):
                required.append("body")
    if operation.kind is not Kind.READ:
        properties["idempotency_key"] = dict(_IDEMPOTENCY_SCHEMA)
    input_schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
    if wanted:
        input_schema["$defs"] = _definitions(wanted, components)
    return ToolDefinition(
        operation=operation,
        input_schema=input_schema,
        capabilities=capabilities,
        path_params=tuple(path_params),
        query_params=tuple(query_params),
        has_body=has_body,
        validator=Draft202012Validator(input_schema),
    )


def build_tools(app: FastAPI) -> dict[str, ToolDefinition]:
    """Every catalogue tool, checked against the API it calls."""
    spec = app.openapi()
    capabilities = route_capabilities(app)
    return {
        operation.name: _build_tool(
            operation, spec, capabilities.get((operation.method, operation.path))
        )
        for operation in OPERATIONS
    }


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _multipart(
    *, file_name: str, media_type: str, content: bytes, sha256: str | None
) -> tuple[bytes, str]:
    boundary = "researchmap-" + secrets.token_hex(16)
    safe_name = file_name.replace('"', "").replace("\r", "").replace("\n", "")
    parts = [
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'.encode(),
        f"Content-Type: {media_type}\r\n\r\n".encode(),
        content,
        b"\r\n",
    ]
    if sha256:
        parts += [
            f"--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="sha256"\r\n\r\n',
            sha256.encode(),
            b"\r\n",
        ]
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def prepare_request(
    tool: ToolDefinition, arguments: Mapping[str, Any], *, max_file_bytes: int
) -> PreparedRequest:
    """The API request a tool call stands for; refuses arguments the schema doesn't allow."""
    try:
        tool.validator.validate(dict(arguments))
    except ValidationError as error:
        where = "/".join(str(part) for part in error.absolute_path)
        raise ToolInputError(f"{where or 'input'}: {error.message}") from error
    operation = tool.operation
    path = operation.path
    for name in tool.path_params:
        path = path.replace("{" + name + "}", quote(_text(arguments[name]), safe=""))
    query: list[tuple[str, str]] = []
    for name in tool.query_params:
        value = arguments.get(name)
        if value is None:
            continue
        for item in value if isinstance(value, list) else [value]:
            query.append((name, _text(item)))
    headers: dict[str, str] = {"accept": "application/json"}
    idempotency_key: str | None = None
    if operation.kind is not Kind.READ:
        idempotency_key = str(arguments.get("idempotency_key") or "agent-" + secrets.token_hex(16))
        headers["idempotency-key"] = idempotency_key
    body = b""
    json_body: Any = None
    if operation.upload:
        try:
            content = base64.b64decode(str(arguments["content_base64"]), validate=True)
        except (binascii.Error, ValueError) as error:
            raise ToolInputError("content_base64: this isn't valid base64.") from error
        if len(content) > max_file_bytes:
            raise ToolInputError(
                f"The file is larger than {max_file_bytes // (1024 * 1024)} MB. "
                "Upload it in ResearchMAP instead."
            )
        body, content_type = _multipart(
            file_name=str(arguments["file_name"]),
            media_type=str(arguments.get("media_type") or "application/octet-stream"),
            content=content,
            sha256=arguments.get("sha256"),
        )
        headers["content-type"] = content_type
    elif tool.has_body and "body" in arguments:
        json_body = arguments["body"]
        body = json.dumps(json_body).encode()
        headers["content-type"] = "application/json"
    return PreparedRequest(
        method=operation.method,
        path=path,
        query=tuple(query),
        headers=headers,
        body=body,
        json_body=json_body,
        idempotency_key=idempotency_key,
    )


def without_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: ("[hidden]" if key in SECRET_FIELDS else without_secrets(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [without_secrets(item) for item in value]
    return value


def _json_result(data: Any, *, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
        structured_content=data if isinstance(data, dict) else None,
        is_error=is_error,
    )


def error_result(code: str, message: str) -> types.CallToolResult:
    return _json_result({"error": {"code": code, "message": message}}, is_error=True)


def message_result(data: dict[str, Any]) -> types.CallToolResult:
    return _json_result(data)


def to_result(
    tool: ToolDefinition, response: ApiResponse, *, max_file_bytes: int
) -> types.CallToolResult:
    """The API's response as a tool result: JSON as text, files as base64 resources."""
    if response.status >= 400:
        # The API's own problem, with its HTTP status, exactly as the browser would get it.
        problem: object = response.json() if response.is_json else None
        data: dict[str, Any] = {"status": response.status}
        if isinstance(problem, dict):
            data.update(cast(dict[str, Any], problem))
        return _json_result(without_secrets(data), is_error=True)
    if tool.operation.binary:
        if response.truncated:
            return error_result(
                "file_too_large",
                f"The file is larger than {max_file_bytes // (1024 * 1024)} MB. "
                "Download it in ResearchMAP instead.",
            )
        mime_type = response.content_type.split(";")[0] or "application/octet-stream"
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text",
                    text=json.dumps({"media_type": mime_type, "size_bytes": len(response.body)}),
                ),
                types.EmbeddedResource(
                    type="resource",
                    resource=types.BlobResourceContents(
                        uri=f"researchmap:/{tool.operation.path}",
                        mime_type=mime_type,
                        blob=base64.b64encode(response.body).decode(),
                    ),
                ),
            ],
        )
    if not response.body:
        return message_result({"status": "done"})
    return _json_result(without_secrets(response.json()) if response.is_json else {})
