import streamlit as st
import sqlite3
import time
import random
import base64
import json
import urllib.request
import urllib.error
import ssl
from datetime import datetime, timezone, timedelta

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CTX = ssl.create_default_context()

# ==========================================
# 基本設定・定数
# ==========================================
st.set_page_config(page_title="FE-AI Tutor (追加評価実験版)", layout="wide")

DB_PATH = "fe_study.db"
JST = timezone(timedelta(hours=9))
STUDY_LIMIT_SECONDS = 600  # 10分（600秒）

# 厳選21用語リスト
TARGET_TERMS_21 = [
    "BLE", "CISC", "ROM",
    "API", "GPL", "OSI基本参照モデル",
    "ACID特性", "B-treeインデックス", "GRANT文",
    "ARP", "DHCP", "DNS",
    "DMZ", "PKI", "WAF",
    "DFD", "E-R図", "UML",
    "BCP", "BI", "OC曲線"
]

# ==========================================
# GitHub REST API ログ送信関数
# ==========================================
def append_log_to_github(user_id, action_type, term_name="", is_correct="", duration_sec=0.0, detail=""):
    token = st.secrets.get("GITHUB_TOKEN", "")
    repo = st.secrets.get("GITHUB_REPO", "SakuSaku0705/de-ta-base")
    file_path = st.secrets.get("LOG_FILE_PATH") or st.secrets.get("GITHUB_LOG_PATH") or "experiment_logs.csv"

    if not token:
        st.error("⚠️ Secrets に GITHUB_TOKEN が設定されていません！")
        return

    now_str = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    new_line = f"{now_str},{user_id},{action_type},{term_name},{is_correct},{round(duration_sec, 2)},{detail}\n"

    api_url = f"https://api.github.com/repos/{repo}/contents/{file_path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "FE-AI-Tutor-Exp2"
    }

    for attempt in range(2):
        try:
            req_get = urllib.request.Request(api_url, headers=headers, method="GET")
            with urllib.request.urlopen(req_get, timeout=10, context=SSL_CTX) as res:
                data = json.loads(res.read().decode("utf-8"))
                sha = data["sha"]
                raw_b64 = data.get("content", "")
                if raw_b64:
                    content = base64.b64decode(raw_b64).decode("utf-8")
                else:
                    blob_url = f"https://api.github.com/repos/{repo}/git/blobs/{sha}"
                    req_blob = urllib.request.Request(blob_url, headers=headers, method="GET")
                    with urllib.request.urlopen(req_blob, timeout=10, context=SSL_CTX) as bres:
                        bdata = json.loads(bres.read().decode("utf-8"))
                        content = base64.b64decode(bdata["content"]).decode("utf-8")
                if not content.endswith("\n"):
                    content += "\n"
                updated_content = content + new_line
        except urllib.error.HTTPError as e:
            if e.code == 404:
                sha = None
                updated_content = "timestamp,user_id,action_type,term_name,is_correct,duration_seconds,detail\n" + new_line
            else:
                st.error(f"⚠️ ログ取得エラー (HTTP {e.code}): {e.reason}")
                return
        except Exception as e:
            st.error(f"⚠️ ログ取得例外: {e}")
            return

        payload = {
            "message": f"Add exp2 log: {user_id} - {action_type}",
            "content": base64.b64encode(updated_content.encode("utf-8")).decode("utf-8"),
            "branch": "main"
        }
        if sha:
            payload["sha"] = sha

        try:
            req_put = urllib.request.Request(
                api_url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="PUT"
            )
            with urllib.request.urlopen(req_put, timeout=10, context=SSL_CTX):
                return
        except urllib.error.HTTPError as e:
            if e.code == 409 and attempt == 0:
                time.sleep(0.5)
                continue
            st.error(f"⚠️ ログ保存エラー (HTTP {e.code}): {e.reason}")
            return
        except Exception as e:
            st.error(f"⚠️ ログ保存例外: {e}")
            return

# ==========================================
# DB読み込み処理
# ==========================================
@st.cache_data
def load_terms():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    placeholders = ",".join(["?"] * len(TARGET_TERMS_21))
    cur.execute(f"SELECT * FROM terms WHERE term_name IN ({placeholders})", TARGET_TERMS_21)
    rows = {row["term_name"]: dict(row) for row in cur.fetchall()}
    conn.close()
    return rows

@st.cache_data
def load_quizzes():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    placeholders = ",".join(["?"] * len(TARGET_TERMS_21))
    cur.execute(
        f"SELECT * FROM terms_master WHERE term_name IN ({placeholders}) AND question_text IS NOT NULL AND question_text != ''",
        TARGET_TERMS_21
    )
    rows = [dict(row) for row in cur.fetchall()]
    conn.close()
    return rows

def flush_term_duration():
    # 10分タイマー開始前（timer_started が False）はログを記録しない
    if not st.session_state.get("timer_started", False):
        st.session_state["active_term"] = None
        st.session_state["term_start_time"] = None
        return

    if st.session_state.get("active_term") and st.session_state.get("term_start_time"):
        elapsed = time.time() - st.session_state["term_start_time"]
        if elapsed >= 1.0:
            mode_tag = st.session_state.get("exp2_mode_code", "C")
            append_log_to_github(
                st.session_state["user_id"],
                f"EXP2_TERM_{mode_tag}",
                st.session_state["active_term"],
                "",
                elapsed
            )
    st.session_state["active_term"] = None
    st.session_state["term_start_time"] = None

def build_quiz_pool(all_quizzes, selected_targets):
    filtered = [q for q in all_quizzes if q["term_name"] in selected_targets]
    random.shuffle(filtered)
    return filtered

# ==========================================
# セッション初期化
# ==========================================
if "logged_in" not in st.session_state:
    st.session_state["logged_in"] = False
if "timer_started" not in st.session_state:
    st.session_state["timer_started"] = False
if "start_timestamp" not in st.session_state:
    st.session_state["start_timestamp"] = None
if "app_mode" not in st.session_state:
    st.session_state["app_mode"] = "📖 用語学習モード"
if "assigned_terms" not in st.session_state:
    st.session_state["assigned_terms"] = []
if "quiz_pool" not in st.session_state:
    st.session_state["quiz_pool"] = []
if "quiz_index" not in st.session_state:
    st.session_state["quiz_index"] = 0
if "quiz_submitted" not in st.session_state:
    st.session_state["quiz_submitted"] = False
if "quiz_start_time" not in st.session_state:
    st.session_state["quiz_start_time"] = None
if "quiz_score" not in st.session_state:
    st.session_state["quiz_score"] = 0
if "quiz_answered_count" not in st.session_state:
    st.session_state["quiz_answered_count"] = 0

terms_dict = load_terms()
available_terms = [t for t in TARGET_TERMS_21 if t in terms_dict]
quizzes_list = load_quizzes()

# ==========================================
# ログイン画面（ID・モード・指定用語の選択）
# ==========================================
if not st.session_state["logged_in"]:
    st.title("FE-AI Tutor（第2回追加実験：10分間集中学習）")
    st.info("実験担当者から指示された「被験者ID」「学習モード」「学習対象用語（最大10個）」を選択して開始してください。")

    user_id_input = st.text_input("1. 被験者ID（例：exp2_A1）")

    mode_choice = st.radio(
        "2. 学習モードを選択してください",
        [
            "A：図解（インフォグラフィック）中心モード",
            "B：試験対策（着眼点とキーワード）中心モード",
            "C：両方（図解 ＋ 試験対策）モード"
        ],
        index=0
    )

    assigned_input = st.multiselect(
        "3. 今回の学習対象用語を選択してください（最大10語／未選択の場合は全21語）",
        options=available_terms,
        max_selections=10,
        placeholder="指定された用語を選んでください（複数選択可）"
    )

    if st.button("実験画面へ進む", type="primary"):
        if user_id_input.strip():
            target_list = assigned_input if len(assigned_input) > 0 else available_terms
            st.session_state["logged_in"] = True
            st.session_state["user_id"] = user_id_input.strip()
            st.session_state["exp2_mode"] = mode_choice
            st.session_state["exp2_mode_code"] = mode_choice[0]  # "A", "B", "C"
            st.session_state["assigned_terms"] = target_list

            # 指定用語のみの問題プールを構築
            st.session_state["quiz_pool"] = build_quiz_pool(quizzes_list, target_list)
            st.session_state["quiz_index"] = 0
            st.session_state["quiz_submitted"] = False
            st.session_state["quiz_start_time"] = None
            st.session_state["quiz_score"] = 0
            st.session_state["quiz_answered_count"] = 0

            append_log_to_github(
                st.session_state["user_id"],
                f"EXP2_LOGIN_{mode_choice[0]}",
                f"targets:{len(target_list)}"
            )
            st.rerun()
        else:
            st.warning("被験者IDを入力してください。")
    st.stop()

# ==========================================
# メイン学習画面（サイドバー）
# ==========================================
target_terms = st.session_state["assigned_terms"]

with st.sidebar:
    st.markdown(f"**被験者ID:** `{st.session_state['user_id']}`")
    st.markdown(f"**実験条件:** {st.session_state['exp2_mode']}")
    st.markdown(f"**対象用語数:** {len(target_terms)} 語")
    st.divider()

    # 10分タイマー制御
    if not st.session_state["timer_started"]:
        st.warning("準備ができたら下のボタンで10分タイマーを開始してください（開始前の操作はログに記録されません）。")
        if st.button("⏱ 10分間タイマーを開始", type="primary", use_container_width=True):
            now_t = time.time()
            st.session_state["timer_started"] = True
            st.session_state["start_timestamp"] = now_t
            # タイマー開始と同時に現在の用語・問題の時間計測をリセットして開始
            st.session_state["term_start_time"] = now_t
            st.session_state["quiz_start_time"] = now_t
            append_log_to_github(st.session_state["user_id"], f"EXP2_TIMER_START_{st.session_state['exp2_mode_code']}")
            st.rerun()
    else:
        elapsed_total = time.time() - st.session_state["start_timestamp"]
        remaining = max(0, int(STUDY_LIMIT_SECONDS - elapsed_total))
        mins, secs = divmod(remaining, 60)
        if remaining > 0:
            st.success(f"⏳ 残り時間: **{mins:02d}:{secs:02d}**")
        else:
            st.error("⏰ 10分経過しました！ログアウトボタンを押して終了してください。")

    st.divider()

    # モード切り替え（用語学習 / 問題演習）
    selected_app_mode = st.radio(
        "学習メニュー",
        ["📖 用語学習モード", "📝 問題演習モード"],
        index=0 if st.session_state["app_mode"] == "📖 用語学習モード" else 1
    )

    if selected_app_mode != st.session_state["app_mode"]:
        flush_term_duration()
        st.session_state["app_mode"] = selected_app_mode
        if selected_app_mode == "📝 問題演習モード" and st.session_state["timer_started"]:
            st.session_state["quiz_start_time"] = time.time()
        st.rerun()

    # 用語学習モード時のみ指定用語プルダウンを表示
    if st.session_state["app_mode"] == "📖 用語学習モード":
        st.divider()
        st.subheader("学習する用語を選択")
        selected_term = st.selectbox(
            f"指定用語（{len(target_terms)}語）",
            target_terms,
            index=0
        )

        # 用語切り替え時の滞在時間ログ記録（タイマー開始後のみ計測）
        if st.session_state.get("active_term") != selected_term:
            flush_term_duration()
            st.session_state["active_term"] = selected_term
            st.session_state["term_start_time"] = time.time() if st.session_state["timer_started"] else None
    else:
        flush_term_duration()
        st.divider()
        with st.expander("出題用語を変更・再シャッフル"):
            updated_targets = st.multiselect(
                "出題対象（最大10語）",
                options=available_terms,
                default=target_terms if len(target_terms) <= 10 else target_terms[:10],
                max_selections=10
            )
            if st.button("この用語で問題を再作成", use_container_width=True):
                new_list = updated_targets if len(updated_targets) > 0 else available_terms
                st.session_state["assigned_terms"] = new_list
                st.session_state["quiz_pool"] = build_quiz_pool(quizzes_list, new_list)
                st.session_state["quiz_index"] = 0
                st.session_state["quiz_submitted"] = False
                st.session_state["quiz_start_time"] = time.time() if st.session_state["timer_started"] else None
                st.rerun()

    st.divider()
    # ログアウトボタン（全ログ確定＋ログイン画面へ戻る）
    if st.button("🚪 ログアウト（学習終了＆ログ確定）", type="secondary", use_container_width=True):
        flush_term_duration()
        append_log_to_github(st.session_state["user_id"], f"EXP2_LOGOUT_{st.session_state['exp2_mode_code']}")
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.rerun()

# ==========================================
# タイマー開始前の待機案内バナー
# ==========================================
if not st.session_state["timer_started"]:
    st.warning("⏸ **まだタイマーが開始されていません。** 左側のメニューにある **「⏱ 10分間タイマーを開始」** ボタンを押してから学習を始めてください（開始前の閲覧・解答は記録されません）。")

# ==========================================
# メインエリア ①：用語学習モード
# ==========================================
if st.session_state["app_mode"] == "📖 用語学習モード":
    term_data = terms_dict[selected_term]
    mode_code = st.session_state["exp2_mode_code"]

    st.markdown(f"### 【{term_data['sub_category']}】 {term_data['term_name']}")
    st.info(f"**公式定義：**\n\n{term_data['official_def']}")

    # モードA または モードC：構造対比インフォグラフィックを表示
    if mode_code in ["A", "C"]:
        st.subheader("📊 構造対比インフォグラフィック")
        img_path = term_data.get("image_path", "")
        if img_path:
            try:
                st.image(img_path, use_container_width=True)
            except Exception:
                st.warning("※この用語の図解画像は未登録です。")
        else:
            st.warning("※この用語の図解画像は未登録です。")

    # モードB または モードC：試験対策（着眼点とキーワード）のみを表示
    if mode_code in ["B", "C"]:
        st.subheader("🎯 試験対策（着眼点とキーワード）")
        st.success(term_data.get("exam_point_text", "解説データなし"))

# ==========================================
# メインエリア ②：問題演習モード
# ==========================================
else:
    st.markdown(f"### 📝 科目A 確認問題演習（指定用語：{len(target_terms)}語）")
    pool = st.session_state["quiz_pool"]

    if not pool:
        st.warning("指定された用語に対応する演習問題データが見つかりませんでした。")
        st.stop()

    idx = st.session_state["quiz_index"]
    if idx >= len(pool):
        st.success(f"指定用語の全{len(pool)}問の演習が完了しました！正答数：{st.session_state['quiz_score']} / {st.session_state['quiz_answered_count']} 問")
        if st.button("もう一度同じ用語で演習する（シャッフル）"):
            st.session_state["quiz_pool"] = build_quiz_pool(quizzes_list, target_terms)
            st.session_state["quiz_index"] = 0
            st.session_state["quiz_submitted"] = False
            st.session_state["quiz_start_time"] = time.time() if st.session_state["timer_started"] else None
            st.rerun()
        st.stop()

    q = pool[idx]
    st.caption(f"第 {idx + 1} 問 / 全 {len(pool)} 問 ｜ 分野：【{q['sub_category']}】 ｜ 現在の正答数：{st.session_state['quiz_score']} / {st.session_state['quiz_answered_count']}")
    st.markdown(f"**問題文：**\n\n{q['question_text']}")

    options = [
        f"ア：{q['choice_a']}",
        f"イ：{q['choice_b']}",
        f"ウ：{q['choice_c']}",
        f"エ：{q['choice_d']}"
    ]

    selected_opt = st.radio(
        "選択肢を選んでください",
        options,
        key=f"quiz_radio_{idx}",
        disabled=st.session_state["quiz_submitted"] or (not st.session_state["timer_started"])
    )

    if not st.session_state["quiz_submitted"]:
        if st.button(
            "解答を送信する",
            type="primary",
            disabled=not st.session_state["timer_started"]
        ):
            ans_time = time.time() - (st.session_state["quiz_start_time"] or time.time())
            user_ans_char = selected_opt[0]  # "ア", "イ", "ウ", "エ"
            correct_char = q["correct_ans"].strip()
            is_ok = 1 if user_ans_char == correct_char else 0

            st.session_state["quiz_submitted"] = True
            st.session_state["quiz_answered_count"] += 1
            if is_ok:
                st.session_state["quiz_score"] += 1

            # タイマー開始後のみログ送信
            if st.session_state["timer_started"]:
                mode_tag = st.session_state["exp2_mode_code"]
                append_log_to_github(
                    st.session_state["user_id"],
                    f"EXP2_QUIZ_{mode_tag}",
                    q["term_name"],
                    is_ok,
                    ans_time
                )
            st.rerun()
    else:
        user_ans_char = selected_opt[0]
        correct_char = q["correct_ans"].strip()
        if user_ans_char == correct_char:
            st.success(f"⭕ 正解です！（正解：{correct_char} ｜ 対象用語：{q['term_name']}）")
        else:
            st.error(f"❌ 不正解です（あなたの解答：{user_ans_char} ／ 正解：{correct_char} ｜ 対象用語：{q['term_name']}）")

        with st.expander("💡 初学者向け分かりやすい解説", expanded=True):
            st.write(q.get("explanation_beginner", "解説データなし"))
        with st.expander("🔬 理系・技術的詳細解説", expanded=True):
            st.write(q.get("explanation_advanced", "解説データなし"))

        if st.button("次の問題へ進む ➡", type="primary"):
            st.session_state["quiz_index"] += 1
            st.session_state["quiz_submitted"] = False
            st.session_state["quiz_start_time"] = time.time()
            st.rerun()