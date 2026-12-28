"""Minimal local test client for the research bot.

It sends what you type to the bot's /api/messages endpoint and prints the replies.
The bot answers by calling back the address in "serviceUrl", so this script also runs
a small local server to receive those replies.

Usage:  python tools/local_client.py            (the bot must be running first)
Local use only: it talks to localhost and sends no credentials.
"""
import asyncio
import logging
import os
import sys

from aiohttp import ClientSession, web

BOT_URL = f"http://localhost:{os.environ.get('PORT', '3978')}/api/messages"
CLIENT_PORT = int(os.environ.get("CLIENT_PORT", "3979"))

replies = []

logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
logger = logging.getLogger("local-client")


def show(text: str) -> None:
    """Write a line of the conversation to the console."""
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


async def receive_reply(request: web.Request) -> web.Response:
    body = await request.json()
    if body.get("text"):
        replies.append(body["text"])
    return web.json_response({"id": f"reply-{len(replies)}"})


async def main() -> None:
    server = web.Application()
    server.router.add_post("/v3/conversations/{conversation}/activities", receive_reply)
    server.router.add_post("/v3/conversations/{conversation}/activities/{activity}", receive_reply)
    runner = web.AppRunner(server)
    await runner.setup()
    await web.TCPSite(runner, "localhost", CLIENT_PORT).start()

    show("Type a message for the bot ('exit' to quit). Start with: hello")
    turn = 0
    async with ClientSession() as session:
        while True:
            text = await asyncio.to_thread(input, "You: ")
            if text.strip().lower() in ("exit", "quit"):
                break
            turn += 1
            activity = {
                "type": "message",
                "id": f"message-{turn}",
                "text": text,
                "channelId": "local-test",
                "serviceUrl": f"http://localhost:{CLIENT_PORT}",
                "from": {"id": "local-analyst", "name": "Analyst"},
                "recipient": {"id": "research-bot", "name": "Research Bot"},
                "conversation": {"id": "local-conversation"},
            }
            seen = len(replies)
            try:
                async with session.post(BOT_URL, json=activity) as response:
                    if response.status >= 400:
                        logger.error("Bot returned HTTP %s. Is it running on %s?", response.status, BOT_URL)
                        continue
            except OSError:
                logger.error("Could not reach the bot at %s. Start it with: python -m src.bot", BOT_URL)
                continue
            # Replies arrive on the local server; wait briefly, longer while the model works.
            for _ in range(120):
                await asyncio.sleep(0.5)
                if len(replies) > seen and not (text.strip().lower() in ("view", "email") and len(replies) < seen + 2):
                    break
            for reply in replies[seen:]:
                show(f"Bot: {reply}")
    await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
