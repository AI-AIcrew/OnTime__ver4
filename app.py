import calendar
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import types
from streamlit_js_eval import get_geolocation

st.set_page_config(
    page_title="OnTime 🧸",
    page_icon="🧸",
    layout="wide",
    initial_sidebar_state="expanded",
)
load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env", override=False)

# ============================================================================
# 데이터 모델 및 로컬 저장소 (단일 파일 동작)
# ============================================================================
DATA_FILE = Path(__file__).resolve().parent / "schedules.json"


@dataclass
class Schedule:
    id: str
    title: str
    location: str
    departure_location: str
    date: str
    start_time: str
    departure_time: str
    travel_minutes: int
    buffer_minutes: int
    preparation_minutes: int
    mobility_mode: str
    memo: str = ""
    punctuality: str = ""  # "", "on_time", "late"

    @classmethod
    def create(cls, **kwargs):
        return cls(id=str(uuid.uuid4())[:8], **kwargs)


def load_schedules():
    if not DATA_FILE.exists():
        return []
    raw = json.loads(DATA_FILE.read_text(encoding="utf-8") or "[]")
    items = []
    for item in raw:
        item.setdefault("punctuality", "")
        items.append(Schedule(**item))
    return items


def _save_all(items):
    DATA_FILE.write_text(
        json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def add_schedule(schedule):
    items = load_schedules()
    items.append(schedule)
    _save_all(items)


def update_schedule(schedule_id, **fields):
    items = load_schedules()
    for i, item in enumerate(items):
        if item.id == schedule_id:
            data = asdict(item)
            data.update(fields)
            items[i] = Schedule(**data)
            break
    _save_all(items)


def delete_schedule(schedule_id):
    items = [x for x in load_schedules() if x.id != schedule_id]
    _save_all(items)


# ============================================================================
# OnTime 🧸 포근한 곰돌이 디자인 테마 (Gowun Dodum 웹폰트 & 둥글몽글 CSS)
# ============================================================================
BG = "#FAF6F0"
PRIMARY = "#B69A82"
DARK = "#735B48"
TEXT = "#524438"
BORDER = "#E8DED3"
ACCENT_BEAR = "#C8A281"
MOBILITY = {"walk": "도보 🐾", "bicycle": "자전거 🚲", "scooter": "킥보드 🛴", "car": "자동차 🚗"}
LABEL_TO_MOBILITY = {v: k for k, v in MOBILITY.items()}
BUFFER_OPTIONS = [5, 10, 15, 20, 30, 45, 60]
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
MAX_TEXT_LEN = 100
MIN_LEAD_MINUTES = 10
KST = ZoneInfo("Asia/Seoul")

# 자주 가는 장소 프리셋
FAVORITE_PLACES = [
    {"label": "🏫 학교", "title": "학교 수업", "location": "가톨릭관동대학교", "mobility": "도보 🐾"},
    {"label": "🚉 강릉역", "title": "기차/역 이동", "location": "강릉역", "mobility": "자동차 🚗"},
    {"label": "☕ 카페", "title": "카페 작업", "location": "안목해변 카페거리", "mobility": "자동차 🚗"},
    {"label": "🏠 집", "title": "귀가", "location": "강릉 내곡동", "mobility": "도보 🐾"},
]

UNREALISTIC_PATTERN = re.compile(
    r"(수성|금성|화성|목성|토성|천왕성|해왕성|명왕성|달나라|우주|은하계|안드로메다|블랙홀|외계|"
    r"이세계|천국|지옥|용궁|무릉도원|아틀란티스|호그와트|타임머신|과거여행|미래여행|차원|텔레포트|"
    r"비트코인|주식|로또|도박|[ㄱ-ㅎㅏ-ㅣ]{2,})"
)


def now_kst():
    return datetime.now(KST)


def get_gemini_client():
    key = os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
    if not key:
        try:
            key = str(
                st.secrets.get("GEMINI_API_KEY", "") or st.secrets.get("GOOGLE_API_KEY", "")
            ).strip()
        except Exception:
            key = ""
    return genai.Client(api_key=key) if key else None


def check_unrealistic_input(title="", location="", departure=""):
    combined = f"{title} {location} {departure}".strip()
    if not combined:
        return False, ""

    match = UNREALISTIC_PATTERN.search(combined)
    if match:
        return (
            True,
            f"비현실적이거나 이동 불가능한 키워드('{match.group(0)}')가 감지되었습니다. 실제 지구상의 일정과 장소를 입력해 주세요.",
        )

    client = get_gemini_client()
    if client is not None:
        try:
            judge_prompt = (
                "너는 일정 관리 서비스의 입력 현실성 검증기다. "
                "주어진 일정 이름, 출발지, 목적지가 현대 지구상에서 사람이 실제로 이동하여 수행할 수 있는 현실적인 일정인지 판별하라. "
                "우주/타 행성(목성, 화성 등), 판타지/가상 공간(호그와트, 용궁 등), 시간여행, 장난성 불가능 일정이면 realistic을 false로 반환하라. "
                "학교, 역, 카페, 회사, 병원, 일반 지명 등 현실적인 장소라면 true로 반환하라. "
