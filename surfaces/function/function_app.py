import logging

import azure.functions as func

from core.agent import create_agent
from core.observability import setup_observability

app = func.FunctionApp()


setup_observability()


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