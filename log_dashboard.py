import io
import ssl
import json
import base64
import urllib.request
import urllib.error
import pandas as pd
import streamlit as st

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CTX = ssl.create_default_context()

st.set_page_config(
    page_title="FE-AI Tutor | 評価実験ログダッシュボード",
    page_icon="📊",
    layout="wide"
)

# --- 管理者ログイン認証（パスワード: admin） ---
if "dashboard_auth" not in st.session_state:
    st.session_state["dashboard_auth"] = False

if not st.session_state["dashboard_auth"]:
    st.title("🔐 管理者ログイン（評価実験ログダッシュボード）")
    st.caption("卒論チーム共有用：閲覧するには管理者パスワードを入力してください。")
    col_login, _ = st.columns([1, 2])
    with col_login:
        with st.form("login_form"):
            pw = st.text_input("管理者パスワード:", type="password", placeholder="パスワードを入力")
            submitted = st.form_submit_button("ログイン", type="primary", use_container_width=True)
            if submitted:
                if pw == "admin":
                    st.session_state["dashboard_auth"] = True
                    st.rerun()
                else:
                    st.error("パスワードが正しくありません。")
    st.stop()

# --- サイドバー（管理者メニュー） ---
st.sidebar.markdown("### 🛠️ 管理者メニュー")
if st.sidebar.button("🔄 データを最新に更新", type="primary", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

exp_filter = st.sidebar.radio(
    "表示する実験データ",
    ["すべて表示", "第2回追加実験のみ（EXP2）", "第1回評価実験のみ"],
    index=1
)

exclude_test = st.sidebar.checkbox("テスト用ID（test系）を除外して集計", value=True)

st.sidebar.divider()
if st.sidebar.button("ログアウト", use_container_width=True):
    st.session_state["dashboard_auth"] = False
    st.rerun()

st.title("📊 FE-AI Tutor 評価実験ログダッシュボード（卒論チーム共有用）")
st.caption("GitHub リポジトリ（SakuSaku0705/de-ta-base）の experiment_logs.csv を最新順でリアルタイム集計します。")

def load_logs_from_github():
    token = st.secrets.get("GITHUB_TOKEN")
    repo = st.secrets.get("GITHUB_REPO", "SakuSaku0705/de-ta-base")
    file_path = st.secrets.get("LOG_FILE_PATH", "experiment_logs.csv")

    if not token:
        st.error("Streamlit Secrets に GITHUB_TOKEN が設定されていません。")
        return pd.DataFrame()

    api_url = f"https://api.github.com/repos/{repo}/contents/{file_path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "FE-AI-Tutor-Dashboard"
    }

    try:
        req = urllib.request.Request(api_url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=10, context=SSL_CTX) as res:
            data = json.loads(res.read().decode("utf-8"))
            raw_b64 = data.get("content", "")
            if raw_b64:
                csv_text = base64.b64decode(raw_b64).decode("utf-8")
            else:
                blob_sha = data.get("sha")
                blob_url = f"https://api.github.com/repos/{repo}/git/blobs/{blob_sha}"
                blob_req = urllib.request.Request(blob_url, headers=headers, method="GET")
                with urllib.request.urlopen(blob_req, timeout=10, context=SSL_CTX) as bres:
                    bdata = json.loads(bres.read().decode("utf-8"))
                    csv_text = base64.b64decode(bdata.get("content", "")).decode("utf-8")
            # 列数が異なる行が混在していても安全に読み込む
            df = pd.read_csv(io.StringIO(csv_text), on_bad_lines="warn")
            return df
    except urllib.error.HTTPError as e:
        if e.code == 404:
            st.warning("まだ experiment_logs.csv が作成されていません。")
        else:
            st.error(f"GitHub API エラー: HTTP {e.code}")
        return pd.DataFrame()
    except Exception as e:
        st.error(f"データの読み込みに失敗しました: {e}")
        return pd.DataFrame()

df = load_logs_from_github()

if df.empty:
    st.stop()

# データ整形（元の行番号を保持して最新順ソートに使う）
df = df.reset_index().rename(columns={"index": "row_order"})
df["user_id"] = df["user_id"].astype(str)
df["action_type"] = df["action_type"].astype(str)

# duration_seconds / duration_sec のどちらの列名でも統一的に扱う
if "duration_seconds" not in df.columns and "duration_sec" in df.columns:
    df["duration_seconds"] = df["duration_sec"]
elif "duration_seconds" in df.columns and "duration_sec" in df.columns:
    df["duration_seconds"] = df["duration_seconds"].fillna(df["duration_sec"])
df["duration_seconds"] = pd.to_numeric(df.get("duration_seconds", 0), errors="coerce").fillna(0)

if "detail" not in df.columns:
    df["detail"] = ""

if exclude_test:
    df = df[~df["user_id"].str.lower().str.startswith("test")].copy()

# 実験回フィルタ適用
if exp_filter == "第2回追加実験のみ（EXP2）":
    df = df[df["action_type"].str.startswith("EXP2_", na=False)].copy()
elif exp_filter == "第1回評価実験のみ":
    df = df[~df["action_type"].str.startswith("EXP2_", na=False)].copy()

if df.empty:
    st.info("選択された条件に一致するログデータがまだありません。")
    st.stop()

# --- 全体KPI（第1回・第2回の両方のアクション名に対応） ---
quiz_mask = df["action_type"].str.startswith("QUIZ", na=False) | df["action_type"].str.startswith("EXP2_QUIZ", na=False)
term_mask = (df["action_type"] == "TERM_STUDY") | df["action_type"].str.startswith("EXP2_TERM", na=False)

quiz_df = df[quiz_mask].copy()
quiz_df["is_correct_num"] = pd.to_numeric(quiz_df["is_correct"], errors="coerce")
term_df = df[term_mask].copy()

m1, m2, m3, m4 = st.columns(4)
m1.metric("総ログ件数", f"{len(df):,} 件")
m2.metric("参加被験者数（ユニークID）", f"{df['user_id'].nunique()} 名")
m3.metric("問題演習 総解答数", f"{len(quiz_df):,} 問")
avg_acc = (quiz_df["is_correct_num"].mean() * 100) if len(quiz_df) > 0 else 0.0
m4.metric("全体平均正答率", f"{avg_acc:.1f} %")

st.divider()

# --- タブ切り替え ---
tab_logs, tab_users, tab_terms = st.tabs([
    "📄 全ログデータ一覧（最新が1行目・絞り込み・CSV出力）",
    "👤 被験者別サマリー（最新順）",
    "📚 用語別の閲覧時間"
])

with tab_logs:
    st.subheader("📄 全ログデータ一覧（最新が1行目・絞り込み・CSV出力）")
    f_col1, f_col2 = st.columns(2)
    with f_col1:
        sel_users = st.multiselect("被験者IDで絞り込み:", options=sorted(df["user_id"].unique()), default=[])
    with f_col2:
        sel_actions = st.multiselect("アクション種別で絞り込み:", options=sorted(df["action_type"].dropna().unique()), default=[])

    filtered = df.sort_values(by=["timestamp", "row_order"], ascending=[False, False]).copy()
    if sel_users:
        filtered = filtered[filtered["user_id"].isin(sel_users)]
    if sel_actions:
        filtered = filtered[filtered["action_type"].isin(sel_actions)]

    display_df = filtered.drop(columns=["row_order"])
    st.dataframe(display_df, use_container_width=True, hide_index=True)

    csv_bytes = display_df.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        label="📥 表示中のログをCSVでダウンロード（最新順・Excel対応UTF-8）",
        data=csv_bytes,
        file_name="fe_ai_tutor_logs_export.csv",
        mime="text/csv",
        type="primary"
    )

with tab_users:
    st.subheader("👤 被験者ごとの学習進捗・成績一覧（最終アクセスが新しい順）")
    users = df["user_id"].unique()
    summary_rows = []
    for uid in users:
        u_all = df[df["user_id"] == uid]
        u_quiz = quiz_df[quiz_df["user_id"] == uid]
        u_term = term_df[term_df["user_id"] == uid]

        # 実験条件の判定（第1回・第2回両対応）
        cond = "-"
        exp2_logins = u_all[u_all["action_type"].str.startswith("EXP2_LOGIN_")]
        login_rows = u_all[u_all["action_type"] == "LOGIN"]
        if not exp2_logins.empty:
            act = str(exp2_logins.iloc[-1]["action_type"])
            if act.endswith("_A"):
                cond = "第2回: A（図解のみ）"
            elif act.endswith("_B"):
                cond = "第2回: B（試験対策のみ）"
            elif act.endswith("_C"):
                cond = "第2回: C（両方）"
        elif not login_rows.empty:
            detail_val = str(login_rows.iloc[-1].get("detail", ""))
            if "proposed" in detail_val:
                cond = "第1回: 提案型 (proposed)"
            elif "baseline" in detail_val:
                cond = "第1回: 従来型 (baseline)"

        q_cnt = len(u_quiz)
        q_corr = int(u_quiz["is_correct_num"].sum()) if q_cnt > 0 else 0
        q_acc = round((q_corr / q_cnt) * 100, 1) if q_cnt > 0 else 0.0
        q_time = round(u_quiz["duration_seconds"].mean(), 1) if q_cnt > 0 else 0.0

        t_cnt = len(u_term)
        t_sec = round(u_term["duration_seconds"].sum(), 1)
        last_ts = str(u_all["timestamp"].max())
        last_row = int(u_all["row_order"].max())

        summary_rows.append({
            "被験者ID": uid,
            "実験条件": cond,
            "最終アクセス日時": last_ts,
            "演習解答数": q_cnt,
            "正解数": q_corr,
            "正答率 (%)": q_acc,
            "平均解答時間 (秒)": q_time,
            "用語閲覧回数": t_cnt,
            "用語学習合計 (秒)": t_sec,
            "_last_row": last_row
        })

    summary_df = pd.DataFrame(summary_rows)
    summary_df = summary_df.sort_values(by=["最終アクセス日時", "_last_row"], ascending=[False, False]).drop(columns=["_last_row"])
    st.dataframe(summary_df, use_container_width=True, hide_index=True)

with tab_terms:
    st.subheader("📚 用語学習：用語別 閲覧回数・平均閲覧時間 (秒)")
    if not term_df.empty:
        t_view_grp = term_df.groupby("term_name").agg(
            閲覧回数=("duration_seconds", "count"),
            合計閲覧秒=("duration_seconds", lambda s: round(s.sum(), 1)),
            平均閲覧秒=("duration_seconds", lambda s: round(s.mean(), 1))
        ).reset_index().rename(columns={"term_name": "用語名"}).sort_values(by="合計閲覧秒", ascending=False)
        st.dataframe(t_view_grp, use_container_width=True, hide_index=True)
    else:
        st.info("用語学習の閲覧データがまだありません。")