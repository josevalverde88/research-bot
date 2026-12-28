"""Microsoft 365 Agents SDK host for the research bot.

AgentApplication receives the activities; the conversation logic lives in src/core.py.
Run:  python -m src.bot      (then connect a local test client to /api/messages)
"""
import asyncio
import logging
from os import environ

from dotenv import load_dotenv
from microsoft_agents.activity import load_configuration_from_env
from microsoft_agents.authentication.msal import MsalConnectionManager
from microsoft_agents.hosting.aiohttp import CloudAdapter, jwt_authorization_middleware, start_agent_process
from microsoft_agents.hosting.core import AgentApplication, MemoryStorage, TurnContext, TurnState
from aiohttp.web import Application, Request, Response, run_app

from src import core

load_dotenv()
core.configure_logging()
logger = logging.getLogger("research-bot")

sdk_config = load_configuration_from_env(environ)

# Known limit: MemoryStorage lives in this process. State is lost on restart;
# use a durable storage package (blob or Cosmos) to keep user state for real.
STORAGE = MemoryStorage()
CONNECTION_MANAGER = MsalConnectionManager(config=sdk_config)
ADAPTER = CloudAdapter(connection_manager=CONNECTION_MANAGER)

app = AgentApplication[TurnState](storage=STORAGE, connection_manager=CONNECTION_MANAGER)

CONVERSATION_KEY = "research"     # conversation state: company, topic, period, stage (this session)
USER_KEY = "preferences"          # user state: preferred report format (across sessions)
TURN_KEY = "input"                # turn state: the text of this exchange only


@app.before_turn
async def log_turn(context: TurnContext, state: TurnState) -> bool:
    # Turn lifecycle: logged once per turn, with the sender anonymized.
    sender = getattr(context.activity, "from_property", None)
    logger.info("activity=%s user=%s", context.activity.type, core.anonymize(getattr(sender, "id", None)))
    return True


@app.activity("message")
async def on_message(context: TurnContext, state: TurnState):
    convo = state.conversation.get_value(CONVERSATION_KEY, lambda: {})
    user = state.user.get_value(USER_KEY, lambda: {})
    state.temp.set_value(TURN_KEY, context.activity.text)

    # The turn runs in a worker thread: the model call is blocking I/O.
    replies = await asyncio.to_thread(core.handle_turn, state.temp.get_value(TURN_KEY), convo, user)

    state.conversation.set_value(CONVERSATION_KEY, convo)
    state.user.set_value(USER_KEY, user)
    for reply in replies:
        await context.send_activity(reply)


@app.error
async def on_error(context: TurnContext, error: Exception):
    logger.error("unhandled turn error: %s", type(error).__name__)
    await context.send_activity(core.TURN_ERROR)


async def _entry_point(request: Request) -> Response:
    return await start_agent_process(request, request.app["agent_app"], request.app["adapter"])


def main() -> None:
    web = Application(middlewares=[jwt_authorization_middleware])
    web.router.add_post("/api/messages", _entry_point)
    web["agent_configuration"] = sdk_config
    web["agent_app"] = app
    web["adapter"] = ADAPTER
    run_app(web, host="localhost", port=int(environ.get("PORT", "3978")))


if __name__ == "__main__":
    main()
