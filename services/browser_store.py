"""브라우저 저장소(localStorage) — 새로고침(F5)해도 일정과 작성 중인 AI 입력이 남게 합니다(13주차 테스트 4).

- 공개 배포(session 모드)에서는 일정을 서버가 아니라 방문자 '자기 브라우저'에만 저장합니다.
  다른 방문자와 공유되지 않고, Streamlit Cloud가 다시 시작돼도 지워지지 않습니다.
- 브라우저에서 읽어 온 값은 믿지 않고, 일정 모델(Schedule)의 검사를 다시 거친 뒤에만 씁니다.
- 브라우저가 저장을 막아도(시크릿 모드 등) 앱은 그대로 동작합니다(그때는 새로고침하면 사라짐).
"""
import json

import streamlit as st

try:
    from streamlit_js_eval import streamlit_js_eval
except Exception:  # 라이브러리가 없어도 앱이 멈추지 않게
    streamlit_js_eval = None

STORAGE_KEY = "ontime_v1"
MAX_BYTES = 400_000


def _run_js(expression, key):
    if streamlit_js_eval is None:
        return None
    try:
        return streamlit_js_eval(js_expressions=expression, key=key)
    except Exception:
        return None


def restore():
    """처음 접속했을 때 한 번 브라우저 값을 읽습니다. 아직 응답 전이면 None, 읽은 뒤에는 dict(없으면 {})."""
    if st.session_state.get("_bs_loaded"):
        return None
    key = json.dumps(STORAGE_KEY)
    raw = _run_js(
        "(()=>{try{return JSON.stringify({v: window.localStorage.getItem(%s)})}"
        "catch(e){return JSON.stringify({v: null})}})()" % key,
        key="ontime_bs_load",
    )
    if raw is None:
        return None
    st.session_state["_bs_loaded"] = True
    try:
        value = json.loads(raw).get("v")
        data = json.loads(value) if value else {}
    except (TypeError, ValueError, AttributeError):
        data = {}
    return data if isinstance(data, dict) else {}


def save(payload):
    """내용이 바뀌었을 때만 씁니다. 브라우저가 '저장 완료'를 알려 올 때까지 같은 요청을 유지합니다."""
    if not st.session_state.get("_bs_loaded"):
        return  # 읽기 전에 쓰면 예전 일정을 빈 목록으로 덮어쓸 수 있어 기다립니다.
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if len(text.encode("utf-8")) > MAX_BYTES or st.session_state.get("_bs_saved") == text:
        return
    pending = st.session_state.get("_bs_pending")
    if not pending or pending[1] != text:
        number = st.session_state.get("_bs_number", 0) + 1
        st.session_state["_bs_number"] = number
        pending = (number, text)
        st.session_state["_bs_pending"] = pending
    number, text = pending
    done = _run_js(
        "(()=>{try{window.localStorage.setItem(%s, %s); return 'ok%d'}catch(e){return 'fail%d'}})()"
        % (json.dumps(STORAGE_KEY), json.dumps(text), number, number),
        key=f"ontime_bs_save_{number}",
    )
    if done in (f"ok{number}", f"fail{number}"):
        st.session_state["_bs_saved"] = text
        st.session_state.pop("_bs_pending", None)

