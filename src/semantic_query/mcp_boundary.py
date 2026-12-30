"""Constrain FastMCP tool inputs and keep caller data out of error channels."""

import logging
from contextlib import ExitStack

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.utilities.func_metadata import FuncMetadata
from pydantic import ValidationError

from .budget import BudgetExceeded

# Only fixed messages. Never forward an exception, file name, unknown tool or argument.
_REASONS = {
    "comparison requires explicit scope": "SQ_SCOPE supply exact conditions via filter_dataset",
    "unknown scan": "SQ_CURSOR unknown scan",
    "unknown scan or changed plan": "SQ_CURSOR unknown scan or changed plan",
    "scan is already in progress": "SQ_BUSY scan is already in progress",
    "private storage changed or unavailable": "SQ_STORAGE private storage unavailable",
    "private storage": "SQ_STORAGE private storage unavailable",
    "unknown snapshot": "SQ_DATASET unknown snapshot",
    "snapshot limit": "SQ_LIMIT snapshot limit",
    "snapshot limit; open a new session": "SQ_LIMIT open a new session",
    "hybrid unavailable": "SQ_RETRIEVAL hybrid unavailable",
    "potentially sensitive text": "SQ_PRIVACY model input rejected",
    "model call budget exhausted before planning": "SQ_BUDGET insufficient calls",
    "configure a separate approved review model": "SQ_REVIEW distinct reviewer required",
    "context review disabled": "SQ_REVIEW context review disabled",
    "page size 1 to 20": "SQ_ARGUMENT page size 1 to 20",
    "resume requires frozen plan and hash": "SQ_CURSOR frozen plan and hash required",
}


class StrictInputs(FuncMetadata):
    def pre_parse_json(self, data):
        # SDK normally decodes JSON-looking strings a second time. A natural
        # language query must stay a string, and misspelled options must fail.
        self.arg_model.model_validate(data, strict=True, extra="forbid")
        return data


class _PrivateDiagnostics(logging.Filter):
    def filter(self, record):
        # The SDK logs unknown tool names before dispatch and invalid envelopes
        # via the root logger. Keep severity and location but not request data.
        if record.name == "root" or record.name.startswith("mcp."):
            record.msg = "SQ_PROTOCOL MCP diagnostic"
            record.args = ()
            record.exc_info = record.exc_text = record.stack_info = None
        return True


def _reason(exc):
    cause = exc.__cause__ if isinstance(exc, ToolError) else exc
    if isinstance(cause, ValidationError):
        return "SQ_ARGUMENT invalid tool arguments"
    if isinstance(cause, BudgetExceeded):
        return "SQ_BUDGET insufficient calls"
    if (
        type(cause) is ValueError
        and len(cause.args) == 1
        and type(cause.args[0]) is str
    ):
        return _REASONS.get(
            cause.args[0], "SQ_REJECTED check scope, arguments and configuration"
        )
    return "SQ_FAILURE tool unavailable or execution failed"


class SemanticMCP(FastMCP):
    def configure_inputs(self):
        # Single adapter for the pinned FastMCP registration API. Keep the
        # SDK's generated argument models, invocation and output conversion.
        for tool in self._tool_manager.list_tools():
            metadata = tool.fn_metadata
            tool.fn_metadata = StrictInputs(
                **{
                    field: getattr(metadata, field)
                    for field in FuncMetadata.model_fields
                }
            )
            tool.parameters = dict(tool.parameters, additionalProperties=False)

    async def call_tool(self, name, arguments):
        try:
            return await super().call_tool(name, arguments)
        except Exception as exc:
            message = _reason(exc)
        # Raise outside the handler to avoid retaining the original exception chain.
        raise ToolError(message)

    async def run_stdio_async(self):
        with ExitStack() as cleanup:
            diagnostics = _PrivateDiagnostics()
            for handler in logging.getLogger().handlers:
                handler.addFilter(diagnostics)
                cleanup.callback(handler.removeFilter, diagnostics)
            await super().run_stdio_async()
