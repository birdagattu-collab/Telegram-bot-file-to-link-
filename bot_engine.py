import asyncio
import logging
from datetime import datetime, timezone
from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import OWNER_ID, STORAGE_CHANNEL_ID, TEXTS
from database import Database
from shortener import shorten_url

logger = logging.getLogger(__name__)


class BotManager:
    """Manages the Master Bot and all dynamically cloned bots in one asyncio loop."""

    def __init__(self, db: Database):
        self.db = db
        self.apps: dict[int, Application] = {}

    async def start_bot(self, bot_row: dict):
        bot_id = bot_row["id"]
        if bot_id in self.apps:
            return
        app = Application.builder().token(bot_row["token"]).build()
        register_handlers(app, self.db, self, bot_id)
        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=True)
        self.apps[bot_id] = app
        logger.info("Started bot @%s (id=%s)", bot_row["username"], bot_id)

    async def stop_bot(self, bot_id: int):
        app = self.apps.pop(bot_id, None)
        if not app:
            return
        try:
            await app.updater.stop()
            await app.stop()
            await app.shutdown()
        except Exception as exc:
            logger.warning("Error stopping bot %s: %s", bot_id, exc)


# ---------------------------------------------------------------------------
# Keyboards matching the reference UI
# ---------------------------------------------------------------------------

def main_reply_keyboard(is_master: bool, is_admin: bool) -> ReplyKeyboardMarkup:
    if is_master:
        rows = [
            [KeyboardButton("📁 My Links"), KeyboardButton("📦 Many Files")],
            [KeyboardButton("🤖 Clone Bots"), KeyboardButton("❓ Help")],
            [KeyboardButton("⚙️ Default settings")],
        ]
    elif is_admin:
        rows = [
            [KeyboardButton("📁 My Links"), KeyboardButton("📦 Many Files")],
            [KeyboardButton("📢 Broadcast"), KeyboardButton("📊 Stats")],
            [KeyboardButton("⚙️ Settings"), KeyboardButton("❓ Help")],
        ]
    else:
        rows = [
            [KeyboardButton("📁 My Links"), KeyboardButton("📦 Many Files")],
            [KeyboardButton("⚙️ Default settings"), KeyboardButton("❓ Help")],
        ]
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def default_settings_keyboard(s: dict) -> InlineKeyboardMarkup:
    exp_label = "Never" if s["expires_minutes"] == 0 else f"{s['expires_minutes']} min"
    pwd_label = "On" if s["password"] else "Off"
    del_label = "Off" if s["auto_delete_minutes"] == 0 else f"{s['auto_delete_minutes']} min"
    resend_label = "On" if s["resend_allowed"] else "Off"
    protect_label = "On" if s["protect_content"] else "Off"
    people_label = "Anyone" if s["people"] == "anyone" else "Members"

    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🌐 Language: {s['language']}", callback_data="def:lang")],
        [InlineKeyboardButton(f"🕒 Time zone: {s['timezone']}", callback_data="def:tz")],
        [InlineKeyboardButton(f"⏱ Expires: {exp_label}", callback_data="def:expires")],
        [InlineKeyboardButton(f"👥 People: {people_label}", callback_data="def:people")],
        [InlineKeyboardButton(f"🔑 Password: {pwd_label}", callback_data="def:password")],
        [InlineKeyboardButton(f"⏲ Auto-delete: {del_label}", callback_data="def:autodelete")],
        [InlineKeyboardButton(f"🔁 Re-send: {resend_label}", callback_data="def:resend")],
        [InlineKeyboardButton(f"🛡 No saving or sharing: {protect_label}", callback_data="def:protect")],
        [InlineKeyboardButton(f"🎨 Link look ({s['link_look']})", callback_data="def:look")],
        [InlineKeyboardButton("↩️ Reset to default", callback_data="def:reset")],
    ])


def admin_settings_keyboard(bot_row: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🚦 Link limits", callback_data="adm:limits"),
            InlineKeyboardButton("🎨 Link look", callback_data="adm:look"),
        ],
        [
            InlineKeyboardButton("📢 Force channels", callback_data="adm:fsub"),
            InlineKeyboardButton("📜 Log channel", callback_data="adm:log"),
        ],
        [
            InlineKeyboardButton("💰 Earn", callback_data="adm:earn"),
            InlineKeyboardButton("🧑‍💼 Moderators", callback_data="adm:mods"),
        ],
        [
            InlineKeyboardButton("🚫 Bans", callback_data="adm:bans"),
            InlineKeyboardButton("👥 Public use", callback_data="adm:public"),
        ],
        [
            InlineKeyboardButton("💬 Bot texts", callback_data="adm:texts"),
            InlineKeyboardButton("🤖 Pause or delete", callback_data="adm:pause"),
        ],
    ])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def is_bot_admin(db: Database, bot_row: dict, user_id: int) -> bool:
    if user_id == bot_row["owner_id"] or user_id == OWNER_ID:
        return True
    mods = await db.get_moderators(bot_row["id"])
    return user_id in mods


def get_text(bot_row: dict, lang: str, key: str) -> str:
    if key == "welcome" and bot_row.get("custom_start_text"):
        return bot_row["custom_start_text"]
    if key == "help" and bot_row.get("custom_help_text"):
        return bot_row["custom_help_text"]
    pack = TEXTS.get(lang, TEXTS["English"])
    return pack.get(key, TEXTS["English"][key])


async def check_force_sub(bot: Bot, db: Database, bot_id: int, user_id: int) -> list[dict]:
    channels = await db.get_force_channels(bot_id)
    missing = []
    for ch in channels:
        try:
            member = await bot.get_chat_member(ch["channel_id"], user_id)
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except Exception:
            missing.append(ch)
    return missing


async def schedule_delete(bot: Bot, chat_id: int, msg_ids: list[int], minutes: int):
    if minutes <= 0 or not msg_ids:
        return
    await asyncio.sleep(minutes * 60)
    for mid in msg_ids:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=mid)
        except Exception:
            pass


async def deliver_link(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    bot_row: dict,
    code: str,
    lang: str,
    bypass_password: bool = False,
):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    link = await db.get_link(code)
    if not link or link["bot_id"] != bot_row["id"]:
        await context.bot.send_message(chat_id, "❌ Link not found or deleted.")
        return

    if link["expires_at"]:
        exp_dt = datetime.fromisoformat(link["expires_at"])
        if datetime.now(timezone.utc) > exp_dt:
            await context.bot.send_message(chat_id, get_text(bot_row, lang, "expired"))
            return

    missing = await check_force_sub(context.bot, db, bot_row["id"], user_id)
    if missing:
        buttons = []
        for ch in missing:
            url = ch["invite_link"] or "https://t.me"
            buttons.append([InlineKeyboardButton(f"Join {ch['title'] or 'Channel'}", url=url)])
        buttons.append([InlineKeyboardButton("🔄 Try Again", callback_data=f"retry:{code}")])
        await context.bot.send_message(
            chat_id,
            get_text(bot_row, lang, "force_sub"),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        return

    if link["password"] and not bypass_password:
        context.user_data["awaiting_password"] = code
        await context.bot.send_message(chat_id, get_text(bot_row, lang, "ask_password"))
        return

    await db.increment_clicks(code)
    sent_ids = []
    protect = bool(link["protect_content"])

    for f in link["files"]:
        try:
            copied = await context.bot.copy_message(
                chat_id=chat_id,
                from_chat_id=f["storage_chat_id"],
                message_id=f["storage_message_id"],
                protect_content=protect,
            )
            sent_ids.append(copied.message_id)
        except Exception as exc:
            logger.error("Failed to copy file %s: %s", f, exc)

    del_min = int(link["auto_delete_minutes"])
    if del_min > 0 and sent_ids:
        notice = await context.bot.send_message(
            chat_id,
            get_text(bot_row, lang, "auto_delete_notice").format(minutes=del_min),
            parse_mode=ParseMode.HTML,
        )
        sent_ids.append(notice.message_id)
        asyncio.create_task(schedule_delete(context.bot, chat_id, sent_ids, del_min))


# ---------------------------------------------------------------------------
# Handler registration
# ---------------------------------------------------------------------------

def register_handlers(app: Application, db: Database, manager: BotManager, bot_id: int):
    async def _guard(update: Update):
        bot_row = await db.get_bot(bot_id)
        user = update.effective_user
        if not bot_row or not user:
            return None, None, False
        await db.register_user(bot_id, user.id, user.username or "", user.first_name or "")
        u_row = await db.get_user(bot_id, user.id)
        lang = u_row["language"] if u_row else "English"
        admin = await is_bot_admin(db, bot_row, user.id)
        if u_row and u_row["is_banned"] and not admin:
            if update.effective_message:
                await update.effective_message.reply_text(get_text(bot_row, lang, "banned"))
            return None, lang, admin
        if bot_row["is_paused"] and not admin:
            if update.effective_message:
                await update.effective_message.reply_text(get_text(bot_row, lang, "paused"))
            return None, lang, admin
        return bot_row, lang, admin

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, lang, admin = await _guard(update)
        if not bot_row:
            return
        if context.args:
            await deliver_link(update, context, db, bot_row, context.args[0], lang)
            return
        welcome = get_text(bot_row, lang, "welcome").format(bot_name=bot_row["name"])
        await update.message.reply_text(
            welcome,
            parse_mode=ParseMode.HTML,
            reply_markup=main_reply_keyboard(bool(bot_row["is_master"]), admin),
        )

    async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, lang, _ = await _guard(update)
        if not bot_row:
            return
        await update.message.reply_text(get_text(bot_row, lang, "help"), parse_mode=ParseMode.HTML)

    async def cmd_mylinks(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, _ = await _guard(update)
        if not bot_row:
            return
        links = await db.get_user_links(bot_id, update.effective_user.id, limit=10)
        if not links:
            await update.message.reply_text("📂 You haven't created any links yet. Send a file to get started!")
            return
        lines = ["📂 <b>Your Recent Links:</b>\n"]
        buttons = []
        for lk in links:
            url = f"https://t.me/{bot_row['username']}?start={lk['code']}"
            lines.append(f"• <a href='{url}'>{lk['code']}</a> — {lk['file_count']} file(s), {lk['clicks']} clicks")
            buttons.append([
                InlineKeyboardButton(f"🔗 Open {lk['code']}", url=url),
                InlineKeyboardButton("🗑 Delete", callback_data=f"dellink:{lk['code']}"),
            ])
        await update.message.reply_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_markup=InlineKeyboardMarkup(buttons),
        )

    async def cmd_batch(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, admin = await _guard(update)
        if not bot_row:
            return
        if not bot_row["public_use"] and not admin:
            await update.message.reply_text("🔒 Only bot admins can upload files right now.")
            return
        context.user_data["batch_files"] = []
        context.user_data["in_batch"] = True
        await update.message.reply_text(
            "📦 <b>Batch Mode Started!</b>\n"
            f"Send up to {bot_row['link_limit']} files, then send /done to get a single link.",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, _ = await _guard(update)
        if not bot_row:
            return
        if not context.user_data.get("in_batch"):
            await update.message.reply_text("You are not in batch mode. Use /batch first.")
            return
        files = context.user_data.pop("batch_files", [])
        context.user_data["in_batch"] = False
        if not files:
            await update.message.reply_text("❌ No files received. Batch cancelled.")
            return
        defaults = await db.get_user_defaults(bot_id, update.effective_user.id)
        code = await db.create_link(bot_id, update.effective_user.id, files, defaults)
        raw_url = f"https://t.me/{bot_row['username']}?start={code}"
        final_url = await shorten_url(bot_row["shortener_url"], bot_row["shortener_api"], raw_url)
        await update.message.reply_text(
            f"✅ <b>Batch Link Ready ({len(files)} files)!</b>\n\n🔗 {final_url}",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Open Link", url=final_url)]]),
        )

    async def cmd_default_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, _ = await _guard(update)
        if not bot_row:
            return
        s = await db.get_user_defaults(bot_id, update.effective_user.id)
        await update.message.reply_text(
            "⚙️ <b>Default Link Settings</b>\nThese apply to every new link you create:",
            parse_mode=ParseMode.HTML,
            reply_markup=default_settings_keyboard(s),
        )

    async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, admin = await _guard(update)
        if not bot_row:
            return
        if not admin:
            await cmd_default_settings(update, context)
            return
        status = "🔴 Paused" if bot_row["is_paused"] else "🟢 Working"
        await update.message.reply_text(
            f"⚙️ <b>SETTINGS</b>\n\n@{bot_row['username']} · {status}\nWhat do you want to change?",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_settings_keyboard(bot_row),
        )

    async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, admin = await _guard(update)
        if not bot_row or not admin:
            return
        st = await db.get_stats(bot_id)
        await update.message.reply_text(
            f"📊 <b>Bot Statistics (@{bot_row['username']})</b>\n\n"
            f"👥 Total Users: <b>{st['users']}</b>\n"
            f"🔗 Total Links: <b>{st['links']}</b>\n"
            f"📁 Stored Files: <b>{st['files']}</b>\n"
            f"👆 Total Clicks: <b>{st['clicks']}</b>",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, admin = await _guard(update)
        if not bot_row or not admin:
            return
        if not update.message.reply_to_message:
            context.user_data["awaiting_broadcast"] = True
            await update.message.reply_text("📢 Send the message (text, photo, or file) you want to broadcast to all users:")
            return
        await run_broadcast(update.message.reply_to_message, update, context, db, bot_id)

    async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, admin = await _guard(update)
        if not bot_row or not admin:
            return
        if not context.args or not context.args[0].isdigit():
            await update.message.reply_text("Usage: /ban <user_id>")
            return
        target = int(context.args[0])
        await db.set_ban(bot_id, target, True)
        await update.message.reply_text(f"🚫 User <code>{target}</code> has been banned.", parse_mode=ParseMode.HTML)

    async def cmd_unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, admin = await _guard(update)
        if not bot_row or not admin:
            return
        if not context.args or not context.args[0].isdigit():
            await update.message.reply_text("Usage: /unban <user_id>")
            return
        target = int(context.args[0])
        await db.set_ban(bot_id, target, False)
        await update.message.reply_text(f"✅ User <code>{target}</code> has been unbanned.", parse_mode=ParseMode.HTML)

    async def cmd_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, _ = await _guard(update)
        if not bot_row:
            return
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🇺🇸 English", callback_data="setlang:English"),
                InlineKeyboardButton("🇮🇳 Hindi", callback_data="setlang:Hindi"),
            ]
        ])
        await update.message.reply_text("🌐 Choose your language:", reply_markup=kb)

    async def cmd_clone_bots(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, _ = await _guard(update)
        if not bot_row:
            return
        my_bots = await db.get_user_bots(update.effective_user.id)
        context.user_data["awaiting_clone_token"] = True
        msg = (
            "🤖 <b>Clone Bots</b>\n\n"
            "Create your own copy of this File Store Bot!\n"
            "1. Open @BotFather and create a new bot with /newbot.\n"
            "2. Copy the <b>HTTP API Token</b> and send it right here."
        )
        if my_bots:
            msg += "\n\n<b>Your Cloned Bots:</b>\n" + "\n".join(
                f"• @{b['username']} ({'Paused' if b['is_paused'] else 'Working'})" for b in my_bots
            )
        await update.message.reply_text(msg, parse_mode=ParseMode.HTML)

    async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, _, admin = await _guard(update)
        if not bot_row:
            return
        if not bot_row["public_use"] and not admin:
            await update.message.reply_text("🔒 Public uploads are disabled on this bot.")
            return

        storage_chat = bot_row["log_channel_id"] or STORAGE_CHANNEL_ID
        if not storage_chat:
            await update.message.reply_text("⚠️ Storage channel is not configured yet.")
            return

        forwarded = await update.message.copy(chat_id=storage_chat)
        file_name = ""
        file_type = "document"
        if update.message.document:
            file_name = update.message.document.file_name or "document"
        elif update.message.video:
            file_name = update.message.video.file_name or "video.mp4"
            file_type = "video"
        elif update.message.photo:
            file_type = "photo"
        elif update.message.audio:
            file_name = update.message.audio.file_name or "audio"
            file_type = "audio"

        file_meta = {
            "storage_chat_id": storage_chat,
            "storage_message_id": forwarded.message_id,
            "file_name": file_name,
            "file_type": file_type,
        }

        if context.user_data.get("in_batch"):
            batch = context.user_data.setdefault("batch_files", [])
            if len(batch) >= bot_row["link_limit"]:
                await update.message.reply_text(f"⚠️ Limit reached ({bot_row['link_limit']} files). Send /done now.")
                return
            batch.append(file_meta)
            await update.message.reply_text(f"➕ Added to batch ({len(batch)}/{bot_row['link_limit']}). Send more or /done.")
            return

        defaults = await db.get_user_defaults(bot_id, update.effective_user.id)
        code = await db.create_link(bot_id, update.effective_user.id, [file_meta], defaults)
        raw_url = f"https://t.me/{bot_row['username']}?start={code}"
        final_url = await shorten_url(bot_row["shortener_url"], bot_row["shortener_api"], raw_url)
        await update.message.reply_text(
            f"✅ <b>File Stored!</b>\n\n🔗 {final_url}",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Open Link", url=final_url)]]),
        )

    async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        bot_row, lang, admin = await _guard(update)
        if not bot_row:
            return
        text = (update.message.text or "").strip()

        # Interactive states
        if context.user_data.get("awaiting_password"):
            code = context.user_data["awaiting_password"]
            link = await db.get_link(code)
            if link and text == link["password"]:
                context.user_data.pop("awaiting_password", None)
                await deliver_link(update, context, db, bot_row, code, lang, bypass_password=True)
            else:
                await update.message.reply_text(get_text(bot_row, lang, "wrong_password"))
            return

        if context.user_data.get("awaiting_clone_token"):
            context.user_data.pop("awaiting_clone_token", None)
            if ":" not in text:
                await update.message.reply_text("❌ That doesn't look like a valid BotFather token.")
                return
            try:
                test_bot = Bot(token=text)
                me = await test_bot.get_me()
                new_bot = await db.upsert_bot(text, me.username, me.first_name, update.effective_user.id, is_master=False)
                await manager.start_bot(new_bot)
                await update.message.reply_text(
                    f"🎉 <b>YOUR BOT IS READY</b>\n\n"
                    f"@{me.username} is yours!\n"
                    f"1️⃣ Open it and send it a file.\n"
                    f"2️⃣ Share @{me.username} so people can use it.\n\n"
                    f"💡 It works just like me.",
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(f"✈️ Open @{me.username}", url=f"https://t.me/{me.username}")],
                    ]),
                )
            except Exception as exc:
                await update.message.reply_text(f"❌ Could not start bot: {exc}")
            return

        if context.user_data.get("awaiting_broadcast") and admin:
            context.user_data.pop("awaiting_broadcast", None)
            await run_broadcast(update.message, update, context, db, bot_id)
            return

        if context.user_data.get("awaiting_setting") and admin:
            field = context.user_data.pop("awaiting_setting")
            if field == "earn":
                parts = text.split(maxsplit=1)
                if len(parts) == 2:
                    await db.update_bot_field(bot_id, "shortener_url", parts[0])
                    await db.update_bot_field(bot_id, "shortener_api", parts[1])
                    await update.message.reply_text("💰 Shortener updated!")
                else:
                    await update.message.reply_text("❌ Send as: <code>https://api-url.com/api YOUR_API_KEY</code>", parse_mode=ParseMode.HTML)
            elif field == "log" and text.lstrip("-").isdigit():
                await db.update_bot_field(bot_id, "log_channel_id", int(text))
                await update.message.reply_text("📜 Log channel updated!")
            elif field == "fsub":
                parts = text.split(maxsplit=2)
                if len(parts) >= 2 and parts[0].lstrip("-").isdigit():
                    ch_id = int(parts[0])
                    inv = parts[1]
                    title = parts[2] if len(parts) > 2 else "Channel"
                    await db.add_force_channel(bot_id, ch_id, title, inv)
                    await update.message.reply_text("📢 Force channel added!")
                else:
                    await update.message.reply_text("❌ Send as: <code>-1001234567890 https://t.me/yourchannel Title</code>", parse_mode=ParseMode.HTML)
            elif field == "limits" and text.isdigit():
                await db.update_bot_field(bot_id, "link_limit", int(text))
                await update.message.reply_text(f"🚦 Link file limit set to {text}!")
            elif field == "mods" and text.isdigit():
                await db.add_moderator(bot_id, int(text))
                await update.message.reply_text(f"🧑‍💼 Added moderator <code>{text}</code>.", parse_mode=ParseMode.HTML)
            elif field == "welcome_text":
                await db.update_bot_field(bot_id, "custom_start_text", text)
                await update.message.reply_text("💬 Custom welcome text saved!")
            return

        if context.user_data.get("awaiting_def_password"):
            context.user_data.pop("awaiting_def_password", None)
            val = "" if text.lower() == "off" else text
            await db.update_user_default(bot_id, update.effective_user.id, "password", val)
            s = await db.get_user_defaults(bot_id, update.effective_user.id)
            await update.message.reply_text("🔑 Password setting updated.", reply_markup=default_settings_keyboard(s))
            return

        # Reply keyboard button routing
        if text in ("📁 My Links", "My Links"):
            await cmd_mylinks(update, context)
        elif text in ("📦 Many Files", "Many Files"):
            await cmd_batch(update, context)
        elif text in ("🤖 Clone Bots", "Clone Bots"):
            await cmd_clone_bots(update, context)
        elif text in ("❓ Help", "Help"):
            await cmd_help(update, context)
        elif text in ("⚙️ Default settings", "Default settings"):
            await cmd_default_settings(update, context)
        elif text in ("⚙️ Settings", "Settings"):
            await cmd_settings(update, context)
        elif text in ("📊 Stats", "Stats"):
            await cmd_stats(update, context)
        elif text in ("📢 Broadcast", "Broadcast"):
            await cmd_broadcast(update, context)

    async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        bot_row, lang, admin = await _guard(update)
        if not bot_row:
            return
        data = q.data or ""
        uid = q.from_user.id

        if data.startswith("retry:"):
            code = data.split(":", 1)[1]
            await deliver_link(update, context, db, bot_row, code, lang)
            return

        if data.startswith("dellink:"):
            code = data.split(":", 1)[1]
            await db.delete_link(code, uid)
            await q.edit_message_text(f"🗑 Link <code>{code}</code> deleted.", parse_mode=ParseMode.HTML)
            return

        if data.startswith("setlang:"):
            new_lang = data.split(":", 1)[1]
            await db.set_user_language(bot_id, uid, new_lang)
            await q.edit_message_text(f"🌐 Language set to <b>{new_lang}</b>.", parse_mode=ParseMode.HTML)
            return

        # Default settings toggles
        if data.startswith("def:"):
            action = data.split(":", 1)[1]
            s = await db.get_user_defaults(bot_id, uid)
            if action == "lang":
                nxt = "Hindi" if s["language"] == "English" else "English"
                await db.update_user_default(bot_id, uid, "language", nxt)
            elif action == "expires":
                cycle = [0, 60, 1440, 10080]
                idx = (cycle.index(s["expires_minutes"]) + 1) % len(cycle) if s["expires_minutes"] in cycle else 0
                await db.update_user_default(bot_id, uid, "expires_minutes", cycle[idx])
            elif action == "people":
                nxt = "members" if s["people"] == "anyone" else "anyone"
                await db.update_user_default(bot_id, uid, "people", nxt)
            elif action == "password":
                context.user_data["awaiting_def_password"] = True
                await q.message.reply_text("🔑 Send the default password (or send <code>off</code> to disable):", parse_mode=ParseMode.HTML)
                return
            elif action == "autodelete":
                cycle = [0, 5, 15, 60]
                idx = (cycle.index(s["auto_delete_minutes"]) + 1) % len(cycle) if s["auto_delete_minutes"] in cycle else 0
                await db.update_user_default(bot_id, uid, "auto_delete_minutes", cycle[idx])
            elif action == "resend":
                await db.update_user_default(bot_id, uid, "resend_allowed", int(not s["resend_allowed"]))
            elif action == "protect":
                await db.update_user_default(bot_id, uid, "protect_content", int(not s["protect_content"]))
            elif action == "look":
                looks = ["default", "compact", "card"]
                nxt = looks[(looks.index(s["link_look"]) + 1) % len(looks)] if s["link_look"] in looks else "default"
                await db.update_user_default(bot_id, uid, "link_look", nxt)
            elif action == "reset":
                await db.reset_user_defaults(bot_id, uid)
            s = await db.get_user_defaults(bot_id, uid)
            await q.edit_message_reply_markup(reply_markup=default_settings_keyboard(s))
            return

        # Admin settings actions
        if data.startswith("adm:") and admin:
            action = data.split(":", 1)[1]
            if action == "public":
                await db.update_bot_field(bot_id, "public_use", int(not bot_row["public_use"]))
                bot_row = await db.get_bot(bot_id)
                state = "Enabled" if bot_row["public_use"] else "Disabled"
                await q.message.reply_text(f"👥 Public use is now <b>{state}</b>.", parse_mode=ParseMode.HTML)
            elif action == "pause":
                if bot_row["is_master"]:
                    await q.message.reply_text("Master bot cannot be paused here.")
                    return
                await db.update_bot_field(bot_id, "is_paused", int(not bot_row["is_paused"]))
                bot_row = await db.get_bot(bot_id)
                status = "🔴 Paused" if bot_row["is_paused"] else "🟢 Working"
                await q.edit_message_text(
                    f"⚙️ <b>SETTINGS</b>\n\n@{bot_row['username']} · {status}\nWhat do you want to change?",
                    parse_mode=ParseMode.HTML,
                    reply_markup=admin_settings_keyboard(bot_row),
                )
            elif action == "bans":
                banned = await db.list_banned(bot_id)
                if not banned:
                    await q.message.reply_text("🚫 No banned users. Use /ban <user_id> or /unban <user_id>.")
                else:
                    txt = "🚫 <b>Banned Users:</b>\n" + "\n".join(f"• <code>{b['user_id']}</code>" for b in banned)
                    await q.message.reply_text(txt, parse_mode=ParseMode.HTML)
            elif action == "earn":
                context.user_data["awaiting_setting"] = "earn"
                await q.message.reply_text("💰 Send shortener API URL & key:\n<code>https://shrinkme.io/api YOUR_KEY</code>", parse_mode=ParseMode.HTML)
            elif action == "log":
                context.user_data["awaiting_setting"] = "log"
                await q.message.reply_text("📜 Send the numeric Log/Storage Channel ID (make sure the bot is admin there):")
            elif action == "fsub":
                context.user_data["awaiting_setting"] = "fsub"
                await q.message.reply_text("📢 Send: <code>-100CHANNEL_ID https://t.me/channel Title</code>", parse_mode=ParseMode.HTML)
            elif action == "limits":
                context.user_data["awaiting_setting"] = "limits"
                await q.message.reply_text("🚦 Send max files per batch link (e.g. <code>50</code>):", parse_mode=ParseMode.HTML)
            elif action == "mods":
                context.user_data["awaiting_setting"] = "mods"
                await q.message.reply_text("🧑‍💼 Send the numeric Telegram User ID to add as moderator:")
            elif action == "texts":
                context.user_data["awaiting_setting"] = "welcome_text"
                await q.message.reply_text("💬 Send the new custom /start welcome text (HTML supported):")

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("mylinks", cmd_mylinks))
    app.add_handler(CommandHandler("batch", cmd_batch))
    app.add_handler(CommandHandler("done", cmd_done))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("ban", cmd_ban))
    app.add_handler(CommandHandler("unban", cmd_unban))
    app.add_handler(CommandHandler("language", cmd_language))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(
        MessageHandler(
            filters.Document.ALL | filters.VIDEO | filters.PHOTO | filters.AUDIO | filters.VOICE,
            handle_file,
        )
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))


async def run_broadcast(source_msg, update: Update, context: ContextTypes.DEFAULT_TYPE, db: Database, bot_id: int):
    user_ids = await db.get_all_user_ids(bot_id)
    ok = 0
    for uid in user_ids:
        try:
            await source_msg.copy(chat_id=uid)
            ok += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass
    await update.effective_message.reply_text(f"📢 Broadcast delivered to <b>{ok}/{len(user_ids)}</b> users.", parse_mode=ParseMode.HTML)
