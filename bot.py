import os
import random
import sqlite3
import telebot
from telebot import types

BOT_TOKEN = os.getenv("BOT_TOKEN", "9261412722:AAEXS53h0Zq7E1XoLjlRU2VxjSIXJfGwP70")
ADMIN_IDS = {123456789}  # <-- Замени на свой Telegram ID (можно несколько через запятую)
DB_PATH = "giveaways.db"

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# Временное состояние админа для пошагового создания конкурса
admin_states = {}


# --- База данных ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS giveaways (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            channel TEXT DEFAULT '',
            status TEXT DEFAULT 'active',
            winner_id INTEGER,
            winner_name TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS participants (
            giveaway_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            username TEXT DEFAULT '',
            full_name TEXT DEFAULT '',
            PRIMARY KEY (giveaway_id, user_id)
        )
    """)
    conn.commit()
    conn.close()


def db_execute(query, params=(), fetchone=False, fetchall=False):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(query, params)
    res = None
    if fetchone:
        res = cur.fetchone()
    elif fetchall:
        res = cur.fetchall()
    conn.commit()
    conn.close()
    return res


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def format_user_mention(user_id: int, username: str, full_name: str) -> str:
    label = full_name or (f"@{username}" if username else f"ID {user_id}")
    return f'<a href="tg://user?id={user_id}">{label}</a>'


def check_channel_sub(channel: str, user_id: int) -> bool:
    if not channel:
        return True
    try:
        member = bot.get_chat_member(channel, user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        # Если бот не админ в канале или канал указан неверно — не блокируем участие
        return True


# --- Клавиатуры ---
def main_user_kb():
    kb = types.InlineKeyboardMarkup()
    active = db_execute("SELECT id, title FROM giveaways WHERE status='active' ORDER BY id DESC", fetchall=True)
    for gid, title in active:
        kb.add(types.InlineKeyboardButton(f"🎁 {title}", callback_data=f"view_ga:{gid}"))
    if not active:
        kb.add(types.InlineKeyboardButton("🔄 Обновить список", callback_data="refresh_user"))
    return kb


def giveaway_join_kb(gid: int, channel: str):
    kb = types.InlineKeyboardMarkup()
    if channel:
        clean = channel.lstrip("@")
        kb.add(types.InlineKeyboardButton("📢 Подписаться на канал", url=f"https://t.me/{clean}"))
    kb.add(types.InlineKeyboardButton("✅ Участвовать", callback_data=f"join_ga:{gid}"))
    return kb


def admin_menu_kb():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        types.InlineKeyboardButton("➕ Создать конкурс", callback_data="adm_create"),
        types.InlineKeyboardButton("📋 Конкурсы и выбор победителя", callback_data="adm_list"),
    )
    return kb


# --- Пользовательская часть ---
@bot.message_handler(commands=["start"])
def cmd_start(message):
    # Поддержка deep-link: /start ga_1
    parts = message.text.split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("ga_"):
        try:
            gid = int(parts[1].replace("ga_", ""))
            show_giveaway_to_user(message.chat.id, gid)
            return
        except ValueError:
            pass

    active = db_execute("SELECT id, title FROM giveaways WHERE status='active' ORDER BY id DESC", fetchall=True)
    text = (
        "🎉 <b>Бот конкурсов и розыгрышей</b>\n\n"
        "Выберите активный конкурс ниже, чтобы принять участие:"
        if active else
        "🎉 <b>Бот конкурсов и розыгрышей</b>\n\n"
        "Сейчас нет активных конкурсов. Загляните позже!"
    )
    bot.send_message(message.chat.id, text, reply_markup=main_user_kb())


def show_giveaway_to_user(chat_id: int, gid: int):
    row = db_execute(
        "SELECT id, title, channel, status, winner_id, winner_name FROM giveaways WHERE id=?",
        (gid,),
        fetchone=True,
    )
    if not row:
        bot.send_message(chat_id, "❌ Конкурс не найден.")
        return

    gid, title, channel, status, winner_id, winner_name = row
    count_row = db_execute("SELECT COUNT(*) FROM participants WHERE giveaway_id=?", (gid,), fetchone=True)
    count = count_row[0] if count_row else 0

    ch_line = f"\n📢 Канал: {channel}" if channel else ""
    if status != "active":
        winner_line = f"\n🏆 Победитель: <b>{winner_name}</b>" if winner_name else "\nКонкурс завершён."
        bot.send_message(chat_id, f"🎁 <b>{title}</b>{ch_line}\n👥 Участников: {count}{winner_line}")
        return

    bot.send_message(
        chat_id,
        f"🎁 <b>{title}</b>{ch_line}\n👥 Участников: <b>{count}</b>\n\nНажмите кнопку ниже, чтобы участвовать:",
        reply_markup=giveaway_join_kb(gid, channel),
    )


@bot.callback_query_handler(func=lambda c: c.data == "refresh_user")
def cb_refresh_user(call):
    active = db_execute("SELECT id, title FROM giveaways WHERE status='active' ORDER BY id DESC", fetchall=True)
    text = (
        "🎉 <b>Активные конкурсы:</b>"
        if active else
        "🎉 <b>Бот конкурсов и розыгрышей</b>\n\nСейчас нет активных конкурсов."
    )
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=main_user_kb())
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("view_ga:"))
def cb_view_ga(call):
    gid = int(call.data.split(":")[1])
    bot.answer_callback_query(call.id)
    show_giveaway_to_user(call.message.chat.id, gid)


@bot.callback_query_handler(func=lambda c: c.data.startswith("join_ga:"))
def cb_join_ga(call):
    gid = int(call.data.split(":")[1])
    row = db_execute("SELECT title, channel, status FROM giveaways WHERE id=?", (gid,), fetchone=True)
    if not row or row[2] != "active":
        bot.answer_callback_query(call.id, "Конкурс уже завершён или недоступен.", show_alert=True)
        return

    title, channel, _ = row
    user = call.from_user

    if channel and not check_channel_sub(channel, user.id):
        bot.answer_callback_query(
            call.id,
            f"Сначала подпишитесь на канал {channel}, затем нажмите «Участвовать»!",
            show_alert=True,
        )
        return

    existing = db_execute(
        "SELECT 1 FROM participants WHERE giveaway_id=? AND user_id=?",
        (gid, user.id),
        fetchone=True,
    )
    if existing:
        bot.answer_callback_query(call.id, "Вы уже участвуете в этом конкурсе! ✅", show_alert=True)
        return

    full_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or f"User {user.id}"
    db_execute(
        "INSERT INTO participants (giveaway_id, user_id, username, full_name) VALUES (?, ?, ?, ?)",
        (gid, user.id, user.username or "", full_name),
    )
    bot.answer_callback_query(call.id, f"Вы зарегистрированы в конкурсе «{title}»! 🎉", show_alert=True)


# --- Админ-панель ---
@bot.message_handler(commands=["admin"])
def cmd_admin(message):
    if not is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "⛔ Доступ запрещён.")
        return
    bot.send_message(message.chat.id, "🛠 <b>Админ-панель конкурсов</b>", reply_markup=admin_menu_kb())


@bot.callback_query_handler(func=lambda c: c.data == "adm_menu")
def cb_adm_menu(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
        return
    admin_states.pop(call.from_user.id, None)
    bot.edit_message_text("🛠 <b>Админ-панель конкурсов</b>", call.message.chat.id, call.message.message_id, reply_markup=admin_menu_kb())
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda c: c.data == "adm_create")
def cb_adm_create(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
        return
    admin_states[call.from_user.id] = {"step": "title"}
    bot.answer_callback_query(call.id)
    bot.send_message(
        call.message.chat.id,
        "✏️ Введите <b>название и описание приза</b> конкурса (например: <code>Telegram Premium на 3 мес</code>):",
    )


@bot.message_handler(func=lambda m: is_admin(m.from_user.id) and m.from_user.id in admin_states)
def handle_admin_wizard(message):
    uid = message.from_user.id
    state = admin_states[uid]

    if state["step"] == "title":
        state["title"] = message.text.strip()
        state["step"] = "channel"
        bot.send_message(
            message.chat.id,
            "📢 Укажите <b>@username канала</b> для проверки подписки или отправьте <code>-</code>, если проверка не нужна:",
        )
    elif state["step"] == "channel":
        raw_ch = message.text.strip()
        channel = "" if raw_ch == "-" else (raw_ch if raw_ch.startswith("@") else f"@{raw_ch}")
        title = state["title"]
        admin_states.pop(uid, None)

        db_execute(
            "INSERT INTO giveaways (title, channel, status) VALUES (?, ?, 'active')",
            (title, channel),
        )
        row = db_execute("SELECT last_insert_rowid()", fetchone=True)
        gid = row[0]

        bot_username = bot.get_me().username
        invite_link = f"https://t.me/{bot_username}?start=ga_{gid}"
        ch_info = f"\nКанал подписки: {channel}" if channel else "\nПроверка подписки: выключена"

        bot.send_message(
            message.chat.id,
            f"✅ Конкурс <b>#{gid}</b> создан: <b>{title}</b>{ch_info}\n\n"
            f"Ссылка для поста/рассылки:\n<code>{invite_link}</code>",
            reply_markup=admin_menu_kb(),
        )


@bot.callback_query_handler(func=lambda c: c.data == "adm_list")
def cb_adm_list(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
        return

    rows = db_execute("SELECT id, title, status, winner_name FROM giveaways ORDER BY id DESC LIMIT 15", fetchall=True)
    kb = types.InlineKeyboardMarkup(row_width=1)
    if not rows:
        bot.edit_message_text(
            "📭 Конкурсов пока нет.",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=admin_menu_kb(),
        )
        bot.answer_callback_query(call.id)
        return

    lines = ["📋 <b>Список конкурсов</b> (нажмите, чтобы открыть участников и выбрать победителя):\n"]
    for gid, title, status, winner_name in rows:
        cnt = db_execute("SELECT COUNT(*) FROM participants WHERE giveaway_id=?", (gid,), fetchone=True)[0]
        badge = "🟢 Активен" if status == "active" else f"🏁 Завершён ({winner_name or '—'})"
        lines.append(f"• <b>#{gid}</b> {title} — {badge}, уч.: {cnt}")
        kb.add(types.InlineKeyboardButton(f"#{gid} — {title} ({cnt} уч.)", callback_data=f"adm_ga:{gid}:0"))

    kb.add(types.InlineKeyboardButton("⬅️ Назад в админку", callback_data="adm_menu"))
    bot.edit_message_text("\n".join(lines), call.message.chat.id, call.message.message_id, reply_markup=kb)
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("adm_ga:"))
def cb_adm_ga_page(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
        return

    _, gid_str, page_str = call.data.split(":")
    gid = int(gid_str)
    page = int(page_str)
    per_page = 8

    ga = db_execute(
        "SELECT id, title, channel, status, winner_id, winner_name FROM giveaways WHERE id=?",
        (gid,),
        fetchone=True,
    )
    if not ga:
        bot.answer_callback_query(call.id, "Конкурс не найден", show_alert=True)
        return

    _, title, channel, status, winner_id, winner_name = ga
    participants = db_execute(
        "SELECT user_id, username, full_name FROM participants WHERE giveaway_id=? ORDER BY rowid ASC",
        (gid,),
        fetchall=True,
    )

    total = len(participants)
    start = page * per_page
    chunk = participants[start : start + per_page]

    text = [
        f"🎁 <b>Конкурс #{gid}: {title}</b>",
        f"Статус: <b>{'Активен' if status == 'active' else 'Завершён'}</b>",
        f"Всего участников: <b>{total}</b>",
    ]
    if winner_name:
        text.append(f"🏆 Победитель: <b>{winner_name}</b> (ID <code>{winner_id}</code>)")

    if chunk:
        text.append("\n<b>Участники (нажмите кнопку с номером, чтобы выбрать победителем вручную):</b>")
        for idx, (uid, uname, fname) in enumerate(chunk, start=start + 1):
            u_str = f"@{uname}" if uname else "без @username"
            text.append(f"{idx}. {fname} ({u_str}) — <code>{uid}</code>")
    else:
        text.append("\nПока нет участников.")

    kb = types.InlineKeyboardMarkup(row_width=4)
    # Кнопки ручного выбора победителя для участников на текущей странице
    num_buttons = []
    for idx, (uid, _, _) in enumerate(chunk, start=start + 1):
        num_buttons.append(types.InlineKeyboardButton(f"👑 #{idx}", callback_data=f"pick_win:{gid}:{uid}"))
    if num_buttons:
        kb.add(*num_buttons)

    # Пагинация
    nav_buttons = []
    if page > 0:
        nav_buttons.append(types.InlineKeyboardButton("⬅️ Пред.", callback_data=f"adm_ga:{gid}:{page - 1}"))
    if start + per_page < total:
        nav_buttons.append(types.InlineKeyboardButton("След. ➡️", callback_data=f"adm_ga:{gid}:{page + 1}"))
    if nav_buttons:
        kb.row(*nav_buttons)

    if participants:
        kb.add(types.InlineKeyboardButton("🎲 Выбрать победителя случайно", callback_data=f"rand_win:{gid}"))

    kb.add(types.InlineKeyboardButton("⬅️ К списку конкурсов", callback_data="adm_list"))

    bot.edit_message_text("\n".join(text), call.message.chat.id, call.message.message_id, reply_markup=kb)
    bot.answer_callback_query(call.id)


def finalize_winner(admin_chat_id: int, message_id: int, gid: int, target_uid: int):
    ga = db_execute("SELECT title, channel FROM giveaways WHERE id=?", (gid,), fetchone=True)
    p = db_execute(
        "SELECT user_id, username, full_name FROM participants WHERE giveaway_id=? AND user_id=?",
        (gid, target_uid),
        fetchone=True,
    )
    if not ga or not p:
        bot.send_message(admin_chat_id, "❌ Не удалось найти конкурс или участника.")
        return

    title, channel = ga
    uid, uname, fname = p
    display_name = f"{fname} (@{uname})" if uname else fname

    db_execute(
        "UPDATE giveaways SET status='finished', winner_id=?, winner_name=? WHERE id=?",
        (uid, display_name, gid),
    )

    # Уведомляем победителя в личку
    try:
        bot.send_message(
            uid,
            f"🎉 Поздравляем! Вы выбраны победителем в конкурсе <b>«{title}»</b>!",
        )
    except Exception:
        pass

    # Если привязан канал — публикуем итог в канал
    if channel:
        try:
            bot.send_message(
                channel,
                f"🏆 <b>Итоги конкурса «{title}»</b>\n\n"
                f"Победитель: {format_user_mention(uid, uname, fname)}!",
            )
        except Exception:
            pass

    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("📋 К списку конкурсов", callback_data="adm_list"))
    bot.edit_message_text(
        f"✅ Победитель конкурса <b>«{title}»</b> выбран!\n\n"
        f"🏆 <b>{display_name}</b> (ID <code>{uid}</code>)\n"
        f"Конкурс переведён в статус <b>Завершён</b>.",
        admin_chat_id,
        message_id,
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("pick_win:"))
def cb_pick_win(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
        return
    _, gid_str, uid_str = call.data.split(":")
    bot.answer_callback_query(call.id, "Победитель назначен!")
    finalize_winner(call.message.chat.id, call.message.message_id, int(gid_str), int(uid_str))


@bot.callback_query_handler(func=lambda c: c.data.startswith("rand_win:"))
def cb_rand_win(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
        return
    gid = int(call.data.split(":")[1])
    rows = db_execute("SELECT user_id FROM participants WHERE giveaway_id=?", (gid,), fetchall=True)
    if not rows:
        bot.answer_callback_query(call.id, "Нет участников", show_alert=True)
        return
    chosen_uid = random.choice([r[0] for r in rows])
    bot.answer_callback_query(call.id, "Случайный победитель выбран!")
    finalize_winner(call.message.chat.id, call.message.message_id, gid, chosen_uid)


if __name__ == "__main__":
    init_db()
    print("Bot started...")
    bot.infinity_polling(skip_pending=True)
