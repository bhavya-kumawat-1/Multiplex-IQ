"""Stateless wrappers over the Azure Databricks Genie Conversation API.

The Genie Conversation API is asynchronous: asking a question returns
identifiers and a non-terminal ``status``; the caller polls until the status is
terminal. These wrappers keep that model explicit so they can be driven by an
agent (Microsoft Agent Framework) that owns the polling loop.

Two layers are provided:

* :class:`GenieClient` — a thin, stateless HTTP client over the raw REST API.
* :class:`GenieTools` — agent-ready tool methods. Secrets (the Databricks PAT)
  and workspace configuration are bound at construction, so they never appear
  in the tool schema exposed to the model. The model only ever supplies the
  question and the conversation identifiers returned by a previous call.

Reference: https://learn.microsoft.com/azure/databricks/genie/conversation-api
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import requests

__all__ = [
    "TERMINAL_STATUSES",
    "GenieError",
    "GenieConfig",
    "GenieClient",
    "GenieTools",
]

# Statuses that mean the message is final and polling must stop.
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"COMPLETED", "FAILED", "CANCELLED", "QUERY_RESULT_EXPIRED"}
)


class GenieError(RuntimeError):
    """Raised when the Genie API returns an error response."""


@dataclass(frozen=True)
class GenieConfig:
    """Connection settings for a single Genie space.

    Attributes:
        host: Databricks workspace URL, e.g. ``https://adb-123.4.azuredatabricks.net``.
        space_id: The Genie space (agent) identifier.
        token: A Databricks personal access token (PAT) used as a bearer token.
        timeout: Per-request timeout in seconds.
    """

    host: str
    space_id: str
    token: str
    timeout: float = 30.0

    @classmethod
    def from_env(cls) -> "GenieConfig":
        """Build a config from ``DATABRICKS_HOST``, ``DATABRICKS_GENIE_SPACE_ID`` and ``DATABRICKS_TOKEN``."""
        try:
            host = os.environ["DATABRICKS_HOST"]
            space_id = os.environ["DATABRICKS_GENIE_SPACE_ID"]
            token = os.environ["DATABRICKS_TOKEN"]
        except KeyError as exc:  # boundary: missing configuration
            raise GenieError(f"Missing required environment variable: {exc.args[0]}") from exc
        host = host.strip().rstrip("/")
        if not host.startswith(("http://", "https://")):
            host = f"https://{host}"
        return cls(host=host, space_id=space_id.strip(), token=token.strip())


class GenieClient:
    """Stateless HTTP client for the Genie Conversation API.

    Each method maps to a single REST call and returns the parsed JSON body.
    The client holds only immutable configuration, never conversation state.
    """

    def __init__(self, config: GenieConfig) -> None:
        self._config = config
        self._base = f"{config.host.rstrip('/')}/api/2.0/genie/spaces/{config.space_id}"

    # -- raw endpoints ---------------------------------------------------

    def start_conversation(self, content: str) -> dict[str, Any]:
        """Start a new conversation with an initial question.

        Returns the raw payload containing ``conversation`` and ``message`` objects.
        """
        return self._post("/start-conversation", {"content": content})

    def create_message(self, conversation_id: str, content: str) -> dict[str, Any]:
        """Ask a follow-up question in an existing conversation."""
        return self._post(
            f"/conversations/{conversation_id}/messages", {"content": content}
        )

    def get_message(self, conversation_id: str, message_id: str) -> dict[str, Any]:
        """Fetch the current state of a message (used for polling)."""
        return self._get(
            f"/conversations/{conversation_id}/messages/{message_id}"
        )

    def get_query_result(
        self, conversation_id: str, message_id: str, attachment_id: str
    ) -> dict[str, Any]:
        """Fetch the tabular result for a query attachment of a completed message."""
        return self._get(
            f"/conversations/{conversation_id}/messages/{message_id}"
            f"/attachments/{attachment_id}/query-result"
        )

    # -- HTTP plumbing ---------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._config.token}",
            "Content-Type": "application/json",
        }

    def _get(self, path: str) -> dict[str, Any]:
        response = requests.get(
            self._base + path, headers=self._headers(), timeout=self._config.timeout
        )
        return self._parse(response)

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = requests.post(
            self._base + path,
            headers=self._headers(),
            json=body,
            timeout=self._config.timeout,
        )
        return self._parse(response)

    @staticmethod
    def _parse(response: requests.Response) -> dict[str, Any]:
        if not response.ok:
            raise GenieError(
                f"Genie API request failed ({response.status_code}): {response.text}"
            )
        return response.json()


def _summarize_message(
    message: dict[str, Any], conversation_id: str
) -> dict[str, Any]:
    """Normalize a Genie ``message`` object into a compact, model-friendly dict.

    Extracts the answer text and the generated SQL/query attachment (if any) so
    the caller does not have to walk the nested ``attachments`` structure.
    """
    status = message.get("status")
    summary: dict[str, Any] = {
        "conversation_id": conversation_id,
        "message_id": message.get("id"),
        "status": status,
        "is_terminal": status in TERMINAL_STATUSES,
        "answer": None,
        "query": None,
        "error": message.get("error"),
    }

    for attachment in message.get("attachments") or []:
        text = attachment.get("text")
        if text and text.get("content") and summary["answer"] is None:
            summary["answer"] = text["content"]

        query = attachment.get("query")
        if query and summary["query"] is None:
            summary["query"] = {
                "attachment_id": attachment.get("attachment_id"),
                "sql": query.get("query"),
                "description": query.get("description"),
            }

    return summary


class GenieTools:
    """Agent-facing Genie tools with the PAT and space bound at construction.

    Genie is slow and rate-limited, so the tools follow a start-then-poll
    pattern rather than blocking: :meth:`query_genie` submits the question and
    returns identifiers plus an initial status; the agent then calls
    :meth:`poll_genie` with those identifiers until ``is_terminal`` is ``True``.
    """

    def __init__(self, config: GenieConfig) -> None:
        self._client = GenieClient(config)

    @classmethod
    def from_env(cls) -> "GenieTools":
        """Construct from ``DATABRICKS_HOST``/``DATABRICKS_GENIE_SPACE_ID``/``DATABRICKS_TOKEN``."""
        return cls(GenieConfig.from_env())

    def query_genie(self, question: str) -> dict[str, Any]:
        """Ask the Genie structured-data agent a question.

        Use for structured data such as the bid register, bid values, outcomes,
        counts and trends. Ask one complete question rather than several partial
        ones. This starts a new conversation and returns immediately without
        waiting for the answer.

        Args:
            question: A single, complete natural-language question.

        Returns:
            A dict with ``conversation_id``, ``message_id``, ``status`` and
            ``is_terminal``. If ``is_terminal`` is ``False``, call
            ``poll_genie`` with the returned identifiers until it becomes
            ``True``.
        """
        payload = self._client.start_conversation(question)
        conversation = payload.get("conversation") or {}
        message = payload.get("message") or {}
        conversation_id = conversation.get("id") or message.get("conversation_id")
        return _summarize_message(message, conversation_id)

    def poll_genie(self, conversation_id: str, message_id: str) -> dict[str, Any]:
        """Check the status of a Genie question and fetch its result when ready.

        Pass the ``conversation_id`` and ``message_id`` returned by
        ``query_genie`` (or ``follow_up_genie``) exactly as given. Keep polling
        while ``is_terminal`` is ``False``. When the message completes and
        produced a query, the tabular result is included under ``result``.

        Args:
            conversation_id: The conversation identifier from a previous call.
            message_id: The message identifier from a previous call.

        Returns:
            A normalized message summary. When terminal and a query ran, adds a
            ``result`` dict with ``columns`` and ``rows``.
        """
        message = self._client.get_message(conversation_id, message_id)
        summary = _summarize_message(message, conversation_id)

        query = summary.get("query")
        if summary["is_terminal"] and summary["status"] == "COMPLETED" and query:
            attachment_id = query.get("attachment_id")
            if attachment_id:
                result = self._client.get_query_result(
                    conversation_id, message_id, attachment_id
                )
                summary["result"] = _extract_table(result)

        return summary

    def follow_up_genie(self, conversation_id: str, question: str) -> dict[str, Any]:
        """Ask a follow-up question in an existing Genie conversation.

        Reuses prior context. Returns identifiers and status just like
        ``query_genie``; poll with ``poll_genie`` until terminal.

        Args:
            conversation_id: The conversation to continue.
            question: The follow-up question.
        """
        message = self._client.create_message(conversation_id, question)
        return _summarize_message(message, conversation_id)


def _extract_table(query_result: dict[str, Any]) -> dict[str, Any]:
    """Flatten a Genie ``statement_response`` into ``columns`` and ``rows``."""
    statement = query_result.get("statement_response") or {}
    manifest = statement.get("manifest") or {}
    schema = manifest.get("schema") or {}
    columns = [col.get("name") for col in schema.get("columns") or []]
    rows = (statement.get("result") or {}).get("data_array") or []
    return {
        "columns": columns,
        "rows": rows,
        "row_count": manifest.get("total_row_count", len(rows)),
    }
