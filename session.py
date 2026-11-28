
import asyncio
import os
from telethon import TelegramClient

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]

async def main():
    client = TelegramClient(
        "shahnawaz_userbot",
        API_ID,
        API_HASH
    )

    await client.start()
    
    me = await client.get_me()
    print("Login successful!")
    print("Account:", me.first_name)
    print("Session file created: shahnawaz_userbot.session")

    await client.disconnect()

asyncio.run(main())
