# O'yinlar boti: Xotira, Krestik-nolik va Viktorina (aiogram 3.x), hammasi bitta faylda.
#
# Ishga tushirish:
#     source venv/bin/activate
#     python memory_game_bot.py

import asyncio
import html
import json
import logging
import os
import random
import time
from dataclasses import dataclass, field
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
TOKEN = "8916069405:AAFRtbz7LEQD8NfdFImcGs0QQrHtMp3uOVM"
SCORES_FILE = Path(os.getenv("SCORES_FILE", Path(__file__).with_name("scores.json")))

router = Router()
HOME_CB = "home"


# =====================================================================
# UMUMIY YORDAMCHILAR
# =====================================================================

def home_button() -> InlineKeyboardButton:
    return InlineKeyboardButton(text="🏠 Bosh menyu", callback_data=HOME_CB)


async def safe_edit(call: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    """Xabarni tahrirlaydi; matn o'zgarmagan bo'lsa xato bermaydi."""
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            logging.warning("Edit xatosi: %s", e)


def load_scores() -> dict:
    if SCORES_FILE.exists():
        try:
            return json.loads(SCORES_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_scores(data: dict) -> None:
    tmp = SCORES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SCORES_FILE)  # fayl yarim yozilib qolmasligi uchun


# =====================================================================
# 🧠 XOTIRA O'YINI
# =====================================================================

MEM_TITLE = "🧠 Xotira o'yini"

# Daraja: (qatorlar, ustunlar, nomi)
MEM_LEVELS = {
    "easy": (3, 4, "🟢 Oson (6 juft)"),
    "medium": (4, 4, "🟡 O'rta (8 juft)"),
    "hard": (5, 4, "🔴 Qiyin (10 juft)"),
}

MEM_EMOJIS = [
    "🍎", "🍌", "🍇", "🍉", "🍓", "🍒", "🍑", "🍍",
    "🥝", "🍋", "🥥", "🍔", "🍕", "⚽", "🚗", "🐶",
]

HIDDEN, OPEN, MATCHED = 0, 1, 2
HIDDEN_ICON = "❓"
MATCHED_ICON = "✅"
FLIP_BACK_DELAY = 1.0  # noto'g'ri juftlik necha soniya ko'rinib turadi

MEM_MENU_TEXT = (
    f"<b>{MEM_TITLE}</b>\n\n"
    "Kartalar ostida emojilar yashiringan. Bir xil juftlarni eng kam yurishda toping!\n\n"
    "Darajani tanlang:"
)


@dataclass
class MemoryGame:
    level: str
    rows: int
    cols: int
    cards: list[str]
    state: list[int]
    first: int | None = None
    moves: int = 0
    started: float = field(default_factory=time.time)
    busy: bool = False

    @property
    def pairs_total(self) -> int:
        return len(self.cards) // 2

    @property
    def pairs_found(self) -> int:
        return sum(1 for s in self.state if s == MATCHED) // 2

    @property
    def finished(self) -> bool:
        return self.pairs_found == self.pairs_total


memory_games: dict[int, MemoryGame] = {}


def mem_save_score(level: str, user_id: int, name: str, moves: int, seconds: int) -> bool:
    """Yangi shaxsiy rekord bo'lsa True qaytaradi."""
    data = load_scores()
    level_scores = data.setdefault("memory", {}).setdefault(level, {})
    old = level_scores.get(str(user_id))
    is_record = old is None or (moves, seconds) < (old["moves"], old["time"])
    if is_record:
        level_scores[str(user_id)] = {"name": name, "moves": moves, "time": seconds}
        save_scores(data)
    return is_record


def mem_top_lines() -> list[str]:
    scores = load_scores().get("memory", {})
    lines = [f"<b>{MEM_TITLE}</b>"]
    for key, (_, _, title) in MEM_LEVELS.items():
        entries = sorted(
            scores.get(key, {}).values(), key=lambda e: (e["moves"], e["time"])
        )[:3]
        lines.append(title)
        if not entries:
            lines.append("  — hali natija yo'q")
        for place, e in enumerate(entries, 1):
            lines.append(
                f"  {place}. {html.escape(e['name'])} — {e['moves']} yurish, {e['time']} soniya"
            )
    return lines


def mem_levels_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, (_, _, title) in MEM_LEVELS.items():
        kb.button(text=title, callback_data=f"mem:lvl:{key}")
    kb.adjust(1)
    kb.row(home_button())
    return kb.as_markup()


def mem_board_keyboard(game: MemoryGame) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for i, card in enumerate(game.cards):
        if game.state[i] == HIDDEN:
            text = HIDDEN_ICON
        elif game.state[i] == OPEN:
            text = card
        else:
            text = MATCHED_ICON
        kb.button(text=text, callback_data=f"mem:c:{i}")
    kb.adjust(game.cols)
    kb.row(
        InlineKeyboardButton(text="🔄 Qayta boshlash", callback_data=f"mem:lvl:{game.level}"),
        InlineKeyboardButton(text="📋 Darajalar", callback_data="mem:menu"),
    )
    return kb.as_markup()


def mem_after_keyboard(level: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔁 Yana o'ynash", callback_data=f"mem:lvl:{level}")
    kb.button(text="📋 Darajalar", callback_data="mem:menu")
    kb.adjust(1)
    kb.row(home_button())
    return kb.as_markup()


def mem_board_text(game: MemoryGame) -> str:
    return (
        f"<b>{MEM_TITLE}</b>\n"
        f"Yurishlar: <b>{game.moves}</b>   "
        f"Topilgan juftlar: <b>{game.pairs_found}/{game.pairs_total}</b>\n\n"
        "Kartalarni oching va bir xil juftlarni toping!"
    )


@router.callback_query(F.data == "mem:menu")
async def mem_menu(call: CallbackQuery) -> None:
    memory_games.pop(call.from_user.id, None)
    await safe_edit(call, MEM_MENU_TEXT, mem_levels_keyboard())
    await call.answer()


@router.callback_query(F.data.startswith("mem:lvl:"))
async def mem_level(call: CallbackQuery) -> None:
    level = call.data.split(":", 2)[2]
    if level not in MEM_LEVELS:
        await call.answer("Noma'lum daraja", show_alert=True)
        return

    rows, cols, _ = MEM_LEVELS[level]
    symbols = random.sample(MEM_EMOJIS, rows * cols // 2) * 2
    random.shuffle(symbols)

    game = MemoryGame(
        level=level, rows=rows, cols=cols, cards=symbols, state=[HIDDEN] * len(symbols)
    )
    memory_games[call.from_user.id] = game
    await safe_edit(call, mem_board_text(game), mem_board_keyboard(game))
    await call.answer()


@router.callback_query(F.data.startswith("mem:c:"))
async def mem_card(call: CallbackQuery) -> None:
    game = memory_games.get(call.from_user.id)
    if game is None:
        await call.answer("O'yin topilmadi. Bosh menyudan qayta boshlang.", show_alert=True)
        return
    if game.busy:
        await call.answer()
        return

    i = int(call.data.split(":", 2)[2])
    if game.state[i] != HIDDEN:
        await call.answer()
        return

    game.state[i] = OPEN

    # Birinchi karta
    if game.first is None:
        game.first = i
        await safe_edit(call, mem_board_text(game), mem_board_keyboard(game))
        await call.answer()
        return

    # Ikkinchi karta
    j, game.first = game.first, None
    game.moves += 1

    if game.cards[i] == game.cards[j]:
        game.state[i] = game.state[j] = MATCHED
        if game.finished:
            await mem_finish(call, game)
            return
        await safe_edit(call, mem_board_text(game), mem_board_keyboard(game))
        await call.answer("✅ Juftlik topildi!")
        return

    # Mos kelmadi: ikkalasini ko'rsatib, keyin yopamiz
    game.busy = True
    try:
        await safe_edit(call, mem_board_text(game), mem_board_keyboard(game))
        await call.answer("❌ Mos kelmadi")
        await asyncio.sleep(FLIP_BACK_DELAY)
    finally:
        game.state[i] = game.state[j] = HIDDEN
        game.busy = False
    await safe_edit(call, mem_board_text(game), mem_board_keyboard(game))


async def mem_finish(call: CallbackQuery, game: MemoryGame) -> None:
    seconds = int(time.time() - game.started)
    user = call.from_user
    is_record = mem_save_score(
        game.level, user.id, user.first_name or "Noma'lum", game.moves, seconds
    )
    memory_games.pop(user.id, None)

    text = (
        "🎉 <b>Tabriklaymiz, g'alaba!</b>\n\n"
        f"Daraja: {MEM_LEVELS[game.level][2]}\n"
        f"Yurishlar: <b>{game.moves}</b>\n"
        f"Vaqt: <b>{seconds} soniya</b>"
    )
    if is_record:
        text += "\n\n🏆 <b>Yangi shaxsiy rekord!</b>"
    await safe_edit(call, text, mem_after_keyboard(game.level))
    await call.answer("🎉 G'alaba!")


# =====================================================================
# ❌⭕ KRESTIK-NOLIK (siz ❌, bot ⭕; birinchi siz yurasiz)
# =====================================================================

XO_TITLE = "❌⭕ Krestik-nolik"

EMPTY, X, O = " ", "X", "O"  # X — o'yinchi, O — bot
XO_ICONS = {EMPTY: "⬜", X: "❌", O: "⭕"}
XO_LINES = [
    (0, 1, 2), (3, 4, 5), (6, 7, 8),
    (0, 3, 6), (1, 4, 7), (2, 5, 8),
    (0, 4, 8), (2, 4, 6),
]

XO_LEVELS = {
    "easy": "🟢 Oson (bot tasodifiy yuradi)",
    "medium": "🟡 O'rta (ba'zan xato qiladi)",
    "hard": "🔴 Qiyin (yengib bo'lmaydi)",
}

XO_MENU_TEXT = (
    f"<b>{XO_TITLE}</b>\n\n"
    "Siz ❌, bot ⭕. Birinchi siz yurasiz. Uchta belgini bir qatorga tering!\n\n"
    "Darajani tanlang:"
)


@dataclass
class XoGame:
    level: str
    board: list[str] = field(default_factory=lambda: [EMPTY] * 9)
    over: bool = False


xo_games: dict[int, XoGame] = {}


def xo_winner(board: list[str]) -> tuple[str, tuple[int, int, int]] | None:
    for line in XO_LINES:
        a, b, c = line
        if board[a] != EMPTY and board[a] == board[b] == board[c]:
            return board[a], line
    return None


def xo_free_cells(board: list[str]) -> list[int]:
    return [i for i, v in enumerate(board) if v == EMPTY]


def xo_minimax(board: list[str], turn: str) -> int:
    """Bot (O) nuqtai nazaridan baho: +1 yutadi, 0 durang, -1 yutqazadi."""
    w = xo_winner(board)
    if w:
        return 1 if w[0] == O else -1
    free = xo_free_cells(board)
    if not free:
        return 0
    scores = []
    for i in free:
        board[i] = turn
        scores.append(xo_minimax(board, X if turn == O else O))
        board[i] = EMPTY
    return max(scores) if turn == O else min(scores)


def xo_best_move(board: list[str]) -> int:
    best_cells: list[int] = []
    best_score = -2
    for i in xo_free_cells(board):
        board[i] = O
        score = xo_minimax(board, X)
        board[i] = EMPTY
        if score > best_score:
            best_score, best_cells = score, [i]
        elif score == best_score:
            best_cells.append(i)
    return random.choice(best_cells)


def xo_bot_move(game: XoGame) -> int:
    free = xo_free_cells(game.board)
    if game.level == "easy":
        return random.choice(free)
    if game.level == "medium" and random.random() < 0.4:
        return random.choice(free)
    return xo_best_move(game.board)


def xo_record_result(user_id: int, name: str, result: str) -> None:
    """result: 'win' | 'draw' | 'lose'"""
    data = load_scores()
    stats = data.setdefault("xo", {}).setdefault(
        str(user_id), {"name": name, "win": 0, "draw": 0, "lose": 0}
    )
    stats["name"] = name
    stats[result] += 1
    save_scores(data)


def xo_top_lines() -> list[str]:
    stats = load_scores().get("xo", {})
    entries = sorted(stats.values(), key=lambda e: (-e["win"], e["lose"]))[:5]
    lines = [f"<b>{XO_TITLE}</b>"]
    if not entries:
        lines.append("  — hali natija yo'q")
    for place, e in enumerate(entries, 1):
        lines.append(
            f"  {place}. {html.escape(e['name'])} — "
            f"{e['win']} g'alaba, {e['draw']} durang, {e['lose']} mag'lubiyat"
        )
    return lines


def xo_levels_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, title in XO_LEVELS.items():
        kb.button(text=title, callback_data=f"xo:new:{key}")
    kb.adjust(1)
    kb.row(home_button())
    return kb.as_markup()


def xo_board_keyboard(
    game: XoGame, win_line: tuple[int, int, int] | None = None
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for i, cell in enumerate(game.board):
        text = XO_ICONS[cell]
        if win_line and i in win_line:
            text = "🟩" if cell == X else "🟥"
        callback = "xo:noop" if game.over else f"xo:m:{i}"
        kb.button(text=text, callback_data=callback)
    kb.adjust(3)
    if game.over:
        kb.row(InlineKeyboardButton(text="🔁 Yana o'ynash", callback_data=f"xo:new:{game.level}"))
        kb.row(
            InlineKeyboardButton(text="📋 Darajalar", callback_data="xo:menu"),
            home_button(),
        )
    else:
        kb.row(
            InlineKeyboardButton(text="🔄 Qayta boshlash", callback_data=f"xo:new:{game.level}"),
            InlineKeyboardButton(text="📋 Darajalar", callback_data="xo:menu"),
        )
    return kb.as_markup()


def xo_header(game: XoGame, status: str) -> str:
    return f"<b>{XO_TITLE}</b>  ({XO_LEVELS[game.level].split(' (')[0]})\n\n{status}"


@router.callback_query(F.data == "xo:menu")
async def xo_menu(call: CallbackQuery) -> None:
    xo_games.pop(call.from_user.id, None)
    await safe_edit(call, XO_MENU_TEXT, xo_levels_keyboard())
    await call.answer()


@router.callback_query(F.data == "xo:noop")
async def xo_noop(call: CallbackQuery) -> None:
    await call.answer()


@router.callback_query(F.data.startswith("xo:new:"))
async def xo_new(call: CallbackQuery) -> None:
    level = call.data.split(":", 2)[2]
    if level not in XO_LEVELS:
        await call.answer("Noma'lum daraja", show_alert=True)
        return
    game = XoGame(level=level)
    xo_games[call.from_user.id] = game
    await safe_edit(call, xo_header(game, "Sizning yurishingiz (❌)."), xo_board_keyboard(game))
    await call.answer()


@router.callback_query(F.data.startswith("xo:m:"))
async def xo_move(call: CallbackQuery) -> None:
    game = xo_games.get(call.from_user.id)
    if game is None or game.over:
        await call.answer("O'yin topilmadi. Bosh menyudan qayta boshlang.", show_alert=True)
        return

    i = int(call.data.split(":", 2)[2])
    if game.board[i] != EMPTY:
        await call.answer("Bu katak band!")
        return

    name = call.from_user.first_name or "Noma'lum"
    game.board[i] = X

    w = xo_winner(game.board)
    if w:
        await xo_finish(call, game, "win", w[1], name)
        return
    if not xo_free_cells(game.board):
        await xo_finish(call, game, "draw", None, name)
        return

    # Bot yurishi
    game.board[xo_bot_move(game)] = O
    w = xo_winner(game.board)
    if w:
        await xo_finish(call, game, "lose", w[1], name)
        return
    if not xo_free_cells(game.board):
        await xo_finish(call, game, "draw", None, name)
        return

    await safe_edit(call, xo_header(game, "Sizning yurishingiz (❌)."), xo_board_keyboard(game))
    await call.answer()


async def xo_finish(
    call: CallbackQuery,
    game: XoGame,
    result: str,
    line: tuple[int, int, int] | None,
    name: str,
) -> None:
    game.over = True
    xo_games.pop(call.from_user.id, None)
    xo_record_result(call.from_user.id, name, result)
    status = {
        "win": "🎉 <b>Siz yutdingiz!</b>",
        "lose": "😅 <b>Bot yutdi.</b> Yana urinib ko'ring!",
        "draw": "🤝 <b>Durang!</b>",
    }[result]
    await safe_edit(call, xo_header(game, status), xo_board_keyboard(game, line))
    await call.answer()


# =====================================================================
# ❓ VIKTORINA (10 ta tasodifiy savol)
# =====================================================================

QZ_TITLE = "❓ Viktorina"
QZ_QUESTIONS_PER_GAME = 10

# (savol, to'g'ri javob, [noto'g'ri javoblar])
QZ_BANK: list[tuple[str, str, list[str]]] = [
    ("O'zbekistonning poytaxti qaysi shahar?", "Toshkent", ["Samarqand", "Buxoro", "Xiva"]),
    ("Dunyodagi eng katta okean qaysi?", "Tinch okeani", ["Atlantika okeani", "Hind okeani", "Shimoliy Muz okeani"]),
    ("Quyosh tizimidagi eng katta sayyora qaysi?", "Yupiter", ["Saturn", "Mars", "Yer"]),
    ("Alisher Navoiyning \"Xamsa\"si nechta dostondan iborat?", "5 ta", ["3 ta", "4 ta", "7 ta"]),
    ("Suvning kimyoviy formulasi qanday?", "H₂O", ["CO₂", "O₂", "NaCl"]),
    ("Amir Temur qaysi shaharda tug'ilgan?", "Shahrisabz (Kesh)", ["Samarqand", "Buxoro", "Xiva"]),
    ("O'zbekiston mustaqilligi qaysi yilda e'lon qilingan?", "1991", ["1989", "1993", "2000"]),
    ("Dunyodagi eng baland tog' cho'qqisi qaysi?", "Everest (Jomolungma)", ["Elbrus", "Kilimanjaro", "Monblan"]),
    ("Katta yoshli odamda nechta suyak bor?", "206 ta", ["106 ta", "306 ta", "412 ta"]),
    ("Yerning tabiiy yo'ldoshi qaysi?", "Oy", ["Mars", "Venera", "Quyosh"]),
    ("Mirzo Ulug'bek qaysi fan bilan mashhur?", "Astronomiya", ["Tibbiyot", "Me'morchilik", "Dengizchilik"]),
    ("Qaysi hayvon \"cho'l kemasi\" deb ataladi?", "Tuya", ["Ot", "Eshak", "Fil"]),
    ("Orol dengizi qaysi ikki davlat o'rtasida joylashgan?", "O'zbekiston va Qozog'iston", ["O'zbekiston va Eron", "Qozog'iston va Rossiya", "Turkmaniston va Eron"]),
    ("Futbolda maydonda bitta jamoadan nechta o'yinchi bo'ladi?", "11 ta", ["9 ta", "10 ta", "12 ta"]),
    ("O'rgimchakning nechta oyog'i bor?", "8 ta", ["6 ta", "10 ta", "4 ta"]),
    ("Muhammad al-Xorazmiy qaysi fanning asoschilaridan biri hisoblanadi?", "Algebra", ["Geografiya", "Kimyo", "Biologiya"]),
    ("Qaysi sayyora \"Qizil sayyora\" deb ataladi?", "Mars", ["Venera", "Saturn", "Merkuriy"]),
    ("Quyidagilardan qaysi biri dasturlash tili?", "Python", ["Chrome", "Windows", "Wi-Fi"]),
    ("Samarqanddagi mashhur maydon qaysi?", "Registon", ["Ark", "Minor", "Bibixonim"]),
    ("Yerdagi eng katta qit'a qaysi?", "Osiyo", ["Afrika", "Yevropa", "Avstraliya"]),
    ("Nafas olishimiz uchun asosan qaysi gaz kerak?", "Kislorod", ["Azot", "Vodorod", "Geliy"]),
    ("Eng kichik tub son qaysi?", "2", ["1", "3", "0"]),
    ("12 × 12 nechaga teng?", "144", ["124", "132", "148"]),
    ("Bir kecha-kunduzda necha soat bor?", "24 soat", ["12 soat", "36 soat", "48 soat"]),
]

QZ_MENU_TEXT = (
    f"<b>{QZ_TITLE}</b>\n\n"
    f"Sizga {QZ_QUESTIONS_PER_GAME} ta savol beriladi. Har bir to'g'ri javob uchun 1 ball.\n\n"
    "Tayyormisiz?"
)


@dataclass
class QzQuestion:
    text: str
    options: list[str]
    correct: int  # to'g'ri javobning options ichidagi o'rni


@dataclass
class Quiz:
    questions: list[QzQuestion]
    index: int = 0
    score: int = 0
    answered: bool = False


quizzes: dict[int, Quiz] = {}


def qz_build() -> Quiz:
    picked = random.sample(QZ_BANK, QZ_QUESTIONS_PER_GAME)
    questions = []
    for text, right, wrong in picked:
        options = [right, *wrong]
        random.shuffle(options)
        questions.append(QzQuestion(text, options, options.index(right)))
    return Quiz(questions)


def qz_save_result(user_id: int, name: str, score: int) -> bool:
    """Yangi shaxsiy rekord bo'lsa True qaytaradi."""
    data = load_scores()
    stats = data.setdefault("quiz", {}).setdefault(
        str(user_id), {"name": name, "best": 0, "games": 0}
    )
    stats["name"] = name
    stats["games"] += 1
    is_record = score > stats["best"]
    if is_record:
        stats["best"] = score
    save_scores(data)
    return is_record


def qz_top_lines() -> list[str]:
    stats = load_scores().get("quiz", {})
    entries = sorted(stats.values(), key=lambda e: -e["best"])[:5]
    lines = [f"<b>{QZ_TITLE}</b>"]
    if not entries:
        lines.append("  — hali natija yo'q")
    for place, e in enumerate(entries, 1):
        lines.append(f"  {place}. {html.escape(e['name'])} — {e['best']}/{QZ_QUESTIONS_PER_GAME}")
    return lines


def qz_start_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="▶️ Boshlash", callback_data="qz:start")
    kb.adjust(1)
    kb.row(home_button())
    return kb.as_markup()


def qz_question_keyboard(question: QzQuestion) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for i, option in enumerate(question.options):
        kb.button(text=option, callback_data=f"qz:a:{i}")
    kb.adjust(1)
    return kb.as_markup()


def qz_next_keyboard(is_last: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(
        text="🏁 Natijani ko'rish" if is_last else "➡️ Keyingi savol",
        callback_data="qz:next",
    )
    return kb.as_markup()


def qz_end_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔁 Yana o'ynash", callback_data="qz:start")
    kb.adjust(1)
    kb.row(home_button())
    return kb.as_markup()


def qz_question_text(quiz: Quiz) -> str:
    q = quiz.questions[quiz.index]
    return (
        f"<b>{QZ_TITLE}</b>  •  Savol {quiz.index + 1}/{len(quiz.questions)}  •  "
        f"Ball: {quiz.score}\n\n{html.escape(q.text)}"
    )


@router.callback_query(F.data == "qz:menu")
async def qz_menu(call: CallbackQuery) -> None:
    quizzes.pop(call.from_user.id, None)
    await safe_edit(call, QZ_MENU_TEXT, qz_start_keyboard())
    await call.answer()


@router.callback_query(F.data == "qz:start")
async def qz_start(call: CallbackQuery) -> None:
    quiz = qz_build()
    quizzes[call.from_user.id] = quiz
    await safe_edit(call, qz_question_text(quiz), qz_question_keyboard(quiz.questions[0]))
    await call.answer()


@router.callback_query(F.data.startswith("qz:a:"))
async def qz_answer(call: CallbackQuery) -> None:
    quiz = quizzes.get(call.from_user.id)
    if quiz is None:
        await call.answer("Viktorina topilmadi. Bosh menyudan qayta boshlang.", show_alert=True)
        return
    if quiz.answered:
        await call.answer()
        return

    quiz.answered = True
    chosen = int(call.data.split(":", 2)[2])
    q = quiz.questions[quiz.index]
    if chosen == q.correct:
        quiz.score += 1
        verdict = "✅ <b>To'g'ri!</b>"
    else:
        verdict = f"❌ <b>Noto'g'ri.</b> To'g'ri javob: <b>{html.escape(q.options[q.correct])}</b>"

    is_last = quiz.index == len(quiz.questions) - 1
    text = (
        f"<b>{QZ_TITLE}</b>  •  Savol {quiz.index + 1}/{len(quiz.questions)}  •  "
        f"Ball: {quiz.score}\n\n{html.escape(q.text)}\n\n{verdict}"
    )
    await safe_edit(call, text, qz_next_keyboard(is_last))
    await call.answer()


@router.callback_query(F.data == "qz:next")
async def qz_next(call: CallbackQuery) -> None:
    quiz = quizzes.get(call.from_user.id)
    if quiz is None or not quiz.answered:
        await call.answer()
        return

    # Oxirgi savoldan keyin natija
    if quiz.index == len(quiz.questions) - 1:
        total = len(quiz.questions)
        user = call.from_user
        is_record = qz_save_result(user.id, user.first_name or "Noma'lum", quiz.score)
        quizzes.pop(user.id, None)

        ratio = quiz.score / total
        if ratio == 1:
            comment = "🏆 Mukammal natija!"
        elif ratio >= 0.7:
            comment = "👏 Juda yaxshi!"
        elif ratio >= 0.4:
            comment = "🙂 Yomon emas, yana urinib ko'ring!"
        else:
            comment = "📚 Mashq qilsangiz, yaxshilanadi!"

        text = f"<b>{QZ_TITLE}</b>\n\nNatija: <b>{quiz.score}/{total}</b>\n{comment}"
        if is_record:
            text += "\n\n🏆 <b>Yangi shaxsiy rekord!</b>"
        await safe_edit(call, text, qz_end_keyboard())
        await call.answer()
        return

    quiz.index += 1
    quiz.answered = False
    await safe_edit(call, qz_question_text(quiz), qz_question_keyboard(quiz.questions[quiz.index]))
    await call.answer()


# =====================================================================
# 🎮 BOSH MENYU VA REYTING
# =====================================================================

def home_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=MEM_TITLE, callback_data="mem:menu")
    kb.button(text=XO_TITLE, callback_data="xo:menu")
    kb.button(text=QZ_TITLE, callback_data="qz:menu")
    kb.button(text="🏆 Reyting", callback_data="top")
    kb.adjust(1)
    return kb.as_markup()


def home_text(name: str | None = None) -> str:
    greeting = f"Salom, <b>{html.escape(name)}</b>! 👋\n\n" if name else ""
    return f"{greeting}🎮 <b>O'yinlar markazi</b>\n\nQaysi o'yinni o'ynaymiz?"


def top_text() -> str:
    lines = ["🏆 <b>Reyting</b>", ""]
    for part in (mem_top_lines(), xo_top_lines(), qz_top_lines()):
        lines.extend(part)
        lines.append("")
    return "\n".join(lines).strip()


def top_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(home_button())
    return kb.as_markup()


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(home_text(message.from_user.first_name), reply_markup=home_keyboard())


@router.message(Command("menu", "play"))
async def cmd_menu(message: Message) -> None:
    await message.answer(home_text(), reply_markup=home_keyboard())


@router.message(Command("top"))
async def cmd_top(message: Message) -> None:
    await message.answer(top_text(), reply_markup=top_keyboard())


@router.callback_query(F.data == HOME_CB)
async def cb_home(call: CallbackQuery) -> None:
    await safe_edit(call, home_text(), home_keyboard())
    await call.answer()


@router.callback_query(F.data == "top")
async def cb_top(call: CallbackQuery) -> None:
    await safe_edit(call, top_text(), top_keyboard())
    await call.answer()


async def main() -> None:
    if not TOKEN:
        raise SystemExit(
            "BOT_TOKEN topilmadi. .env faylini yarating (.env.example'dan nusxa oling) "
            "va unga @BotFather bergan tokenni yozing."
        )
    logging.basicConfig(level=logging.INFO)

    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Botni ishga tushirish"),
            BotCommand(command="menu", description="O'yinlar menyusi"),
            BotCommand(command="top", description="Reyting"),
        ]
    )
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
