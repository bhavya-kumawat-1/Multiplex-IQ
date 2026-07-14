"""Configure OpenTelemetry tracing, metrics, and logs for the Multiplex IQ agent.

Telemetry is exported to Azure Application Insights via Azure Monitor. The
Microsoft Agent Framework already auto-instruments agent runs, model calls, and
tool invocations following the OpenTelemetry GenAI semantic conventions; this
module only wires up the exporter and turns instrumentation on.

Sensitive data (chat message content, tool arguments and results) is *not*
captured unless ``ENABLE_SENSITIVE_DATA=true`` is set, which the framework reads
directly. Keep that disabled in production.
"""

from __future__ import annotations

import logging
import os

from agent_framework.observability import enable_instrumentation
from azure.monitor.opentelemetry import configure_azure_monitor

from core.env import load_env

logger = logging.getLogger(__name__)

_CONFIGURED = False


def setup_observability() -> None:
    """Export agent telemetry to Application Insights. Safe to call repeatedly.

    Reads the connection string from ``APPLICATIONINSIGHTS_CONNECTION_STRING``.
    When it is not set, observability is skipped so the app can still run
    without a configured backend.
    """
    global _CONFIGURED
    if _CONFIGURED:
        return

    load_env()

    connection_string = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if not connection_string:
        logger.warning(
            "APPLICATIONINSIGHTS_CONNECTION_STRING is not set; "
            "agent telemetry will not be exported."
        )
        return

    configure_azure_monitor(connection_string=connection_string)
    enable_instrumentation()
    _CONFIGURED = True
    logger.info("Observability configured; exporting telemetry to Application Insights.")
