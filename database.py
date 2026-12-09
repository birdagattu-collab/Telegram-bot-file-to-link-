import aiosqlite
import secrets
import string
from datetime import datetime, timedelta, timezone
from config import DB_PATH, DEFAULT_USER_SETTINGS


def gen_code(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


class Database:
    def __init__(self, path: str = DB_PATH):
        self.path = path

    async def init(self):
        async with aiosqlite.connect(self.path) as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS bots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token TEXT UNIQUE NOT NULL,
                    username TEXT NOT NULL,
                    name TEXT NOT NULL,
                    owner_id INTEGER NOT NULL,
                    is_master INTEGER DEFAULT 0,
                    is_paused INTEGER DEFAULT 0,
                    public_use INTEGER DEFAULT 1,
                    link_limit INTEGER DEFAULT 50,
                    link_look TEXT DEFAULT 'default',
                    log_channel_id INTEGER DEFAULT 0,
                    shortener_url TEXT DEFAULT '',
                    shortener_api TEXT DEFAULT '',
                    custom_start_text TEXT DEFAULT '',
                    custom_help_text TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    bot_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    username TEXT DEFAULT '',
                    first_name TEXT DEFAULT '',
                    language TEXT DEFAULT 'English',
                    is_banned INTEGER DEFAULT 0,
                    joined_at TEXT NOT NULL,
                    PRIMARY KEY (bot_id, user_id)
                );

                CREATE TABLE IF NOT EXISTS user_defaults (
                    bot_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    language TEXT DEFAULT 'English',
                    timezone TEXT DEFAULT 'India (UTC+5:30)',
                    expires_minutes INTEGER DEFAULT 0,
                    people TEXT DEFAULT 'anyone',
                    password TEXT DEFAULT '',
                    auto_delete_minutes INTEGER DEFAULT 5,
                    resend_allowed INTEGER DEFAULT 0,
                    protect_content INTEGER DEFAULT 0,
                    link_look TEXT DEFAULT 'default',
                    PRIMARY KEY (bot_id, user_id)
                );

                CREATE TABLE IF NOT EXISTS links (
                    code TEXT PRIMARY KEY,
                    bot_id INTEGER NOT NULL,
                    owner_id INTEGER NOT NULL,
                    expires_at TEXT DEFAULT '',
                    people TEXT DEFAULT 'anyone',
                    password TEXT DEFAULT '',
                    auto_delete_minutes INTEGER DEFAULT 5,
                    resend_allowed INTEGER DEFAULT 0,
                    protect_content INTEGER DEFAULT 0,
                    link_look TEXT DEFAULT 'default',
                    clicks INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS link_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    link_code TEXT NOT NULL,
                    storage_chat_id INTEGER NOT NULL,
                    storage_message_id INTEGER NOT NULL,
                    file_name TEXT DEFAULT '',
                    file_type TEXT DEFAULT 'document'
                );

                CREATE TABLE IF NOT EXISTS force_channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    title TEXT DEFAULT '',
                    invite_link TEXT DEFAULT '',
                    UNIQUE (bot_id, channel_id)
                );

                CREATE TABLE IF NOT EXISTS moderators (
                    bot_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (bot_id, user_id)
                );
                """
            )
            await db.commit()

    async def upsert_bot(self, token: str, username: str, name: str, owner_id: int, is_master: bool = False) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """
                INSERT INTO bots (token, username, name, owner_id, is_master, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(token) DO UPDATE SET username=excluded.username, name=excluded.name
                """,
                (token, username, name, owner_id, int(is_master), now),
            )
            await db.commit()
            cur = await db.execute("SELECT * FROM bots WHERE token = ?", (token,))
            row = await cur.fetchone()
            return dict(row)

    async def get_bot(self, bot_id: int) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM bots WHERE id = ?", (bot_id,))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def get_active_cloned_bots(self) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM bots WHERE is_master = 0")
            return [dict(r) for r in await cur.fetchall()]

    async def get_user_bots(self, owner_id: int) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM bots WHERE owner_id = ? AND is_master = 0", (owner_id,))
            return [dict(r) for r in await cur.fetchall()]

    async def update_bot_field(self, bot_id: int, field: str, value):
        allowed = {
            "is_paused", "public_use", "link_limit", "link_look",
            "log_channel_id", "shortener_url", "shortener_api",
            "custom_start_text", "custom_help_text",
        }
        if field not in allowed:
            raise ValueError(f"Disallowed field: {field}")
        async with aiosqlite.connect(self.path) as db:
            await db.execute(f"UPDATE bots SET {field} = ? WHERE id = ?", (value, bot_id))
            await db.commit()

    async def delete_bot(self, bot_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM bots WHERE id = ? AND is_master = 0", (bot_id,))
            await db.commit()

    async def register_user(self, bot_id: int, user_id: int, username: str, first_name: str):
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO users (bot_id, user_id, username, first_name, joined_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(bot_id, user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name
                """,
                (bot_id, user_id, username or "", first_name or "", now),
            )
            await db.commit()

    async def get_user(self, bot_id: int, user_id: int) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM users WHERE bot_id = ? AND user_id = ?", (bot_id, user_id))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def set_user_language(self, bot_id: int, user_id: int, language: str):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("UPDATE users SET language = ? WHERE bot_id = ? AND user_id = ?", (language, bot_id, user_id))
            await db.execute(
                """
                INSERT INTO user_defaults (bot_id, user_id, language) VALUES (?, ?, ?)
                ON CONFLICT(bot_id, user_id) DO UPDATE SET language=excluded.language
                """,
                (bot_id, user_id, language),
            )
            await db.commit()

    async def set_ban(self, bot_id: int, user_id: int, banned: bool):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO users (bot_id, user_id, is_banned, joined_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(bot_id, user_id) DO UPDATE SET is_banned=excluded.is_banned
                """,
                (bot_id, user_id, int(banned), datetime.now(timezone.utc).isoformat()),
            )
            await db.commit()

    async def list_banned(self, bot_id: int) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM users WHERE bot_id = ? AND is_banned = 1", (bot_id,))
            return [dict(r) for r in await cur.fetchall()]

    async def get_all_user_ids(self, bot_id: int) -> list[int]:
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute("SELECT user_id FROM users WHERE bot_id = ? AND is_banned = 0", (bot_id,))
            return [r[0] for r in await cur.fetchall()]

    async def get_user_defaults(self, bot_id: int, user_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM user_defaults WHERE bot_id = ? AND user_id = ?", (bot_id, user_id))
            row = await cur.fetchone()
            if row:
                return dict(row)
            return {"bot_id": bot_id, "user_id": user_id, **DEFAULT_USER_SETTINGS}

    async def update_user_default(self, bot_id: int, user_id: int, field: str, value):
        allowed = {
            "language", "timezone", "expires_minutes", "people", "password",
            "auto_delete_minutes", "resend_allowed", "protect_content", "link_look",
        }
        if field not in allowed:
            raise ValueError(f"Disallowed field: {field}")
        async with aiosqlite.connect(self.path) as db:
            await db.execute("INSERT OR IGNORE INTO user_defaults (bot_id, user_id) VALUES (?, ?)", (bot_id, user_id))
            await db.execute(f"UPDATE user_defaults SET {field} = ? WHERE bot_id = ? AND user_id = ?", (value, bot_id, user_id))
            await db.commit()

    async def reset_user_defaults(self, bot_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM user_defaults WHERE bot_id = ? AND user_id = ?", (bot_id, user_id))
            await db.commit()

    async def create_link(self, bot_id: int, owner_id: int, files: list[dict], settings: dict) -> str:
        code = gen_code(10)
        now = datetime.now(timezone.utc)
        exp_min = int(settings.get("expires_minutes", 0))
        expires_at = (now + timedelta(minutes=exp_min)).isoformat() if exp_min > 0 else ""

        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO links (
                    code, bot_id, owner_id, expires_at, people, password,
                    auto_delete_minutes, resend_allowed, protect_content, link_look, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code, bot_id, owner_id, expires_at,
                    settings.get("people", "anyone"),
                    settings.get("password", ""),
                    int(settings.get("auto_delete_minutes", 5)),
                    int(bool(settings.get("resend_allowed", False))),
                    int(bool(settings.get("protect_content", False))),
                    settings.get("link_look", "default"),
                    now.isoformat(),
                ),
            )
            for f in files:
                await db.execute(
                    """
                    INSERT INTO link_files (link_code, storage_chat_id, storage_message_id, file_name, file_type)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (code, f["storage_chat_id"], f["storage_message_id"], f.get("file_name", ""), f.get("file_type", "document")),
                )
            await db.commit()
        return code

    async def get_link(self, code: str) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM links WHERE code = ?", (code,))
            row = await cur.fetchone()
            if not row:
                return None
            link = dict(row)
            fcur = await db.execute("SELECT * FROM link_files WHERE link_code = ? ORDER BY id ASC", (code,))
            link["files"] = [dict(fr) for fr in await fcur.fetchall()]
            return link

    async def increment_clicks(self, code: str):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("UPDATE links SET clicks = clicks + 1 WHERE code = ?", (code,))
            await db.commit()

    async def get_user_links(self, bot_id: int, owner_id: int, limit: int = 10) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """
                SELECT l.*, COUNT(lf.id) AS file_count
                FROM links l
                LEFT JOIN link_files lf ON lf.link_code = l.code
                WHERE l.bot_id = ? AND l.owner_id = ?
                GROUP BY l.code
                ORDER BY l.created_at DESC
                LIMIT ?
                """,
                (bot_id, owner_id, limit),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def delete_link(self, code: str, owner_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM link_files WHERE link_code = ?", (code,))
            await db.execute("DELETE FROM links WHERE code = ? AND owner_id = ?", (code, owner_id))
            await db.commit()

    async def add_force_channel(self, bot_id: int, channel_id: int, title: str, invite_link: str):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO force_channels (bot_id, channel_id, title, invite_link)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(bot_id, channel_id) DO UPDATE SET title=excluded.title, invite_link=excluded.invite_link
                """,
                (bot_id, channel_id, title, invite_link),
            )
            await db.commit()

    async def remove_force_channel(self, bot_id: int, channel_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM force_channels WHERE bot_id = ? AND channel_id = ?", (bot_id, channel_id))
            await db.commit()

    async def get_force_channels(self, bot_id: int) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM force_channels WHERE bot_id = ?", (bot_id,))
            return [dict(r) for r in await cur.fetchall()]

    async def add_moderator(self, bot_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("INSERT OR IGNORE INTO moderators (bot_id, user_id) VALUES (?, ?)", (bot_id, user_id))
            await db.commit()

    async def remove_moderator(self, bot_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM moderators WHERE bot_id = ? AND user_id = ?", (bot_id, user_id))
            await db.commit()

    async def get_moderators(self, bot_id: int) -> list[int]:
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute("SELECT user_id FROM moderators WHERE bot_id = ?", (bot_id,))
            return [r[0] for r in await cur.fetchall()]

    async def get_stats(self, bot_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            u_cur = await db.execute("SELECT COUNT(*) FROM users WHERE bot_id = ?", (bot_id,))
            users_count = (await u_cur.fetchone())[0]
            l_cur = await db.execute("SELECT COUNT(*), COALESCE(SUM(clicks), 0) FROM links WHERE bot_id = ?", (bot_id,))
            links_count, total_clicks = await l_cur.fetchone()
            f_cur = await db.execute(
                "SELECT COUNT(*) FROM link_files lf JOIN links l ON l.code = lf.link_code WHERE l.bot_id = ?",
                (bot_id,),
            )
            files_count = (await f_cur.fetchone())[0]
            return {
                "users": users_count,
                "links": links_count,
                "clicks": total_clicks,
                "files": files_count,
            }
