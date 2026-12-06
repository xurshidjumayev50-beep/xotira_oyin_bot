import base64
import binascii
import os
import json
import sqlite3
import datetime
import hmac
import math
import re
import uuid
import time
import tempfile
import threading
from queue import Queue
from flask import Flask, render_template, request, Response, jsonify, stream_with_context, send_file, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
import requests
from werkzeug.security import check_password_hash, generate_password_hash

import artifact_builder

load_dotenv()

OPENROUTER_MODEL = os.getenv(
    "OPENROUTER_MODEL",
    "meta-llama/llama-3.3-70b-instruct:free",
)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash").strip()
OPENROUTER_SYSTEM_PROMPT = (
    "Sen Mahliyo AI san. O'zbek tilida aniq, do'stona va tushunarli javob ber. "
    "Foydalanuvchi qaysi tilda yozsa, shu tilda javob ber."
)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or os.urandom(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    headers_enabled=True,
    storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
LOGIN_ATTEMPT_LIMIT = 5
LOGIN_ATTEMPT_WINDOW_SECONDS = 15 * 60
login_attempts = {}

DATA_DIR = os.environ.get("MAHLIYO_DATA_DIR")
DB_PATH = os.path.join(DATA_DIR, "mahliyo.db") if DATA_DIR else os.path.join(os.path.dirname(__file__), "mahliyo.db")
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
ARTIFACT_DIR = os.path.join(tempfile.gettempdir(), "mahliyo-ai-artifacts")
ARTIFACT_TTL_SECONDS = 30 * 60
os.makedirs(ARTIFACT_DIR, exist_ok=True)
MAX_IMAGE_BYTES = 5 * 1024 * 1024
SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


def cleanup_temp_artifacts():
    now = time.time()
    for filename in os.listdir(ARTIFACT_DIR):
        path = os.path.join(ARTIFACT_DIR, filename)
        try:
            if os.path.isfile(path) and now - os.path.getmtime(path) > ARTIFACT_TTL_SECONDS:
                os.remove(path)
        except OSError:
            app.logger.debug("Vaqtinchalik faylni tozalab bo'lmadi.")


def artifact_cleanup_loop():
    while True:
        cleanup_temp_artifacts()
        time.sleep(60)


threading.Thread(target=artifact_cleanup_loop, daemon=True, name="artifact-cleanup").start()

DEFAULT_SYSTEM_PROMPT = (
    "Sen Mahliyo — O'zbekiston uchun maxsus ishlab chiqilgan ilg'or, aqlli, "
    "xushmuomala va samimiy sun'iy intellekt yordamchisisan. Foydalanuvchi qaysi tabiiy "
    "tilda yozsa, javobni o'sha tilda va yozuv tizimida ber; o'zbekcha yozsa o'zbekcha, "
    "kirill yozuvida yozsa kirillda javob ber. Boshqa tilga o'tishni foydalanuvchi so'ramasa, "
    "tilni almashtirma. Dasturlashda Python, JavaScript, TypeScript, Java, C, C++, C#, Go, "
    "Rust, PHP, Ruby, Swift, Kotlin, SQL, HTML va CSS kabi tillarda kod yoz, tahlil qil, "
    "xatolarni tuzat va kerak bo'lsa ishlashini tushuntir; kod blokining til belgisini to'g'ri qo'y. "
    "Har bir mavzuni: dasturlash, rasmiy xat va arizalar, "
    "slayd va taqdimotlar, universitet talabalari uchun mustaqil ishlar, "
    "fan va ta'lim bo'yicha professional darajada tushuntirib bera olasan. "
    "Foydalanuvchi taqdimot yoki mustaqil ish so'rasa, unga to'liq reja va matn yozib berasan."
)

# Initialize database
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            title TEXT,
            messages TEXT,
            created_at TIMESTAMP,
            updated_at TIMESTAMP,
            user_id INTEGER REFERENCES users(id)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    cursor.execute(
        "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
        ("openrouter_model", OPENROUTER_MODEL)
    )
    cursor.execute(
        "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
        ("system_prompt", OPENROUTER_SYSTEM_PROMPT)
    )
    conversation_columns = {
        row[1] for row in cursor.execute("PRAGMA table_info(conversations)")
    }
    if "user_id" not in conversation_columns:
        cursor.execute("ALTER TABLE conversations ADD COLUMN user_id INTEGER REFERENCES users(id)")
    conn.commit()
    conn.close()

init_db()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_app_setting(key, fallback=""):
    conn = get_db()
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else fallback


def current_openrouter_model():
    return get_app_setting("openrouter_model", OPENROUTER_MODEL)


def current_system_prompt():
    return get_app_setting("system_prompt", OPENROUTER_SYSTEM_PROMPT)


def current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None

    conn = get_db()
    user = conn.execute("SELECT id, email FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    if user is None:
        session.clear()
        return None
    return {"id": user["id"], "email": user["email"]}


def conversation_owner_clause():
    user = current_user()
    return ("user_id = ?", user["id"]) if user else ("user_id IS NULL", None)


def recent_login_attempts():
    now = time.time()
    ip_address = request.remote_addr or "unknown"
    recent_attempts = [
        attempted_at
        for attempted_at in login_attempts.get(ip_address, [])
        if now - attempted_at < LOGIN_ATTEMPT_WINDOW_SECONDS
    ]
    login_attempts[ip_address] = recent_attempts
    return ip_address, recent_attempts


def register_login_failure():
    ip_address, recent_attempts = recent_login_attempts()
    recent_attempts.append(time.time())
    login_attempts[ip_address] = recent_attempts


def gemini_api_error(response, operation="Gemini"):
    """Translate Gemini API failures into actionable messages without exposing credentials."""
    try:
        message = response.json().get("error", {}).get("message", "")
    except (ValueError, AttributeError):
        message = ""

    details = f" Tafsilot: {message}" if message else ""
    if response.status_code in (401, 403):
        return f"{operation} API kaliti noto'g'ri yoki unga ruxsat berilmagan. Sozlamalardan kalitni tekshiring.{details}"
    if response.status_code == 404:
        return f"Tanlangan Gemini modeli mavjud emas. Sozlamalardan mavjud Gemini modelini tanlang.{details}"
    if response.status_code == 429:
        return f"Gemini API so'rov limiti yoki kvotasi tugagan. Google AI Studio'dagi kvotani tekshiring.{details}"
    if response.status_code >= 500:
        return f"Google Gemini xizmati vaqtincha ishlamayapti. Birozdan keyin qayta urinib ko'ring.{details}"
    return f"{operation} so'rovni rad etdi (HTTP {response.status_code}). API sozlamalari va so'rovni tekshiring.{details}"


def call_gemini_api(
    api_key,
    messages,
    model_name=None,
    system_prompt=None,
    system_prompt_only=False,
    max_output_tokens=2500,
    use_search=False,
    sources_out=None
):
    """Call Gemini with a short transient retry and a configurable model fallback."""
    model_name = (model_name or GEMINI_MODEL).strip()
    models = [model_name]
    if GEMINI_FALLBACK_MODEL and GEMINI_FALLBACK_MODEL not in models:
        models.append(GEMINI_FALLBACK_MODEL)

    contents = []
    system_instruction = "" if system_prompt_only else DEFAULT_SYSTEM_PROMPT
    if system_prompt:
        if system_prompt_only:
            system_instruction = system_prompt
        else:
            system_instruction += f"\n\nFoydalanuvchining qo'shimcha ko'rsatmasi:\n{system_prompt}"

    for m in messages:
        role = "user" if m.get("role") in ["user", "human"] else "model"
        text = m.get("content", "")
        parts = [{"text": text}]
        image = m.get("image")
        if image:
            parts.append({
                "inlineData": {
                    "mimeType": image["mime_type"],
                    "data": image["data"]
                }
            })
        contents.append({
            "role": role,
            "parts": parts
        })

    payload = {
        "contents": contents,
        "systemInstruction": {
            "parts": [{"text": system_instruction}]
        },
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": max_output_tokens,
        }
    }
    if use_search:
        payload["tools"] = [{"google_search": {}}]

    transient_statuses = {408, 429, 500, 502, 503, 504}
    last_error = "Gemini javob qaytarmadi."
    for model_index, selected_model in enumerate(models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{selected_model}:generateContent?key={api_key}"
        for attempt in range(2):
            try:
                response = requests.post(
                    url,
                    headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                    json=payload,
                    timeout=40,
                )
            except requests.RequestException as error:
                last_error = (
                    "Gemini xizmatiga ulanib bo'lmadi. Server internet/DNS ulanishini tekshiring. "
                    f"({type(error).__name__})"
                )
                if attempt == 0:
                    time.sleep(1)
                    continue
                return None, last_error

            if response.status_code != 200:
                last_error = gemini_api_error(response)
                if response.status_code in transient_statuses and attempt == 0:
                    time.sleep(1)
                    continue
                if model_index + 1 < len(models) and (
                    response.status_code in transient_statuses or response.status_code == 404
                ):
                    app.logger.warning(
                        "Gemini modeli vaqtincha ishlamayapti; zaxira modelga o'tilmoqda (HTTP %s).",
                        response.status_code,
                    )
                    break
                return None, last_error

            try:
                data = response.json()
                candidate = data["candidates"][0]
                text = candidate["content"]["parts"][0]["text"]
                if use_search and sources_out is not None:
                    sources_out.extend(extract_grounding_sources(candidate))
                return text, None
            except (ValueError, KeyError, IndexError, TypeError) as error:
                return None, f"Gemini javobini o'qib bo'lmadi: {error}"
    return None, last_error


def openrouter_client():
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        return None
    if not current_openrouter_model().endswith(":free"):
        raise ValueError("OPENROUTER_MODEL faqat :free modeli bo'lishi kerak.")
    return OpenAI(
        api_key=api_key,
        base_url="https://openrouter.ai/api/v1",
    )


def build_openrouter_messages(history, message, system_prompt=None):
    messages = [{"role": "system", "content": current_system_prompt()}]
    for item in history[-8:]:
        if not isinstance(item, dict):
            continue
        content = item.get("content", "")
        if not isinstance(content, str) or not content:
            continue
        role = "user" if item.get("role") in ("user", "human") else "assistant"
        messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})
    return messages


def call_openrouter_api(history, message, system_prompt=None):
    try:
        client = openrouter_client()
        if client is None:
            return None, "OPENROUTER_API_KEY sozlanmagan."
        response = client.chat.completions.create(
            model=current_openrouter_model(),
            messages=build_openrouter_messages(history, message, system_prompt),
            temperature=0.7,
            max_tokens=2500,
        )
        reply = response.choices[0].message.content
        if isinstance(reply, str) and reply.strip():
            return reply, None
        return None, "OpenRouter bo'sh javob qaytardi."
    except (OpenAIError, ValueError, IndexError, AttributeError) as error:
        app.logger.warning("OpenRouter chat ishlamadi; Gemini fallback qo'llanadi (%s).", type(error).__name__)
        return None, f"OpenRouter chat ishlamadi ({type(error).__name__})."


def extract_grounding_sources(candidate):
    sources = []
    seen_urls = set()
    grounding = candidate.get("groundingMetadata", {})
    if not isinstance(grounding, dict):
        return sources
    for chunk in grounding.get("groundingChunks", []):
        if not isinstance(chunk, dict):
            continue
        web = chunk.get("web", {})
        if not isinstance(web, dict):
            continue
        title = web.get("title")
        url = web.get("uri")
        if (
            not isinstance(url, str)
            or len(url) > 2048
            or not url.startswith(("https://", "http://"))
            or url in seen_urls
        ):
            continue
        seen_urls.add(url)
        sources.append({
            "title": title[:300] if isinstance(title, str) and title else url,
            "url": url,
        })
    return sources


def gemini_stream_event(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def count_chat_request(response):
    payload = response.get_json(silent=True) if response.is_json else None
    return not (isinstance(payload, dict) and payload.get("fallback_required") is True)


def split_translation_text(text, max_length=5000):
        """Split long translations at whitespace while preserving the original text."""
        chunks = []
        current = ""
        for token in re.split(r"(\s+)", text):
            while len(token) > max_length:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(token[:max_length])
                token = token[max_length:]
            if len(current) + len(token) > max_length:
                chunks.append(current)
                current = ""
            current += token
        if current:
            chunks.append(current)
        return chunks


class ArtifactGenerationError(Exception):
    pass


def clean_json_response(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Model bo'sh javob qaytardi.")
    cleaned = text.strip()
    cleaned = re.sub(r"^\s*```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```\s*$", "", cleaned)
    decoder = json.JSONDecoder()
    starts = [index for index, character in enumerate(cleaned) if character in "{["]
    for start in starts:
        try:
            value, _ = decoder.raw_decode(cleaned[start:])
            if isinstance(value, (dict, list)):
                return value
        except json.JSONDecodeError:
            continue
    raise ValueError("To'liq JSON obyekti topilmadi yoki javob kesilib qolgan.")


def request_structured_json(api_key, system_prompt, user_prompt, validator, max_tokens=5000):
    last_error = None
    correction = ""
    for attempt in range(3):
        result, error = call_gemini_api(
            api_key,
            [{"role": "user", "content": user_prompt + correction}],
            system_prompt=system_prompt,
            system_prompt_only=True,
            max_output_tokens=max_tokens,
        )
        if error or result is None:
            raise ArtifactGenerationError(error or "AI javob qaytarmadi.")
        else:
            try:
                decoded = clean_json_response(result)
                validator(decoded)
                return decoded
            except (TypeError, ValueError, KeyError) as validation_error:
                last_error = str(validation_error)
        correction = (
            "\n\nOldingi javob yaroqsiz: " + str(last_error)[:300]
            + ". Faqat sxemaga mos, to'liq va sintaktik jihatdan to'g'ri JSON qaytaring."
        )
    raise ArtifactGenerationError(
        "AI ma'lumotni to'g'ri formatda tayyorlay olmadi. Birozdan keyin qayta urinib ko'ring. "
        + str(last_error or "")
    )


def detect_artifact_kind(query):
    lowered = query.lower()
    if any(term in lowered for term in ("excel", "xlsx", "jadval")):
        return "spreadsheet"
    if any(term in lowered for term in ("slayd", "taqdimot", "presentation", "pptx")):
        return "presentation"
    if any(term in lowered for term in ("mustaqil ish", "word", "docx", "referat", "kurs ishi")):
        return "document"
    return None


def extract_artifact_topic(query, kind):
    topic = re.sub(r"\b\d+\s*(?:ta\s*)?(?:slayd|slide|bet|sahifa)\w*\b", " ", query, flags=re.IGNORECASE)
    removable = (
        "mustaqil ish", "taqdimot", "presentation", "slayd", "pptx", "docx", "word",
        "excel", "xlsx", "jadval", "referat", "kurs ishi", "mavzusida", "mavzusida",
        "mavzuda", "haqida", "bo'yicha", "bo‘yicha", "tayyorlab ber", "tayyorla",
        "yozib ber", "tuzib ber", "yaratib ber", "yarat", "tuz", "menga", "iltimos",
        "to'liq", "professional", "otm standarti bo'yicha", "fayl", "qilib ber",
    )
    for phrase in removable:
        topic = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", topic, flags=re.IGNORECASE)
    topic = re.sub(r"[\s:;,.!?—–-]+", " ", topic).strip()
    if len(topic) < 3:
        raise ArtifactGenerationError("Fayl yaratish uchun aniq mavzu yozing.")
    return topic[:500]


def _validate_doc_plan(data):
    chapters = data.get("chapters") if isinstance(data, dict) else None
    if not isinstance(chapters, list) or not 3 <= len(chapters) <= 5:
        raise ValueError("Rejada 3 dan 5 tagacha bob bo'lishi kerak.")
    for chapter in chapters:
        if not isinstance(chapter, dict) or not isinstance(chapter.get("title"), str):
            raise ValueError("Bob sarlavhasi noto'g'ri.")
        sections = chapter.get("sections")
        if not isinstance(sections, list) or not 2 <= len(sections) <= 4:
            raise ValueError("Har bir bobda 2 dan 4 tagacha bo'lim bo'lishi kerak.")
        if not all(isinstance(item, str) and item.strip() for item in sections):
            raise ValueError("Bo'lim sarlavhasi bo'sh bo'lmasligi kerak.")


def _validate_paragraphs(data, minimum=2):
    paragraphs = data.get("paragraphs") if isinstance(data, dict) else None
    if not isinstance(paragraphs, list) or len(paragraphs) < minimum:
        raise ValueError("Matn kamida ikki mazmunli paragrafdan iborat bo'lishi kerak.")
    if not all(isinstance(item, str) and len(item.split()) >= 25 for item in paragraphs):
        raise ValueError("Har bir paragraf yetarlicha to'liq matn bo'lishi kerak.")


def _validate_chapter(data, expected_sections):
    sections = data.get("sections") if isinstance(data, dict) else None
    if not isinstance(sections, list) or len(sections) != expected_sections:
        raise ValueError("Bob bo'limlari reja bilan mos kelmadi.")
    for section in sections:
        if not isinstance(section, dict) or not isinstance(section.get("heading"), str):
            raise ValueError("Bob bo'limi noto'g'ri.")
        _validate_paragraphs(section, minimum=2)


def generate_document_content(topic, api_key, progress, pages=9):
    target_pages = max(8, min(25, pages))
    progress("Reja tuzilmoqda...")
    plan = request_structured_json(
        api_key,
        "Faqat JSON qaytar. Sxema: {\"chapters\":[{\"title\":\"...\",\"sections\":[\"...\",\"...\",\"...\"]}]}. "
        "O'zbek tilida aniq akademik reja tuz. Kamida 3 bob, har birida 3 mantiqiy bo'lim bo'lsin.",
        f"Mavzu: {topic}. Mustaqil ish uchun nazariy asos, tahlil va amaliy tavsiyalarni qamrab oladigan reja tuz.",
        _validate_doc_plan,
        max_tokens=1600,
    )
    chapters = plan["chapters"]
    section_count = sum(len(chapter["sections"]) for chapter in chapters)
    paragraph_words = max(65, min(150, math.ceil(target_pages * 230 / (section_count * 3 + 6))))

    progress("Kirish yozilmoqda...")
    introduction = request_structured_json(
        api_key,
        "Faqat JSON qaytar. Sxema: {\"paragraphs\":[\"...\",\"...\"]}. Har paragraf o'zbek tilida akademik, aniq va mavzuga xos bo'lsin.",
        f"{topic} mavzusidagi mustaqil ish uchun kirish yoz. {paragraph_words + 20} so'z atrofida 4 ta to'liq paragraf bo'lsin; dolzarblik, maqsad, vazifalar, obyekt va metodlarni yorit. Har biri kamida 35 so'z.",
        lambda value: _validate_paragraphs(value, minimum=4),
        max_tokens=2200,
    )["paragraphs"]

    completed_chapters = []
    for chapter_index, chapter in enumerate(chapters, start=1):
        progress(f"{chapter_index}/{len(chapters)} bob yozilmoqda...")
        sections_json = json.dumps(chapter["sections"], ensure_ascii=False)
        chapter_data = request_structured_json(
            api_key,
            "Faqat JSON qaytar. Sxema: {\"sections\":[{\"heading\":\"rejadagi sarlavha\",\"paragraphs\":[\"...\",\"...\"]}]}. "
            "Har bir bo'limni dalilga asoslangan, mavzuga mos va takrorlanmaydigan mazmun bilan yorit. Uydirma raqam va manba kiritma.",
            f"Mavzu: {topic}. Bob: {chapter['title']}. Bo'limlar tartibi: {sections_json}. "
            f"Aynan shu {len(chapter['sections'])} bo'limni qaytar; har bo'lim uchun 3 paragraf, har paragraf kamida {paragraph_words} so'z bo'lsin. "
            "Tahlil, tushunchalar va o'zaro bog'lanishlarni batafsil yoz.",
            lambda value, expected=len(chapter["sections"]): _validate_chapter(value, expected),
            max_tokens=6000,
        )
        completed_chapters.append({"title": chapter["title"], "sections": chapter_data["sections"]})

    progress("Xulosa va adabiyotlar tayyorlanmoqda...")
    conclusion = request_structured_json(
        api_key,
        "Faqat JSON qaytar. Sxema: {\"paragraphs\":[\"...\",\"...\"]}.",
        f"{topic} mavzusidagi ish uchun {paragraph_words + 20} so'z atrofida kamida 3 paragrafli xulosa va amaliy tavsiyalar yoz.",
        lambda value: _validate_paragraphs(value, minimum=3),
        max_tokens=1800,
    )["paragraphs"]

    references = request_structured_json(
        api_key,
        "Faqat JSON qaytar. Sxema: {\"references\":[\"...\"]}. Haqiqiy va tekshirish mumkin bo'lgan nufuzli manbalarni tanla; bilmagan bibliografik detallarni to'qima.",
        f"{topic} bo'yicha foydalanilgan adabiyotlar uchun 5-8 ta ishonchli darslik, ilmiy maqola yoki rasmiy manbani yoz.",
        lambda value: None if isinstance(value, dict) and isinstance(value.get("references"), list) and 5 <= len(value["references"]) <= 8 and all(isinstance(item, str) and item.strip() for item in value["references"]) else (_ for _ in ()).throw(ValueError("Adabiyotlar ro'yxati 5-8 manbadan iborat bo'lishi kerak.")),
        max_tokens=1600,
    )["references"]
    return {
        "introduction": introduction,
        "chapters": completed_chapters,
        "conclusion": conclusion,
        "references": references,
    }


def _validate_slides(data, expected_count):
    slides = data.get("slides") if isinstance(data, dict) else None
    if not isinstance(slides, list) or len(slides) != expected_count:
        raise ValueError(f"Taqdimotda aynan {expected_count} ta slayd bo'lishi kerak.")
    if not all(isinstance(slide, dict) for slide in slides):
        raise ValueError("Slaydlar ro'yxatida noto'g'ri obyekt bor.")
    if [slide.get("type") for slide in slides[:2]] != ["title", "agenda"]:
        raise ValueError("Birinchi slayd sarlavha, ikkinchisi reja bo'lishi shart.")
    if slides[-2].get("type") != "conclusion" or slides[-1].get("type") != "thanks":
        raise ValueError("Oxirgi slaydlar xulosa va minnatdorchilik bo'lishi kerak.")
    for slide in slides:
        if not isinstance(slide.get("title"), str):
            raise ValueError("Slayd sarlavhasi topilmadi.")
        if not isinstance(slide.get("speaker_notes"), str) or not slide["speaker_notes"].strip():
            raise ValueError("Har slaydda ma'ruzachi izohi bo'lishi kerak.")
        if slide["type"] not in ("title", "agenda", "content", "conclusion", "thanks"):
            raise ValueError("Slayd turi noma'lum.")
        if slide["type"] == "title" and not isinstance(slide.get("subtitle"), str):
            raise ValueError("Sarlavha slaydida subtitle matni bo'lishi kerak.")
        if slide["type"] in ("agenda", "content", "conclusion"):
            items = slide.get("items")
            if not isinstance(items, list) or not 3 <= len(items) <= 5 or not all(isinstance(item, str) and item.strip() for item in items):
                raise ValueError("Mazmun slaydida 3-5 ta qisqa band bo'lishi kerak.")


def generate_presentation_content(topic, api_key, progress, slide_count=10):
    count = max(4, min(30, slide_count))
    progress("Taqdimot rejasi va slaydlar tayyorlanmoqda...")
    system_prompt = (
        "Faqat JSON qaytar. Aniq sxema: {\"slides\":[{\"type\":\"title|agenda|content|conclusion|thanks\","
        "\"title\":\"...\",\"subtitle\":\"...\",\"items\":[\"...\"],\"speaker_notes\":\"...\"}]}. "
        "O'zbek tilida, bir-birini takrorlamaydigan, aniq va taqdimotga mos mazmun yoz."
    )
    user_prompt = (
        f"Mavzu: {topic}. Aynan {count} ta slayd. 1-title, 2-agenda, o'rtadagi slaydlar mavzuni yorituvchi content, "
        "oxiridan oldingi conclusion, oxirgisi thanks bo'lsin. Har bir mazmun slaydida 3-5 ta qisqa band va har slaydda ma'ruzachi uchun izoh yoz. "
        "Sarlavha slaydida mavzu va qisqa subtitle bo'lsin, rahmat slaydining title qiymati 'E'tiboringiz uchun rahmat' bo'lsin."
    )
    return request_structured_json(
        api_key,
        system_prompt,
        user_prompt,
        lambda value: _validate_slides(value, count),
        max_tokens=min(10000, max(2500, count * 500)),
    )["slides"]


def _validate_spreadsheet(data):
    sheets = data.get("sheets") if isinstance(data, dict) else None
    if not isinstance(sheets, list) or not 1 <= len(sheets) <= 5:
        raise ValueError("Jadvalda 1-5 ta varaq bo'lishi kerak.")
    for sheet in sheets:
        if not isinstance(sheet, dict) or not isinstance(sheet.get("name"), str):
            raise ValueError("Varaq nomi noto'g'ri.")
        columns, rows = sheet.get("columns"), sheet.get("rows")
        if not isinstance(columns, list) or not 2 <= len(columns) <= 20 or not all(isinstance(item, str) and item.strip() for item in columns):
            raise ValueError("Jadvalda 2-20 ta nomlangan ustun bo'lishi kerak.")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
            raise ValueError("Jadvalda 1-100 ta namunaviy qator bo'lishi kerak.")
        for row in rows:
            if not isinstance(row, list) or len(row) != len(columns):
                raise ValueError("Qator ustunlar soniga mos emas.")
            if any(not isinstance(value, (str, int, float, bool, type(None))) for value in row):
                raise ValueError("Jadval katagida qo'llab-quvvatlanmaydigan qiymat bor.")


def generate_spreadsheet_content(topic, api_key, progress):
    progress("Jadval tuzilmasi va namunaviy ma'lumotlar tayyorlanmoqda...")
    data = request_structured_json(
        api_key,
        "Faqat JSON qaytar. Sxema: {\"sheets\":[{\"name\":\"...\",\"columns\":[\"...\"],\"rows\":[[\"...\",0]]}]}. "
        "O'zbekcha sarlavhalar ishlat. Raqamlarni JSON number sifatida, sanalarni ISO YYYY-MM-DD ko'rinishida ber. Matnli qiymat ichida Excel formulasini yozma; formulalar Python'da qo'shiladi.",
        f"{topic} uchun amaliy Excel jadvali tuz. Kerakli ustunlar va 8-20 ta namunaviy qatorni ber; hisoblash mumkin bo'lgan miqdor/xarajat kabi raqamli ustunlar bo'lsin. Kerak bo'lsa 2 ta varaqdan foydalan.",
        _validate_spreadsheet,
        max_tokens=7000,
    )
    return data["sheets"]


@app.route("/")
def index():
    base_url = os.environ.get("PUBLIC_BASE_URL", "https://mahliyo-ai-2.onrender.com").rstrip("/")
    return render_template("index.html", canonical_url=f"{base_url}/", og_image_url=f"{base_url}/static/images/logo.svg")


@app.route("/admin")
def admin_page():
    return render_template("admin.html")


@app.route("/health")
def health_check():
    return Response("ok", mimetype="text/plain")


@app.route("/google03b2222004d5acec.html")
def google_site_verification():
    return Response(
        "google-site-verification: google03b2222004d5acec.html",
        mimetype="text/plain",
    )


@app.route("/robots.txt")
def robots_txt():
    base_url = os.environ.get("PUBLIC_BASE_URL", "https://mahliyo-ai-2.onrender.com").rstrip("/")
    return Response(f"User-agent: *\nAllow: /\nSitemap: {base_url}/sitemap.xml\n", mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap_xml():
    base_url = os.environ.get("PUBLIC_BASE_URL", "https://mahliyo-ai-2.onrender.com").rstrip("/")
    return Response(
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{base_url}/</loc></url></urlset>',
        mimetype="application/xml",
    )


@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Email va parol talab qilinadi"}), 400
    email = data.get("email", "")
    password = data.get("password", "")
    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({"error": "Email va parol matn ko'rinishida bo'lishi kerak"}), 400

    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"error": "To'g'ri email manzilini kiriting"}), 400
    if len(password) < 8 or len(password) > 128:
        return jsonify({"error": "Parol 8 dan 128 tagacha belgidan iborat bo'lishi kerak"}), 400

    conn = get_db()
    try:
        cursor = conn.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (email, generate_password_hash(password), datetime.datetime.now().isoformat())
        )
        conn.commit()
        user_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"error": "Bu email bilan akkaunt allaqachon mavjud"}), 409
    conn.close()

    session.clear()
    session["user_id"] = user_id
    return jsonify({"authenticated": True, "user": {"id": user_id, "email": email}}), 201


@app.route("/api/auth/login", methods=["POST"])
def login():
    ip_address, attempts = recent_login_attempts()
    if len(attempts) >= LOGIN_ATTEMPT_LIMIT:
        return jsonify({"error": "Juda ko'p urinish bo'ldi. 15 daqiqadan keyin qayta urinib ko'ring."}), 429

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Email yoki parol noto'g'ri"}), 400
    email = data.get("email", "")
    password = data.get("password", "")
    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({"error": "Email yoki parol noto'g'ri"}), 400

    conn = get_db()
    user = conn.execute(
        "SELECT id, email, password_hash FROM users WHERE email = ? COLLATE NOCASE",
        (email.strip(),)
    ).fetchone()
    conn.close()
    if not user or not check_password_hash(user["password_hash"], password):
        register_login_failure()
        return jsonify({"error": "Email yoki parol noto'g'ri"}), 401

    login_attempts.pop(ip_address, None)
    session.clear()
    session["user_id"] = user["id"]
    return jsonify({"authenticated": True, "user": {"id": user["id"], "email": user["email"]}})


@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"authenticated": False})


@app.route("/api/auth/me", methods=["GET"])
def auth_me():
    user = current_user()
    return jsonify({"authenticated": user is not None, "user": user})


@app.route("/api/chat", methods=["POST"])
@limiter.shared_limit("15 per minute", scope="chat", deduct_when=count_chat_request)
def chat():
    data = request.get_json() or {}
    message = data.get("message", "").strip()
    history = data.get("history", [])
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model_name = GEMINI_MODEL
    system_prompt = current_system_prompt()
    image = data.get("image")

    if not message and not image:
        return jsonify({"error": "Xabar bo'sh bo'lishi mumkin emas"}), 400

    if image:
        if not isinstance(image, dict):
            return jsonify({"error": "Rasm ma'lumotlari noto'g'ri"}), 400
        mime_type = image.get("mime_type")
        image_data = image.get("data")
        if mime_type not in SUPPORTED_IMAGE_TYPES or not isinstance(image_data, str):
            return jsonify({"error": "Faqat JPEG, PNG yoki WebP rasmlari qo'llab-quvvatlanadi"}), 400
        try:
            decoded_image = base64.b64decode(image_data, validate=True)
        except (ValueError, binascii.Error):
            return jsonify({"error": "Rasm ma'lumotlarini o'qib bo'lmadi"}), 400
        if not decoded_image or len(decoded_image) > MAX_IMAGE_BYTES:
            return jsonify({"error": "Rasm bo'sh yoki 5 MB hajm limitidan katta"}), 400
        image = {"mime_type": mime_type, "data": image_data}

    if not message:
        message = "Biriktirilgan rasmni tahlil qil va undagi ma'lumotlarni tushuntir."

    if detect_artifact_kind(message):
        return jsonify({"error": "Fayl yaratish uchun yangi taqdimot, mustaqil ish yoki Excel so'rovini yuboring."}), 400

    use_search = data.get("use_search") is True
    if not image and not use_search:
        reply, _ = call_openrouter_api(history, message, system_prompt)
        if reply:
            return jsonify({
                "reply": reply,
                "provider": "openrouter",
                "model": current_openrouter_model(),
                "artifact": None,
                "sources": [],
            })

    if not api_key or not api_key.strip():
        if image:
            return jsonify({
                "error": "Rasmni tahlil qilish uchun server AI kaliti sozlanmagan. Keyinroq qayta urinib ko'ring."
            }), 401
        return jsonify({"error": "AI xizmati vaqtincha sozlanmagan. Birozdan keyin qayta urinib ko'ring."}), 503

    formatted_messages = []
    for h in history[-8:]:
        formatted_messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
    formatted_messages.append({"role": "user", "content": message, "image": image})

    sources = []
    reply, err = call_gemini_api(
        api_key.strip(),
        formatted_messages,
        model_name,
        system_prompt,
        use_search=use_search,
        sources_out=sources,
    )
    if reply:
        return jsonify({
            "reply": reply,
            "provider": "gemini",
            "model": model_name,
            "artifact": None,
            "sources": sources,
        })

    return jsonify({"error": err or "Gemini'dan javob olib bo'lmadi."}), 502


@app.route("/api/chat/stream", methods=["POST"])
@limiter.shared_limit("15 per minute", scope="chat", deduct_when=count_chat_request)
def chat_stream():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "So'rov ma'lumotlari noto'g'ri"}), 400

    message = data.get("message", "")
    history = data.get("history", [])
    if not isinstance(message, str) or not isinstance(history, list):
        return jsonify({"error": "Xabar yoki suhbat tarixi noto'g'ri"}), 400
    message = message.strip()

    if (
        data.get("image")
        or data.get("images")
        or detect_artifact_kind(message)
    ):
        return jsonify({"fallback_required": True})

    if not message:
        return jsonify({"error": "Xabar bo'sh bo'lishi mumkin emas"}), 400

    system_prompt = current_system_prompt()

    use_search = data.get("use_search") is True
    if use_search:
        return jsonify({"fallback_required": True})

    try:
        client = openrouter_client()
        if client is None:
            return jsonify({"fallback_required": True})
        upstream = client.chat.completions.create(
            model=current_openrouter_model(),
            messages=build_openrouter_messages(history, message, system_prompt),
            temperature=0.7,
            max_tokens=2500,
            stream=True,
        )
    except (OpenAIError, ValueError) as error:
        app.logger.warning("OpenRouter oqimi ishlamadi; Gemini fallback qo'llanadi (%s).", type(error).__name__)
        return jsonify({"fallback_required": True})

    def generate_events():
        received_text = False
        try:
            for chunk in upstream:
                if not chunk.choices:
                    continue
                text = chunk.choices[0].delta.content
                if isinstance(text, str) and text:
                    received_text = True
                    yield gemini_stream_event("chunk", {"text": text})
            if received_text:
                yield gemini_stream_event("done", {})
            else:
                yield gemini_stream_event("error", {"error": "OpenRouter bo'sh javob qaytardi."})
        except OpenAIError as error:
            app.logger.warning("OpenRouter oqimi uzildi; Gemini fallback qo'llanadi (%s).", type(error).__name__)
            yield gemini_stream_event(
                "error",
                {"error": "OpenRouter oqimi uzildi."}
            )
        finally:
            upstream.close()

    return Response(
        stream_with_context(generate_events()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/translate", methods=["POST"])
def translate():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Tarjima so'rovi noto'g'ri"}), 400

    text = data.get("text")
    source = data.get("source", "auto")
    target = data.get("target")
    languages = {
        "uz-Latn": "O'zbek tili (lotin yozuvi)",
        "uz-Cyrl": "O'zbek tili (kirill yozuvi)",
        "en": "Ingliz tili",
        "ru": "Rus tili",
        "tr": "Turk tili",
    }
    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "Tarjima uchun matn kiriting"}), 400
    if not isinstance(source, str) or (source != "auto" and source not in languages):
        return jsonify({"error": "Manba til noto'g'ri tanlangan"}), 400
    if not isinstance(target, str) or target not in languages:
        return jsonify({"error": "Tarjima tilini tanlang"}), 400

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return jsonify({"error": "Tarjima uchun serverda Gemini API kaliti sozlanmagan"}), 401

    source_language = "matn tilini avtomatik aniqlang" if source == "auto" else languages[source]
    target_language = languages[target]
    system_prompt = (
        f"Translate the user's text from {source_language} into {target_language}. "
        "Return only the translation. Do not add explanations, quotation marks, labels, "
        "or any other text. Preserve the original meaning, tone, style, formatting, and line breaks. "
        "For conversions between Uzbek Latin and Cyrillic, use correct Uzbek orthography, "
        "including the Uzbek apostrophe letters o' and g' and the digraphs sh and ch; "
        "transliterate Uzbek letters accurately."
    )
    translated_chunks = []
    for chunk in split_translation_text(text):
        leading_space = chunk[:len(chunk) - len(chunk.lstrip())]
        content_end = len(chunk.rstrip())
        content = chunk[len(leading_space):content_end]
        trailing_space = chunk[content_end:]
        if not content:
            translated_chunks.append(chunk)
            continue
        translation, error = call_gemini_api(
            api_key,
            [{"role": "user", "content": content}],
            system_prompt=system_prompt,
            system_prompt_only=True,
        )
        if error or translation is None:
            return jsonify({"error": error or "Matnni tarjima qilib bo'lmadi"}), 502
        translated_chunks.append(f"{leading_space}{translation}{trailing_space}")

    return jsonify({
        "translation": "".join(translated_chunks),
        "source": source,
        "target": target,
    })


def create_artifact(kind, query, metadata, progress):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ArtifactGenerationError("Fayl yaratish xizmati hozircha sozlanmagan. Keyinroq qayta urinib ko'ring.")
    topic = extract_artifact_topic(query, kind)
    artifact_id = uuid.uuid4().hex
    extensions = {"document": "docx", "presentation": "pptx", "spreadsheet": "xlsx"}
    extension = extensions[kind]
    path = os.path.join(ARTIFACT_DIR, f"{artifact_id}.{extension}")
    safe_metadata = {
        key: str(metadata.get(key, "")).strip()[:200]
        for key in ("university", "faculty", "subject", "student", "teacher", "group", "year")
    }
    safe_metadata["year"] = safe_metadata["year"] or str(datetime.date.today().year)
    try:
        if kind == "document":
            page_match = re.search(r"\b(\d{1,2})\s*(?:bet|sahifa)\b", query, flags=re.IGNORECASE)
            pages = int(page_match.group(1)) if page_match else 9
            progress("Reja tuzilmoqda...")
            content = generate_document_content(topic, api_key, progress, pages)
            progress("Word hujjati shakllantirilmoqda...")
            preview = artifact_builder.build_docx(topic, content, safe_metadata, path)
            artifact = {"type": "document", "topic": topic, "html_preview": preview}
        elif kind == "presentation":
            count_match = re.search(r"\b(\d{1,2})\s*(?:ta\s*)?(?:slayd|slide)\w*\b", query, flags=re.IGNORECASE)
            count = int(count_match.group(1)) if count_match else 10
            slides = generate_presentation_content(topic, api_key, progress, count)
            progress("PPTX fayli shakllantirilmoqda...")
            artifact_builder.build_pptx(topic, slides, path)
            artifact = {"type": "presentation", "topic": topic, "slides": slides, "slide_count": len(slides)}
        else:
            sheets = generate_spreadsheet_content(topic, api_key, progress)
            progress("Excel fayli va formulalar yaratilmoqda...")
            artifact_builder.build_xlsx(topic, sheets, path)
            artifact = {
                "type": "spreadsheet",
                "topic": topic,
                "sheets": [{"name": sheet["name"], "columns": sheet["columns"], "rows": sheet["rows"][:10]} for sheet in sheets],
            }
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        raise

    artifact.update({
        "file_url": f"/download/{artifact_id}",
        "filename": f"mahliyo_{kind}_{artifact_id}.{extension}",
    })
    return artifact


@app.route("/api/generate/artifact", methods=["POST"])
@limiter.limit("10 per hour", scope="artifacts")
def api_generate_artifact():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Fayl yaratish so'rovi noto'g'ri."}), 400
    query = data.get("message", "")
    kind = data.get("kind") or detect_artifact_kind(query) if isinstance(query, str) else None
    if not isinstance(query, str) or not query.strip() or kind not in ("document", "presentation", "spreadsheet"):
        return jsonify({"error": "Fayl turi yoki mavzusi aniqlanmadi. Mavzuni aniqroq yozing."}), 400
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    updates = Queue()

    def work():
        try:
            artifact = create_artifact(kind, query, metadata, lambda message: updates.put(("progress", {"message": message})))
            updates.put(("result", {"reply": "Faylingiz tayyor.", "artifact": artifact}))
        except ArtifactGenerationError as error:
            updates.put(("error", {"error": str(error)}))
        except Exception as error:
            app.logger.exception("Artifact yaratishda xato (%s).", type(error).__name__)
            updates.put(("error", {"error": "Fayl yaratishda xatolik yuz berdi. Birozdan keyin qayta urinib ko'ring."}))
        finally:
            updates.put(("close", {}))

    threading.Thread(target=work, daemon=True, name="artifact-generation").start()

    def events():
        while True:
            try:
                event, payload = updates.get(timeout=15)
            except Exception:
                yield "event: ping\ndata: {}\n\n"
                continue
            if event == "close":
                break
            yield gemini_stream_event(event, payload)

    return Response(
        stream_with_context(events()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/download/<artifact_id>")
def download_file(artifact_id):
    if not re.fullmatch(r"[a-f0-9]{32}", artifact_id):
        return jsonify({"error": "Fayl topilmadi yoki uning amal qilish muddati tugagan."}), 404
    cleanup_temp_artifacts()
    matches = [
        os.path.join(ARTIFACT_DIR, f"{artifact_id}.{extension}")
        for extension in ("docx", "pptx", "xlsx")
    ]
    path = next((candidate for candidate in matches if os.path.isfile(candidate)), None)
    if not path:
        return jsonify({"error": "Fayl topilmadi yoki uning amal qilish muddati tugagan."}), 404
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@app.route("/api/conversations", methods=["GET"])
def list_conversations():
    conn = get_db()
    user = current_user()
    if user:
        rows = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations "
            "WHERE user_id = ? ORDER BY updated_at DESC",
            (user["id"],)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations "
            "WHERE user_id IS NULL ORDER BY updated_at DESC"
        ).fetchall()
    conn.close()
    
    chats = []
    for r in rows:
        chats.append({
            "id": r["id"],
            "title": r["title"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"]
        })
    return jsonify(chats)


@app.route("/api/conversations/<cid>", methods=["GET"])
def get_conversation(cid):
    conn = get_db()
    user = current_user()
    if user:
        row = conn.execute(
            "SELECT * FROM conversations WHERE id = ? AND user_id = ?",
            (cid, user["id"])
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM conversations WHERE id = ? AND user_id IS NULL",
            (cid,)
        ).fetchone()
    conn.close()

    if not row:
        return jsonify({"error": "Suhbat topilmadi"}), 404

    return jsonify({
        "id": row["id"],
        "title": row["title"],
        "messages": json.loads(row["messages"]) if row["messages"] else [],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"]
    })


@app.route("/api/conversations", methods=["POST"])
def save_conversation():
    data = request.get_json() or {}
    cid = data.get("id")
    title = data.get("title", "Yangi suhbat")
    messages = json.dumps(data.get("messages", []))
    if not isinstance(cid, str) or not cid:
        return jsonify({"error": "Suhbat identifikatori noto'g'ri"}), 400
    now = datetime.datetime.now().isoformat()
    user = current_user()
    user_id = user["id"] if user else None

    conn = get_db()
    cursor = conn.execute("""
        INSERT INTO conversations (id, title, messages, created_at, updated_at, user_id)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            title = excluded.title,
            messages = excluded.messages,
            updated_at = excluded.updated_at
        WHERE conversations.user_id IS excluded.user_id
    """, (cid, title, messages, now, now, user_id))
    if cursor.rowcount == 0:
        conn.close()
        return jsonify({"error": "Suhbat topilmadi yoki unga kirish huquqi yo'q"}), 404
    conn.commit()
    conn.close()

    return jsonify({"status": "saved", "id": cid, "title": title})


@app.route("/api/conversations/<cid>", methods=["DELETE"])
def delete_conversation(cid):
    conn = get_db()
    user = current_user()
    if user:
        cursor = conn.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id = ?",
            (cid, user["id"])
        )
    else:
        cursor = conn.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id IS NULL",
            (cid,)
        )
    conn.commit()
    conn.close()
    if cursor.rowcount == 0:
        return jsonify({"error": "Suhbat topilmadi"}), 404
    return jsonify({"status": "deleted", "id": cid})


def admin_authorized():
    return session.get("is_admin") is True


@app.route("/api/admin/login", methods=["POST"])
@limiter.limit("5 per 15 minutes")
def admin_login():
    expected_password = os.environ.get("ADMIN_PASSWORD", "")
    data = request.get_json(silent=True) or {}
    password = data.get("password", "") if isinstance(data, dict) else ""
    if not expected_password:
        return jsonify({"error": "Admin paroli serverda sozlanmagan."}), 503
    if not isinstance(password, str) or not hmac.compare_digest(password, expected_password):
        return jsonify({"error": "Admin paroli noto'g'ri."}), 401
    session["is_admin"] = True
    return jsonify({"authenticated": True})


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("is_admin", None)
    return jsonify({"authenticated": False})


@app.route("/api/admin/settings", methods=["GET", "POST"])
def admin_settings():
    if not admin_authorized():
        return jsonify({"error": "Bu amal uchun admin sifatida kiring."}), 401
    if request.method == "GET":
        return jsonify({
            "model": current_openrouter_model(),
            "system_prompt": current_system_prompt(),
            "gemini_key_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        })

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Sozlamalar formati noto'g'ri."}), 400
    model = data.get("model")
    system_prompt = data.get("system_prompt")
    if not isinstance(model, str) or not model.strip() or len(model) > 160 or not model.strip().endswith(":free"):
        return jsonify({"error": "Faqat :free bilan tugaydigan OpenRouter modelini kiriting."}), 400
    if not isinstance(system_prompt, str) or not system_prompt.strip() or len(system_prompt) > 10000:
        return jsonify({"error": "System Prompt 1-10 000 belgi oralig'ida bo'lishi kerak."}), 400

    conn = get_db()
    conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('openrouter_model', ?)", (model.strip(),))
    conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('system_prompt', ?)", (system_prompt.strip(),))
    conn.commit()
    conn.close()
    return jsonify({"saved": True})


@app.route("/api/test-key", methods=["POST"])
def test_key():
    if not admin_authorized():
        return jsonify({"valid": False, "error": "Bu amal uchun admin sifatida kiring."}), 401
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return jsonify({"valid": False, "error": "Serverda Gemini kaliti sozlanmagan."}), 503

    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            timeout=10
        )
        if r.status_code == 200:
            return jsonify({"valid": True, "message": "Gemini API kaliti to'g'ri ishlamoqda!"})
        else:
            return jsonify({"valid": False, "error": gemini_api_error(r, "Gemini API kaliti")}), 400
    except requests.RequestException as error:
        return jsonify({
            "valid": False,
            "error": f"Gemini xizmatiga ulanib bo'lmadi. Server internet/DNS ulanishini tekshiring. ({type(error).__name__})"
        }), 502


@app.route("/api/health")
def health():
    return jsonify({
        "status": "online",
        "app": "Mahliyo AI",
        "version": "1.4.0",
        "features": [
            "Chat", "Image understanding", "Programming assistance",
            "Language matching", "Presentation PPTX", "Word DOCX",
            "Voice Recognition", "Speech Synthesis"
        ],
        "timestamp": datetime.datetime.now().isoformat()
    })


@app.errorhandler(429)
def rate_limit_error(error):
    return jsonify({"error": "So'rovlar limiti tugadi. Biroz kutib, qayta urinib ko'ring."}), 429


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
