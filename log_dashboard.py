import io
import json
import base64
import urllib.request
import ssl
import urllib.error
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CTX = ssl.create_default_context()
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="FE-AI Tutor | 評価実験ログダッシュボード",
    page_icon="📊",
    layout="wide"
)

st.title("📊 FE-AI Tutor 評価実験ログダッシュボード（卒論チーム共有用）")
st.caption("GitHub リポジトリ（SakuSaku0705/de-ta-base）の experiment_logs.csv をリアルタイム集計します。")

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
            csv_text = base64.b64decode(data.get("content", "")).decode("utf-8")
            df = pd.read_csv(io.StringIO(csv_text))
            return df
    except urllib.error.HTTPError as e:
        if e.code == 404:
            st.warning("まだ experiment_logs.csv が作成されていません（実験ログが1件も記録されていません）。")
        else:
            st.error(f"GitHub API エラー: HTTP {e.code}")
        return pd.DataFrame()
    except Exception as e:
        st.error(f"データの読み込みに失敗しました: {e}")
        return pd.DataFrame()

col_top1, col_top2 = st.columns([1, 4])
with col_top1:
    if st.button("🔄 最新データに更新", type="primary", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

df = load_logs_from_github()

if df.empty:
    st.stop()

# データ整形
df["user_id"] = df["user_id"].astype(str)
df["duration_seconds"] = pd.to_numeric(df["duration_seconds"], errors="coerce").fillna(0)

# --- 全体KPI ---
quiz_df = df[df["action_type"].str.startswith("QUIZ", na=False)].copy()
quiz_df["is_correct_num"] = pd.to_numeric(quiz_df["is_correct"], errors="coerce")
term_df = df[df["action_type"] == "TERM_STUDY"].copy()

m1, m2, m3, m4 = st.columns(4)
m1.metric("総ログ件数", f"{len(df):,} 件")
m2.metric("参加被験者数（ユニークID）", f"{df['user_id'].nunique()} 名")
m3.metric("問題演習 総解答数", f"{len(quiz_df):,} 問")
avg_acc = (quiz_df["is_correct_num"].mean() * 100) if len(quiz_df) > 0 else 0.0
m4.metric("全体平均正答率", f"{avg_acc:.1f} %")

st.divider()

# --- タブ切り替え ---
tab1, tab2, tab3 = st.tabs(["👤 被験者別サマリー", "📚 用語別の正答率・閲覧時間", "📄 生ログ一覧 ＆ CSV出力"])

with tab1:
    st.subheader("👤 被験者ごとの学習進捗・成績一覧")
    users = sorted(df["user_id"].unique())
    summary_rows = []
    for uid in users:
        u_all = df[df["user_id"] == uid]
        u_quiz = quiz_df[quiz_df["user_id"] == uid]
        u_term = term_df[term_df["user_id"] == uid]

        # 実験条件の推定
        login_rows = u_all[u_all["action_type"] == "LOGIN"]
        cond = "-"
        if not login_rows.empty:
            detail_val = str(login_rows.iloc[-1]["detail"])
            if "proposed" in detail_val:
                cond = "提案型 (proposed)"
            elif "baseline" in detail_val:
                cond = "従来型 (baseline)"

        q_cnt = len(u_quiz)
        q_corr = int(u_quiz["is_correct_num"].sum()) if q_cnt > 0 else 0
        q_acc = round((q_corr / q_cnt) * 100, 1) if q_cnt > 0 else 0.0
        q_time = round(u_quiz["duration_seconds"].mean(), 1) if q_cnt > 0 else 0.0

        t_cnt = len(u_term)
        t_sec = round(u_term["duration_seconds"].sum(), 1)
        last_ts = u_all["timestamp"].max()

        summary_rows.append({
            "被験者ID": uid,
            "実験条件": cond,
            "演習解答数": q_cnt,
            "正解数": q_corr,
            "正答率 (%)": q_acc,
            "平均解答時間 (秒)": q_time,
            "用語閲覧回数": t_cnt,
            "用語学習合計 (秒)": t_sec,
            "最終アクセス": last_ts
        })

    summary_df = pd.DataFrame(summary_rows)
    st.dataframe(summary_df, use_container_width=True, hide_index=True)

with tab2:
    st.subheader("📚 用語ごとの問題正答率と学習閲覧時間")
    col_t1, col_t2 = st.columns(2)
    with col_t1:
        st.markdown("**問題演習：用語別 正答率 (%)**")
        if not quiz_df.empty:
            t_quiz_grp = quiz_df.groupby("term_name").agg(
                解答数=("is_correct_num", "count"),
                正解数=("is_correct_num", "sum"),
                正答率=("is_correct_num", lambda s: round(s.mean() * 100, 1)),
                平均解答秒=("duration_seconds", lambda s: round(s.mean(), 1))
            ).reset_index().rename(columns={"term_name": "用語名"})
            st.dataframe(t_quiz_grp, use_container_width=True, hide_index=True)
        else:
            st.info("問題演習データがまだありません。")

    with col_t2:
        st.markdown("**用語学習：用語別 閲覧回数・平均閲覧時間 (秒)**")
        if not term_df.empty:
            t_view_grp = term_df.groupby("term_name").agg(
                閲覧回数=("duration_seconds", "count"),
                合計閲覧秒=("duration_seconds", lambda s: round(s.sum(), 1)),
                平均閲覧秒=("duration_seconds", lambda s: round(s.mean(), 1))
            ).reset_index().rename(columns={"term_name": "用語名"})
            st.dataframe(t_view_grp, use_container_width=True, hide_index=True)
        else:
            st.info("用語学習の閲覧データがまだありません。")

with tab3:
    st.subheader("📄 全ログデータ一覧（絞り込み・ダウンロード）")
    f_col1, f_col2 = st.columns(2)
    with f_col1:
        sel_users = st.multiselect("被験者IDで絞り込み:", options=sorted(df["user_id"].unique()), default=[])
    with f_col2:
        sel_actions = st.multiselect("アクション種別で絞り込み:", options=sorted(df["action_type"].dropna().unique()), default=[])

    filtered = df.copy()
    if sel_users:
        filtered = filtered[filtered["user_id"].isin(sel_users)]
    if sel_actions:
        filtered = filtered[filtered["action_type"].isin(sel_actions)]

    st.dataframe(filtered.sort_values("timestamp", ascending=False), use_container_width=True, hide_index=True)

    csv_bytes = filtered.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        label="📥 表示中のログをCSVでダウンロード（Excel対応UTF-8）",
        data=csv_bytes,
        file_name="fe_ai_tutor_logs_export.csv",
        mime="text/csv",
        type="primary"
    )
