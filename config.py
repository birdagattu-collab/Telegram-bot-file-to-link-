import os
from dotenv import load_dotenv

load_dotenv()

MASTER_BOT_TOKEN = os.getenv("9007345525:AAHXypaNOuX4qoCls5LzmXm67docI7nljgg", "")
STORAGE_CHANNEL_ID = int(os.getenv("-1005815479422", "0"))
OWNER_ID = int(os.getenv("6024843711", "0"))
DB_PATH = os.getenv("DB_PATH", "filestore.db")

DEFAULT_USER_SETTINGS = {
    "language": "English",
    "timezone": "India (UTC+5:30)",
    "expires_minutes": 0,       # 0 = Never
    "people": "anyone",         # anyone | members
    "password": "",             # empty = Off
    "auto_delete_minutes": 5,   # 0 = Off, default 5 min
    "resend_allowed": False,    # Re-send: Off
    "protect_content": False,   # No saving or sharing: Off
    "link_look": "default",     # default | compact | card
}

TEXTS = {
    "English": {
        "welcome": (
            "👋 <b>Welcome to {bot_name}!</b>\n\n"
            "Send me any file (video, photo, document, audio) and I'll generate a shareable link.\n"
            "Use /batch to pack many files into a single link."
        ),
        "help": (
            "❓ <b>How it works</b>\n\n"
            "1. Send any file to get a link instantly.\n"
            "2. Use <b>Many Files</b> (/batch) to combine multiple files into one link.\n"
            "3. Customize expiry, password, auto-delete & protection in <b>Default settings</b>.\n"
            "4. Use <b>Clone Bots</b> to launch your own copy of this bot!"
        ),
        "force_sub": "📢 <b>Please join our required channel(s) first to access this file:</b>",
        "banned": "🚫 You are banned from using this bot.",
        "paused": "⏸️ This bot is currently paused by its owner.",
        "expired": "⏳ This link has expired.",
        "ask_password": "🔐 This link is password-protected. Please send the password:",
        "wrong_password": "❌ Incorrect password. Try again:",
        "auto_delete_notice": "⏱️ <i>Files will be deleted from this chat in {minutes} min. Forward or save them before then.</i>",
    },
    "Hindi": {
        "welcome": (
            "👋 <b>{bot_name} mein aapka swagat hai!</b>\n\n"
            "Koi bhi file (video, photo, document, audio) bhejein aur shareable link paayein.\n"
            "Ek link mein multiple files ke liye /batch use karein."
        ),
        "help": (
            "❓ <b>Kaise kaam karta hai</b>\n\n"
            "1. Koi bhi file bhejein aur turant link paayein.\n"
            "2. Multiple files ke liye <b>Many Files</b> (/batch) use karein.\n"
            "3. Expiry, password, auto-delete aur protection <b>Default settings</b> mein set karein.\n"
            "4. <b>Clone Bots</b> se apna khud ka bot banayein!"
        ),
        "force_sub": "📢 <b>File access karne ke liye pehle neeche diye gaye channel(s) join karein:</b>",
        "banned": "🚫 Aapko is bot se ban kiya gaya hai.",
        "paused": "⏸️ Yeh bot abhi owner dwara pause kiya gaya hai.",
        "expired": "⏳ Yeh link expire ho chuka hai.",
        "ask_password": "🔐 Yeh link password-protected hai. Kripya password bhejein:",
        "wrong_password": "❌ Galat password. Dobara koshish karein:",
        "auto_delete_notice": "⏱️ <i>Yeh files {minutes} min mein chat se delete ho jayengi.</i>",
    },
}
