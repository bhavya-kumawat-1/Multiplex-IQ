"""Assemble the Multiplex IQ agent with the Microsoft Agent Framework.

The agent is backed by an Azure AI Foundry model and grounded by two tool sets:

* Databricks Genie (`query_genie` / `poll_genie` / `follow_up_genie`) for
  structured bid data.
* SharePoint retrieval (`search_sharepoint`) for qualitative bid documents.

Secrets are bound to the tools at construction, so the model never sees the
Databricks PAT or the Microsoft Graph access token. The Graph token is a
per-user delegated token, so :func:`create_agent` takes it as an argument and
each call produces an independently configured agent.
"""

from __future__ import annotations

import os
from pathlib import Path

from agent_framework import Agent
from agent_framework_foundry import FoundryChatClient
from azure.identity import ManagedIdentityCredential 

from core.env import load_env
from core.observability import setup_observability
from core.tools.copilot_retrieval import RetrievalConfig, SharePointRetrievalTool
from core.tools.databricks_genie import GenieTools

INSTRUCTIONS_PATH = Path(__file__).resolve().parent / "instructions.md"

AGENT_NAME = "Multiplex IQ"
AGENT_DESCRIPTION = "Bid intelligence assistant for Multiplex, a global construction contractor."


def _load_instructions(sharepoint_site: str) -> str:
    """Read the system prompt and inject the SharePoint site identifier."""
    text = INSTRUCTIONS_PATH.read_text(encoding="utf-8")
    return text.replace("{SITE_ID}", sharepoint_site)


def create_agent(
    graph_access_token: str | None = None,
    *,
    credential: ManagedIdentityCredential  | None = None,
) -> Agent:
    """Build a configured Multiplex IQ agent.

    Args:
        graph_access_token: A delegated Microsoft Graph bearer token for the
            current user (needs ``Files.Read.All`` and ``Sites.Read.All``).
            Defaults to the ``GRAPH_ACCESS_TOKEN`` environment variable. When a
            token is available, the ``search_sharepoint`` tool is registered and
            scoped to the ``SHAREPOINT_SITE``; otherwise only the Genie tools
            are registered.
        credential: Azure credential for the Foundry model. Defaults to
            :class:`ManagedIdentityCredential`.

    Returns:
        A ready-to-run :class:`agent_framework.Agent`.
    """
    load_env()

    sharepoint_site = os.environ["SHAREPOINT_SITE"]
    graph_access_token = graph_access_token or os.environ.get("GRAPH_ACCESS_TOKEN")

    genie = GenieTools.from_env()
    tools = [genie.query_genie, genie.poll_genie, genie.follow_up_genie]

    if graph_access_token:
        sharepoint = SharePointRetrievalTool(
            RetrievalConfig(access_token=graph_access_token),
            default_filter_expression=f'path:"{sharepoint_site}"',
        )
        tools.append(sharepoint.search_sharepoint)

    client = FoundryChatClient(
        project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
        model=os.environ["FOUNDRY_MODEL"],
        credential=credential or ManagedIdentityCredential(),
    )

    return Agent(
        client=client,
        instructions=_load_instructions(sharepoint_site),
        name=AGENT_NAME,
        description=AGENT_DESCRIPTION,
        tools=tools,
    )


async def _demo() -> None:
    """Run a single sample question. Requires Azure sign-in and a Graph token."""
    setup_observability()
    agent = create_agent()
    async with agent:
        response = await agent.run(
            "What are the key risks on the Pinewood bid?"
        )
        print(response)


if __name__ == "__main__":
    import asyncio

    load_env()
    asyncio.run(_demo())
