"""Validate tool calls against their schema before anything executes (spec §4.2, §7.2.1)."""

import json
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from enzo.brain.models import ToolCall, ToolResult


@dataclass(frozen=True, slots=True)
class ValidatedCall:
    call: ToolCall
    args: BaseModel


@dataclass(frozen=True, slots=True)
class ToolCallRejection:
    """A call that must not run. ``as_result`` makes it an error result for the brain to fix."""

    call: ToolCall
    reason: str

    def as_result(self) -> ToolResult:
        return ToolResult(
            call_id=self.call.id, name=self.call.name, content=self.reason, is_error=True
        )


def validate_call(
    call: ToolCall, params: Mapping[str, type[BaseModel]]
) -> ValidatedCall | ToolCallRejection:
    """Strictly parse a call's raw JSON arguments. No type coercion, no unknown fields."""
    model = params.get(call.name)
    if model is None:
        available = ", ".join(sorted(params)) or "none"
        return ToolCallRejection(call, f"Unknown tool '{call.name}'. Available tools: {available}.")
    try:
        args = _parse(model, call.arguments_json)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}"
            for err in exc.errors(include_url=False)
        )
        return ToolCallRejection(call, f"Invalid arguments for {call.name}: {problems}.")
    return ValidatedCall(call, args)


def _parse(model: type[BaseModel], arguments: str) -> BaseModel:
    """Some models name every setting and send null for the ones they do not use: a refused null
    counts as left out where there is a default."""
    try:
        return model.model_validate_json(arguments, strict=True)
    except ValidationError as exc:
        refused = {err["loc"][0] for err in exc.errors() if err["loc"]}
        optional = {name for name, field in model.model_fields.items() if not field.is_required()}
        if not refused & optional:
            raise
        given = json.loads(arguments)
        kept = {k: v for k, v in given.items() if v is not None or k not in refused & optional}
        return model.model_validate_json(json.dumps(kept), strict=True)
