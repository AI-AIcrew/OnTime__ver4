# ==========================================================
# [가톨릭관동대학교 AI 서비스 캡스톤디자인 통합 앱]
# 팀명: AI크루 | 서비스명: OnTime (늦지 않도록, 여유롭게)
# 12주차 5대 계층: 1 환경 설정 → 2 API 키 로드 → 3 상태 초기화 → 4 AI 함수 → 5 UI·인터랙션
# 실행: streamlit run app.py  (AI 키가 없어도 일정 직접 입력·저장·출발 시각 계산은 동작합니다)
# ==========================================================
import calendar
import html
import json
import math
import os
import re
import threading
import time as time_module
from datetime import date, datetime, time, timedelta
from pathlib import Path

import requests
import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from streamlit_js_eval import get_geolocation

from models.schedule import Schedule
from services import ai_guard, browser_store
from services.ai_guard import KST
from services.schedule_service import (add_schedule, clear_session, delete_schedule, import_session,
                                       load_schedules, skipped_count, storage_mode, update_schedule)

# ==========================================================
# 1. 페이지 기본 환경 설정
# ==========================================================
st.set_page_config(page_title="OnTime", page_icon="⏰", layout="wide", initial_sidebar_state="auto")

# Flutter OnTime 색상 체계
BG = "#FBF9F5"
DARK = "#806B5C"
TEXT = "#5B514A"
BORDER = "#EAE2D9"
MOBILITY = {"walk": "도보", "bicycle": "자전거", "scooter": "킥보드", "car": "자동차"}
LABEL_TO_MOBILITY = {v: k for k, v in MOBILITY.items()}
BUFFER_OPTIONS = [5, 10, 15, 20, 30, 45, 60]
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
MAX_TEXT_LEN = ai_guard.MAX_TEXT_LEN      # AI 자연어 입력 100자
MAX_TITLE = ai_guard.MAX_TITLE            # 일정 이름 30자
MAX_PLACE = ai_guard.MAX_PLACE            # 장소 50자
MAX_MEMO = ai_guard.MAX_MEMO              # 메모 200자
ALERT_OFFSETS = (10, 5, 0)                # 출발 10분 전·5분 전·출발 시각
# 7·12주차 보고서의 입력 안내(Placeholder)와 로딩 문구
AI_PLACEHOLDER = "예: 오후 4시 AI 서비스 캡스톤디자인, 도보 이동, 노트북과 발표자료 챙겨야함!"
SPINNER_AI = "🤖 AI가 일정의 날짜·시간·장소를 확인하고 있습니다. 잠시만 기다려 주세요."
AI_EXAMPLES = [
    "내일 오후 2시 가톨릭관동대학교 수업, 자동차로 가고 준비 20분",
    "금요일 저녁 7시 강릉역 앞 카페에서 동아리 모임, 걸어서 15분",
    "모레 오전 10시 30분 진실관 302호 팀 회의, 자전거",
]
# 공개 지도 서비스 이용 규칙(Nominatim: 앱 이름과 연락처를 밝히고 초당 1회 이하) — 연락처는 ONTIME_CONTACT로
GEO_HEADERS = {"User-Agent": f"OnTime-Capstone/1.2 ({os.getenv('ONTIME_CONTACT', 'student project')})"}
_GEO_LOCK = threading.Lock()
_GEO_LAST = {"t": 0.0}
# 실제 지명과 겹치는 단어(화성시, 금성면, 토성면, 주식회사, 우주항공, 3차원 등)는 넣지 않습니다.
UNREALISTIC_PATTERN = re.compile(
    r"(달나라|은하계|안드로메다|블랙홀|이세계|용궁|무릉도원|아틀란티스|호그와트|타임머신|과거여행|미래여행|텔레포트|"
    r"외계 ?행성|(수성|금성|화성|목성|토성|천왕성|해왕성|명왕성) ?(행성|탐사|기지|여행)|우주 ?정거장|"
    r"[ㄱ-ㅎㅏ-ㅣ]{3,})"
)

st.markdown(f"""
<style>
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
    background:{BG} !important; color:{TEXT} !important;
    font-family:"Pretendard","Malgun Gothic",sans-serif;
}}
[data-testid="stHeader"] {{ background:rgba(251,249,245,.96) !important; }}
h1,h2,h3,h4,h5,h6 {{ color:{DARK} !important; font-weight:700 !important; }}
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li,
[data-testid="stMarkdownContainer"] span, [data-testid="stCaptionContainer"], label, legend {{ color:{TEXT} !important; }}
[data-testid="stCaptionContainer"] {{ color:#81766D !important; font-size:.94rem !important; }}
[data-testid="stSidebar"], [data-testid="stSidebar"] > div {{ background:#F3EEE8 !important; }}
[data-testid="stSidebar"] * {{ color:{TEXT} !important; }}
.stTextInput input, .stTextArea textarea, .stNumberInput input,
[data-baseweb="input"] input, [data-baseweb="textarea"] textarea,
[data-testid="stDateInput"] input, [data-testid="stTimeInput"] input {{
    background:#FFFEFC !important; color:#5B514A !important; -webkit-text-fill-color:#5B514A !important;
    border:1px solid #D9CEC3 !important; border-radius:9px !important; font-size:1rem !important;
}}
.stTextInput input::placeholder, .stTextArea textarea::placeholder,
[data-baseweb="input"] input::placeholder, [data-baseweb="textarea"] textarea::placeholder {{
    color:#958A80 !important; -webkit-text-fill-color:#958A80 !important; opacity:1 !important;
}}
[data-baseweb="select"] > div {{ background:#FFFEFC !important; color:#5B514A !important; border-color:#D9CEC3 !important; }}
[data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"], [role="option"] {{ background:#FFFEFC !important; color:#5B514A !important; }}
[role="option"]:hover, [role="option"][aria-selected="true"] {{ background:#F3EDE6 !important; }}
input[type="radio"], input[type="checkbox"] {{ accent-color:#B69A82 !important; }}
.stButton>button, .stDownloadButton>button, .stFormSubmitButton>button {{
    border-radius:11px !important; border:1px solid #D9CEC3 !important; background:#F7F2EC !important;
    color:#756458 !important; font-weight:650 !important; min-height:2.65rem;
}}
.stButton>button:hover, .stDownloadButton>button:hover {{ background:#EFE6DC !important; border-color:#C9B6A3 !important; }}
.stButton>button[kind="primary"], .stFormSubmitButton>button[kind="primary"] {{
    background:#78869A !important; border:1px solid #78869A !important; color:#FFFFFF !important;
    -webkit-text-fill-color:#FFFFFF !important;
}}
div[data-testid="stExpander"] {{ background:#FFFEFC !important; border:1px solid #E5DCD2 !important; border-radius:13px; }}
div[data-testid="stExpander"] summary, div[data-testid="stExpander"] summary span {{ color:{DARK} !important; font-weight:650 !important; }}
.ontime-card {{ background:#FFFEFC !important; color:{TEXT} !important; border:1px solid {BORDER} !important;
    border-radius:16px; padding:16px 18px; margin:7px 0; font-size:1rem; line-height:1.7; }}
.ontime-card b {{ color:{DARK} !important; font-size:1.08rem; }}
.ontime-muted {{ color:#81766D !important; font-size:.92rem; }}
.ontime-pill {{ display:inline-block; background:#F3EAE0 !important; color:#806B5C !important; border-radius:20px;
    padding:3px 10px; font-size:.84rem; font-weight:650; }}
.ontime-dep {{ color:#5F7490 !important; font-weight:700; }}
[data-testid="stAlert"] {{ border:1px solid #E7DDD2 !important; }}
.stCode, pre, code {{ color:#5B514A !important; background:#F7F3EE !important; }}
hr {{ border-color:#EAE2D9 !important; }}
/* 휴대폰에서도 달력 7칸을 한 줄에(기본값은 칸이 세로로 쌓여 버튼 35개가 길게 늘어섬) */
.st-key-ontime_calendar [data-testid="stHorizontalBlock"] {{ flex-wrap:nowrap !important; gap:.25rem !important; }}
.st-key-ontime_calendar [data-testid="stColumn"] {{ min-width:0 !important; width:auto !important; flex:1 1 0 !important; }}
.st-key-ontime_calendar .stButton>button {{ min-height:2.3rem; padding:.15rem 0 !important; font-size:.88rem; }}
.st-key-ontime_calendar [data-testid="stMarkdownContainer"] p {{ text-align:center; margin:0; }}
.st-key-ontime_calendar_nav [data-testid="stHorizontalBlock"] {{ flex-wrap:nowrap !important; align-items:center; }}
.st-key-ontime_calendar_nav [data-testid="stColumn"] {{ min-width:0 !important; }}
.st-key-ontime_calendar_nav h3 {{ font-size:1.15rem !important; }}
/* 브라우저 저장소용 보이지 않는 구성요소 */
.st-key-ontime_storage, .st-key-ontime_storage_save {{ position:absolute !important; left:-9999px !important;
    width:1px !important; height:1px !important; overflow:hidden !important; }}
</style>
""", unsafe_allow_html=True)


def now_kst():
    return datetime.now(KST)


# ==========================================================
# 2. 보안 API Key 로드 및 클라이언트 초기화
#    - 키는 코드에 쓰지 않고 .env(내 PC) 또는 Streamlit Secrets(배포)에서만 읽습니다.
#    - 키가 없으면 AI 분석만 끄고(st.warning) 나머지 기능은 계속 쓸 수 있게 합니다.
# ==========================================================
load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env", override=False)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"


def get_api_key():
    key = os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
    if not key:
        try:
            key = str(st.secrets.get("GEMINI_API_KEY", "") or st.secrets.get("GOOGLE_API_KEY", "")).strip()
        except Exception:  # secrets.toml이 없을 때
            key = ""
    return key


def get_gemini_client():
    key = get_api_key()
    return genai.Client(api_key=key) if key else None


# ==========================================================
# 3. st.session_state 상태 초기화 (+ 새로고침 뒤 브라우저 저장분 복원)
# ==========================================================
for _key, _default in {
    "page": "홈",
    "sidebar_navigation": "홈",
    "selected_day": now_kst().date(),
    "calendar_month": now_kst().date().replace(day=1),
    "list_view": True,
    "sound_enabled": False,
    "ai_text": "",
    "edit_schedule_id": None,
}.items():
    if _key not in st.session_state:
        st.session_state[_key] = _default

# 버튼으로 화면을 바꿀 때(go) 사이드바 메뉴도 같은 값으로 맞춥니다. 메뉴 위젯이 그려지기 전에만 바꿀 수 있어요.
if "_nav_to" in st.session_state:
    st.session_state.page = st.session_state.sidebar_navigation = st.session_state.pop("_nav_to")
    if st.session_state.page != "일정 등록":
        st.session_state.pop("edit_schedule_id", None)
        st.session_state.pop("form_init_key", None)

# 위젯이 그려진 뒤에는 값을 바꿀 수 없어서, 예시·초기화·저장 버튼이 바꾼 입력값은 '다음 실행' 맨 앞에서 적용합니다.
if "_ai_text_next" in st.session_state:
    st.session_state.ai_text = st.session_state.pop("_ai_text_next")

with st.container(key="ontime_storage"):
    _restored = browser_store.restore()
if _restored:
    if storage_mode() == "session":
        import_session(_restored.get("schedules"))
    _draft = _restored.get("draft") if isinstance(_restored.get("draft"), dict) else {}
    if _draft and not st.session_state.get("ai_text"):
        st.session_state.ai_text = ai_guard.clean_text(_draft.get("ai_text"), MAX_TEXT_LEN)
        if isinstance(_draft.get("ai_extracted"), dict):
            try:
                st.session_state.ai_extracted = ai_guard.sanitize_result(
                    {**_draft["ai_extracted"], "is_schedule": True}, now_kst().date())
            except ai_guard.AIGuardError:
                pass


# ==========================================================
# 4. 백엔드 AI 호출 함수 (가드레일 & try-except)
#    프롬프트 본문은 services/ai_guard.py (11주차 양식 1~5번 + Few-shot)
# ==========================================================
def analyze_schedule_with_ai(text):
    """자연어 일정 → 검증된 일정 정보. AI 호출은 1회(현실성 판단도 같은 호출에서)."""
    cleaned = ai_guard.check_input(text)                 # 빈칸·기호·장문·탈옥·도메인 이탈 → 호출 전 차단
    today = now_kst().date()
    cached = ai_guard.cached_result(st.session_state, cleaned, today)
    if cached is not None:                               # 광클·새로고침으로 같은 문장을 다시 보내면 재사용
        return cached
    client = get_gemini_client()
    if client is None:
        raise ai_guard.AIGuardError("🔑 Gemini API 키가 없어요. .env 또는 Streamlit Secrets의 GEMINI_API_KEY를 확인해 주세요.")
    ai_guard.check_rate_limit(st.session_state)          # 연타 3초·세션 10분 15회·하루 200회
    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=f"<user_input>\n{cleaned}\n</user_input>",
            config=types.GenerateContentConfig(
                system_instruction=ai_guard.build_system_prompt(today),
                response_mime_type="application/json",
                response_schema=ai_guard.RESPONSE_SCHEMA,
                max_output_tokens=500,                   # 비용 상한
                http_options=types.HttpOptions(timeout=25000),  # 25초 넘으면 중단(무한 대기 방지)
            ),
        )
        result = json.loads(response.text or "{}")
    except json.JSONDecodeError:
        raise ai_guard.AIGuardError("🚨 AI 응답을 읽지 못했어요. 다시 시도하거나 직접 입력해 주세요.") from None
    except genai_errors.APIError as exc:                 # 인증(401/403)·한도(429)·서버 혼잡(5xx)
        raise ai_guard.AIGuardError(ai_guard.friendly_error(exc)) from None
    except Exception as exc:                             # 시간 초과·네트워크 등 그 밖의 오류
        raise ai_guard.AIGuardError(ai_guard.friendly_error(exc)) from None
    checked = ai_guard.sanitize_result(result, today)    # AI 결과를 코드가 다시 검증(환각 방어)
    ai_guard.remember_result(st.session_state, cleaned, today, checked)
    return checked


def check_unrealistic_input(title="", location="", departure="", use_ai=True):
    """비현실적인 일정·장소 검사. 금지어(무료) 먼저, 필요할 때만 AI 검증(세션·하루 한도 안에서)."""
    combined = f"{title} {location} {departure}".strip()
    if not combined:
        return False, ""
    match = UNREALISTIC_PATTERN.search(combined)
    if match:
        return True, f"비현실적이거나 이동 불가능한 키워드('{match.group(0)}')가 감지되었습니다. 실제 일정과 장소를 입력해 주세요."
    if not use_ai:
        return False, ""
    cache = st.session_state.setdefault("_reality_cache", {})
    if combined in cache:
        return cache[combined]
    client = get_gemini_client()
    if client is None or not ai_guard.try_judge_budget(st.session_state):
        return False, ""  # 키가 없거나 한도를 넘으면 AI 검증만 건너뜁니다(저장은 막지 않음).
    try:
        res = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=(f"<data>일정: {ai_guard.clean_text(title, MAX_TITLE) or '미입력'} / "
                      f"출발지: {ai_guard.clean_text(departure, MAX_PLACE) or '미입력'} / "
                      f"목적지: {ai_guard.clean_text(location, MAX_PLACE) or '미입력'}</data>"),
            config=types.GenerateContentConfig(
                system_instruction=ai_guard.build_judge_prompt(),
                response_mime_type="application/json",
                response_schema=ai_guard.JUDGE_SCHEMA,
                max_output_tokens=100,
                http_options=types.HttpOptions(timeout=15000),
            ),
        )
        verdict = json.loads(res.text or "{}")
    except Exception:
        return False, ""  # 검증 서버 문제로 저장까지 막지 않습니다(결과는 기억하지 않음).
    if isinstance(verdict, dict) and verdict.get("realistic") is False:
        reason = ai_guard.clean_text(verdict.get("reason"), 40) or "현실적으로 이동 가능한 일정이나 장소가 아닙니다."
        cache[combined] = (True, f"AI 현실성 검증 차단: {reason}")
    else:
        cache[combined] = (False, "")
    return cache[combined]


def test_gemini_connection():
    client = get_gemini_client()
    if client is None:
        raise ai_guard.AIGuardError("🔑 Gemini API 키를 찾지 못했습니다. .env 또는 Streamlit Secrets에 GEMINI_API_KEY를 설정해 주세요.")
    ai_guard.check_rate_limit(st.session_state)
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents="연결 확인입니다. '연결 성공'이라고 짧게 답하세요.",
        config=types.GenerateContentConfig(max_output_tokens=20, http_options=types.HttpOptions(timeout=15000)),
    )
    if not (response.text or "").strip():
        raise ai_guard.AIGuardError("API 응답이 비어 있습니다. 모델 설정을 확인해 주세요.")
    return GEMINI_MODEL


# ---------- 4-1. 지도·경로 계산 (공개 지도 서버) ----------
def _geo_get(url, params):
    """공개 지도 서버 호출: 초당 1회 이하로 줄이고, 앱 이름을 밝힙니다."""
    with _GEO_LOCK:
        wait = 1.0 - (time_module.time() - _GEO_LAST["t"])
        if wait > 0:
            time_module.sleep(wait)
        _GEO_LAST["t"] = time_module.time()
    resp = requests.get(url, params=params, headers=GEO_HEADERS, timeout=6)
    resp.raise_for_status()
    return resp.json()


@st.cache_data(ttl=86400, max_entries=500, show_spinner=False)
def reverse_geocode_coords(lat, lon):
    """위도·경도 좌표를 한국어 지명/주소로 변환합니다 (Nominatim Reverse Geocoding)."""
    data = _geo_get("https://nominatim.openstreetmap.org/reverse",
                    {"lat": lat, "lon": lon, "format": "json", "accept-language": "ko"})
    addr = data.get("address", {})
    parts = [
        addr.get("city") or addr.get("county") or "",
        addr.get("suburb") or addr.get("borough") or addr.get("town") or addr.get("village") or "",
        addr.get("road") or addr.get("amenity") or addr.get("building") or "",
    ]
    short_addr = " ".join(p for p in parts if p).strip()
    return (short_addr or data.get("display_name", f"{round(lat, 4)}, {round(lon, 4)}"))[:MAX_PLACE]


@st.cache_data(ttl=86400, max_entries=500, show_spinner=False)
def geocode_place(place_name):
    """Nominatim 지오코딩을 통해 장소명을 위도·경도 좌표로 변환합니다."""
    results = _geo_get("https://nominatim.openstreetmap.org/search",
                       {"q": place_name, "format": "json", "limit": 1, "countrycodes": "kr"})
    if not results:
        raise ValueError(f"'{place_name}'의 위치 좌표를 찾을 수 없습니다. (예: 강릉역, 가톨릭관동대학교)")
    return round(float(results[0]["lat"]), 5), round(float(results[0]["lon"]), 5)


def estimate_route_minutes(departure_name, destination_name, mobility_code, dep_coords_override=None):
    """출발지(GPS 좌표 우선 또는 지오코딩)와 목적지 좌표 간 OSRM 실제 도로 거리와 이동시간을 계산합니다."""
    if dep_coords_override:
        dep_lat, dep_lon = round(dep_coords_override[0], 5), round(dep_coords_override[1], 5)
    else:
        dep_lat, dep_lon = geocode_place(departure_name)
    dst_lat, dst_lon = geocode_place(destination_name)
    # 공개 OSRM 데모 서버(https). 시연용이며 대량 사용·상업 서비스에는 쓰지 않습니다.
    resp = requests.get(f"https://router.project-osrm.org/route/v1/driving/{dep_lon},{dep_lat};{dst_lon},{dst_lat}",
                        params={"overview": "false"}, headers=GEO_HEADERS, timeout=8)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("두 좌표 간의 이동 경로를 계산할 수 없습니다.")
    route = data["routes"][0]
    distance_km = round(route["distance"] / 1000.0, 2)
    car_minutes = max(1, round(route["duration"] / 60.0))
    speed = {"walk": 4.0, "bicycle": 15.0, "scooter": 18.0}.get(mobility_code)
    est_minutes = max(1, round(distance_km / speed * 60)) if speed else car_minutes
    return {"dep_coords": (dep_lat, dep_lon), "dst_coords": (dst_lat, dst_lon),
            "distance_km": distance_km, "minutes": min(600, est_minutes)}


# ---------- 4-2. 일정 계산·표시 도우미 ----------
def parse_date(value, fallback):
    try:
        return date.fromisoformat(str(value)[:10]) if value else fallback
    except (TypeError, ValueError):
        return fallback


def parse_time(value, fallback):
    m = re.search(r"(\d{1,2}):(\d{2})", str(value or ""))
    if m and int(m.group(1)) <= 23 and int(m.group(2)) <= 59:
        return time(int(m.group(1)), int(m.group(2)))
    return fallback


def normalize_mobility(value):
    aliases = {"walking": "walk", "bike": "bicycle", "kickboard": "scooter", "driving": "car",
               "도보": "walk", "자전거": "bicycle", "킥보드": "scooter", "자동차": "car", "차": "car"}
    return value if value in MOBILITY else aliases.get(str(value).lower(), "walk")


def schedule_times(s):
    """(시작, 출발, 준비 시작) 시각. 출발 = 시작 − (이동 + 여유), 자정을 넘으면 전날로 계산됩니다."""
    event = datetime.combine(parse_date(s.date, date.min), parse_time(s.start_time, time.min)).replace(tzinfo=KST)
    departure = event - timedelta(minutes=int(s.travel_minutes) + int(s.buffer_minutes))
    return event, departure, departure - timedelta(minutes=int(s.preparation_minutes))


def when_label(moment, base):
    """같은 날이면 'HH:MM', 날짜가 다르면 '12/09 23:30'."""
    return moment.strftime("%H:%M") if moment.date() == base.date() else moment.strftime("%m/%d %H:%M")


def esc(value):
    """HTML로 그리기 전에 꼭 거치는 함수(일정 이름에 <script>, <img onerror> 등을 넣는 공격 차단)."""
    return html.escape(str(value if value is not None else ""), quote=True)


def md(value):
    """사용자 글을 st.markdown·st.warning 등에 넣기 전 마크다운 기호를 글자로 바꿉니다(링크·서식 주입 방지)."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|>~<$])", r"\\\1", str(value if value is not None else ""))


def load_all(quiet=False):
    try:
        return sorted(load_schedules(), key=lambda x: (x.date, x.start_time))
    except ValueError as exc:  # 파일 손상(백업 후 안내)
        if not quiet:
            st.error(f"일정 파일을 읽지 못했습니다: {exc}")
        return []
    except Exception:
        if not quiet:
            st.error("일정 파일을 읽지 못했습니다. 잠시 후 다시 시도해 주세요.")
        return []


def schedule_summary(s):
    event, departure, prep = schedule_times(s)
    return (f"[OnTime] {s.title}\n일정 시작: {s.date} {s.start_time}\n"
            f"출발: {when_label(departure, event)} ({MOBILITY.get(s.mobility_mode, '도보')} {s.travel_minutes}분 · 여유 {s.buffer_minutes}분)\n"
            f"준비 시작: {when_label(prep, event)} (준비 {s.preparation_minutes}분)\n"
            f"장소: {s.location} / 출발지: {s.departure_location or '미입력'}\n메모: {s.memo or '없음'}")


def alert_rows(schedules, now):
    """출발 10분 전·5분 전·출발 시각 알림 목록(웹 화면 알림과 '알림 기록' 화면에서 사용)."""
    rows = []
    for s in schedules:
        _, departure, _ = schedule_times(s)
        for offset in ALERT_OFFSETS:
            rows.append((departure - timedelta(minutes=offset), offset, s))
    return rows


# ==========================================================
# 5. 프론트엔드 UI 레이아웃 및 인터랙션
# ==========================================================
def go(page):
    """화면 이동. 사이드바 메뉴 선택도 함께 바꿔 화면과 메뉴가 어긋나지 않게 합니다."""
    st.session_state._nav_to = page
    st.rerun()


@st.fragment(run_every="1s")
def show_live_clock():
    now = now_kst()
    st.markdown(f"**{now.strftime('%Y년 %m월 %d일')} · {WEEKDAYS[now.weekday()]}요일** `{now.strftime('%H:%M:%S')}`",
                help="한국 표준시(KST), 1초마다 갱신됩니다.")


@st.fragment(run_every="30s")
def departure_alerts():
    """화면을 열어 둔 동안 출발 30분 전부터 배너로, 10분·5분 전·출발 시각에는 팝업(toast)으로 알립니다."""
    now = now_kst()
    soon = []
    for s in load_all(quiet=True):
        _, departure, _ = schedule_times(s)
        minutes = (departure - now).total_seconds() / 60
        if -10 < minutes <= 30:
            soon.append((minutes, departure, s))
    shown = st.session_state.setdefault("_alerted", set())
    for minutes, departure, s in sorted(soon, key=lambda x: x[0])[:3]:
        if minutes <= 0:
            st.error(f"🚨 지금 출발하세요! **{md(s.title)}** · 출발 시각 {departure:%H:%M}")
        else:
            st.warning(f"⏰ **{md(s.title)}** 출발까지 {math.ceil(minutes)}분 남았어요 · 출발 {departure:%H:%M}")
        due = [o for o in ALERT_OFFSETS if minutes <= o]
        if due and (s.id, min(due)) not in shown:
            shown.update((s.id, o) for o in due)
            st.toast(f"⏰ {md(s.title)}: " + ("지금 출발하세요!" if min(due) == 0 else f"출발 {min(due)}분 전이에요"))


def show_schedule_card(s, show_actions=True, key_prefix="card"):
    event, departure, prep = schedule_times(s)
    dep = when_label(departure, event)
    st.markdown(f'''<div class="ontime-card"><b>{esc(s.title)}</b> <span class="ontime-pill">{esc(MOBILITY.get(s.mobility_mode, "도보"))}</span><br>
    <span class="ontime-muted">{esc(s.date)} · {esc(s.start_time)} 시작 ·</span> <span class="ontime-dep">{esc(dep)} 출발</span><br>
    📍 {esc(s.location)} 🚩 {esc(s.departure_location or "출발지 미입력")}<br>
    <span class="ontime-muted">이동 {int(s.travel_minutes)}분 · 여유 {int(s.buffer_minutes)}분 · 준비 {int(s.preparation_minutes)}분</span></div>''',
                unsafe_allow_html=True)
    with st.expander(f"상세 내용 · {md(s.title)}", expanded=False):
        st.markdown(f"**일정 시작:** {md(s.date)} {md(s.start_time)}  \n**준비 시작:** {when_label(prep, event)}  \n"
                    f"**출발 시간:** {dep}  \n**목적지:** {md(s.location)}  \n**출발지:** {md(s.departure_location or '미입력')}  \n"
                    f"**이동수단:** {MOBILITY.get(s.mobility_mode, '도보')}  \n**메모:** {md(s.memo or '없음')}  \n"
                    "**알림:** 출발 10분 전 · 5분 전 · 출발 시각 (웹은 화면을 열어 둔 동안 화면 알림)")
        st.code(schedule_summary(s), language=None)  # 오른쪽 위 복사 버튼(12주차 원클릭 복사)
        st.download_button("📥 일정 요약 저장(.txt)", schedule_summary(s), file_name=f"OnTime_{s.date}.txt",
                           key=f"dl_{key_prefix}_{s.id}", width="stretch")
        if show_actions:
            c1, c2 = st.columns(2)
            if c1.button("✏️ 수정", key=f"edit_{key_prefix}_{s.id}", width="stretch"):
                st.session_state.edit_schedule_id = s.id
                st.session_state.pop("form_init_key", None)
                go("일정 등록")
            if st.session_state.get("confirm_delete") == s.id:
                st.warning(f"'{md(s.title)}' 일정을 삭제할까요? 되돌릴 수 없어요.")
                d1, d2 = st.columns(2)
                if d1.button("삭제 확인", key=f"delok_{key_prefix}_{s.id}", type="primary", width="stretch"):
                    delete_schedule(s.id)
                    st.session_state.pop("confirm_delete", None)
                    if st.session_state.get("edit_schedule_id") == s.id:
                        st.session_state.pop("edit_schedule_id", None)
                    st.toast("🗑️ 일정을 삭제했습니다.")
                    st.rerun()
                if d2.button("취소", key=f"delno_{key_prefix}_{s.id}", width="stretch"):
                    st.session_state.pop("confirm_delete", None)
                    st.rerun()
            elif c2.button("🗑️ 삭제", key=f"del_{key_prefix}_{s.id}", width="stretch"):
                st.session_state.confirm_delete = s.id
                st.rerun()


def calendar_view(schedules, selected_day, month):
    first_weekday, days_in_month = calendar.monthrange(month.year, month.month)
    cells = [None] * first_weekday + list(range(1, days_in_month + 1))
    while len(cells) % 7:
        cells.append(None)
    grouped = {}
    for s in schedules:
        if s.date.startswith(month.strftime("%Y-%m")):
            grouped[int(s.date[-2:])] = grouped.get(int(s.date[-2:]), 0) + 1
    with st.container(key="ontime_calendar"):
        cols = st.columns(7)
        for i, wd in enumerate(WEEKDAYS):
            cols[i].markdown(f"**{wd}**")
        for row_start in range(0, len(cells), 7):
            cols = st.columns(7)
            for i, day_num in enumerate(cells[row_start:row_start + 7]):
                with cols[i]:
                    if day_num is None:
                        st.write(" ")
                        continue
                    label = f"{day_num}·{grouped[day_num]}" if day_num in grouped else f"{day_num}"
                    picked = (selected_day.day, selected_day.month, selected_day.year) == (day_num, month.month, month.year)
                    if st.button(label, key=f"cal_{month.year}_{month.month}_{day_num}", width="stretch",
                                 type="primary" if picked else "secondary"):
                        st.session_state.selected_day = date(month.year, month.month, day_num)
                        st.rerun()


def schedule_form_page():
    existing = None
    edit_id = st.session_state.get("edit_schedule_id")
    if edit_id:
        existing = next((x for x in load_all() if x.id == edit_id), None)

    st.title("일정 수정" if existing else "일정 등록")
    st.caption("자연어 AI 추출, GPS 현재 위치 감지, 좌표 기반 경로 계산으로 출발시간을 정확하게 역산합니다.")

    # 5-1. 자연어 AI 입력 (입력 장벽 제거: Placeholder + 추천 예시 버튼)
    with st.expander("🤖 자연어로 일정 입력", expanded=not bool(existing)):
        ai_text = st.text_area("일정 내용을 문장으로 입력", key="ai_text", height=90, max_chars=MAX_TEXT_LEN,
                               placeholder=AI_PLACEHOLDER)
        if len(ai_text or "") >= MAX_TEXT_LEN:  # 13주차 테스트 2: 장문을 붙여 넣으면 100자에서 잘렸다고 알려 줌
            st.info(f"✂️ 일정 내용은 {MAX_TEXT_LEN}자까지만 입력돼요. 넘치는 부분은 잘렸어요. 꼭 필요한 내용만 남겨 주세요.")
        else:
            st.caption(f"{ai_guard.MIN_TEXT_LEN}자 이상 {MAX_TEXT_LEN}자 이하로 적어 주세요. 날짜·시간·장소·이동수단을 함께 쓰면 더 정확해요.")
        ex_cols = st.columns(len(AI_EXAMPLES))
        for i, example in enumerate(AI_EXAMPLES):
            if ex_cols[i].button(f"예시 {i + 1}", key=f"ai_example_{i}", help=example, width="stretch"):
                st.session_state._ai_text_next = example
                st.rerun()
        b1, b2 = st.columns([3, 1])
        run_ai = b1.button("AI로 정보 추출", width="stretch", type="primary")
        if b2.button("🔄 초기화", width="stretch", help="입력과 AI 결과를 모두 지웁니다."):
            for k in ("ai_extracted", "form_init_key", "route_info", "gps_coords", "request_gps"):
                st.session_state.pop(k, None)
            st.session_state._ai_text_next = ""
            st.rerun()
        if run_ai:
            cleaned = None
            try:
                cleaned = ai_guard.check_input(ai_text)   # 13주차 공격 1·2·3·5 → API 호출 전 경고
            except ai_guard.AIGuardError as exc:
                st.warning(str(exc))
            if cleaned:
                is_bad, bad_msg = check_unrealistic_input(title=cleaned, use_ai=False)
                if is_bad:
                    st.error(f"⚠️ {bad_msg}")
                else:
                    try:
                        with st.spinner(SPINNER_AI):
                            d = analyze_schedule_with_ai(cleaned)
                    except ai_guard.AIGuardError as exc:
                        st.error(str(exc))
                    else:
                        is_bad, bad_msg = check_unrealistic_input(title=str(d.get("title") or ""),
                                                                  location=str(d.get("location") or ""),
                                                                  departure=str(d.get("departure_location") or ""),
                                                                  use_ai=False)
                        if is_bad:
                            st.error(f"⚠️ {bad_msg}")
                        else:
                            st.session_state.ai_extracted = d
                            for k in ("form_init_key", "route_info", "gps_coords"):
                                st.session_state.pop(k, None)
                            st.session_state._ai_done = True
                            st.rerun()
        if st.session_state.pop("_ai_done", False):
            st.success("✅ 추출 완료! 아래 입력 항목을 확인한 뒤 저장해 주세요.")

    # 폼 초기값 세션 동기화(수정 화면이면 기존 값, 아니면 AI 결과)
    extracted = st.session_state.get("ai_extracted", {}) or {}
    current_init_key = f"edit_{edit_id}" if existing else f"ai_{hash(json.dumps(extracted, sort_keys=True, default=str))}"
    if st.session_state.get("form_init_key") != current_init_key:
        def val(k, default):
            if existing:
                return getattr(existing, k)
            return extracted.get(k) if extracted.get(k) is not None else default

        st.session_state.f_title = str(val("title", ""))[:MAX_TITLE]
        st.session_state.f_location = str(val("location", ""))[:MAX_PLACE]
        st.session_state.f_departure = str(val("departure_location", ""))[:MAX_PLACE]
        st.session_state.f_day = parse_date(val("date", None), now_kst().date())
        st.session_state.f_start = parse_time(val("start_time", "09:00"), time(9, 0))
        mob = existing.mobility_mode if existing else normalize_mobility(extracted.get("mobility") or "walk")
        st.session_state.f_mobility = MOBILITY.get(mob, "도보")
        st.session_state.f_travel = ai_guard.safe_int(val("travel_minutes", 15), 0, 600, 15)
        st.session_state.f_prep = ai_guard.safe_int(val("preparation_minutes", 20), 0, 600, 20)
        old_buf = ai_guard.safe_int(val("buffer_minutes", 10), 0, 120, 10)
        st.session_state.f_buffer = old_buf if old_buf in BUFFER_OPTIONS else 10
        st.session_state.f_memo = str(val("memo", ""))[:MAX_MEMO]
        st.session_state.form_init_key = current_init_key

    # 5-2. 현재 위치(GPS) + 좌표 기반 경로·이동시간 계산
    st.markdown("<div class='ontime-card'><b>📍 현재 내 위치(GPS) 감지 및 좌표 기반 이동시간 계산</b><br>"
                "<span class='ontime-muted'>브라우저 GPS로 내 현재 위치를 자동 입력하거나, 출발지·목적지 좌표로 실제 도로 거리와 "
                "이동시간을 계산합니다.</span></div>", unsafe_allow_html=True)
    if st.session_state.get("request_gps"):
        loc_data = get_geolocation(component_key="ontime_gps_sensor")
        if loc_data and "coords" in loc_data:
            lat, lon = loc_data["coords"]["latitude"], loc_data["coords"]["longitude"]
            try:
                detected_addr = reverse_geocode_coords(lat, lon)
            except Exception:
                detected_addr = f"현재 위치 ({round(lat, 4)}, {round(lon, 4)})"
            st.session_state.f_departure = detected_addr
            st.session_state.gps_coords = (lat, lon)
            st.session_state.request_gps = False
            dst_now = st.session_state.f_location.strip()
            if dst_now and not check_unrealistic_input(location=dst_now, use_ai=False)[0]:
                try:
                    r_info = estimate_route_minutes(detected_addr, dst_now, LABEL_TO_MOBILITY[st.session_state.f_mobility],
                                                    dep_coords_override=(lat, lon))
                    st.session_state.f_travel = r_info["minutes"]
                    st.session_state.route_info = r_info
                except Exception:
                    pass
            st.rerun()
        elif loc_data and "error" in loc_data:
            st.session_state.request_gps = False
            st.error("⚠️ 브라우저 위치 권한이 거부되었거나 GPS를 불러올 수 없습니다. 주소창 왼쪽 자물쇠 아이콘에서 '위치 권한'을 허용해 주세요.")

    lc1, lc2, lc3 = st.columns([2, 2, 1])
    with lc1:
        st.text_input("출발지", key="f_departure", max_chars=MAX_PLACE, placeholder="예: 현재 위치 또는 집 주소")
    with lc2:
        st.text_input("목적지", key="f_location", max_chars=MAX_PLACE, placeholder="예: 가톨릭관동대학교")
    with lc3:
        st.selectbox("이동수단", list(MOBILITY.values()), key="f_mobility")

    btn_c1, btn_c2 = st.columns(2)
    with btn_c1:
        if st.button("📡 현재 내 위치 GPS로 자동 찾기", width="stretch"):
            st.session_state.request_gps = True
            st.rerun()
    with btn_c2:
        if st.button("🗺️ 좌표 변환 및 실제 이동시간 계산", width="stretch"):
            dep_q, dst_q = st.session_state.f_departure.strip(), st.session_state.f_location.strip()
            if not dep_q or not dst_q:
                st.warning("⚠️ 출발지와 목적지를 모두 입력해 주세요.")
            else:
                is_bad, bad_msg = check_unrealistic_input(location=dst_q, departure=dep_q, use_ai=False)
                if is_bad:
                    st.error(f"⚠️ {bad_msg}")
                else:
                    try:
                        with st.spinner("🗺️ 좌표 변환 및 OSRM 경로를 조회하고 있습니다..."):
                            r_info = estimate_route_minutes(dep_q, dst_q, LABEL_TO_MOBILITY[st.session_state.f_mobility],
                                                            dep_coords_override=st.session_state.get("gps_coords"))
                        st.session_state.f_travel = r_info["minutes"]
                        st.session_state.route_info = r_info
                        st.rerun()
                    except ValueError as exc:
                        st.error(f"좌표 경로 조회 실패: {md(exc)}")
                    except Exception:
                        st.error("🌐 지도 서버에 연결하지 못했어요. 잠시 후 다시 시도하거나 이동시간을 직접 입력해 주세요.")

    if st.session_state.get("gps_coords") and not st.session_state.get("route_info"):
        glat, glon = st.session_state.gps_coords
        st.success(f"📡 **현재 GPS 위치 감지 완료:** {md(st.session_state.f_departure)} (위도 {round(glat, 5)}, 경도 {round(glon, 5)}) "
                   "— 목적지를 입력한 뒤 오른쪽 계산 버튼을 누르세요.")
    if st.session_state.get("route_info"):
        ri = st.session_state.route_info
        st.info(f"📌 **좌표 탐색 결과:** {md(st.session_state.f_departure)} {ri['dep_coords']} → {md(st.session_state.f_location)} "
                f"{ri['dst_coords']} | 실거리 **약 {ri['distance_km']}km** · **{st.session_state.f_mobility} {ri['minutes']}분** 자동 입력")

    # 5-3. 상세 정보 및 저장 폼
    with st.form("schedule_editor", clear_on_submit=False):
        title = st.text_input("일정 이름", key="f_title", max_chars=MAX_TITLE, placeholder="예: AI 서비스 캡스톤디자인 발표")
        c1, c2 = st.columns(2)
        with c1:
            day = st.date_input("일정 날짜", key="f_day")
        with c2:
            start = st.time_input("일정 시작 시간", key="f_start", step=300)
        c1, c2, c3 = st.columns(3)
        with c1:
            travel = st.number_input("이동시간(분)", 0, 600, key="f_travel", step=5, help="온라인 일정처럼 이동이 없으면 0")
        with c2:
            prep = st.number_input("준비시간(분)", 0, 600, key="f_prep", step=5)
        with c3:
            buffer = st.select_slider("여유시간", options=BUFFER_OPTIONS, key="f_buffer", format_func=lambda x: f"{x}분")
        memo = st.text_area("메모", key="f_memo", height=80, max_chars=MAX_MEMO, placeholder="예: 노트북과 발표자료 챙기기")
        save = st.form_submit_button("💾 일정 저장", width="stretch")

    if save:
        clean_title = ai_guard.clean_plain(title, MAX_TITLE)
        clean_loc = ai_guard.clean_plain(st.session_state.f_location, MAX_PLACE)
        clean_dep = ai_guard.clean_plain(st.session_state.f_departure, MAX_PLACE)
        clean_memo = str(memo or "").strip()[:MAX_MEMO]
        event_dt = datetime.combine(day, start).replace(tzinfo=KST)
        if not clean_title:
            st.warning("⚠️ 일정 이름을 입력해 주세요!")
        elif not clean_loc:
            st.warning("⚠️ 목적지를 입력해 주세요!")
        elif len(clean_title) < 2 or len(clean_loc) < 2:
            st.warning("⚠️ 일정 이름과 목적지는 2자 이상 입력해 주세요.")
        elif not existing and event_dt <= now_kst():
            st.warning("⚠️ 이미 지난 시간이에요. 일정 날짜와 시작 시간을 확인해 주세요.")
        else:
            with st.spinner("일정 및 장소의 현실성을 검증하고 있습니다..."):
                is_bad, bad_msg = check_unrealistic_input(title=clean_title, location=clean_loc, departure=clean_dep)
            if is_bad:
                st.error(f"⚠️ {bad_msg}")
            else:
                departure = event_dt - timedelta(minutes=int(travel) + int(buffer))
                fields = dict(title=clean_title, location=clean_loc, departure_location=clean_dep, date=day.isoformat(),
                              start_time=start.strftime("%H:%M"), departure_time=departure.strftime("%H:%M"),
                              travel_minutes=int(travel), buffer_minutes=int(buffer), preparation_minutes=int(prep),
                              mobility_mode=LABEL_TO_MOBILITY[st.session_state.f_mobility], memo=clean_memo)
                route = st.session_state.get("route_info")
                if route:  # 좌표도 함께 저장(Flutter 앱과 같은 항목)
                    fields.update(departure_lat=route["dep_coords"][0], departure_lon=route["dep_coords"][1],
                                  destination_lat=route["dst_coords"][0], destination_lon=route["dst_coords"][1])
                try:
                    if existing:
                        update_schedule(existing.id, **fields)
                        st.toast("✏️ 일정을 수정했습니다.")
                    else:
                        add_schedule(Schedule.create(**fields))
                        st.toast("💾 일정을 저장했습니다.")
                    for k in ("edit_schedule_id", "ai_extracted", "form_init_key", "route_info",
                              "gps_coords", "request_gps"):
                        st.session_state.pop(k, None)
                    st.session_state._ai_text_next = ""
                    st.session_state.selected_day = day
                    st.session_state.calendar_month = day.replace(day=1)
                    go("홈")
                except ValueError as exc:
                    st.error(f"저장 실패: {md(exc)}")

    if existing and st.button("수정 취소", width="stretch"):
        for k in ("edit_schedule_id", "form_init_key", "route_info", "gps_coords", "request_gps"):
            st.session_state.pop(k, None)
        go("홈")


def notification_page(schedules):
    st.title("알림 기록")
    st.caption("출발 10분 전 · 5분 전 · 출발 시각 알림입니다. 웹 버전은 이 앱을 열어 둔 동안 화면 알림(배너·팝업)으로 알려 주고, "
               "화면을 닫아도 울리는 휴대폰 알림은 Flutter 앱에서 동작합니다.")
    departure_alerts()
    now = now_kst()
    rows = alert_rows(schedules, now)

    def table(items):
        return [{"알림 시각": at.strftime("%m/%d(%a) %H:%M").replace("Mon", "월").replace("Tue", "화").replace("Wed", "수")
                 .replace("Thu", "목").replace("Fri", "금").replace("Sat", "토").replace("Sun", "일"),
                 "내용": "지금 출발하세요" if offset == 0 else f"출발 {offset}분 전",
                 "일정": s.title, "목적지": s.location} for at, offset, s in items]

    upcoming = sorted((r for r in rows if r[0] > now), key=lambda r: r[0])[:30]
    past = sorted((r for r in rows if now - timedelta(days=7) <= r[0] <= now), key=lambda r: r[0], reverse=True)[:30]
    st.subheader(f"다가오는 알림 {len(upcoming)}개")
    if upcoming:
        st.dataframe(table(upcoming), hide_index=True, width="stretch")
    else:
        st.info("예정된 출발 알림이 없습니다. 일정을 등록하면 여기에 표시돼요.")
    st.subheader(f"지난 알림(최근 7일) {len(past)}개")
    if past:
        st.dataframe(table(past), hide_index=True, width="stretch")
    else:
        st.info("최근 7일 동안 지난 알림이 없습니다.")


def change_page():
    st.session_state.page = st.session_state.sidebar_navigation
    if st.session_state.page != "일정 등록":
        st.session_state.pop("edit_schedule_id", None)
        st.session_state.pop("form_init_key", None)


with st.sidebar:
    st.markdown("# ⏰ OnTime")
    st.caption("늦지 않도록, 여유롭게")
    st.radio("메뉴", ["홈", "전체 일정", "지난 일정", "알림 기록", "일정 등록"], key="sidebar_navigation", on_change=change_page)
    st.divider()
    st.toggle("소리 알림 설정", key="sound_enabled", disabled=True,
              help="웹 버전은 소리 알림이 없어요. 소리 알림은 Flutter 휴대폰 앱에서 울립니다.")
    if get_api_key():
        st.success("🤖 AI 일정 분석 사용 가능")
        if storage_mode() == "file":  # 내 PC에서만 연결 테스트(공개 배포에서는 호출 남용을 막으려고 숨김)
            if st.button("🔌 Gemini API 연결 테스트", width="stretch", key="test_gemini_api"):
                try:
                    with st.spinner("Gemini API 연결 확인 중..."):
                        st.session_state.gemini_test_result = f"성공 · {test_gemini_connection()}"
                except ai_guard.AIGuardError as exc:
                    st.session_state.gemini_test_result = f"실패 · {exc}"
                except genai_errors.APIError as exc:
                    st.session_state.gemini_test_result = f"실패 · {ai_guard.friendly_error(exc)}"
                except Exception as exc:  # noqa: BLE001 - 네트워크 등
                    st.session_state.gemini_test_result = f"실패 · {ai_guard.friendly_error(exc)}"
            result = st.session_state.get("gemini_test_result")
            if result:
                (st.success if result.startswith("성공") else st.error)(f"Gemini API 연결 {result}")
    else:
        st.warning("AI 키가 없어 자연어 분석은 꺼져 있어요. 일정 직접 입력·저장은 그대로 쓸 수 있어요. "
                   "(.env 또는 Streamlit Secrets에 GEMINI_API_KEY)")
    st.caption("출발 알림은 이 화면을 열어 둔 동안 배너와 팝업으로 보여 줍니다. 화면을 닫아도 울리는 알림은 Flutter 앱을 써 주세요.")
    if storage_mode() == "session":
        st.caption("🔒 공개 배포 모드: 일정은 서버가 아니라 이 브라우저에만 저장돼요. 다른 방문자에게 보이지 않고, 새로고침해도 남아요.")
        if st.session_state.get("_confirm_clear"):
            st.warning("이 브라우저에 저장된 일정을 모두 지울까요?")
            k1, k2 = st.columns(2)
            if k1.button("모두 지우기", type="primary", width="stretch"):
                clear_session()
                for k in ("_confirm_clear", "ai_extracted", "form_init_key"):
                    st.session_state.pop(k, None)
                st.session_state._ai_text_next = ""
                st.rerun()
            if k2.button("취소", key="clear_cancel", width="stretch"):
                st.session_state.pop("_confirm_clear", None)
                st.rerun()
        elif st.button("🧹 이 브라우저의 일정 지우기", width="stretch", help="공용 PC에서 다 쓴 뒤 눌러 주세요."):
            st.session_state._confirm_clear = True
            st.rerun()

schedules = load_all()
if skipped_count():
    st.warning(f"⚠️ 형식이 올바르지 않은 일정 {skipped_count()}개를 건너뛰었어요(원본 파일은 그대로 두었습니다).")

if st.session_state.page == "일정 등록":
    schedule_form_page()
elif st.session_state.page == "홈":
    st.title("⏰ OnTime")
    show_live_clock()
    st.caption("오늘의 일정을 확인하고, 여유 있게 출발하세요.")
    departure_alerts()
    c1, c2 = st.columns([4, 1])
    with c1:
        st.subheader("월간 달력")
    with c2:
        if st.button("＋ 일정 등록", width="stretch", type="primary"):
            st.session_state.pop("edit_schedule_id", None)
            st.session_state.pop("form_init_key", None)
            go("일정 등록")
    with st.container(key="ontime_calendar_nav"):
        m1, m2, m3 = st.columns([1, 3, 1])
        if m1.button("◀", width="stretch", help="이전 달", key="prev_month"):
            m = st.session_state.calendar_month
            st.session_state.calendar_month = (m.replace(day=1) - timedelta(days=1)).replace(day=1)
            st.rerun()
        m2.markdown(f"<h3 style='text-align:center;margin:0'>{st.session_state.calendar_month.year}년 "
                    f"{st.session_state.calendar_month.month}월</h3>", unsafe_allow_html=True)
        if m3.button("▶", width="stretch", help="다음 달", key="next_month"):
            m = st.session_state.calendar_month
            st.session_state.calendar_month = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
            st.rerun()
    calendar_view(schedules, st.session_state.selected_day, st.session_state.calendar_month)
    selected = st.session_state.selected_day
    st.subheader(f"{selected.month}월 {selected.day}일 일정")
    st.caption(f"저장된 전체 일정 {len(schedules)}개 · 저장 위치: "
               + ("이 브라우저(공개 배포 모드)" if storage_mode() == "session" else "data/schedules.json"))
    day_schedules = sorted((s for s in schedules if s.date == selected.isoformat()), key=lambda x: x.start_time)
    if not day_schedules:
        st.info("선택한 날짜에 등록된 일정이 없습니다." if schedules else
                "아직 등록된 일정이 없어요. 오른쪽 위 '＋ 일정 등록'으로 첫 일정을 만들어 보세요.")
    else:
        grid = st.toggle("아이콘형으로 보기", value=not st.session_state.list_view, key="home_grid_toggle")
        st.session_state.list_view = not grid
        if st.session_state.list_view:
            for s in day_schedules:
                show_schedule_card(s, key_prefix="home")
        else:
            cols = st.columns(2)
            for i, s in enumerate(day_schedules):
                with cols[i % 2]:
                    show_schedule_card(s, key_prefix="grid")
    with st.expander("📘 OnTime 사용 방법"):
        st.markdown("1. **일정 등록** — 문장으로 적고 'AI로 정보 추출'을 누르거나, 이름·날짜·시간·장소를 직접 입력합니다.\n"
                    "2. **이동시간 계산** — GPS로 내 위치를 찾거나 출발지·목적지로 실제 도로 거리를 계산합니다.\n"
                    "3. **출발시간 확인** — 일정 시작 시간에서 이동·여유시간을 빼서 출발 시각을 계산합니다(계산은 AI가 아닌 코드가 합니다).\n"
                    "4. **출발 알림** — 이 화면을 열어 두면 출발 10분 전·5분 전·출발 시각에 화면 알림이 뜹니다.")
elif st.session_state.page == "전체 일정":
    st.title("전체 일정")
    mode = st.radio("보기 방식", ["월별", "주별", "전체"], horizontal=True)
    if mode == "월별":
        month = st.date_input("조회할 월", value=now_kst().date().replace(day=1), key="all_month")
        items = [s for s in schedules if s.date[:7] == month.strftime("%Y-%m")]
    elif mode == "주별":
        anchor = st.date_input("조회할 날짜", value=now_kst().date(), key="all_week")
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
        items = [s for s in schedules if start.isoformat() <= s.date <= end.isoformat()]
        st.caption(f"{start} ~ {end}")
    else:
        items = list(schedules)
    items.sort(key=lambda x: (x.date, x.start_time))
    if items:
        csv_lines = ["날짜,시작,출발,준비 시작,일정,장소,출발지,이동수단,이동(분),여유(분),준비(분),메모"]
        for s in items:
            event, departure, prep = schedule_times(s)
            cells = [s.date, s.start_time, when_label(departure, event), when_label(prep, event), s.title, s.location,
                     s.departure_location, MOBILITY.get(s.mobility_mode, ""), s.travel_minutes, s.buffer_minutes,
                     s.preparation_minutes, s.memo]
            # 엑셀에서 수식으로 실행되지 않게(=,+,-,@로 시작하는 값 앞에 ' 추가)
            safe = [("'" + str(c)) if str(c)[:1] in ("=", "+", "-", "@") else str(c) for c in cells]
            csv_lines.append(",".join('"' + v.replace('"', '""') + '"' for v in safe))
        st.download_button("📥 이 목록 내려받기(.csv)", "\ufeff" + "\n".join(csv_lines), file_name="OnTime_schedules.csv",
                           mime="text/csv", width="stretch")
    else:
        st.info("등록된 일정이 없습니다.")
    for s in items:
        show_schedule_card(s, key_prefix="all")
elif st.session_state.page == "지난 일정":
    st.title("지난 일정")
    now = now_kst()
    items = sorted((s for s in schedules if schedule_times(s)[0] < now), key=lambda s: schedule_times(s)[0], reverse=True)
    if not items:
        st.info("지난 일정이 없습니다.")
    else:
        st.caption(f"지난 일정 {len(items)}개")
        for s in items:
            show_schedule_card(s, key_prefix="past", show_actions=False)
elif st.session_state.page == "알림 기록":
    notification_page(schedules)

st.divider()
st.caption("OnTime · 일정 관리 및 출발시간 계산 · AI는 일정 정보만 정리하고, 출발 시각은 코드가 계산합니다.")

# 새로고침(F5)해도 남도록 브라우저에 저장(공개 배포 모드: 일정 + 작성 중인 AI 입력, 내 PC: 작성 중인 AI 입력)
_payload = {"v": 1, "draft": {"ai_text": st.session_state.get("ai_text", ""),
                              "ai_extracted": st.session_state.get("ai_extracted") or None}}
if storage_mode() == "session":
    _payload["schedules"] = [s.to_dict() for s in load_all(quiet=True)]
with st.container(key="ontime_storage_save"):
    browser_store.save(_payload)
