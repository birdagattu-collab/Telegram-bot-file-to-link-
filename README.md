# Telegram File Store & Clone Bot

A modular Python Telegram bot (`python-telegram-bot` v21 + `aiosqlite`) matching the features shown in your screenshots:

- **Single & Batch File Links** (`/start`, `/batch`, `/done`, `/mylinks`)
- **Default Link Settings**: Language, Time zone, Expiry timer, People access, Password protection, Auto-delete timer, Re-send toggle, No saving or sharing (`protect_content`), Link look, Reset to default
- **Clone Bots**: Users send a `@BotFather` token and the engine launches their own bot dynamically in the same process
- **Admin Settings** (`/settings`): Link limits, Force-subscribe channels, Log/Storage channel, Earn (URL shortener API), Moderators, Bans (`/ban`, `/unban`), Public use toggle, Custom bot texts, Pause/Resume
- **Broadcast & Stats**: `/broadcast` (reply or interactive) and `/stats`

## Setup Guide

1. **Create your Master Bot & Storage Channel**
   - Open `@BotFather` on Telegram -> `/newbot` -> copy the **Bot Token**.
   - Create a **private Telegram Channel** (this acts as your free unlimited file storage), add your bot as an **Admin** with permission to post messages, and get its Channel ID (e.g. `-1001234567890` via `@userinfobot` or `@RawDataBot`).
   - Get your own Telegram numeric User ID (`OWNER_ID`) from `@userinfobot`.

2. **Install dependencies & configure `.env`**
   ```bash
   pip install -r requirements.txt
   cp .env.example .env
   ```
   Edit `.env` and fill in `MASTER_BOT_TOKEN`, `STORAGE_CHANNEL_ID`, and `OWNER_ID`.

3. **Run the bot**
   ```bash
   python main.py
   ```
