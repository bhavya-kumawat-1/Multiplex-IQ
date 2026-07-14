"""Stateless wrappers over the Microsoft 365 Copilot Retrieval API.

The Retrieval API returns relevant text extracts from SharePoint, OneDrive and
Copilot connectors that the calling user can access, respecting the tenant's
access controls. These wrappers expose it to an agent (Microsoft Agent
Framework) for grounding.

Two layers are provided:

* :class:`RetrievalClient` — a thin, stateless HTTP client over the raw REST
  endpoint (``POST /copilot/retrieval``).
* :class:`SharePointRetrievalTool` — an agent-ready tool. The Microsoft Graph
  access token is bound at construction so it never appears in the tool schema
  exposed to the model. A default ``filterExpression`` can also be bound to
  restrict retrieval to a single SharePoint site.

Auth: a delegated Microsoft Graph bearer token with ``Files.Read.All`` and
``Sites.Read.All`` (plus ``ExternalItem.Read.All`` for Copilot connectors).

Reference: https://learn.microsoft.com/microsoft-365-copilot/extensibility/api/copilotroot-retrieval
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import requests

__all__ = [
    "DATA_SOURCES",
    "RetrievalError",
    "RetrievalConfig",
    "RetrievalClient",
    "SharePointRetrievalTool",
]

# Accepted values for the ``dataSource`` request parameter.
DATA_SOURCES: frozenset[str] = frozenset(
    {"sharePoint", "oneDriveBusiness", "externalItem"}
)


class RetrievalError(RuntimeError):
    """Raised when the Retrieval API returns an error response."""


@dataclass(frozen=True)
class RetrievalConfig:
    """Settings for calling the Retrieval API.

    Attributes:
        access_token: A delegated Microsoft Graph bearer token for the user.
        base_url: Graph endpoint base, defaults to the beta ``/copilot`` root.
        timeout: Per-request timeout in seconds.
    """

    access_token: str
    base_url: str = "https://graph.microsoft.com/beta"
    timeout: float = 30.0

    @classmethod
    def from_env(cls) -> "RetrievalConfig":
        """Build a config from the ``GRAPH_ACCESS_TOKEN`` environment variable.

        Optionally overrides ``base_url`` from ``GRAPH_API_BASE_URL``.
        """
        try:
            access_token = os.environ["GRAPH_ACCESS_TOKEN"]
        except KeyError as exc:  # boundary: missing configuration
            raise RetrievalError(
                f"Missing required environment variable: {exc.args[0]}"
            ) from exc
        if not access_token.strip():
            raise RetrievalError("GRAPH_ACCESS_TOKEN is set but empty.")
        base_url = os.environ.get("GRAPH_API_BASE_URL", cls.base_url)
        return cls(access_token=access_token, base_url=base_url)


class RetrievalClient:
    """Stateless HTTP client for the Copilot Retrieval API."""

    def __init__(self, config: RetrievalConfig) -> None:
        self._config = config
        self._url = f"{config.base_url.rstrip('/')}/copilot/retrieval"

    def retrieve(
        self,
        query_string: str,
        data_source: str = "sharePoint",
        filter_expression: str | None = None,
        resource_metadata: list[str] | None = None,
        maximum_number_of_results: int | None = None,
    ) -> dict[str, Any]:
        """Call ``POST /copilot/retrieval`` and return the parsed JSON body.

        Args:
            query_string: Natural-language query (max 1,500 characters).
            data_source: One of ``sharePoint``, ``oneDriveBusiness`` or ``externalItem``.
            filter_expression: Optional KQL expression to scope the retrieval.
            resource_metadata: Optional metadata fields to return per hit.
            maximum_number_of_results: Optional cap between 1 and 25.
        """
        if data_source not in DATA_SOURCES:
            raise RetrievalError(
                f"Invalid data_source {data_source!r}; expected one of {sorted(DATA_SOURCES)}"
            )

        body: dict[str, Any] = {
            "queryString": query_string,
            "dataSource": data_source,
        }
        if filter_expression:
            body["filterExpression"] = filter_expression
        if resource_metadata:
            body["resourceMetadata"] = list(resource_metadata)
        if maximum_number_of_results is not None:
            body["maximumNumberOfResults"] = maximum_number_of_results

        response = requests.post(
            self._url,
            headers={
                "Authorization": f"Bearer {self._config.access_token}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=self._config.timeout,
        )
        if not response.ok:
            raise RetrievalError(
                f"Retrieval API request failed ({response.status_code}): {response.text}"
            )
        return response.json()


def _summarize_hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize ``retrievalHits`` into a compact, model-friendly list.

    Flattens each hit to its URL, resource type, extract texts, requested
    metadata and sensitivity-label display name.
    """
    hits: list[dict[str, Any]] = []
    for hit in payload.get("retrievalHits") or []:
        extracts = [
            extract.get("text")
            for extract in hit.get("extracts") or []
            if extract.get("text")
        ]
        sensitivity = hit.get("sensitivityLabel") or {}
        hits.append(
            {
                "web_url": hit.get("webUrl"),
                "resource_type": hit.get("resourceType"),
                "extracts": extracts,
                "metadata": hit.get("resourceMetadata") or {},
                "sensitivity_label": sensitivity.get("displayName"),
            }
        )
    return hits


class SharePointRetrievalTool:
    """Agent-facing SharePoint retrieval tool with the Graph token bound.

    The Microsoft Graph access token is bound at construction and is never
    exposed to the model. An optional ``default_filter_expression`` restricts
    every query to a fixed scope (for example a single site via
    ``SiteID:"..."`` or ``path:"..."``).
    """

    def __init__(
        self,
        config: RetrievalConfig,
        default_filter_expression: str | None = None,
        default_resource_metadata: tuple[str, ...] = ("title", "author"),
    ) -> None:
        self._client = RetrievalClient(config)
        self._default_filter = default_filter_expression
        self._default_metadata = list(default_resource_metadata)

    def search_sharepoint(
        self,
        query: str,
        filter_expression: str | None = None,
        max_results: int = 10,
    ) -> dict[str, Any]:
        """Retrieve relevant text extracts from SharePoint to ground an answer.

        Use for qualitative bid content: documents, reviews, tender packs,
        lessons learned and win strategies. Results are unordered text extracts
        the user is allowed to see; cite the returned ``web_url`` for each claim.

        Args:
            query: A single, context-rich natural-language sentence (max 1,500
                characters). Avoid generic queries and spelling errors.
            filter_expression: Optional KQL to further scope results (for
                example ``FileType:"pdf"`` or ``Author:"Megan Bowen"``). It is
                combined with any site scope configured on the tool.
            max_results: Maximum number of documents to return (1-25).

        Returns:
            A dict with ``hits``: a list of ``{web_url, resource_type, extracts,
            metadata, sensitivity_label}`` entries.
        """
        scoped_filter = _combine_filters(self._default_filter, filter_expression)
        payload = self._client.retrieve(
            query_string=query,
            data_source="sharePoint",
            filter_expression=scoped_filter,
            resource_metadata=self._default_metadata,
            maximum_number_of_results=max_results,
        )
        return {"hits": _summarize_hits(payload)}


def _combine_filters(base: str | None, extra: str | None) -> str | None:
    """Combine two KQL filter expressions with ``AND``, ignoring empty ones."""
    parts = [part for part in (base, extra) if part]
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return " AND ".join(f"({part})" for part in parts)
