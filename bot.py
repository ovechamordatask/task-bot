import os
import threading
import time
from datetime import datetime, timedelta
import warnings
import uuid

import telebot
from telebot import types
import requests
from pydub import AudioSegment
import speech_recognition as sr
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from openai import OpenAI
from dotenv import load_dotenv
import dateparser

warnings.filterwarnings("ignore", category=DeprecationWarning)

# ======================= ІНІЦІАЛІЗАЦІЯ =======================
load_dotenv()
bot = telebot.TeleBot(os.getenv('TELEGRAM_TOKEN'))
client = OpenAI(api_key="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",
                base_url="https://openrouter.ai/api/v1")

scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/spreadsheets']
creds = ServiceAccountCredentials.from_json_keyfile_name(os.getenv('GOOGLE_CREDENTIALS_JSON'), scope)
sheet = gspread.authorize(creds).open_by_key(os.getenv('GOOGLE_SHEETS_ID')).sheet1

user_chat_id = 3050939

# ======================= ФУНКЦІЇ =======================
def safe_parse_date(date_str):
    if not date_str or date_str == "-":
        return None
    parts = date_str.strip().split(".")
    if len(parts) >= 2 and len(parts[-1]) != 4:
        date_str = f"{date_str} {datetime.now().year}"
    return dateparser.parse(date_str, languages=["uk", "ru", "en"])

def voice_to_text(file_path):
    recognizer = sr.Recognizer()
    with sr.AudioFile(file_path) as source:
        audio = recognizer.record(source)
    try:
        return recognizer.recognize_google(audio, language="uk-UA")
    except:
        return ""

def detect_voice_command(text):
    text = text.lower().strip()
    text = text.replace("усі", "всі")

    if "покажи" in text and "сьогодні" in text and "завдан" in text:
        return "today"
    if ("покажи" in text and "завдан" in text) or ("всі завдання" in text):
        return "tasks"
    if "заверши" in text and "завдан" in text:
        numbers = [int(s) for s in text.split() if s.isdigit()]
        if numbers:
            return ("done", numbers[0])
    if "скільки" in text and "завдан" in text:
        return "stats"
    return None

def parse_task(task_text):
    prompt = f"""Користувач надіслав завдання: "{task_text}"
Розбери його на три частини у форматі:
Завдання|Дедлайн|Пріоритет
- Завдання — коротко, як дія (без слова "завдання").
- Дедлайн — точний час/дата (наприклад, "07.08.2025 15:00" або "-" якщо не вказано).
- Пріоритет — високий, середній або низький.
Відповідай тільки у форматі: Завдання|Дедлайн|Пріоритет"""

    try:
        response = client.chat.completions.create(
            model="mistralai/mistral-7b-instruct",
            messages=[{"role": "user", "content": prompt}]
        )
        result = response.choices[0].message.content.strip().split('|')
    except Exception:
        return task_text, "-", "середній"

    if len(result) != 3:
        return task_text, "-", "середній"

    task = result[0].strip()
    deadline_text = result[1].strip()
    priority = result[2].strip().lower()

    if not task or task.lower() == "завдання":
        task = task_text
    if priority not in ["високий", "середній", "низький"]:
        priority = "середній"

    parsed_date = safe_parse_date(deadline_text)
    deadline = parsed_date.strftime("%d.%m.%Y %H:%M") if parsed_date else "-"

    return task, deadline, priority

def format_task_output(task):
    return f"✅ *Завдання додано:* {task}"

def get_all_tasks(filter_today=False):
    all_tasks = sheet.get_all_values()[1:]
    active = [t for t in all_tasks if t[5].lower() == "в роботі"]
    if filter_today:
        today = datetime.now().strftime("%d.%m.%Y")
        active = [t for t in active if today in t[2]]
    return active

def task_buttons(task_id):
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(types.InlineKeyboardButton("✅ Завершити", callback_data=f"done_{task_id}"))
    keyboard.add(types.InlineKeyboardButton("🔄 Відкласти на завтра", callback_data=f"postpone_{task_id}"))
    keyboard.add(types.InlineKeyboardButton("⏰ Нагадування 1 год", callback_data=f"reminder1h_{task_id}"))
    keyboard.add(types.InlineKeyboardButton("⏰ Нагадування 1 день", callback_data=f"reminder1d_{task_id}"))
    return keyboard

def get_stats():
    all_tasks = sheet.get_all_values()[1:]
    total = len(all_tasks)
    done = sum(1 for t in all_tasks if t[5].lower() == "завершено")
    active = sum(1 for t in all_tasks if t[5].lower() == "в роботі")
    return f"📊 *Статистика:*\n\nВсього завдань: {total}\nАктивних: {active}\nЗавершених: {done}"

# ======================= INLINE CALLBACK =======================
@bot.callback_query_handler(func=lambda call: True)
def callback_inline(call):
    bot.answer_callback_query(call.id)
    data = call.data.split('_')
    action, task_id = data[0], data[1]

    all_tasks = sheet.get_all_values()
    task_row = None
    for idx, row in enumerate(all_tasks[1:], start=2):
        if row[0] == task_id:
            task_row = idx
            break

    if task_row:
        if action == "done":
            sheet.update_cell(task_row, 6, "завершено")
            bot.send_message(call.message.chat.id, "✅ Завдання завершено!")
        elif action == "postpone":
            old_date = safe_parse_date(all_tasks[task_row - 1][2])
            if old_date:
                new_date = old_date + timedelta(days=1)
                sheet.update_cell(task_row, 3, new_date.strftime("%d.%m.%Y %H:%M"))
            bot.send_message(call.message.chat.id, "🔄 Завдання відкладено на завтра!")
        elif action == "reminder1h":
            sheet.update_cell(task_row, 7, "1h")
            bot.send_message(call.message.chat.id, "⏰ Нагадування встановлено за 1 годину!")
        elif action == "reminder1d":
            sheet.update_cell(task_row, 7, "1d")
            bot.send_message(call.message.chat.id, "⏰ Нагадування встановлено за 1 день!")

# ======================= HANDLERS =======================
@bot.message_handler(content_types=['voice'])
def handle_voice(message):
    global user_chat_id
    user_chat_id = message.chat.id
    ogg_path, wav_path = "voice.ogg", "voice.wav"

    try:
        file_info = bot.get_file(message.voice.file_id)
        file_url = f"https://api.telegram.org/file/bot{os.getenv('TELEGRAM_TOKEN')}/{file_info.file_path}"
        response = requests.get(file_url)
        with open(ogg_path, 'wb') as f:
            f.write(response.content)

        sound = AudioSegment.from_file(ogg_path)
        sound.export(wav_path, format="wav")

        text = voice_to_text(wav_path)
        if not text:
            bot.reply_to(message, "❌ Не вдалося розпізнати голосове повідомлення")
            return

        command = detect_voice_command(text)
        if command == "today":
            show_tasks(message)
            return
        if command == "tasks":
            show_tasks(message)
            return
        if isinstance(command, tuple) and command[0] == "done":
            message.text = f"/done {command[1]}"
            mark_done(message)
            return
        if command == "stats":
            bot.send_message(message.chat.id, get_stats(), parse_mode="Markdown")
            return

        task, deadline, priority = parse_task(text)
        task_id = str(uuid.uuid4())[:8]
        sheet.append_row([task_id, task, deadline, priority, "Я", "в роботі", "15m"])
        bot.send_message(message.chat.id,
                         format_task_output(task),
                         parse_mode="Markdown",
                         reply_markup=task_buttons(task_id))

    except Exception as e:
        bot.reply_to(message, f"Помилка при обробці голосового повідомлення: {e}")
    finally:
        if os.path.exists(ogg_path):
            os.remove(ogg_path)
        if os.path.exists(wav_path):
            os.remove(wav_path)

@bot.message_handler(commands=['tasks'])
def show_tasks(message):
    tasks = get_all_tasks()
    if not tasks:
        bot.send_message(message.chat.id, "Немає активних завдань.")
        return
    for t in tasks:
        task_id, task_name = t[0], t[1]
        bot.send_message(message.chat.id, f"• *{task_name}*", parse_mode="Markdown",
                         reply_markup=task_buttons(task_id))

@bot.message_handler(commands=['stats'])
def stats_command(message):
    bot.send_message(message.chat.id, get_stats(), parse_mode="Markdown")

@bot.message_handler(func=lambda m: True, content_types=['text'])
def handle_task(message):
    task, deadline, priority = parse_task(message.text)
    task_id = str(uuid.uuid4())[:8]
    sheet.append_row([task_id, task, deadline, priority, "Я", "в роботі", "15m"])
    bot.send_message(message.chat.id, format_task_output(task),
                     parse_mode="Markdown", reply_markup=task_buttons(task_id))

# ======================= НАГАДУВАННЯ =======================
def reminder_schedule():
    sent_ids = set()
    last_report_15 = None
    last_report_22 = None

    while True:
        tasks = get_all_tasks()
        now = datetime.now()

        for t in tasks:
            try:
                task_id, task_name, deadline_str, _, _, status, reminder_type = t[:7]
                if task_id in sent_ids:
                    continue
                deadline = safe_parse_date(deadline_str)
                if not deadline:
                    continue

                if abs((deadline - now).total_seconds()) <= 30:
                    bot.send_message(user_chat_id, f"⏰ *Нагадування:*\n{task_name}", parse_mode="Markdown")
                    sent_ids.add(task_id)
            except:
                pass

        if now.strftime("%H:%M") == "15:00" and last_report_15 != now.date():
            all_active = get_all_tasks()
            if all_active:
                report = "⏰ *Проміжний звіт (15:00):*\n\n" + "\n".join([f"• {x[1]}" for x in all_active])
                bot.send_message(user_chat_id, report, parse_mode="Markdown")
            last_report_15 = now.date()

        if now.strftime("%H:%M") == "22:00" and last_report_22 != now.date():
            all_active = get_all_tasks()
            if all_active:
                report = "🌙 *Вечірній звіт (22:00):*\n\n" + "\n".join([f"• {x[1]}" for x in all_active])
                bot.send_message(user_chat_id, report, parse_mode="Markdown")
            last_report_22 = now.date()

        time.sleep(30)

def morning_plan():
    while True:
        now = datetime.now().strftime("%H:%M")
        if now == "08:00":
            tasks = get_all_tasks()
            if tasks:
                top5 = tasks[:5]
                text = "🗓 *Планувальник дня (топ-5 завдань):*\n\n"
                for t in top5:
                    text += f"• *{t[1]}*\n"
                bot.send_message(user_chat_id, text, parse_mode="Markdown")
        time.sleep(60)

threading.Thread(target=reminder_schedule, daemon=True).start()
threading.Thread(target=morning_plan, daemon=True).start()

# ======================= СТАРТ =======================
if __name__ == "__main__":
    print("🚀 Бот із виправленими автозвітами та нагадуваннями запущений...")
    bot.polling()