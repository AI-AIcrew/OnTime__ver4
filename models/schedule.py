import re
from dataclasses import dataclass, asdict
from datetime import date as _date
from typing import Optional
from uuid import uuid4

MOBILITY_CODES = ("walk", "bicycle", "scooter", "car")
# 입력 길이 제한(13주차 핫픽스: 제목 30자·메모 200자, Flutter 앱과 같은 기준)
_TEXT_LIMITS = {"title": 30, "location": 50, "departure_location": 50, "memo": 200, "icon": 4, "status": 10}
_INT_LIMITS = {"travel_minutes": (0, 1440, 0), "buffer_minutes": (0, 1440, 10), "preparation_minutes": (0, 1440, 0)}


def _clean_text(value, limit):
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(value or ""))
    return text.strip()[:limit]


def _clean_int(value, low, high, default):
    try:
        return max(low, min(high, int(float(value))))
    except (TypeError, ValueError):
        return default


def _clean_time(value, required=False):
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or "").strip())
    if match and int(match.group(1)) <= 23 and int(match.group(2)) <= 59:
        return f"{int(match.group(1)):02d}:{match.group(2)}"
    if required:
        raise ValueError("시작 시간 형식이 올바르지 않습니다.")
    return ""


def _clean_coord(value, limit):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if -limit <= number <= limit else None


@dataclass
class Schedule:
    """OnTime 일정 데이터 모델"""
    id: str
    title: str
    location: str
    departure_location: str
    date: str
    start_time: str
    departure_time: str
    travel_minutes: int = 0
    buffer_minutes: int = 10
    preparation_minutes: int = 0
    mobility_mode: str = "walk"
    memo: str = ""
    icon: str = "📅"
    status: str = "예정"
    departure_lat: Optional[float] = None
    departure_lon: Optional[float] = None
    destination_lat: Optional[float] = None
    destination_lon: Optional[float] = None

    @classmethod
    def create(cls, title, location, date, start_time, departure_location="",
               travel_minutes=0, buffer_minutes=10, preparation_minutes=0,
               mobility_mode="walk", memo="", **kwargs):
        return cls(
            id=str(uuid4()), title=title, location=location,
            departure_location=departure_location, date=date,
            start_time=start_time, departure_time=kwargs.pop("departure_time", ""),
            travel_minutes=travel_minutes, buffer_minutes=buffer_minutes,
            preparation_minutes=preparation_minutes, mobility_mode=mobility_mode,
            memo=memo, **kwargs,
        )

    def to_dict(self):
        return asdict(self)

    def __post_init__(self):
        """모든 값의 형식·길이·범위를 검사합니다(파일이 손상되거나 조작돼도 안전하게)."""
        self.id = re.sub(r"[^0-9A-Za-z_-]", "", str(self.id or ""))[:40] or str(uuid4())
        for key, limit in _TEXT_LIMITS.items():
            setattr(self, key, _clean_text(getattr(self, key), limit))
        if not self.title:
            raise ValueError("일정 이름이 비어 있습니다.")
        try:
            self.date = _date.fromisoformat(str(self.date)[:10]).isoformat()
        except ValueError as exc:
            raise ValueError("일정 날짜 형식이 올바르지 않습니다.") from exc
        self.start_time = _clean_time(self.start_time, required=True)
        self.departure_time = _clean_time(self.departure_time)
        for key, (low, high, default) in _INT_LIMITS.items():
            setattr(self, key, _clean_int(getattr(self, key), low, high, default))
        if self.mobility_mode not in MOBILITY_CODES:
            self.mobility_mode = "walk"
        self.departure_lat = _clean_coord(self.departure_lat, 90)
        self.destination_lat = _clean_coord(self.destination_lat, 90)
        self.departure_lon = _clean_coord(self.departure_lon, 180)
        self.destination_lon = _clean_coord(self.destination_lon, 180)

    @classmethod
    def from_dict(cls, data):
        # 예전 저장 데이터에 새 필드가 없어도 읽을 수 있도록 기본값 보정
        if not isinstance(data, dict):
            raise ValueError("일정 형식이 올바르지 않습니다.")
        fields = cls.__dataclass_fields__
        cleaned = {k: v for k, v in data.items() if k in fields}
        defaults = {
            "departure_location": "", "travel_minutes": 0,
            "buffer_minutes": 10, "preparation_minutes": 0,
            "mobility_mode": "walk", "memo": "", "icon": "📅",
            "status": "예정", "departure_lat": None, "departure_lon": None,
            "destination_lat": None, "destination_lon": None,
        }
        for key, value in defaults.items():
            cleaned.setdefault(key, value)
        return cls(**cleaned)

    def update(self, **changes):
        allowed = set(self.__dataclass_fields__) - {"id"}
        for key, value in changes.items():
            if key in allowed:
                setattr(self, key, value)
        self.__post_init__()  # 바꾼 값도 다시 검사
