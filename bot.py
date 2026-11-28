"""
SHΛHNΛWΛZ USERBOT — Telethon single-file edition
Command prefix: .
Python: 3.10+

IMPORTANT:
- This is a clean single-file implementation based on the menu requested.
- It is NOT a byte-for-byte modification of your older bot.py because that
  original file is not attached in this chat. Upload the old file if you want
  its exact existing features preserved and merged.
- Intentionally excludes mass-spam, raids, unsolicited mass-tagging,
  profile cloning/impersonation, and invasive stalking.
- Run locally or on a persistent host. Do not share your .session file.
"""

import os
import re
import io
import time
import json
import math
import random
import asyncio
import logging
import sqlite3
import tempfile
import subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from telethon import TelegramClient, events, utils
from telethon.errors import RPCError
from telethon.tl.types import ChannelParticipantsAdmins

try:
    from PIL import Image, ImageFilter
except ImportError:
    Image = None

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


# ============================================================================
# CONFIG — set these in Render Environment or a local .env file
# ============================================================================

API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
SESSION_NAME = os.getenv("SESSION_NAME", "shahnawaz_userbot")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "@Shahnawazzz_1")
BRAND_NAME = os.getenv("BRAND_NAME", "𝕾𝕳𝑨𝑯𝑵𝑨𝖂𝑨𝖅 ⚡")
PREFIX = "."
TIMEZONE_NAME = os.getenv("TIMEZONE", "Asia/Kolkata")
TIMEZONE = ZoneInfo(TIMEZONE_NAME)

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-oss-120b")
OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY", "")
NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")
AQICN_TOKEN = os.getenv("AQICN_TOKEN", "")

DATA_DIR = os.getenv("DATA_DIR", "./data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "shahnawaz_userbot.sqlite3")

if not API_ID or not API_HASH:
    raise SystemExit("ERROR: Set API_ID and API_HASH before starting the userbot.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("shahnawaz-userbot")

SESSION_PATH = os.path.join(DATA_DIR, SESSION_NAME)
client = TelegramClient(SESSION_PATH, API_ID, API_HASH, connection_retries=10, retry_delay=3, auto_reconnect=True)
SELF_ID = None
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("""
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat TEXT NOT NULL,
    send_at TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
)
""")
db.execute("""
CREATE TABLE IF NOT EXISTS approved_users (
    user_id INTEGER PRIMARY KEY
)
""")
db.execute("""
CREATE TABLE IF NOT EXISTS blacklist (
    user_id INTEGER PRIMARY KEY
)
""")
db.execute("""
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
""")
db.commit()

scheduler_task = None
auto_reply_enabled = False
auto_reply_text = "Thanks for your message. I will reply when I am available."
auto_reply_seen = set()
auto_react_enabled = False
ai_dm_enabled = False
ai_group_enabled = False
active_tasks = {}


# ============================================================================
# COMMON HELPERS
# ============================================================================

def owner_only(event):
    """Only the signed-in Telegram account (and optional matching OWNER_ID) can run commands."""
    expected_id = OWNER_ID or SELF_ID
    return bool(expected_id and event.sender_id == expected_id)


def setting_get(key, default=""):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def setting_set(key, value):
    db.execute(
        "INSERT INTO settings(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
    db.commit()


def parse_target(value):
    value = (value or "").strip()
    if not value:
        return None
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


async def resolve_target(event, arg=""):
    if event.is_reply:
        replied = await event.get_reply_message()
        if replied and replied.sender_id:
            return replied.sender_id
    return parse_target(arg)


async def say(event, text):
    await event.reply(str(text)[:4000], link_preview=False)


async def download_reply_media(event):
    if not event.is_reply:
        return None, "Reply to a media message first."
    msg = await event.get_reply_message()
    if not msg or not msg.media:
        return None, "The replied message does not contain media."
    path = await msg.download_media()
    if not path:
        return None, "Media download failed."
    return path, None


def weather_request(city, days=1):
    if not OPENWEATHER_API_KEY:
        return None, "Weather API is not configured. Add OPENWEATHER_API_KEY."
    endpoint = (
        "https://api.openweathermap.org/data/2.5/forecast"
        if days > 1 else "https://api.openweathermap.org/data/2.5/weather"
    )
    try:
        r = requests.get(
            endpoint,
            params={"q": city, "appid": OPENWEATHER_API_KEY, "units": "metric"},
            timeout=20,
        )
        if r.status_code != 200:
            return None, f"Weather API error: {r.status_code} — {r.text[:250]}"
        return r.json(), None
    except Exception as exc:
        return None, str(exc)


async def ask_ai(prompt):
    """Groq primary; OpenRouter fallback. Configure keys in the host environment."""
    messages = [
        {"role": "system", "content": (
            f"You are a helpful assistant for {BRAND_NAME}. "
            "Answer clearly and safely. Prefer Hinglish if the user writes Hinglish."
        )},
        {"role": "user", "content": prompt[:8000]},
    ]
    providers = []
    if GROQ_API_KEY:
        providers.append((
            "Groq", "https://api.groq.com/openai/v1/chat/completions",
            GROQ_API_KEY, GROQ_MODEL
        ))
    if OPENROUTER_API_KEY:
        providers.append((
            "OpenRouter", "https://openrouter.ai/api/v1/chat/completions",
            OPENROUTER_API_KEY, OPENROUTER_MODEL
        ))
    if not providers:
        return "AI is not configured. Add GROQ_API_KEY (recommended) or OPENROUTER_API_KEY."
    errors = []
    for provider, url, key, model in providers:
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if provider == "OpenRouter":
            headers["HTTP-Referer"] = "https://telegram.org"
            headers["X-Title"] = BRAND_NAME
        payload = {"model": model, "messages": messages, "temperature": 0.65, "max_tokens": 1000}
        try:
            response = await asyncio.to_thread(
                requests.post, url, headers=headers, json=payload, timeout=35
            )
            if response.status_code == 200:
                return response.json()["choices"][0]["message"]["content"].strip()
            errors.append(f"{provider} {response.status_code}: {response.text[:180]}")
        except Exception as exc:
            errors.append(f"{provider}: {exc}")
    return "AI providers are temporarily unavailable. " + " | ".join(errors)


def human_duration(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}m {seconds % 60}s"


# ============================================================================
# HELP MENU
# ============================================================================

HELP = f"""
╭━━━━━━━━━━━━━━━━━━━━╮
⚙️ USERBOT MENU (1/2)
╰━━━━━━━━━━━━━━━━━━━━╯
👑 {BRAND_NAME}

BASIC
.help — Show menu
.alive — Check status
.profile — Your profile
.id — Get ID
.info — Public user info (reply/@username/id)

AI
.ai <question> — Ask AI

SAVE
.save — Save replied media to Saved Messages
.saveaudio — Extract audio from replied video (ffmpeg needed)
.savemsg — Save replied message to Saved Messages

PROFILE BACKUP
.saveprofile — Back up your current profile details/photo
.restoreprofile — Restore the saved profile photo/details
(Does not clone or impersonate another user.)

GROUP MODERATION
.admins — List group admins
.mute / .unmute — Reply or use user ID
.ban / .unban — Reply or use user ID

UTILITIES
.ping — Latency
.flip — Coin
.dice — Dice
.weather <city>
.forecast <city>
.aqi <city>
.news [query]

IMAGE TOOLS
.blur — Blur replied image
.toimg — Convert replied sticker to PNG
.img2pdf — Convert replied image to PDF

TEXT / ANIMATIONS
.text <text> — Banner
.banner <text> — Fancy banner
.wave <text>
.hearts <text>
.countdown [n]
.spinner [seconds]

AUTOMATION
.autoreply on/off
.autoreply set <text>
.autoreply status
.autoreact on/off
.aireply on/off — DM AI reply
.aireplyg on/off — Group AI reply when mentioned/replied to
.approve <reply/@username/id>
.disapprove <reply/@username/id>
.approvelist
.blacklist <reply/@username/id>
.removeblacklist <reply/@username/id>

SCHEDULER
.schedule YYYY-MM-DD HH:MM <chat_id/@username> | <message>
.schedules — Pending schedules
.cancelschedule <id> — Cancel a schedule

Times use {TIMEZONE_NAME}.
"""

HELP2 = """
╭━━━━━━━━━━━━━━━━━━━━╮
⚙️ USERBOT MENU (2/2)
╰━━━━━━━━━━━━━━━━━━━━╯
AUTO SYSTEM
.autoreply on/off — First-message auto reply
.autoreply set <text> — Set reply text
.autoreply reset — Clear first-message tracking
.autoreply status — Current status
.autoreact on/off — React to incoming messages
.aireply on/off — AI replies in private chats
.aireplyg on/off — AI replies when tagged/replied to in groups

SAFETY / ACCESS
.approve <reply/@username/id> — Allowlisted user
.disapprove <reply/@username/id> — Remove allowlist
.approvelist — Show allowlisted users
.blacklist <reply/@username/id> — Blocklisted user
.removeblacklist <reply/@username/id> — Remove blocklist entry

NOTE
Bulk spam, raids, mass-tagging, profile cloning/impersonation and invasive stalking
commands are intentionally not included.
"""


# ============================================================================
# BASIC COMMANDS
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.help$"))
async def cmd_help(event):
    if owner_only(event):
        await say(event, HELP + "\n" + HELP2)


@client.on(events.NewMessage(pattern=r"^\.alive$"))
async def cmd_alive(event):
    if not owner_only(event):
        return
    me = await client.get_me()
    await say(
        event,
        f"✅ {BRAND_NAME} is online.\n"
        f"Account: {utils.get_display_name(me)}\n"
        f"Username: @{me.username if me.username else 'not set'}\n"
        f"ID: `{me.id}`",
    )


@client.on(events.NewMessage(pattern=r"^\.profile$"))
async def cmd_profile(event):
    if not owner_only(event):
        return
    me = await client.get_me()
    await say(
        event,
        f"👤 **Your Profile**\n"
        f"Name: {utils.get_display_name(me)}\n"
        f"Username: @{me.username if me.username else 'not set'}\n"
        f"ID: `{me.id}`\n"
        f"Brand: {BRAND_NAME}\n"
        f"Owner label: {OWNER_USERNAME}\n"
        "Phone number is intentionally not displayed.",
    )


@client.on(events.NewMessage(pattern=r"^\.id$"))
async def cmd_id(event):
    if not owner_only(event):
        return
    text = f"Your ID: `{event.sender_id}`\nChat ID: `{event.chat_id}`"
    if event.is_reply:
        msg = await event.get_reply_message()
        text += f"\nReplied sender ID: `{msg.sender_id}`"
    await say(event, text)


@client.on(events.NewMessage(pattern=r"^\.info(?:\s+(.+))?$"))
async def cmd_info(event):
    if not owner_only(event):
        return
    arg = event.pattern_match.group(1) or ""
    target = await resolve_target(event, arg)
    if not target:
        return await say(event, "Reply to a user or use .info @username / user_id")
    try:
        user = await client.get_entity(target)
        username = f"@{user.username}" if getattr(user, "username", None) else "Not set"
        await say(
            event,
            f"Name: {utils.get_display_name(user)}\n"
            f"Username: {username}\nID: `{user.id}`",
        )
    except Exception as exc:
        await say(event, f"Could not fetch public profile: {exc}")


# ============================================================================
# AI
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.ai\s+([\s\S]+)$"))
async def cmd_ai(event):
    if not owner_only(event):
        return
    status = await event.reply("🤖 Thinking...")
    answer = await ask_ai(event.pattern_match.group(1).strip())
    await status.edit(answer[:4000])


# ============================================================================
# SAVE / DOWNLOAD UTILITIES
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.save$"))
async def cmd_save(event):
    if not owner_only(event):
        return
    path, error = await download_reply_media(event)
    if error:
        return await say(event, error)
    try:
        await client.send_file("me", path, caption="Saved using .save")
        await say(event, "✅ Media saved to Saved Messages.")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


@client.on(events.NewMessage(pattern=r"^\.savemsg$"))
async def cmd_savemsg(event):
    if not owner_only(event):
        return
    if not event.is_reply:
        return await say(event, "Reply to a message and send .savemsg")
    msg = await event.get_reply_message()
    caption = msg.message or ""
    if msg.media:
        path = await msg.download_media()
        if not path:
            return await say(event, "Could not download replied media.")
        try:
            await client.send_file("me", path, caption=caption[:900])
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    elif caption:
        await client.send_message("me", caption)
    else:
        return await say(event, "Nothing to save in that message.")
    await say(event, "✅ Saved to Saved Messages.")


@client.on(events.NewMessage(pattern=r"^\.saveaudio$"))
async def cmd_saveaudio(event):
    if not owner_only(event):
        return
    path, error = await download_reply_media(event)
    if error:
        return await say(event, error)
    output = path + ".mp3"
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", path, "-vn", "-acodec", "libmp3lame", output,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.communicate()
        if proc.returncode != 0 or not os.path.exists(output):
            return await say(event, "Audio extraction failed. Check ffmpeg and the replied file.")
        await client.send_file("me", output, caption="Audio extracted using .saveaudio")
        await say(event, "✅ Audio saved.")
    except FileNotFoundError:
        await say(event, "ffmpeg is not installed on this host.")
    finally:
        for file_path in (path, output):
            try:
                os.remove(file_path)
            except OSError:
                pass


# ============================================================================
# PROFILE BACKUP / RESTORE — ONLY YOUR OWN ACCOUNT
# ============================================================================

PROFILE_BACKUP = os.path.join(DATA_DIR, "profile_backup.json")
PROFILE_PHOTO = os.path.join(DATA_DIR, "profile_backup.jpg")


@client.on(events.NewMessage(pattern=r"^\.saveprofile$"))
async def cmd_saveprofile(event):
    if not owner_only(event):
        return
    me = await client.get_me()
    data = {
        "first_name": me.first_name or "",
        "last_name": me.last_name or "",
        "about": "",
    }
    try:
        full = await client(functions.users.GetFullUserRequest(me))
        data["about"] = getattr(full.full_user, "about", "") or ""
    except Exception:
        pass
    with open(PROFILE_BACKUP, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)
    photos = await client.get_profile_photos("me", limit=1)
    if photos:
        await client.download_profile_photo("me", file=PROFILE_PHOTO)
    await say(event, "✅ Your current profile details/photo backup has been saved.")


@client.on(events.NewMessage(pattern=r"^\.restoreprofile$"))
async def cmd_restoreprofile(event):
    if not owner_only(event):
        return
    if not os.path.exists(PROFILE_BACKUP):
        return await say(event, "No profile backup found. Run .saveprofile first.")
    try:
        with open(PROFILE_BACKUP, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        await client(functions.account.UpdateProfileRequest(
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
            about=data.get("about", ""),
        ))
        if os.path.exists(PROFILE_PHOTO):
            await client(functions.photos.UploadProfilePhotoRequest(
                file=await client.upload_file(PROFILE_PHOTO)
            ))
        await say(event, "✅ Your saved profile details/photo were restored where Telegram permits.")
    except Exception as exc:
        await say(event, f"Profile restore failed: {exc}")


# Import Telethon request functions after client initialization.
from telethon.tl import functions


# ============================================================================
# GROUP ADMIN LIST + MODERATION
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.admins$"))
async def cmd_admins(event):
    if not owner_only(event):
        return
    try:
        admins = await client.get_participants(
            event.chat_id, filter=ChannelParticipantsAdmins
        )
        lines = [
            f"• {utils.get_display_name(user)} (`{user.id}`)"
            for user in admins[:60]
        ]
        await say(event, "👮 **Group admins**\n" + ("\n".join(lines) or "No admins found."))
    except Exception as exc:
        await say(event, f"Could not get admin list: {exc}")


async def moderate(event, action):
    if not owner_only(event):
        return
    parts = event.raw_text.split(maxsplit=1)
    arg = parts[1] if len(parts) > 1 else ""
    target = await resolve_target(event, arg)
    if not target:
        return await say(event, f"Reply to a user or use .{action} @username / user_id")
    try:
        user = await client.get_entity(target)
        if action == "ban":
            await client.edit_permissions(event.chat_id, user, view_messages=False)
            result = "🚫 User banned."
        elif action == "unban":
            await client.edit_permissions(
                event.chat_id, user,
                view_messages=True, send_messages=True, send_media=True,
                send_stickers=True, send_gifs=True, send_games=True,
                send_inline=True, send_polls=True,
            )
            result = "✅ User unbanned."
        elif action == "mute":
            await client.edit_permissions(
                event.chat_id, user,
                send_messages=False, send_media=False, send_stickers=False,
                send_gifs=False, send_games=False, send_inline=False, send_polls=False,
            )
            result = "🔇 User muted."
        else:
            await client.edit_permissions(
                event.chat_id, user,
                send_messages=True, send_media=True, send_stickers=True,
                send_gifs=True, send_games=True, send_inline=True, send_polls=True,
            )
            result = "🔊 User unmuted."
        await say(event, result)
    except RPCError as exc:
        await say(event, f"Telegram rejected the action. Check admin rights.\n{exc}")


@client.on(events.NewMessage(pattern=r"^\.ban(?:\s+.*)?$"))
async def cmd_ban(event):
    await moderate(event, "ban")


@client.on(events.NewMessage(pattern=r"^\.unban(?:\s+.*)?$"))
async def cmd_unban(event):
    await moderate(event, "unban")


@client.on(events.NewMessage(pattern=r"^\.mute(?:\s+.*)?$"))
async def cmd_mute(event):
    await moderate(event, "mute")


@client.on(events.NewMessage(pattern=r"^\.unmute(?:\s+.*)?$"))
async def cmd_unmute(event):
    await moderate(event, "unmute")


# ============================================================================
# APPROVED / BLOCKLISTED USERS
# ============================================================================

async def add_user_to_table(event, table, remove=False):
    if not owner_only(event):
        return
    arg = event.raw_text.split(maxsplit=1)[1] if len(event.raw_text.split(maxsplit=1)) > 1 else ""
    target = await resolve_target(event, arg)
    if not target:
        return await say(event, "Reply to a user or provide @username / user_id.")
    try:
        entity = await client.get_entity(target)
        uid = int(entity.id)
        if remove:
            db.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
            message = f"Removed `{uid}` from {table}."
        else:
            db.execute(f"INSERT OR IGNORE INTO {table}(user_id) VALUES(?)", (uid,))
            message = f"Added `{uid}` to {table}."
        db.commit()
        await say(event, "✅ " + message)
    except Exception as exc:
        await say(event, f"Could not update list: {exc}")


@client.on(events.NewMessage(pattern=r"^\.approve(?:\s+.*)?$"))
async def cmd_approve(event):
    await add_user_to_table(event, "approved_users")


@client.on(events.NewMessage(pattern=r"^\.disapprove(?:\s+.*)?$"))
async def cmd_disapprove(event):
    await add_user_to_table(event, "approved_users", remove=True)


@client.on(events.NewMessage(pattern=r"^\.blacklist(?:\s+.*)?$"))
async def cmd_blacklist(event):
    await add_user_to_table(event, "blacklist")


@client.on(events.NewMessage(pattern=r"^\.removeblacklist(?:\s+.*)?$"))
async def cmd_removeblacklist(event):
    await add_user_to_table(event, "blacklist", remove=True)


@client.on(events.NewMessage(pattern=r"^\.approvelist$"))
async def cmd_approvelist(event):
    if not owner_only(event):
        return
    rows = db.execute("SELECT user_id FROM approved_users ORDER BY user_id").fetchall()
    await say(event, "Approved users:\n" + ("\n".join(f"• `{r[0]}`" for r in rows) or "List is empty."))


# ============================================================================
# AUTO REPLY / AI REPLY / AUTO REACTION
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.autoreply(?:\s+([\s\S]+))?$"))
async def cmd_autoreply(event):
    global auto_reply_enabled, auto_reply_text, auto_reply_seen
    if not owner_only(event):
        return
    arg = (event.pattern_match.group(1) or "").strip()
    if arg.lower() == "on":
        auto_reply_enabled = True
        return await say(event, "✅ Auto-reply enabled.")
    if arg.lower() == "off":
        auto_reply_enabled = False
        return await say(event, "⛔ Auto-reply disabled.")
    if arg.lower().startswith("set "):
        auto_reply_text = arg[4:].strip()
        return await say(event, "✅ Auto-reply text updated.")
    if arg.lower() == "reset":
        auto_reply_seen.clear()
        return await say(event, "✅ First-message tracking reset.")
    if arg.lower() == "status":
        return await say(event, f"Auto-reply: {'ON' if auto_reply_enabled else 'OFF'}\nText: {auto_reply_text}")
    await say(event, "Usage: .autoreply on/off | set <text> | reset | status")


@client.on(events.NewMessage(pattern=r"^\.autoreact\s+(on|off)$", incoming=False))
async def cmd_autoreact(event):
    global auto_react_enabled
    if not owner_only(event):
        return
    auto_react_enabled = event.pattern_match.group(1) == "on"
    await say(event, f"Auto-reaction {'enabled' if auto_react_enabled else 'disabled'}.")


@client.on(events.NewMessage(pattern=r"^\.aireply(?:g)?\s+(on|off)$", incoming=False))
async def cmd_aireply_toggle(event):
    global ai_dm_enabled, ai_group_enabled
    if not owner_only(event):
        return
    is_group = event.raw_text.startswith(".aireplyg")
    enabled = event.pattern_match.group(1) == "on"
    if is_group:
        ai_group_enabled = enabled
        label = "Group AI reply"
    else:
        ai_dm_enabled = enabled
        label = "DM AI reply"
    await say(event, f"{label}: {'ON' if enabled else 'OFF'}")


@client.on(events.NewMessage(incoming=True))
async def incoming_automation(event):
    global auto_reply_enabled, auto_react_enabled, ai_dm_enabled, ai_group_enabled
    if event.sender_id is None or event.sender_id == (await client.get_me()).id:
        return
    blocked = db.execute(
        "SELECT 1 FROM blacklist WHERE user_id=?", (event.sender_id,)
    ).fetchone()
    if blocked:
        return

    is_private = bool(event.is_private)
    text = (event.raw_text or "").strip()

    if auto_react_enabled and text:
        try:
            await event.react(random.choice(["👍", "❤️", "🔥"]))
        except Exception:
            pass

    if is_private and auto_reply_enabled and event.sender_id not in auto_reply_seen:
        auto_reply_seen.add(event.sender_id)
        try:
            await event.reply(auto_reply_text[:1000])
        except Exception:
            pass

    if is_private and ai_dm_enabled and text:
        answer = await ask_ai(text)
        try:
            await event.reply(answer[:3500])
        except Exception:
            pass

    if not is_private and ai_group_enabled and text:
        me = await client.get_me()
        mentioned = me.username and f"@{me.username.lower()}" in text.lower()
        replied_to_me = False
        if event.is_reply:
            try:
                replied_to_me = (await event.get_reply_message()).sender_id == me.id
            except Exception:
                pass
        if mentioned or replied_to_me:
            answer = await ask_ai(text)
            try:
                await event.reply(answer[:3500])
            except Exception:
                pass


# ============================================================================
# FUN / TEXT / ANIMATIONS
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.ping$"))
async def cmd_ping(event):
    if not owner_only(event):
        return
    start = time.perf_counter()
    msg = await event.reply("Pinging...")
    ms = (time.perf_counter() - start) * 1000
    await msg.edit(f"🏓 Pong! `{ms:.0f} ms`")


@client.on(events.NewMessage(pattern=r"^\.flip$"))
async def cmd_flip(event):
    if owner_only(event):
        await say(event, random.choice(["🪙 Heads", "🪙 Tails"]))


@client.on(events.NewMessage(pattern=r"^\.dice$"))
async def cmd_dice(event):
    if owner_only(event):
        await say(event, f"🎲 You rolled: **{random.randint(1, 6)}**")


@client.on(events.NewMessage(pattern=r"^\.text\s+([\s\S]+)$"))
async def cmd_text(event):
    if owner_only(event):
        text = event.pattern_match.group(1).strip()
        await say(event, f"╭━━━━━━━━━━━━━━╮\n✨ {text[:250]}\n╰━━━━━━━━━━━━━━╯")


@client.on(events.NewMessage(pattern=r"^\.banner\s+([\s\S]+)$"))
async def cmd_banner(event):
    if owner_only(event):
        word = event.pattern_match.group(1).strip()[:100]
        await say(event, f"╔══════════════════╗\n     {word}\n╚══════════════════╝")


@client.on(events.NewMessage(pattern=r"^\.wave\s+([\s\S]+)$"))
async def cmd_wave(event):
    if owner_only(event):
        value = event.pattern_match.group(1).strip()[:100]
        await say(event, " ".join(f"〰️ {ch}" for ch in value))


@client.on(events.NewMessage(pattern=r"^\.hearts\s+([\s\S]+)$"))
async def cmd_hearts(event):
    if owner_only(event):
        value = event.pattern_match.group(1).strip()[:100]
        await say(event, f"💗 {' 💞 '.join(value)} 💗")


@client.on(events.NewMessage(pattern=r"^\.countdown(?:\s+(\d+))?$"))
async def cmd_countdown(event):
    if not owner_only(event):
        return
    n = int(event.pattern_match.group(1) or 5)
    n = max(1, min(n, 15))
    msg = await event.reply(f"⏳ {n}")
    for number in range(n - 1, 0, -1):
        await asyncio.sleep(1)
        await msg.edit(f"⏳ {number}")
    await asyncio.sleep(1)
    await msg.edit("🚀 Go!")


@client.on(events.NewMessage(pattern=r"^\.spinner(?:\s+(\d+))?$"))
async def cmd_spinner(event):
    if not owner_only(event):
        return
    seconds = max(1, min(int(event.pattern_match.group(1) or 5), 15))
    msg = await event.reply("⏳ Working...")
    frames = ["◐", "◓", "◑", "◒"]
    end = time.monotonic() + seconds
    i = 0
    while time.monotonic() < end:
        try:
            await msg.edit(f"{frames[i % len(frames)]} Processing...")
        except Exception:
            pass
        i += 1
        await asyncio.sleep(0.8)
    await msg.edit("✅ Done!")


# ============================================================================
# WEATHER / FORECAST / AQI / NEWS
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.weather\s+(.+)$"))
async def cmd_weather(event):
    if not owner_only(event):
        return
    city = event.pattern_match.group(1).strip()
    data, error = await asyncio.to_thread(weather_request, city, 1)
    if error:
        return await say(event, error)
    main = data.get("main", {})
    weather = (data.get("weather") or [{}])[0]
    await say(
        event,
        f"🌤️ **Weather: {data.get('name', city)}**\n"
        f"Condition: {weather.get('description', 'N/A')}\n"
        f"Temperature: {main.get('temp', 'N/A')}°C\n"
        f"Feels like: {main.get('feels_like', 'N/A')}°C\n"
        f"Humidity: {main.get('humidity', 'N/A')}%\n"
        f"Wind: {data.get('wind', {}).get('speed', 'N/A')} m/s",
    )


@client.on(events.NewMessage(pattern=r"^\.forecast\s+(.+)$"))
async def cmd_forecast(event):
    if not owner_only(event):
        return
    city = event.pattern_match.group(1).strip()
    data, error = await asyncio.to_thread(weather_request, city, 5)
    if error:
        return await say(event, error)
    entries = data.get("list", [])
    grouped = {}
    for item in entries:
        day = item["dt_txt"][:10]
        if day not in grouped:
            grouped[day] = []
        grouped[day].append(item)
    lines = []
    for day, items in list(grouped.items())[:5]:
        temps = [x["main"]["temp"] for x in items]
        desc = items[0]["weather"][0]["description"]
        lines.append(f"• {day}: {min(temps):.1f}–{max(temps):.1f}°C, {desc}")
    await say(event, f"📅 **5-day forecast: {data.get('city', {}).get('name', city)}**\n" + "\n".join(lines))


@client.on(events.NewMessage(pattern=r"^\.aqi\s+(.+)$"))
async def cmd_aqi(event):
    if not owner_only(event):
        return
    if not AQICN_TOKEN:
        return await say(event, "AQI is not configured. Add AQICN_TOKEN.")
    city = event.pattern_match.group(1).strip()
    try:
        r = await asyncio.to_thread(
            requests.get,
            f"https://api.waqi.info/feed/{city}/",
            params={"token": AQICN_TOKEN},
            timeout=20,
        )
        data = r.json()
        if data.get("status") != "ok":
            return await say(event, f"AQI lookup failed: {data.get('data', 'unknown error')}")
        aqi = data["data"]["aqi"]
        station = data["data"].get("city", {}).get("name", city)
        await say(event, f"🌫️ **AQI: {station}**\nIndex: **{aqi}**")
    except Exception as exc:
        await say(event, f"AQI request failed: {exc}")


@client.on(events.NewMessage(pattern=r"^\.news(?:\s+(.+))?$"))
async def cmd_news(event):
    if not owner_only(event):
        return
    if not NEWS_API_KEY:
        return await say(event, "News is not configured. Add NEWS_API_KEY.")
    query = (event.pattern_match.group(1) or "India").strip()
    try:
        r = await asyncio.to_thread(
            requests.get,
            "https://newsapi.org/v2/everything",
            params={
                "q": query,
                "language": "en",
                "sortBy": "publishedAt",
                "pageSize": 5,
                "apiKey": NEWS_API_KEY,
            },
            timeout=20,
        )
        data = r.json()
        if r.status_code != 200:
            return await say(event, f"News API error: {data.get('message', r.status_code)}")
        articles = data.get("articles", [])
        lines = [
            f"• **{a.get('title', 'Untitled')}**\n{a.get('url', '')}"
            for a in articles[:5]
        ]
        await say(event, "📰 **News**\n" + ("\n\n".join(lines) or "No articles found."))
    except Exception as exc:
        await say(event, f"News request failed: {exc}")


# ============================================================================
# IMAGE TOOLS
# ============================================================================

@client.on(events.NewMessage(pattern=r"^\.blur$"))
async def cmd_blur(event):
    if not owner_only(event):
        return
    if Image is None:
        return await say(event, "Pillow is missing. Install requirements.txt.")
    path, error = await download_reply_media(event)
    if error:
        return await say(event, error)
    output = path + "_blur.jpg"
    try:
        with Image.open(path) as img:
            img.convert("RGB").filter(ImageFilter.GaussianBlur(radius=12)).save(output, "JPEG")
        await client.send_file(event.chat_id, output, reply_to=event.id, caption="Blurred image")
    except Exception as exc:
        await say(event, f"Could not blur this file: {exc}")
    finally:
        for p in (path, output):
            try:
                os.remove(p)
            except OSError:
                pass


@client.on(events.NewMessage(pattern=r"^\.toimg$"))
async def cmd_toimg(event):
    if not owner_only(event):
        return
    if Image is None:
        return await say(event, "Pillow is missing. Install requirements.txt.")
    path, error = await download_reply_media(event)
    if error:
        return await say(event, error)
    output = path + ".png"
    try:
        with Image.open(path) as img:
            img.save(output, "PNG")
        await client.send_file(event.chat_id, output, reply_to=event.id)
    except Exception as exc:
        await say(event, f"Conversion failed: {exc}")
    finally:
        for p in (path, output):
            try:
                os.remove(p)
            except OSError:
                pass


@client.on(events.NewMessage(pattern=r"^\.img2pdf$"))
async def cmd_img2pdf(event):
    if not owner_only(event):
        return
    if Image is None:
        return await say(event, "Pillow is missing. Install requirements.txt.")
    path, error = await download_reply_media(event)
    if error:
        return await say(event, error)
    output = path + ".pdf"
    try:
        with Image.open(path) as img:
            img.convert("RGB").save(output, "PDF", resolution=150)
        await client.send_file(event.chat_id, output, reply_to=event.id, caption="Image converted to PDF")
    except Exception as exc:
        await say(event, f"PDF conversion failed: {exc}")
    finally:
        for p in (path, output):
            try:
                os.remove(p)
            except OSError:
                pass


# ============================================================================
# SCHEDULER
# ============================================================================

def parse_schedule_command(raw):
    # .schedule YYYY-MM-DD HH:MM <chat_id/@username> | <message>
    match = re.match(
        r"^\.schedule\s+(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})\s+(\S+)\s*\|\s*([\s\S]+)$",
        raw.strip(),
    )
    return match.groups() if match else None


@client.on(events.NewMessage(pattern=r"^\.schedule\s+[\s\S]+$"))
async def cmd_schedule(event):
    if not owner_only(event):
        return
    parsed = parse_schedule_command(event.raw_text)
    if not parsed:
        return await say(
            event,
            "Usage:\n.schedule YYYY-MM-DD HH:MM <chat_id/@username> | <message>",
        )
    date_text, time_text, target, message = parsed
    try:
        send_at = datetime.strptime(
            f"{date_text} {time_text}", "%Y-%m-%d %H:%M"
        ).replace(tzinfo=TIMEZONE)
        if send_at <= datetime.now(TIMEZONE):
            return await say(event, "Please choose a future date and time.")
        count = db.execute("SELECT COUNT(*) FROM schedules").fetchone()[0]
        if count >= 200:
            return await say(event, "Schedule limit reached (200 pending messages).")
        cur = db.execute(
            "INSERT INTO schedules(chat,send_at,message,created_at) VALUES(?,?,?,?)",
            (
                target,
                send_at.isoformat(),
                message.strip(),
                datetime.now(TIMEZONE).isoformat(),
            ),
        )
        db.commit()
        await say(
            event,
            f"✅ Schedule created.\nID: `{cur.lastrowid}`\n"
            f"Target: `{target}`\nTime: `{send_at.strftime('%Y-%m-%d %H:%M %Z')}`",
        )
    except ValueError:
        await say(event, "Invalid date/time. Use YYYY-MM-DD HH:MM.")


@client.on(events.NewMessage(pattern=r"^\.schedules$"))
async def cmd_schedules(event):
    if not owner_only(event):
        return
    rows = db.execute(
        "SELECT id,chat,send_at,message FROM schedules ORDER BY send_at LIMIT 50"
    ).fetchall()
    if not rows:
        return await say(event, "No pending schedules.")
    lines = []
    for sid, chat, send_at, message in rows:
        dt = datetime.fromisoformat(send_at)
        lines.append(
            f"ID `{sid}` | `{chat}` | {dt.strftime('%Y-%m-%d %H:%M')}\n"
            f"{message[:100]}"
        )
    await say(event, "⏰ **Pending schedules**\n\n" + "\n\n".join(lines))


@client.on(events.NewMessage(pattern=r"^\.cancelschedule\s+(\d+)$"))
async def cmd_cancelschedule(event):
    if not owner_only(event):
        return
    sid = int(event.pattern_match.group(1))
    cur = db.execute("DELETE FROM schedules WHERE id=?", (sid,))
    db.commit()
    await say(event, "✅ Schedule cancelled." if cur.rowcount else "Schedule ID not found.")


async def scheduler_loop():
    while True:
        try:
            now = datetime.now(TIMEZONE)
            rows = db.execute(
                "SELECT id,chat,send_at,message FROM schedules ORDER BY send_at"
            ).fetchall()
            for sid, chat, send_at, message in rows:
                due = datetime.fromisoformat(send_at)
                if due <= now:
                    try:
                        await client.send_message(parse_target(chat), message)
                        db.execute("DELETE FROM schedules WHERE id=?", (sid,))
                        db.commit()
                        log.info("Schedule %s sent", sid)
                    except Exception as exc:
                        log.error("Schedule %s failed; retained for retry/cancel: %s", sid, exc)
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Scheduler loop error")
            await asyncio.sleep(10)


# ============================================================================
# STARTUP
# ============================================================================

async def main():
    global scheduler_task, SELF_ID
    await client.connect()
    if not await client.is_user_authorized():
        raise RuntimeError(
            f"No authorized session file found at {SESSION_PATH}. "
            "First sign in interactively on your own computer with this same bot.py "
            "and complete Telegram's official login flow. Then securely copy the "
            f"{SESSION_NAME}.session file into DATA_DIR on the host. Never share it."
        )
    me = await client.get_me()
    SELF_ID = me.id
    log.info("Logged in as %s (%s)", utils.get_display_name(me), me.id)
    if OWNER_ID and OWNER_ID != me.id:
        log.warning(
            "OWNER_ID (%s) does not match signed-in account (%s). "
            "Owner commands will be blocked.",
            OWNER_ID, me.id,
        )
    scheduler_task = asyncio.create_task(scheduler_loop())
    print(f"\n{BRAND_NAME} USERBOT STARTED")
    print(f"Signed in: {utils.get_display_name(me)} | ID: {me.id}")
    print("Prefix: . | Send .help in Saved Messages or a chat.")
    await client.run_until_disconnected()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Userbot stopped.")
    except Exception as exc:
        log.exception("Userbot startup/runtime failed: %s", exc)
        raise
    finally:
        try:
            db.close()
        except Exception:
            pass
