# Multiplex IQ

Multiplex IQ is a bid intelligence agent for construction tenders, grounded in Databricks Genie (structured bid data) and SharePoint (bid documents). It is built on the Microsoft Agent Framework and Azure AI Foundry, and the same core agent is deployed across three surfaces: an Azure Functions bot, a Foundry hosted agent, and Foundry prompt agents.

## How it fits together

The agent is built in [core/](core) with the Microsoft Agent Framework — a single `create_agent()` that wires the Foundry chat client, the system prompt and the tools. Each folder under [surfaces/](surfaces) is a different way of shipping that same agent, so tools, instructions and model configuration never fork between hosting models.

## Repository layout

| Path | Purpose |
| --- | --- |
| [core/agent.py](core/agent.py) | Builds the `Agent` with the Microsoft Agent Framework — Foundry chat client, instructions, tool registration |
| [core/instructions.md](core/instructions.md) | System prompt (the `{SITE_ID}` placeholder is injected at build time) |
| [core/env.py](core/env.py) | Loads the repo-root `.env` into the process environment |
| [core/observability.py](core/observability.py) | OpenTelemetry → Application Insights wiring |
| [core/tools/databricks_genie.py](core/tools/databricks_genie.py) | `query_genie` / `poll_genie` / `follow_up_genie` against the bid register |
| [core/tools/copilot_retrieval.py](core/tools/copilot_retrieval.py) | `search_sharepoint` over bid documents |
| [surfaces/function/](surfaces/function) | Azure Functions app — Bot Framework endpoint + plain HTTP endpoint |
| [surfaces/hosted/](surfaces/hosted) | Foundry hosted agent (containerised, deployed with `azd`) |
| [surfaces/prompt/](surfaces/prompt) | Foundry prompt agents — instructions for portals that supply their own tools |

`core/` is vendored into each surface at deploy time by that surface's `deploy.sh`, so the surfaces stay in sync with a single source of truth.

## Tools

Both tools are thin wrappers over REST APIs. Each is split into two layers: a stateless HTTP client that maps one method to one endpoint, and an agent-ready tool class that binds secrets and configuration at construction — so credentials never appear in the tool schema exposed to the model.

**Databricks Genie** — wraps the [Databricks Genie Conversation API](https://learn.microsoft.com/azure/databricks/genie/conversation-api) (`/api/2.0/genie/spaces/{space_id}`) over `requests`. The API is asynchronous: `query_genie` calls `start-conversation`, `poll_genie` fetches the message until it reaches a terminal status and then pulls the query result, and `follow_up_genie` posts a new message into an existing conversation. The agent owns the polling loop. Used for anything numeric or filterable over the bid register — win rates, margins, statuses, team allocations — across `fact_bids`, `dim_clients`, `dim_projects`, `fact_bid_work_packages` and `fact_bid_team_assignments`.

**SharePoint retrieval** — wraps the [Microsoft 365 Copilot Retrieval API](https://learn.microsoft.com/microsoft-365-copilot/extensibility/api/copilotroot-retrieval) (`POST /copilot/retrieval` on Microsoft Graph) over `requests`. It returns text extracts from SharePoint that the calling user can access, respecting tenant access controls, and is scoped to `SHAREPOINT_SITE` through a bound KQL `filterExpression`. It needs a delegated Graph token with `Files.Read.All` and `Sites.Read.All`; because that token is per-user, `create_agent()` accepts it as an argument and each call yields an independently configured agent. Without a token, the agent starts with the Genie tools only.

## Prerequisites

- Python 3.13+
- [uv](https://docs.astral.sh/uv/) for dependency management
- Azure CLI, signed in (`az login`) — `DefaultAzureCredential` authenticates to the Foundry model
- Azure Functions Core Tools (`func`) for the Functions surface
- Azure Developer CLI (`azd`) for the hosted surface

## Configuration

Copy [.env.example](.env.example) to `.env` in the repo root and fill in the values:

```bash
cp .env.example .env
```

| Variable | Purpose |
| --- | --- |
| `FOUNDRY_PROJECT_ENDPOINT` | Azure AI Foundry project endpoint |
| `FOUNDRY_MODEL` | Model deployment name |
| `DATABRICKS_HOST` | Databricks workspace URL |
| `DATABRICKS_GENIE_SPACE_ID` | Genie space identifier |
| `DATABRICKS_TOKEN` | Databricks personal access token |
| `SHAREPOINT_SITE` | Site the retrieval tool is scoped to |
| `GRAPH_ACCESS_TOKEN` | Delegated Graph token (`Files.Read.All`, `Sites.Read.All`) — optional |
| `GRAPH_API_BASE_URL` | Overrides the Graph endpoint base — optional |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Enables telemetry export — optional |
| `ENABLE_SENSITIVE_DATA` | Captures message content and tool arguments in telemetry — keep off in production |
| `FUNCTION_APP_NAME`, `RESOURCE_GROUP` | Targets for the Functions deploy script |
| `MicrosoftApp*` | Bot Framework registration for the Functions surface |

Without `GRAPH_ACCESS_TOKEN` the agent starts with the Genie tools only.

## Run locally

```bash
uv sync
az login
uv run python -m core.agent
```

That executes the demo in [core/agent.py](core/agent.py#L90), which asks a single sample question and prints the response.

## Deploy

### Azure Functions surface

Exposes two endpoints: `/api/messages` for Bot Framework channels (Teams), and `/api/multiplex-iq-agent` for direct HTTP calls with a `prompt` body.

```bash
./surfaces/function/deploy.sh
```

The script vendors `core/`, exports `requirements.txt` from the uv lock, pushes `.env` values as app settings, and publishes with a remote build. Set `FUNCTION_APP_NAME` and `RESOURCE_GROUP` in `.env` first.

`/api/multiplex-iq-agent` runs at `AuthLevel.FUNCTION`, so every call must carry the Function App key in the `x-functions-key` header. The optional `X-Graph-Token` header carries the caller's delegated Graph token and determines whether the SharePoint tool is available for that request. Channel registration is covered in [surfaces/function/bot-service-setup.md](surfaces/function/bot-service-setup.md).

### Foundry hosted surface

```bash
./surfaces/hosted/agent-framework-agent-with-local-tools-responses/deploy.sh
```

Runs from the repo root. It vendors `core/` (excluding `observability.py`, since the Foundry runtime handles telemetry), then runs `azd deploy`. Environment values reach the container through `azd` substitution in `azure.yaml` — no `.env` is ever built into the image.

## Observability

[core/observability.py](core/observability.py) configures Azure Monitor and enables Agent Framework instrumentation, which emits agent runs, model calls and tool invocations using the OpenTelemetry GenAI semantic conventions. If `APPLICATIONINSIGHTS_CONNECTION_STRING` is unset, telemetry is skipped and the app still runs.
