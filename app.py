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
                '반드시 JSON만 반환: {"realistic": true 또는 false, "reason": "차단 시 짧은 한국어 사유"}'
            )
            query = f"일정: {title or '미입력'} / 출발지: {departure or '미입력'} / 목적지: {location or '미입력'}"
            res = client.models.generate_content(
                model=(os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"),
                contents=query,
                config=types.GenerateContentConfig(
                    system_instruction=judge_prompt,
                    response_mime_type="application/json",
                    temperature=0.0,
                ),
            )
            verdict = json.loads(res.text or "{}")
            if isinstance(verdict, dict) and verdict.get("realistic") is False:
                reason = verdict.get("reason") or "현실적으로 이동 가능한 일정이나 장소가 아닙니다."
                return True, f"{reason}"
        except Exception:
            pass

    return False, ""


# ============================================================================
# 날씨 조회 (Open-Meteo 무료 API · 별도 키 불필요)
# ============================================================================
@st.cache_data(ttl=900, show_spinner=False)
def fetch_current_weather(lat=37.7519, lon=128.8761):
    try:
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": round(lat, 3),
            "longitude": round(lon, 3),
            "current": "temperature_2m,weather_code",
            "timezone": "Asia/Seoul",
        }
        resp = requests.get(url, params=params, timeout=4)
        resp.raise_for_status()
        cur = resp.json().get("current", {})
        temp = cur.get("temperature_2m")
        code = int(cur.get("weather_code", 0))

        if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99):
            return {"temp": temp, "label": "🌧️ 비/소나기", "is_bad": True, "tip": "비가 오니 곰돌이 우산을 챙기고 20% 일찍 출발해요 ☔"}
        if code in (71, 73, 75, 77, 85, 86):
            return {"temp": temp, "label": "❄️ 눈", "is_bad": True, "tip": "눈길 미끄럼 조심! 곰돌이 발자국 남기며 여유롭게 ❄️"}
        if code in (45, 48):
            return {"temp": temp, "label": "🌫️ 안개", "is_bad": False, "tip": "안개가 자욱해요, 조심해서 이동해요 🐻"}
        if code in (1, 2, 3):
            return {"temp": temp, "label": "⛅ 구름/흐림", "is_bad": False, "tip": "구름 낀 날씨, 이동하기 딱 좋은 선선함이에요 ⛅"}
        return {"temp": temp, "label": "☀️ 맑음", "is_bad": False, "tip": "햇살이 따뜻해요! 기분 좋게 출발해볼까요 🐻☀️"}
    except Exception:
        return None


def apply_weather_buffer(travel_minutes, mobility_code, weather):
    if weather and weather.get("is_bad") and mobility_code in ("walk", "bicycle", "scooter"):
        extra = max(5, round(travel_minutes * 0.2))
        return travel_minutes + extra, extra
    return travel_minutes, 0


st.markdown(
    f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Gowun+Dodum&display=swap');

.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
    background: {BG} !important;
    background-image: radial-gradient(#F0E6D8 1px, transparent 1px) !important;
    background-size: 20px 20px !important;
    color: {TEXT} !important;
    font-family: "Gowun Dodum", "Pretendard", sans-serif !important;
}}
[data-testid="stHeader"] {{ background: rgba(250,246,240,.95) !important; }}
h1, h2, h3, h4, h5, h6 {{ color: {DARK} !important; font-weight: 700 !important; font-family: "Gowun Dodum", sans-serif !important; }}
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li,
[data-testid="stMarkdownContainer"] span,
[data-testid="stCaptionContainer"], label, legend {{ color: {TEXT} !important; font-family: "Gowun Dodum", sans-serif !important; }}
[data-testid="stCaptionContainer"] {{ color: #8A735E !important; font-size: .94rem !important; }}

[data-testid="stSidebar"], [data-testid="stSidebar"] > div {{
    background: #F4ECE1 !important;
    border-right: 1px solid #E8DCD0 !important;
}}
[data-testid="stSidebar"] * {{ color: {TEXT} !important; font-family: "Gowun Dodum", sans-serif !important; }}

.stTextInput input, .stTextArea textarea, .stNumberInput input,
[data-baseweb="input"] input, [data-baseweb="textarea"] textarea,
[data-testid="stDateInput"] input, [data-testid="stTimeInput"] input {{
    background: #FFFFFF !important; color: #524438 !important;
    -webkit-text-fill-color: #524438 !important;
    border: 2px solid #E2D3C4 !important; border-radius: 14px !important; font-size: 1rem !important;
    box-shadow: inset 0 1px 3px rgba(0,0,0,0.03);
}}
.stTextInput input:focus, .stTextArea textarea:focus {{
    border-color: #B69A82 !important;
}}
[data-baseweb="select"] > div {{ background: #FFFFFF !important; color: #524438 !important; border: 2px solid #E2D3C4 !important; border-radius: 14px !important; }}
[data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"] {{ background: #FFFFFF !important; color: #524438 !important; border-radius: 12px; }}
[role="option"] {{ color: #524438 !important; }}
[role="option"]:hover, [role="option"][aria-selected="true"] {{ background: #F5EDE2 !important; }}

input[type="radio"], input[type="checkbox"] {{ accent-color: #B69A82 !important; }}
.stButton>button, .stDownloadButton>button, .stFormSubmitButton>button {{
    border-radius: 16px !important; border: 2px solid #DFD2C4 !important;
    background: #F7F0E6 !important; color: #6D5643 !important;
    font-weight: bold !important; min-height: 2.7rem;
    box-shadow: 0 2px 4px rgba(115,91,72,0.08);
    transition: all 0.2s ease-in-out;
}}
.stButton>button:hover, .stDownloadButton>button:hover {{
    background: #EFE3D4 !important; border-color: #C8B29C !important; color: #574231 !important;
    transform: translateY(-1px);
    box-shadow: 0 4px 6px rgba(115,91,72,0.12);
}}
.stButton>button[kind="primary"], .stFormSubmitButton>button[kind="primary"] {{
    background: #9B826C !important;
    border: 2px solid #8C735E !important;
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
}}
.stButton>button[kind="primary"]:hover {{
    background: #856E5A !important;
}}
div[data-testid="stExpander"] {{
    background: #FFFFFF !important;
    border: 2px solid #EADECF !important;
    border-radius: 18px;
    box-shadow: 0 2px 6px rgba(115,91,72,0.05);
}}
div[data-testid="stExpander"] summary, div[data-testid="stExpander"] summary span {{ color: {DARK} !important; font-weight: bold !important; }}

.ontime-card {{
    background: #FFFFFF !important;
    color: {TEXT} !important;
    border: 2px solid #EADECF !important;
    border-radius: 22px;
    padding: 18px 22px;
    margin: 9px 0;
    font-size: 1rem;
    line-height: 1.7;
    box-shadow: 0 4px 12px rgba(115, 91, 72, 0.06);
    position: relative;
}}
.ontime-card b {{ color: {DARK} !important; font-size: 1.15rem; }}
.ontime-muted {{ color: #8A735E !important; font-size: .92rem; }}
.ontime-pill {{
    display: inline-block;
    background: #F3EAE0 !important;
    color: #735B48 !important;
    border-radius: 20px;
    padding: 3px 12px;
    font-size: .84rem;
    font-weight: bold;
    border: 1px solid #E5D5C5;
}}
.countdown-banner {{
    border-radius: 22px;
    padding: 18px 22px;
    margin: 10px 0 16px 0;
    border: 2px solid #E6D8C8;
    box-shadow: 0 4px 14px rgba(115, 91, 72, 0.08);
}}
.countdown-normal {{ background: #F5EFE6 !important; border-color: #E2D2C0 !important; }}
.countdown-warn {{ background: #FFF0E0 !important; border-color: #F0D2B4 !important; }}
.countdown-urgent {{ background: #FCE8E5 !important; border-color: #E8B4AC !important; }}
div[data-testid="stMetric"] {{
    background: #FFFFFF !important;
    border: 2px solid #EADECF !important;
    padding: 14px;
    border-radius: 18px;
    box-shadow: 0 3px 8px rgba(115,91,72,0.05);
}}
[data-testid="stAlert"] {{ background: #F8F3EC !important; border: 2px solid #E6DBCF !important; border-radius: 16px; }}
hr {{ border-color: #EADECF !important; }}
</style>
""",
    unsafe_allow_html=True,
)


def reverse_geocode_coords(lat, lon):
    url = "https://nominatim.openstreetmap.org/reverse"
    params = {"lat": lat, "lon": lon, "format": "json", "accept-language": "ko"}
    headers = {"User-Agent": "OnTime-WebApp/1.0"}
    resp = requests.get(url, params=params, headers=headers, timeout=6)
    resp.raise_for_status()
    data = resp.json()
    addr = data.get("address", {})
    parts = [
        addr.get("city") or addr.get("county") or "",
        addr.get("suburb") or addr.get("borough") or addr.get("town") or addr.get("village") or "",
        addr.get("road") or addr.get("amenity") or addr.get("building") or "",
    ]
    short_addr = " ".join(p for p in parts if p).strip()
    return (short_addr or data.get("display_name", f"{round(lat, 4)}, {round(lon, 4)}"))[:MAX_TEXT_LEN]


def geocode_place(place_name):
    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": place_name, "format": "json", "limit": 1, "countrycodes": "kr"}
    headers = {"User-Agent": "OnTime-WebApp/1.0"}
    resp = requests.get(url, params=params, headers=headers, timeout=6)
    resp.raise_for_status()
    results = resp.json()
    if not results:
        raise ValueError(f"'{place_name}'의 위치 좌표를 찾을 수 없습니다.")
    return round(float(results[0]["lat"]), 5), round(float(results[0]["lon"]), 5)


def estimate_route_minutes(departure_name, destination_name, mobility_code, dep_coords_override=None):
    if dep_coords_override:
        dep_lat, dep_lon = round(dep_coords_override[0], 5), round(dep_coords_override[1], 5)
    else:
        dep_lat, dep_lon = geocode_place(departure_name)
    dst_lat, dst_lon = geocode_place(destination_name)

    osrm_url = f"http://router.project-osrm.org/route/v1/driving/{dep_lon},{dep_lat};{dst_lon},{dst_lat}"
    resp = requests.get(osrm_url, params={"overview": "false"}, timeout=6)
    resp.raise_for_status()
    data = resp.json()

    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("두 좌표 간의 이동 경로를 계산할 수 없습니다.")

    route = data["routes"][0]
    distance_km = round(route["distance"] / 1000.0, 2)
    car_minutes = max(1, round(route["duration"] / 60.0))

    if mobility_code == "car":
        est_minutes = car_minutes
    elif mobility_code == "walk":
        est_minutes = max(1, round((distance_km / 4.0) * 60))
    elif mobility_code == "bicycle":
        est_minutes = max(1, round((distance_km / 15.0) * 60))
    elif mobility_code == "scooter":
        est_minutes = max(1, round((distance_km / 18.0) * 60))
    else:
        est_minutes = car_minutes

    return {
        "dep_coords": (dep_lat, dep_lon),
        "dst_coords": (dst_lat, dst_lon),
        "distance_km": distance_km,
        "minutes": min(600, est_minutes),
    }


def auto_detect_current_location():
    if st.session_state.get("detected_dep") or st.session_state.get("gps_failed"):
        return
    loc_data = get_geolocation(component_key="ontime_auto_gps")
    if loc_data:
        if "coords" in loc_data:
            lat, lon = loc_data["coords"]["latitude"], loc_data["coords"]["longitude"]
            try:
                addr = reverse_geocode_coords(lat, lon)
            except Exception:
                addr = f"현재 위치 ({round(lat, 4)}, {round(lon, 4)})"
            st.session_state.detected_dep = addr
            st.session_state.gps_coords = (lat, lon)
            st.session_state.gps_failed = False
            st.rerun()
        elif "error" in loc_data:
            st.session_state.gps_failed = True


def parse_date(value, fallback):
    try:
        return date.fromisoformat(str(value)[:10]) if value else fallback
    except (TypeError, ValueError):
        return fallback


def parse_time(value, fallback):
    try:
        m = re.search(r"(\d{1,2}):(\d{2})", str(value))
        if m:
            h, minute = int(m.group(1)), int(m.group(2))
            if 0 <= h <= 23 and 0 <= minute <= 59:
                return time(h, minute)
    except (TypeError, ValueError):
        pass
    return fallback


def schedule_dt(s):
    return datetime.combine(parse_date(s.date, date.min), parse_time(s.start_time, time.min)).replace(tzinfo=KST)


def schedule_departure_dt(s):
    dep_str = s.departure_time or s.start_time
    return datetime.combine(parse_date(s.date, date.min), parse_time(dep_str, time.min)).replace(tzinfo=KST)


# 출발 임박 곰돌이 카운트다운 배너 (1초마다 자동 갱신)
@st.fragment(run_every="1s")
def show_countdown_banner(schedules):
    now = now_kst()
    upcoming = [s for s in schedules if schedule_dt(s) >= now]
    upcoming.sort(key=schedule_departure_dt)

    clock_line = f"**📅 {now.strftime('%Y년 %m월 %d일')} · {WEEKDAYS[now.weekday()]}요일** 🐾 `{now.strftime('%H:%M:%S')}`"
    st.markdown(clock_line)

    if not upcoming:
        st.markdown(
            f"""<div class="countdown-banner countdown-normal">
            <b style="font-size:1.1rem; color:{DARK};">🧸 예정된 일정이 없다곰!</b><br>
            <span style="font-size:1.02rem; color:{TEXT};">새로운 일정을 등록하고 여유로운 하루를 보내요 🐾</span>
            </div>""",
            unsafe_allow_html=True,
        )
        return

    nxt = upcoming[0]
    dep_dt = schedule_departure_dt(nxt)
    diff_sec = int((dep_dt - now).total_seconds())

    if diff_sec <= 0:
        css_cls = "countdown-urgent"
        bear_msg = "🧸💦 “앗, 이미 출발 시간이 지났다곰! 조심히 가요!”"
        status_txt = f"🚨 지금 바로 출발해야 해요! ({nxt.start_time} 시작)"
    elif diff_sec <= 600:
        css_cls = "countdown-urgent"
        mins, secs = divmod(diff_sec, 60)
        bear_msg = "🚨 “허걱, 얼른 가야 해요! 늦지 않게 서두르곰!”"
        status_txt = f"🔥 출발까지 {mins}분 {secs:02d}초 남음!"
    elif diff_sec <= 1800:
        css_cls = "countdown-warn"
        mins, secs = divmod(diff_sec, 60)
        bear_msg = "🐻 “슬슬 챙겨볼까요? 나갈 채비 하라곰!”"
        status_txt = f"⏳ 출발까지 {mins}분 {secs:02d}초 남음"
    else:
        css_cls = "countdown-normal"
        hours, rem = divmod(diff_sec, 3600)
        mins = rem // 60
        bear_msg = "🧸 “아직 시간 넉넉하다곰~ 느긋하게 준비해요!”"
        status_txt = f"🚪 출발까지 약 {hours}시간 {mins}분 남음" if hours else f"🚪 출발까지 {mins}분 남음"

    st.markdown(
        f"""<div class="countdown-banner {css_cls}">
        <b style="font-size:1.1rem; color:{DARK};">🐾 다음 일정: {nxt.title}</b> · <span class="ontime-pill">⏰ {nxt.departure_time} 출발</span><br>
        <span style="font-size:1.02rem; font-weight:700; color:{TEXT};">{status_txt}</span><br>
        <span class="ontime-muted" style="font-size:0.92rem; font-style:italic;">{bear_msg} (📍 {nxt.location})</span>
        </div>""",
        unsafe_allow_html=True,
    )


def normalize_mobility(value):
    aliases = {
        "walking": "walk", "on foot": "walk", "bike": "bicycle", "cycling": "bicycle",
        "kickboard": "scooter", "electric scooter": "scooter", "자동차": "car", "차": "car",
        "도보": "walk", "자전거": "bicycle", "킥보드": "scooter", "도보 🐾": "walk", "자전거 🚲": "bicycle", "킥보드 🛴": "scooter", "자동차 🚗": "car",
    }
    return value if value in MOBILITY else aliases.get(str(value).lower(), LABEL_TO_MOBILITY.get(value, "walk"))


def analyze_schedule_with_ai(text, default_date_str):
    client = get_gemini_client()
    if client is None:
        raise RuntimeError("일정 분석 서비스가 일시적으로 준비되지 않았습니다.")
    prompt = f'''너는 일정 정보 추출 도우미다. 기준 날짜는 {default_date_str} 이다.
사용자 문장에서 일정 정보를 추출하라. 날짜 언급이 없으면 기준 날짜({default_date_str})를 사용하라.
시간 언급이 없으면 "09:00", 이동수단 언급이 없으면 "walk"로 둔다.
출발지는 문장에 없으면 빈 문자열("")로 둔다.
이동수단은 walk/bicycle/scooter/car 중 하나.
반드시 JSON 객체만 반환: {{"title":"일정명","location":"목적지","departure_location":"","date":"YYYY-MM-DD",
"start_time":"HH:MM","mobility":"walk","travel_minutes":15,"preparation_minutes":20,"buffer_minutes":10,"memo":""}}'''
    response = client.models.generate_content(
        model=(os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"),
        contents=text,
        config=types.GenerateContentConfig(
            system_instruction=prompt,
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    result = json.loads(response.text or "{}")
    if not isinstance(result, dict):
        raise ValueError("응답 형식이 올바르지 않습니다.")
    return result


def departure_values(day, start, travel, buffer, preparation):
    event_dt = datetime.combine(day, start)
    departure_dt = event_dt - timedelta(minutes=int(travel) + int(buffer))
    preparation_dt = departure_dt - timedelta(minutes=int(preparation))
    return event_dt, departure_dt, preparation_dt


def load_all():
    try:
        return sorted(load_schedules(), key=lambda x: (x.date, x.start_time))
    except Exception:
        return []


def show_schedule_card(s, show_actions=True, show_punctuality=False, key_prefix="card"):
    dep = s.departure_time or "미계산"
    badge = ""
    if s.punctuality == "on_time":
        badge = " <span class='ontime-pill' style='background:#E2EFE0 !important; color:#3B6638 !important; border-color:#C2D9BE;'>✅ 정시 출발</span>"
    elif s.punctuality == "late":
        badge = " <span class='ontime-pill' style='background:#FBE0DD !important; color:#9C3D34 !important; border-color:#ECC2BD;'>😅 지각</span>"

    st.markdown(
        f"""<div class="ontime-card"><b>🧸 {s.title}</b> <span class="ontime-pill">{MOBILITY.get(s.mobility_mode, "도보 🐾")}</span>{badge}<br>
    <span class="ontime-muted">📅 {s.date} · ⏰ {s.start_time} 시작 · 🚀 {dep} 출발 예정</span><br>
    📍 {s.location} 🚩 {s.departure_location or "현재 위치"}<br>
    <span class="ontime-muted">🐾 이동 {s.travel_minutes}분 · 여유 {s.buffer_minutes}분 · 준비 {s.preparation_minutes}분</span></div>""",
        unsafe_allow_html=True,
    )

    if show_punctuality:
        if s.punctuality in ("on_time", "late"):
            st.caption("🐾 이미 출발 기록이 완료된 일정입니다.")
        else:
            now = now_kst()
            planned_dep = schedule_departure_dt(s)
            diff_minutes = (planned_dep - now).total_seconds() / 60

            # 출발 예정 시각 30분 전부터만 버튼 활성화 (전날이나 이른 시간 오클릭 원천 차단)
            if diff_minutes > 30:
                st.button(
                    "🚀 지금 출발하기 (출발 30분 전부터 활성화)",
                    key=f"depart_{key_prefix}_{s.id}",
                    use_container_width=True,
                    disabled=True,
                )
            else:
                if st.button("🚀 지금 출발하기", key=f"depart_{key_prefix}_{s.id}", type="primary", use_container_width=True):
                    if now <= planned_dep:
                        update_schedule(s.id, punctuality="on_time")
                        st.success(f"✅ 정시 출발로 기록되었습니다! (실제 출발: {now.strftime('%H:%M')} / 예정: {s.departure_time}) 🐾")
                    else:
                        late_min = max(1, int((now - planned_dep).total_seconds() // 60))
                        update_schedule(s.id, punctuality="late")
                        st.warning(f"😅 예정보다 {late_min}분 늦어 지각으로 기록되었습니다. (실제 출발: {now.strftime('%H:%M')} / 예정: {s.departure_time}) 🐾")
                    st.rerun()

    with st.expander(f"상세 내용 · {s.title}", expanded=False):
        st.write(f"**일정 시작:** {s.date} {s.start_time}")
        st.write(f"**출발 시간:** {s.departure_time or '미계산'}")
        st.write(f"**목적지:** {s.location}")
        st.write(f"**출발지:** {s.departure_location or '현재 위치'}")
        st.write(f"**이동수단:** {MOBILITY.get(s.mobility_mode, s.mobility_mode)}")
        st.write(f"**메모:** {s.memo or '없음'}")
        if show_actions:
            c1, c2 = st.columns(2)
            if c1.button("✏️ 수정", key=f"edit_{key_prefix}_{s.id}", use_container_width=True):
                st.session_state.edit_schedule_id = s.id
                st.session_state.show_inline_editor = True
                st.session_state.selected_day = parse_date(s.date, st.session_state.selected_day)
                st.session_state.pop("form_init_key", None)
                st.rerun()
            if c2.button("🗑️ 삭제", key=f"del_{key_prefix}_{s.id}", use_container_width=True):
                delete_schedule(s.id)
                st.success("일정을 삭제했습니다.")
                st.rerun()


def calendar_view(schedules, selected_day, month):
    today = now_kst().date()
    first_weekday, days_in_month = calendar.monthrange(month.year, month.month)
    cells = [None] * first_weekday + list(range(1, days_in_month + 1))
    while len(cells) % 7:
        cells.append(None)
    grouped = {}
    for s in schedules:
        if s.date.startswith(month.strftime("%Y-%m")):
            d = int(s.date[-2:])
            grouped[d] = grouped.get(d, 0) + 1
    st.markdown("<div class='ontime-card'>", unsafe_allow_html=True)
    cols = st.columns(7)
    for i, wd in enumerate(WEEKDAYS):
        cols[i].markdown(f"**{wd}**")
    for row_start in range(0, len(cells), 7):
        cols = st.columns(7)
        for i, day_num in enumerate(cells[row_start : row_start + 7]):
            with cols[i]:
                if day_num is None:
                    st.write(" ")
                else:
                    clicked_date = date(month.year, month.month, day_num)
                    is_past = clicked_date < today
                    marker = f" ·{grouped[day_num]}" if day_num in grouped else ""
                    label = f"{day_num}{marker}"
                    is_selected = (
                        selected_day.day == day_num
                        and selected_day.month == month.month
                        and selected_day.year == month.year
                    )
                    if st.button(
                        label,
                        key=f"cal_{month.year}_{month.month}_{day_num}",
                        use_container_width=True,
                        type="primary" if is_selected else "secondary",
                        disabled=is_past,
                    ):
                        st.session_state.selected_day = clicked_date
                        st.session_state.show_inline_editor = True
                        st.session_state.edit_schedule_id = None
                        st.session_state.pop("preset_data", None)
                        st.session_state.pop("form_init_key", None)
                        st.rerun()
    st.markdown(
        "<div class='ontime-muted' style='text-align:center; margin-top:6px;'>오늘 이후 날짜를 누르면 바로 일정을 등록할 수 있습니다 🐾 (지난 날짜는 선택 불가)</div></div>",
        unsafe_allow_html=True,
    )


def schedule_form_section(weather, is_inline=False):
    now = now_kst()
    today = now.date()
    existing = None
    edit_id = st.session_state.get("edit_schedule_id")
    if edit_id:
        existing = next((x for x in load_all() if x.id == edit_id), None)

    preset = st.session_state.get("preset_data")
    selected_day = st.session_state.selected_day
    if not existing and selected_day < today:
        selected_day = today
        st.session_state.selected_day = today

    if is_inline:
        hc1, hc2 = st.columns([5, 1])
        with hc1:
            st.subheader(
                f"✏️ 일정 수정 · {existing.title}"
                if existing
                else f"📝 {selected_day.month}월 {selected_day.day}일 일정 등록"
            )
        with hc2:
            if st.button("✖ 닫기", key="close_inline_editor", use_container_width=True):
                st.session_state.show_inline_editor = False
                st.session_state.edit_schedule_id = None
                st.session_state.pop("preset_data", None)
                st.session_state.pop("form_init_key", None)
                st.rerun()
    else:
        st.title("일정 수정" if existing else "일정 등록")
        st.caption(f"현재 시각 +{MIN_LEAD_MINUTES}분 이후 일정부터 등록할 수 있습니다 🐾")

    detected_dep = st.session_state.get("detected_dep")
    if detected_dep:
        st.caption(f"📡 **출발지 (자동 감지):** {detected_dep}")
    elif st.session_state.get("gps_failed"):
        st.caption("📡 위치 권한이 꺼져 있어 출발지가 자동 입력되지 않습니다. 브라우저에서 위치 권한을 허용해 주세요.")

    if not existing:
        ai_text = st.text_area(
            "도착지와 시간을 편하게 한 문장으로 적어주세요",
            key="quick_ai_text",
            height=90,
            max_chars=MAX_TEXT_LEN,
            placeholder="예: 오후 2시 가톨릭관동대학교 수업. 자동차로 이동, 준비 20분.",
        )

        run_quick = st.button("✨ 한 번에 일정 등록", type="primary", use_container_width=True)

        if run_quick:
            raw_ai = ai_text.strip()
            if not raw_ai:
                st.warning("도착지와 일정 내용을 입력해 주세요.")
            else:
                is_bad, bad_msg = check_unrealistic_input(title=raw_ai)
                if is_bad:
                    st.error(f"⚠️ {bad_msg}")
                else:
                    try:
                        with st.spinner("일정 분석 및 출발시간을 계산하고 있습니다..."):
                            d = analyze_schedule_with_ai(raw_ai, selected_day.isoformat())
                            clean_title = str(d.get("title") or raw_ai)[:MAX_TEXT_LEN].strip()
                            clean_loc = str(d.get("location") or "미지정")[:MAX_TEXT_LEN].strip()
                            clean_dep = str(
                                d.get("departure_location") or st.session_state.get("detected_dep") or ""
                            )[:MAX_TEXT_LEN].strip()

                            is_bad_ext, bad_ext_msg = check_unrealistic_input(
                                title=clean_title, location=clean_loc, departure=clean_dep
                            )
                            if is_bad_ext:
                                st.error(f"⚠️ {bad_ext_msg}")
                            else:
                                day = parse_date(d.get("date"), selected_day)
                                start = parse_time(d.get("start_time"), time(9, 0))
                                target_dt = datetime.combine(day, start).replace(tzinfo=KST)
                                min_allowed_dt = now_kst() + timedelta(minutes=MIN_LEAD_MINUTES)
                                if target_dt < min_allowed_dt:
                                    st.error(
                                        f"⚠️ 현재 시각보다 최소 {MIN_LEAD_MINUTES}분 이후({min_allowed_dt.strftime('%m/%d %H:%M')} 이후) 일정만 등록할 수 있습니다."
                                    )
                                else:
                                    mob_code = normalize_mobility(d.get("mobility"))
                                    travel = int(d.get("travel_minutes") or 15)
                                    prep = int(d.get("preparation_minutes") or 20)
                                    buffer = int(d.get("buffer_minutes") or 10)
                                    if buffer not in BUFFER_OPTIONS:
                                        buffer = 10

                                    if clean_dep and clean_loc and clean_loc != "미지정":
                                        try:
                                            r_info = estimate_route_minutes(
                                                clean_dep,
                                                clean_loc,
                                                mob_code,
                                                dep_coords_override=st.session_state.get("gps_coords"),
                                            )
                                            travel = r_info["minutes"]
                                        except Exception:
                                            pass

                                    travel, weather_extra = apply_weather_buffer(travel, mob_code, weather)
                                    _, departure_dt, _ = departure_values(day, start, travel, buffer, prep)
                                    add_schedule(
                                        Schedule.create(
                                            title=clean_title,
                                            location=clean_loc,
                                            departure_location=clean_dep,
                                            date=day.isoformat(),
                                            start_time=start.strftime("%H:%M"),
                                            departure_time=departure_dt.strftime("%H:%M"),
                                            travel_minutes=max(1, min(600, travel)),
                                            buffer_minutes=buffer,
                                            preparation_minutes=max(0, min(1440, prep)),
                                            mobility_mode=mob_code,
                                            memo=str(d.get("memo") or "")[:MAX_TEXT_LEN],
                                        )
                                    )
                                    st.session_state.selected_day = day
                                    st.session_state.show_inline_editor = False
                                    st.session_state.pop("quick_ai_text", None)
                                    st.session_state.page = "홈"
                                    extra_msg = f" (날씨 보정 +{weather_extra}분 반영)" if weather_extra else ""
                                    st.success(f"✅ '{clean_title}' 등록 완료! 출발 시각: {departure_dt.strftime('%H:%M')}{extra_msg} 🧸")
                                    st.rerun()
                    except Exception as exc:
                        st.error(f"일정 등록 중 문제가 발생했습니다: {exc}")

    with st.expander("상세 정보 직접 입력·수정하기", expanded=bool(existing or preset)):
        preset_key = preset["location"] if preset else ""
        current_init_key = f"edit_{edit_id}" if existing else f"day_{selected_day.isoformat()}_{preset_key}_{bool(detected_dep)}"
        if st.session_state.get("form_init_key") != current_init_key:
            st.session_state.f_title = existing.title if existing else (preset["title"] if preset else "")
            st.session_state.f_location = existing.location if existing else (preset["location"] if preset else "")
            st.session_state.f_departure = (
                existing.departure_location if existing else (st.session_state.get("detected_dep") or "")
            )
            st.session_state.f_day = parse_date(existing.date, selected_day) if existing else selected_day
            st.session_state.f_start = parse_time(existing.start_time, time(9, 0)) if existing else time(9, 0)
            st.session_state.f_mobility = (
                MOBILITY.get(existing.mobility_mode, "도보 🐾")
                if existing
                else (preset["mobility"] if preset else "도보 🐾")
            )
            st.session_state.f_travel = existing.travel_minutes if existing else 15
            st.session_state.f_prep = existing.preparation_minutes if existing else 20
            st.session_state.f_buffer = (
                existing.buffer_minutes if (existing and existing.buffer_minutes in BUFFER_OPTIONS) else 10
            )
            st.session_state.f_memo = existing.memo if existing else ""
            st.session_state.form_init_key = current_init_key

        with st.form("schedule_editor", clear_on_submit=False):
            title = st.text_input("일정 이름", key="f_title", max_chars=MAX_TEXT_LEN)
            st.text_input("도착지 (목적지)", key="f_location", max_chars=MAX_TEXT_LEN, placeholder="예: 가톨릭관동대학교")
            st.text_input("출발지 (비워두면 현재 위치 자동 적용)", key="f_departure", max_chars=MAX_TEXT_LEN)
            c1, c2, c3 = st.columns(3)
            with c1:
                min_day = None if existing else today
                day = st.date_input("일정 날짜", key="f_day", min_value=min_day)
            with c2:
                start = st.time_input("시작 시간", key="f_start", step=300)
            with c3:
                st.selectbox("이동수단", list(MOBILITY.values()), key="f_mobility")
            c1, c2, c3 = st.columns(3)
            with c1:
                travel = st.number_input("이동시간(분)", 0, 1440, key="f_travel", step=5)
            with c2:
                prep = st.number_input("준비시간(분)", 0, 1440, key="f_prep", step=5)
            with c3:
                buffer = st.select_slider(
                    "여유시간", options=BUFFER_OPTIONS, key="f_buffer", format_func=lambda x: f"{x}분"
                )
            memo = st.text_area("메모", key="f_memo", height=60, max_chars=MAX_TEXT_LEN)
            save = st.form_submit_button("💾 저장 (경로·날씨 반영 출발시간 자동 계산)", use_container_width=True)

        if save:
            clean_title = title.strip()[:MAX_TEXT_LEN]
            clean_loc = st.session_state.f_location.strip()[:MAX_TEXT_LEN]
            clean_dep = (
                st.session_state.f_departure.strip() or st.session_state.get("detected_dep") or ""
            )[:MAX_TEXT_LEN]
            clean_memo = memo.strip()[:MAX_TEXT_LEN]
            target_dt = datetime.combine(day, start).replace(tzinfo=KST)
            min_allowed_dt = now_kst() + timedelta(minutes=MIN_LEAD_MINUTES)

            if len(clean_title) < 2 or len(clean_loc) < 2:
                st.error("⚠️ 일정 이름과 도착지는 2자 이상 필수입니다.")
            elif not existing and target_dt < min_allowed_dt:
                st.error(
                    f"⚠️ 현재 시각보다 최소 {MIN_LEAD_MINUTES}분 이후({min_allowed_dt.strftime('%m/%d %H:%M')} 이후) 일정만 등록할 수 있습니다."
                )
            else:
                is_bad, bad_msg = check_unrealistic_input(clean_title, clean_loc, clean_dep)
                if is_bad:
                    st.error(f"⚠️ {bad_msg}")
                else:
                    mob_code = LABEL_TO_MOBILITY[st.session_state.f_mobility]
                    calc_travel = int(travel)
                    if clean_dep and clean_loc:
                        try:
                            r_info = estimate_route_minutes(
                                clean_dep,
                                clean_loc,
                                mob_code,
                                dep_coords_override=st.session_state.get("gps_coords")
                                if clean_dep == st.session_state.get("detected_dep")
                                else None,
                            )
                            calc_travel = r_info["minutes"]
                        except Exception:
                            pass

                    calc_travel, _ = apply_weather_buffer(calc_travel, mob_code, weather)
                    _, departure, _ = departure_values(day, start, calc_travel, buffer, prep)
                    fields = dict(
                        title=clean_title,
                        location=clean_loc,
                        departure_location=clean_dep,
                        date=day.isoformat(),
                        start_time=start.strftime("%H:%M"),
                        departure_time=departure.strftime("%H:%M"),
                        travel_minutes=max(1, min(600, calc_travel)),
                        buffer_minutes=int(buffer),
                        preparation_minutes=max(0, min(1440, int(prep))),
                        mobility_mode=mob_code,
                        memo=clean_memo,
                    )
                    if existing:
                        update_schedule(existing.id, **fields)
                        st.success("일정을 수정했습니다.")
                    else:
                        add_schedule(Schedule.create(**fields))
                        st.success("일정을 저장했습니다.")
                    st.session_state.pop("edit_schedule_id", None)
                    st.session_state.pop("preset_data", None)
                    st.session_state.pop("form_init_key", None)
                    st.session_state.show_inline_editor = False
                    st.session_state.selected_day = day
                    st.session_state.page = "홈"
                    st.rerun()


def change_page():
    st.session_state.page = st.session_state.sidebar_navigation
    if st.session_state.page != "일정 등록":
        st.session_state.pop("edit_schedule_id", None)
        st.session_state.pop("preset_data", None)
        st.session_state.pop("form_init_key", None)


for key, default in {
    "page": "홈",
    "selected_day": now_kst().date(),
    "calendar_month": now_kst().date().replace(day=1),
    "show_inline_editor": False,
    "sound_enabled": True,
    "edit_schedule_id": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

auto_detect_current_location()

coords = st.session_state.get("gps_coords")
weather = fetch_current_weather(coords[0], coords[1]) if coords else fetch_current_weather()

with st.sidebar:
    st.markdown("<h2 style='margin-bottom:0;'>🧸 OnTime</h2>", unsafe_allow_html=True)
    st.caption("늦지 않도록, 곰돌이와 여유롭게 🐾")

    st.radio(
        "메뉴",
        ["홈", "전체 일정", "지난 일정", "일정 등록"],
        key="sidebar_navigation",
        on_change=change_page,
    )

    st.divider()
    if weather:
        temp_txt = f" {weather['temp']}°C" if weather["temp"] is not None else ""
        st.caption(f"현재 날씨: **{weather['label']}{temp_txt}**")
    st.toggle("소리 알림 설정 🐾", key="sound_enabled")

schedules = load_all()

if st.session_state.page == "일정 등록":
    schedule_form_section(weather, is_inline=False)
elif st.session_state.page == "홈":
    st.title("🧸 OnTime")
    show_countdown_banner(schedules)

    if weather:
        st.caption(f"{weather['label']} ({weather['temp']}°C) · {weather['tip']}")

    m1, m2, m3 = st.columns([1, 3, 1])
    with m1:
        if st.button("◀ 이전 달", use_container_width=True):
            m = st.session_state.calendar_month
            st.session_state.calendar_month = (m.replace(day=1) - timedelta(days=1)).replace(day=1)
            st.rerun()

    with m2:
        st.markdown(
            f"<h3 style='text-align:center'>{st.session_state.calendar_month.year}년 {st.session_state.calendar_month.month}월</h3>",
            unsafe_allow_html=True,
        )

    with m3:
        if st.button("다음 달 ▶", use_container_width=True):
            m = st.session_state.calendar_month
            st.session_state.calendar_month = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
            st.rerun()

    calendar_view(schedules, st.session_state.selected_day, st.session_state.calendar_month)

    st.markdown("**자주 가는 장소 빠른 등록 🐾**")
    fav_cols = st.columns(len(FAVORITE_PLACES))
    for i, fav in enumerate(FAVORITE_PLACES):
        if fav_cols[i].button(fav["label"], key=f"fav_{i}", use_container_width=True):
            st.session_state.preset_data = fav
            st.session_state.edit_schedule_id = None
            st.session_state.show_inline_editor = True
            st.session_state.pop("form_init_key", None)
            st.rerun()

    if st.session_state.get("show_inline_editor"):
        st.markdown("<div class='ontime-card'>", unsafe_allow_html=True)
        schedule_form_section(weather, is_inline=True)
        st.markdown("</div>", unsafe_allow_html=True)

    selected = st.session_state.selected_day
    st.subheader(f"🐾 {selected.month}월 {selected.day}일 일정")
    day_schedules = [s for s in schedules if s.date == selected.isoformat()]
    day_schedules.sort(key=lambda x: x.start_time)
    if not day_schedules:
        st.info("선택한 날짜에 등록된 일정이 없습니다.")
    else:
        for s in day_schedules:
            show_schedule_card(s, key_prefix="home", show_punctuality=True)

elif st.session_state.page == "전체 일정":
    st.title("전체 일정 🐾")
    mode = st.radio("보기 방식", ["월별", "주별", "전체"], horizontal=True)
    if mode == "월별":
        month = st.date_input("조회할 월", value=now_kst().date().replace(day=1), key="all_month")
        items = [s for s in schedules if s.date[:7] == month.strftime("%Y-%m")]
    elif mode == "주별":
        anchor = st.date_input("조회할 날짜", value=now_kst().date(), key="all_week")
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
        items = [s for s in schedules if start <= date.fromisoformat(s.date) <= end]
        st.caption(f"{start} ~ {end}")
    else:
        items = schedules
    items.sort(key=lambda x: (x.date, x.start_time))
    if not items:
        st.info("등록된 일정이 없습니다.")
    for s in items:
        show_schedule_card(s, key_prefix="all")

elif st.session_state.page == "지난 일정":
    st.title("지난 일정 🐾")
    now = now_kst()
    items = [s for s in schedules if schedule_dt(s) < now]
    items.sort(key=schedule_dt, reverse=True)

    recorded = [s for s in items if s.punctuality in ("on_time", "late")]
    on_time_cnt = sum(1 for s in recorded if s.punctuality == "on_time")
    late_cnt = sum(1 for s in recorded if s.punctuality == "late")
    rate = round((on_time_cnt / len(recorded)) * 100) if recorded else 0

    mc1, mc2, mc3 = st.columns(3)
    mc1.metric("정시 출발률 🐾", f"{rate}%" if recorded else "-")
    mc2.metric("정시 출발", f"{on_time_cnt}회")
    mc3.metric("지각", f"{late_cnt}회")
    st.divider()

    if not items:
        st.info("지난 일정이 없습니다.")
    else:
        for s in items:
            show_schedule_card(s, key_prefix="past", show_actions=False, show_punctuality=True)

st.divider()
st.caption("OnTime 🧸 · 곰돌이와 함께하는 정시 출발 여정")
