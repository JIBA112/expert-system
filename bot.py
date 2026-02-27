import os
import time
import hashlib
import random
import asyncio
from collections import defaultdict, deque
from typing import List, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

BOT_TOKEN = "8200925614:AAGn6tx3TnDLKMbSAr-TPduqXtM56aC6hww"

# ---------------- 文案 ----------------
WELCOME_TEXT = "欢迎使用PC28Fight 这里可以模拟加拿大以此达到训练你的算法的目的,是否开始?"
AFTER_INIT_TEXT = (
    "您好,我已经为您生成了20条模拟开奖数据,是否追加? 如追加,请输入/zhui [追加期数](10-100)"
)
CALC_TEXT = "请您开始计算,计算好了点击下方按钮开出下一个数字,输入/edit退出"

# ---------------- 键盘 ----------------
def get_start_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("我确认开始✅️", callback_data="confirm_start")]])

def get_begin_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("不了,开始吧✅️", callback_data="begin_calc")]])

def get_draw_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("开奖✅️", callback_data="draw_next")]])

# ---------------- 随机生成 ----------------
def entropy_random() -> random.Random:
    raw = os.urandom(64) + str(time.time_ns()).encode() + str(os.getpid()).encode()
    seed_int = int.from_bytes(hashlib.sha256(raw).digest(), "big")
    return random.Random(seed_int)

def generate_one_draw() -> Tuple[str, List[int]]:
    rng = entropy_random()
    nums = sorted(rng.sample(range(1, 81), 20))

    s1 = sum(nums[i] for i in [1, 4, 7, 10, 13, 16]) % 10
    s2 = sum(nums[i] for i in [2, 5, 8, 11, 14, 17]) % 10
    s3 = sum(nums[i] for i in [3, 6, 9, 12, 15, 18]) % 10
    total = s1 + s2 + s3
    return f"{s1}+{s2}+{s3}={total}", nums

def render_history(history: List[str]) -> str:
    return "\n\n".join([f"{i+1}. {x}" for i, x in enumerate(history)])

async def send_long_text(chat_send_func, text: str, limit: int = 3500):
    if len(text) <= limit:
        await chat_send_func(text)
        return
    rows = text.split("\n\n")
    buf, cur = [], 0
    for r in rows:
        add = len(r) + 2
        if cur + add > limit:
            await chat_send_func("\n\n".join(buf))
            buf, cur = [r], len(r)
        else:
            buf.append(r)
            cur += add
    if buf:
        await chat_send_func("\n\n".join(buf))

# ---------------- 防刷限频 ----------------
# 规则：action -> (窗口秒数, 最大次数)
RATE_RULES = {
    "start": (30, 5),
    "edit": (30, 6),
    "zhui": (60, 4),
    "confirm_start": (30, 4),
    "begin_calc": (20, 6),
    "draw_next": (60, 25),   # 分钟总量限制
    "draw_fast": (2, 1),     # 开奖按钮最小点击间隔（2秒内最多1次）
}

def init_bot_data(context: ContextTypes.DEFAULT_TYPE):
    bd = context.application.bot_data
    if "rate" not in bd:
        bd["rate"] = defaultdict(lambda: defaultdict(deque))  # rate[user_id][action] = deque[timestamps]
    if "locks" not in bd:
        bd["locks"] = defaultdict(asyncio.Lock)               # locks[user_id]

def check_rate_limit(context: ContextTypes.DEFAULT_TYPE, user_id: int, action: str) -> bool:
    init_bot_data(context)
    window, limit = RATE_RULES[action]
    now = time.monotonic()
    q = context.application.bot_data["rate"][user_id][action]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(now)
    return True

async def deny_too_fast(update: Update, text="操作过快，请稍后再试。"):
    if update.callback_query:
        await update.callback_query.answer(text, show_alert=False)
    else:
        await update.message.reply_text(text)

# ---------------- 指令 ----------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not check_rate_limit(context, user_id, "start"):
        return await deny_too_fast(update)

    context.user_data.clear()
    context.user_data["history"] = []
    context.user_data["started"] = False
    context.user_data["calc_mode"] = False

    await update.message.reply_text(WELCOME_TEXT, reply_markup=get_start_keyboard())

async def edit_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not check_rate_limit(context, user_id, "edit"):
        return await deny_too_fast(update)

    context.user_data.clear()
    await update.message.reply_text(WELCOME_TEXT, reply_markup=get_start_keyboard())

async def zhui(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not check_rate_limit(context, user_id, "zhui"):
        return await deny_too_fast(update)

    if not context.user_data.get("started"):
        return await update.message.reply_text("请先输入/start并点击“我确认开始✅️”。")

    if len(context.args) != 1:
        return await update.message.reply_text("用法: /zhui 期数   (10-100)")

    try:
        n = int(context.args[0])
    except ValueError:
        return await update.message.reply_text("期数必须是数字，范围10-100。")

    if not (10 <= n <= 100):
        return await update.message.reply_text("追加期数范围必须是10-100。")

    # 用户级锁，避免并发追加导致历史乱序
    init_bot_data(context)
    lock = context.application.bot_data["locks"][user_id]
    async with lock:
        history = context.user_data.get("history", [])
        for _ in range(n):
            line, _ = generate_one_draw()
            history.append(line)
        context.user_data["history"] = history

    await send_long_text(update.message.reply_text, render_history(context.user_data["history"]))
    await update.message.reply_text(AFTER_INIT_TEXT, reply_markup=get_begin_keyboard())

# ---------------- 按钮 ----------------
async def button_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    data = query.data

    # 各按钮限频
    if data in ("confirm_start", "begin_calc", "draw_next"):
        if not check_rate_limit(context, user_id, data):
            return await deny_too_fast(update)

    # 开奖按钮额外“快速点击”限制
    if data == "draw_next" and not check_rate_limit(context, user_id, "draw_fast"):
        return await deny_too_fast(update, "点击太快，请稍等2秒。")

    await query.answer()

    if data == "confirm_start":
        init_bot_data(context)
        lock = context.application.bot_data["locks"][user_id]
        async with lock:
            history = []
            for _ in range(20):
                line, _ = generate_one_draw()
                history.append(line)
            context.user_data["history"] = history
            context.user_data["started"] = True
            context.user_data["calc_mode"] = False

        await query.message.reply_text(render_history(history))
        await query.message.reply_text(AFTER_INIT_TEXT, reply_markup=get_begin_keyboard())

    elif data == "begin_calc":
        context.user_data["calc_mode"] = True
        await query.message.reply_text(CALC_TEXT, reply_markup=get_draw_keyboard())

    elif data == "draw_next":
        if not context.user_data.get("started"):
            return await query.message.reply_text("请先 /start 并点击确认开始。")

        init_bot_data(context)
        lock = context.application.bot_data["locks"][user_id]
        async with lock:
            history = context.user_data.get("history", [])
            line, _ = generate_one_draw()
            history.append(line)
            context.user_data["history"] = history
            all_text = render_history(history)

        await send_long_text(query.message.reply_text, all_text)
        await query.message.reply_text("继续请点击：", reply_markup=get_draw_keyboard())

# ---------------- 启动 ----------------
def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("edit", edit_cmd))
    app.add_handler(CommandHandler("zhui", zhui))
    app.add_handler(CallbackQueryHandler(button_router))
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
