"""일정 저장소.

- file 모드(기본, 내 PC): data/schedules.json에 저장. 여러 탭에서 동시에 저장해도 꼬이지 않게 잠금을 겁니다.
- session 모드(공개 배포): 방문자마다 따로 저장(브라우저 세션). Streamlit Cloud에서는 자동으로 이 모드가 됩니다.
  → 공개 주소에서 모든 방문자가 한 파일을 같이 쓰면 남의 일정이 보이고, Cloud의 파일은 재시작 때 지워지기 때문입니다.
  ONTIME_STORAGE=file 또는 session 으로 직접 정할 수 있습니다.
- 깨진 일정 1개 때문에 전체가 안 보이는 일이 없도록, 읽을 수 없는 항목은 건너뛰고 원본 파일은 백업합니다.
"""
import json
import os
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from models.schedule import Schedule

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_FILE = DATA_DIR / "schedules.json"
MAX_SCHEDULES = 500
_LOCK = threading.RLock()
_last_skipped = {"count": 0}


def storage_mode():
    mode = os.getenv("ONTIME_STORAGE", "").strip().lower()
    if mode in ("file", "session"):
        return mode
    return "session" if str(BASE_DIR).replace("\\", "/").startswith("/mount/src/") else "file"


def skipped_count():
    """마지막으로 읽을 때 형식이 틀려 건너뛴 일정 수."""
    return _last_skipped["count"]


def _session_list():
    import streamlit as st
    if "_ontime_schedules" not in st.session_state:
        st.session_state["_ontime_schedules"] = []
    return st.session_state["_ontime_schedules"]


def _read_raw():
    if storage_mode() == "session":
        return [dict(item) for item in _session_list()]
    if not DATA_FILE.exists():
        return []
    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        backup = DATA_FILE.with_name(f"schedules.broken-{datetime.now():%Y%m%d%H%M%S}.json")
        shutil.copy2(DATA_FILE, backup)
        raise ValueError(f"일정 파일이 손상되어 {backup.name}으로 백업했어요.") from exc
    return data if isinstance(data, list) else []


def load_schedules():
    with _LOCK:
        items, skipped = [], 0
        for raw in _read_raw()[:MAX_SCHEDULES]:
            try:
                items.append(Schedule.from_dict(raw))
            except (TypeError, ValueError, AttributeError):
                skipped += 1
        _last_skipped["count"] = skipped
        return items


def save_schedules(schedules):
    data = [s.to_dict() for s in schedules][:MAX_SCHEDULES]
    with _LOCK:
        if storage_mode() == "session":
            _session_list()[:] = data
            return
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="schedules-", suffix=".tmp", dir=DATA_DIR)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, DATA_FILE)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def import_session(raw_items):
    """브라우저에 저장돼 있던 일정을 이 세션으로 불러옵니다(검사를 통과한 것만, 같은 id는 한 번만)."""
    if storage_mode() != "session" or not isinstance(raw_items, list):
        return 0
    with _LOCK:
        current = _session_list()
        ids = {item.get("id") for item in current if isinstance(item, dict)}
        added = 0
        for raw in raw_items[:MAX_SCHEDULES]:
            try:
                item = Schedule.from_dict(raw)
            except (TypeError, ValueError, AttributeError):
                continue
            if item.id in ids or len(current) >= MAX_SCHEDULES:
                continue
            current.append(item.to_dict())
            ids.add(item.id)
            added += 1
        return added


def clear_session():
    """공개 배포 모드에서 이 방문자의 일정을 모두 지웁니다(브라우저 저장분도 다음 저장 때 비워짐)."""
    if storage_mode() == "session":
        with _LOCK:
            _session_list().clear()


def add_schedule(schedule):
    with _LOCK:
        schedules = load_schedules()
        if len(schedules) >= MAX_SCHEDULES:
            raise ValueError(f"일정은 최대 {MAX_SCHEDULES}개까지 저장할 수 있어요.")
        if any(s.id == schedule.id for s in schedules):
            raise ValueError("이미 존재하는 일정 ID입니다.")
        schedules.append(schedule)
        save_schedules(schedules)


def update_schedule(schedule_id, **changes):
    with _LOCK:
        schedules = load_schedules()
        for item in schedules:
            if item.id == schedule_id:
                item.update(**changes)
                save_schedules(schedules)
                return True
        return False


def delete_schedule(schedule_id):
    with _LOCK:
        schedules = load_schedules()
        updated = [s for s in schedules if s.id != schedule_id]
        if len(updated) == len(schedules):
            return False
        save_schedules(updated)
        return True


def get_schedule(schedule_id):
    return next((s for s in load_schedules() if s.id == schedule_id), None)
