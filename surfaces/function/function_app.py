import json
import os

import logging

import azure.functions as func

from core.agent import create_agent
from core.observability import setup_observability

from botbuilder.core import TurnContext
from botbuilder.integration.aiohttp import (
    CloudAdapter,
    ConfigurationBotFrameworkAuthentication,
)
from botbuilder.schema import Activity

app = func.FunctionApp()


setup_observability()


class _BotConfig:
    APP_ID = os.environ.get("MicrosoftAppId", "")
    APP_PASSWORD = os.environ.get("MicrosoftAppPassword", "")
    APP_TYPE = os.environ.get("MicrosoftAppType", "MultiTenant")   # = "UserAssignedMSI"
    APP_TENANTID = os.environ.get("MicrosoftAppTenantId", "")


_adapter = CloudAdapter(ConfigurationBotFrameworkAuthentication(_BotConfig()))


@app.route(route="messages", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
async def messages(req: func.HttpRequest) -> func.HttpResponse:
    try:
        activity = Activity().deserialize(req.get_json())
    except ValueError:
        return func.HttpResponse("Invalid activity payload.", status_code=400)

    auth_header = req.headers.get("Authorization", "")

    async def on_turn(turn_context: TurnContext):
        if turn_context.activity.type == "message":
            agent = create_agent()
            async with agent:
                reply = await agent.run(turn_context.activity.text)
            await turn_context.send_activity(str(reply))

    try:
        invoke_response = await _adapter.process_activity(auth_header, activity, on_turn)
    except PermissionError:
        logging.warning("Unauthorized request to /api/messages.")
        return func.HttpResponse(status_code=401)
    except Exception:
        logging.exception("Error handling bot activity on /api/messages.")
        return func.HttpResponse(status_code=500)

    if invoke_response:
        return func.HttpResponse(
            json.dumps(invoke_response.body),
            status_code=invoke_response.status,
            mimetype="application/json",
        )
    return func.HttpResponse(status_code=201)


@app.route(route="multiplex-iq-agent", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
async def multiplex_iq_agent(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Multiplex iQ Agent HTTP trigger processed a request.')

    try:
        body = req.get_json()
    except ValueError:
        body = None

    prompt = body.get("prompt") if body else None

    if not prompt:
        return func.HttpResponse(
            "Please provide a 'prompt' in the request body.",
            status_code=400,
        )

    graph_access_token = req.headers.get("X-Graph-Token")

    try:
        agent = create_agent(graph_access_token=graph_access_token)
        async with agent:
            response = await agent.run(prompt)
        return func.HttpResponse(str(response), status_code=200)
    except Exception as e:
        logging.error(f"Error executing Multiplex IQ agent: {e}")
        return func.HttpResponse(
            "Error executing Multiplex IQ agent.",
            status_code=500,
        )