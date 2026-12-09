import asyncio
import logging
from telegram import Bot

from bot_engine import BotManager
from config import MASTER_BOT_TOKEN, OWNER_ID
from database import Database

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def main():
    if not MASTER_BOT_TOKEN:
        raise RuntimeError("MASTER_BOT_TOKEN is missing in .env")

    db = Database()
    await db.init()

    me = await Bot(token=MASTER_BOT_TOKEN).get_me()
    master_bot = await db.upsert_bot(
        token=MASTER_BOT_TOKEN,
        username=me.username,
        name=me.first_name,
        owner_id=OWNER_ID,
        is_master=True,
    )

    manager = BotManager(db)
    await manager.start_bot(master_bot)

    cloned_bots = await db.get_active_cloned_bots()
    for cb in cloned_bots:
        try:
            await manager.start_bot(cb)
        except Exception as exc:
            logger.warning("Failed to start cloned bot @%s: %s", cb["username"], exc)

    logger.info("Master bot @%s and %d cloned bot(s) are running.", me.username, len(manager.apps) - 1)

    try:
        await asyncio.Event().wait()
    finally:
        for bid in list(manager.apps.keys()):
            await manager.stop_bot(bid)


if __name__ == "__main__":
    asyncio.run(main())
