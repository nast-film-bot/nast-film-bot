# -*- coding: utf-8 -*-
"""
Webhook-ready bot.py for Render (Flask).
Autostore movies and series (keeps existing files in movies/ and series/).
Author: prepared for Oleg
"""

import os
import uuid
import threading
from typing import Dict, Any, List

from flask import Flask, request
import telebot
from telebot import types

# ---------------------------
# Настройки под Render (безопасные)
# ---------------------------
TOKEN = os.environ.get("", None)
if not TOKEN:
    raise RuntimeError("❌ TELEGRAM_TOKEN не установлен! Укажи его в Render → Environment.")

WEBHOOK_HOST = os.environ.get("WEBHOOK_HOST", None)

WEBHOOK_PATH = f"/{TOKEN}"
WEBHOOK_URL = f"{WEBHOOK_HOST}{WEBHOOK_PATH}" if WEBHOOK_HOST else None

# ---------------------------
# Инициализация
# ---------------------------
bot = telebot.TeleBot(TOKEN)
app = Flask(__name__)

# Директории
MOVIES_DIR = "movies"
SERIES_DIR = "series"
os.makedirs(MOVIES_DIR, exist_ok=True)
os.makedirs(SERIES_DIR, exist_ok=True)

# Временное хранилище загруженных медиа (pid -> {file_id, name})
pending_uploads: Dict[str, Dict[str, Any]] = {}
pending_lock = threading.Lock()


# ---------------------------
# Утилиты
# ---------------------------
def short_id() -> str:
    return uuid.uuid4().hex[:8]


def pretty_title(name: str) -> str:
    return name.replace("_", " ")


def list_movies() -> List[str]:
    if not os.path.exists(MOVIES_DIR):
        return []
    return sorted([os.path.splitext(fn)[0] for fn in os.listdir(MOVIES_DIR) if fn.lower().endswith(".txt")], key=str.lower)


def list_series() -> List[str]:
    if not os.path.exists(SERIES_DIR):
        return []
    return sorted([d for d in os.listdir(SERIES_DIR) if os.path.isdir(os.path.join(SERIES_DIR, d))], key=str.lower)


def list_seasons(sname: str) -> List[str]:
    path = os.path.join(SERIES_DIR, sname)
    if not os.path.exists(path):
        return []
    seasons = [d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d))]
    try:
        seasons_sorted = sorted(seasons, key=lambda x: int(x) if x.isdigit() else 9999)
    except Exception:
        seasons_sorted = seasons
    return seasons_sorted


def list_episodes(sname: str, season: str) -> List[str]:
    path = os.path.join(SERIES_DIR, sname, season)
    if not os.path.exists(path):
        return []
    return [f for f in os.listdir(path) if f.lower().endswith(".txt")]


def extract_digits(name: str) -> int:
    digits = ''.join(ch for ch in name if ch.isdigit())
    return int(digits) if digits else 9999


# ---------------------------
# Telegram handlers
# ---------------------------

@bot.message_handler(commands=['start', 'menu'])
def cmd_start(message):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🎬 Фильмы", callback_data="open_movies"))
    kb.add(types.InlineKeyboardButton("📺 Сериалы", callback_data="open_series"))
    bot.send_message(message.chat.id, "Выберите категорию:", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "open_movies")
def cb_open_movies(call):
    movies = list_movies()
    kb = types.InlineKeyboardMarkup()
    if not movies:
        bot.send_message(call.message.chat.id, "Фильмов пока нет.")
        return
    for m in movies:
        kb.add(types.InlineKeyboardButton(pretty_title(m), callback_data=f"movie:{m}"))
    bot.edit_message_text("Выберите фильм:", call.message.chat.id, call.message.message_id, reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("movie:"))
def cb_send_movie(call):
    _, name = call.data.split(":", 1)
    path = os.path.join(MOVIES_DIR, f"{name}.txt")
    if not os.path.exists(path):
        bot.answer_callback_query(call.id, "Фильм не найден.")
        return
    with open(path, "r", encoding="utf-8") as f:
        file_id = f.read().strip()
    try:
        bot.send_video(call.message.chat.id, file_id)
    except Exception as e:
        bot.send_message(call.message.chat.id, f"Ошибка отправки: {e}")


@bot.callback_query_handler(func=lambda c: c.data == "open_series")
def cb_open_series(call):
    series = list_series()
    kb = types.InlineKeyboardMarkup()
    if not series:
        bot.send_message(call.message.chat.id, "Сериалов пока нет.")
        return
    for s in series:
        kb.add(types.InlineKeyboardButton(pretty_title(s), callback_data=f"series:{s}"))
    bot.edit_message_text("Выберите сериал:", call.message.chat.id, call.message.message_id, reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("series:"))
def cb_series_seasons(call):
    _, name = call.data.split(":", 1)
    seasons = list_seasons(name)
    if not seasons:
        bot.answer_callback_query(call.id, "Сезонов не найдено.")
        return
    kb = types.InlineKeyboardMarkup()
    for s in seasons:
        kb.add(types.InlineKeyboardButton(f"Сезон {s}", callback_data=f"season:{name}:{s}"))
    bot.send_message(call.message.chat.id, f"Сериал: {pretty_title(name)}\nВыберите сезон:", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("season:"))
def cb_show_episodes(call):
    _, name, season = call.data.split(":", 2)
    eps = list_episodes(name, season)
    if not eps:
        bot.answer_callback_query(call.id, "Эпизодов не найдено.")
        return
    eps_sorted = sorted(eps, key=extract_digits)
    kb = types.InlineKeyboardMarkup()
    for ep in eps_sorted:
        epnum = ep.replace(".txt", "")
        kb.add(types.InlineKeyboardButton(epnum, callback_data=f"ep:{name}:{season}:{epnum}"))
    bot.send_message(call.message.chat.id, f"Сезон {season}\nВыберите эпизод:", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ep:"))
def cb_send_episode(call):
    try:
        _, name, season, epnum = call.data.split(":", 3)
    except ValueError:
        bot.answer_callback_query(call.id, "Неправильные данные.")
        return
    path = os.path.join(SERIES_DIR, name, season, f"{epnum}.txt")
    if not os.path.exists(path):
        bot.answer_callback_query(call.id, "Эпизод не найден.")
        return
    with open(path, "r", encoding="utf-8") as f:
        file_id = f.read().strip()
    try:
        bot.send_video(call.message.chat.id, file_id)
    except Exception as e:
        bot.send_message(call.message.chat.id, f"Ошибка отправки: {e}")


# ---------------------------
# Автосохранение видео
# ---------------------------

@bot.message_handler(content_types=["video"])
def handle_video(msg):
    file_id = msg.video.file_id
    pid = short_id()
    with pending_lock:
        pending_uploads[pid] = {"file_id": file_id, "name": None}

    bot.send_message(msg.chat.id, "🎥 Видео получено! Напиши название:")
    bot.register_next_step_handler(msg, handle_name, pid)


def handle_name(msg, pid):
    name = msg.text.strip().replace(" ", "_")
    with pending_lock:
        if pid not in pending_uploads:
            bot.send_message(msg.chat.id, "Время ожидания истекло, отправь снова.")
            return
        pending_uploads[pid]["name"] = name

    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🎬 Фильм", callback_data=f"sf:{pid}"))
    kb.add(types.InlineKeyboardButton("📺 Сериал", callback_data=f"ss:{pid}"))
    bot.send_message(msg.chat.id, "Это фильм или сериал?", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("sf:"))
def cb_save_film(call):
    _, pid = call.data.split(":", 1)
    with pending_lock:
        entry = pending_uploads.pop(pid, None)

    if not entry:
        bot.answer_callback_query(call.id, "Нет временной записи.")
        return

    name = entry["name"]
    file_id = entry["file_id"]

    os.makedirs(MOVIES_DIR, exist_ok=True)
    path = os.path.join(MOVIES_DIR, f"{name}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(file_id)

    bot.answer_callback_query(call.id)
    bot.send_message(call.message.chat.id, f"✔ Фильм '{pretty_title(name)}' сохранён!")


@bot.callback_query_handler(func=lambda c: c.data.startswith("ss:"))
def cb_save_series(call):
    _, pid = call.data.split(":", 1)
    with pending_lock:
        entry = pending_uploads.pop(pid, None)

    if not entry:
        bot.answer_callback_query(call.id, "Нет временной записи.")
        return

    name = entry["name"]
    file_id = entry["file_id"]

    season = "1"
    season_path = os.path.join(SERIES_DIR, name, season)
    os.makedirs(season_path, exist_ok=True)

    existing = [f for f in os.listdir(season_path) if f.lower().endswith(".txt")]
    epnum = len(existing) + 1
    path = os.path.join(season_path, f"episode_{epnum}.txt")

    with open(path, "w", encoding="utf-8") as f:
        f.write(file_id)

    bot.answer_callback_query(call.id)
    bot.send_message(call.message.chat.id, f"✔ Эпизод {epnum} сохранён!")


# ---------------------------
# Webhook route
# ---------------------------

@app.route(WEBHOOK_PATH, methods=['POST'])
def webhook_handler():
    json_str = request.get_data().decode('utf-8')
    update = telebot.types.Update.de_json(json_str)
    bot.process_new_updates([update])
    return '', 200


# ---------------------------
# Функция установки webhook
# ---------------------------

def setup_webhook():
    try:
        bot.remove_webhook()
    except Exception:
        pass

    s = bot.set_webhook(url=WEBHOOK_URL)
    if not s:
        print("Webhook set failed. Check URL and token.")
    else:
        print(f"Webhook set to: {WEBHOOK_URL}")


# ---------------------------
# Авто-установка webhook при запуске на Render
# ---------------------------
if WEBHOOK_URL:
    try:
        setup_webhook()
        print(f"Webhook установлен: {WEBHOOK_URL}")
    except Exception as e:
        print("❌ Ошибка установки webhook:", e)
else:
    print("⚠️ WEBHOOK_HOST не установлен — webhook не будет работать.")


# ---------------------------
# Запуск приложения локально
# ---------------------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
