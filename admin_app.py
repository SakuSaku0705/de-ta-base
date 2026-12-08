"""
FE-AI Tutor: 管理者用コンテンツ可視化 ＆ 研究データ分析ダッシュボード
"""

import streamlit as st
import sqlite3
import pandas as pd
import os
import re
import io
import base64
import json
import requests

st.set_page_config(page_title="FE-AI Tutor 管理者ダッシュボード", layout="wide", page_icon="📊")

DB_FILE = "fe_study.db"
GITHUB_REPO = "SakuSaku0705/de-ta-base"
GITHUB_BRANCH = "main"
GITHUB_CSV_PATH = "experiment_logs.csv"

if not os.path.exists(DB_FILE):
    st.error("⚠️ データベース（fe_study.db）が見つかりません。")
    st.stop()

def get_conn():
    return sqlite3.connect(DB_FILE)

def get_github_token():
    token = None
    try:
        token = st.secrets.get("GITHUB_TOKEN") or st.secrets.get("github_token")
    except Exception:
        token = os.environ.get("GITHUB_TOKEN")
    return token

def fetch_github_experiment_logs_with_sha():
    """GitHubリポジトリから experiment_logs.csv の DataFrame と最新の sha を取得する"""
    token = get_github_token()
    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_CSV_PATH}?ref={GITHUB_BRANCH}"
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "FE-AI-Tutor-Admin"
    }
    if token:
        headers["Authorization"] = f"token {token}"

    res = requests.get(api_url, headers=headers, timeout=10)
    res.raise_for_status()
    payload = res.json()
    sha = payload.get("sha")
    csv_bytes = base64.b64decode(payload["content"])
    df = pd.read_csv(io.BytesIO(csv_bytes))
    return df, sha

def update_github_experiment_logs(df_updated, sha, commit_message):
    """更新後の DataFrame を CSV 化して GitHub 上の experiment_logs.csv にコミットする"""
    token = get_github_token()
    if not token:
        raise RuntimeError("GitHubへの書き込みには GITHUB_TOKEN が必要です（.streamlit/secrets.toml に設定してください）。")

    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_CSV_PATH}"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "FE-AI-Tutor-Admin"
    }
    csv_str = df_updated.to_csv(index=False)
    b64_content = base64.b64encode(csv_str.encode("utf-8")).decode("utf-8")

    body = {
        "message": commit_message,
        "content": b64_content,
        "sha": sha,
        "branch": GITHUB_BRANCH
    }
    res = requests.put(api_url, headers=headers, json=body, timeout=15)
    res.raise_for_status()
    return res.json()

conn = get_conn()

st.title("📊 FE-AI Tutor 管理者ダッシュボード")
st.caption("データベース登録コンテンツ（用語・問題・図解）の網羅性可視化 ＆ GitHub実験ログ管理")

# =========================================================
# 1. 全体サマリー指標（DBコンテンツ）
# =========================================================
col1, col2, col3, col4 = st.columns(4)

try:
    total_terms = pd.read_sql("SELECT COUNT(*) FROM terms", conn).iloc[0, 0]
except Exception:
    total_terms = 0

try:
    total_q1 = pd.read_sql("SELECT COUNT(*) FROM terms_master WHERE question_text IS NOT NULL AND TRIM(question_text) != ''", conn).iloc[0, 0]
    total_q2 = pd.read_sql("SELECT COUNT(*) FROM terms_master WHERE q2_question_text IS NOT NULL AND TRIM(q2_question_text) != ''", conn).iloc[0, 0]
except Exception:
    total_q1, total_q2 = 0, 0

col1.metric("DB登録 総用語数", f"{total_terms:,} 用語")
col2.metric("Q1問題（基本）登録数", f"{total_q1:,} 問")
col3.metric("Q2問題（応用）登録数", f"{total_q2:,} 問")
col4.metric("合計問題数（Q1+Q2）", f"{(total_q1 + total_q2):,} 問")

st.markdown("---")

# GitHub CSV を事前に1回取得（タブ2とタブ3で共有）
df_gh = pd.DataFrame()
gh_sha = None
gh_error = None
try:
    df_gh, gh_sha = fetch_github_experiment_logs_with_sha()
except Exception as e:
    gh_error = str(e)

tab_db, tab_timeline, tab_manage = st.tabs([
    "📚 DB登録コンテンツ可視化（用語・問題数）",
    "🕒 時系列アクションログ（GitHub CSV）",
    "🗑️ テストデータ管理（GitHub CSV削除）"
])

# =========================================================
# TAB 1: DB登録コンテンツの可視化（そのまま維持）
# =========================================================
with tab_db:
    st.subheader("📚 分野別 登録用語数・問題数・解説完備状況")
    st.caption("卒論（第4章）に記載する正確なデータ件数と、各分野のコンテンツ充実度を確認できます。")

    try:
        df_terms = pd.read_sql("SELECT term_name, sub_category, official_def, exam_point_text, metaphor_def, practical_ex, image_path FROM terms", conn)
        df_master = pd.read_sql("SELECT term_name, question_text, q2_question_text FROM terms_master", conn)

        df_merged = pd.merge(df_terms, df_master, on="term_name", how="left")

        def is_valid(series):
            return series.notna() & (~series.astype(str).str.strip().isin(["", "None", "nan"]))

        df_merged["公式定義あり"] = is_valid(df_merged["official_def"]).astype(int)
        df_merged["試験対策あり"] = is_valid(df_merged["exam_point_text"]).astype(int)
        df_merged["日常比喩あり"] = is_valid(df_merged["metaphor_def"]).astype(int)
        df_merged["実社会例あり"] = is_valid(df_merged["practical_ex"]).astype(int)
        df_merged["図解パスあり"] = is_valid(df_merged["image_path"]).astype(int)
        df_merged["Q1問題あり"] = is_valid(df_merged["question_text"]).astype(int)
        df_merged["Q2問題あり"] = is_valid(df_merged["q2_question_text"]).astype(int)

        summary_by_cat = df_merged.groupby("sub_category", as_index=False).agg(
            登録用語数=("term_name", "count"),
            公式定義=("公式定義あり", "sum"),
            試験対策=("試験対策あり", "sum"),
            日常比喩=("日常比喩あり", "sum"),
            実社会例=("実社会例あり", "sum"),
            図解数=("図解パスあり", "sum"),
            Q1問題数=("Q1問題あり", "sum"),
            Q2問題数=("Q2問題あり", "sum")
        )

        def extract_num(cat_str):
            m = re.match(r"^(\d+)", str(cat_str))
            return int(m.group(1)) if m else 999

        summary_by_cat["sort_key"] = summary_by_cat["sub_category"].apply(extract_num)
        summary_by_cat = summary_by_cat.sort_values("sort_key").drop(columns=["sort_key"])
        summary_by_cat.rename(columns={"sub_category": "分野名"}, inplace=True)

        st.dataframe(summary_by_cat, use_container_width=True, hide_index=True)

        st.markdown("##### 📊 分野別の登録用語数 ＆ 問題数分布")
        chart_df = summary_by_cat.set_index("分野名")[["登録用語数", "Q1問題数", "Q2問題数"]]
        st.bar_chart(chart_df)

        st.markdown("##### 🔍 用語・問題データのプレビュー検索")
        kw = st.text_input("DB内の用語を検索して登録内容を確認:", placeholder="例: ファイアウォール, 正規化...")
        if kw.strip():
            filtered = df_merged[df_merged["term_name"].str.contains(kw.strip(), na=False)]
            st.dataframe(filtered[["term_name", "sub_category", "official_def", "question_text", "q2_question_text"]], use_container_width=True)

    except Exception as e:
        st.error(f"DB可視化エラー: {e}")

# =========================================================
# TAB 2: 時系列アクションログ（GitHub experiment_logs.csv）
# =========================================================
with tab_timeline:
    col_h1, col_h2 = st.columns([4, 1])
    with col_h1:
        st.subheader("🕒 時系列アクションログ（GitHub: experiment_logs.csv）")
        st.caption(f"取得元: `https://github.com/{GITHUB_REPO}/blob/{GITHUB_BRANCH}/{GITHUB_CSV_PATH}`")
    with col_h2:
        if st.button("🔄 最新ログを再取得", use_container_width=True):
            st.rerun()

    if gh_error:
        st.error(f"GitHubからのログ取得エラー: {gh_error}")
    elif df_gh.empty:
        st.info("experiment_logs.csv にまだログデータがありません。")
    else:
        f_col1, f_col2 = st.columns(2)
        filtered_gh = df_gh.copy()

        if "user_id" in filtered_gh.columns:
            users = ["すべて"] + sorted(filtered_gh["user_id"].dropna().astype(str).unique().tolist())
            sel_user = f_col1.selectbox("被験者IDで絞り込み:", users, key="filter_user_timeline")
            if sel_user != "すべて":
                filtered_gh = filtered_gh[filtered_gh["user_id"].astype(str) == sel_user]

        if "action_type" in filtered_gh.columns:
            actions = ["すべて"] + sorted(filtered_gh["action_type"].dropna().astype(str).unique().tolist())
            sel_act = f_col2.selectbox("アクション種別で絞り込み:", actions, key="filter_act_timeline")
            if sel_act != "すべて":
                filtered_gh = filtered_gh[filtered_gh["action_type"].astype(str) == sel_act]

        if "timestamp" in filtered_gh.columns:
            filtered_gh = filtered_gh.sort_values("timestamp", ascending=False)

        st.write(f"表示件数: **{len(filtered_gh):,} 件**（全 {len(df_gh):,} 件中）")
        st.dataframe(filtered_gh, use_container_width=True, hide_index=True)

        csv_download = filtered_gh.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 表示中のログをCSVで保存（バックアップ用）",
            data=csv_download,
            file_name="experiment_logs_backup.csv",
            mime="text/csv"
        )

# =========================================================
# TAB 3: データ管理・削除（GitHub experiment_logs.csv 連携）
# =========================================================
with tab_manage:
    st.subheader("🗑️ GitHub実験ログ（experiment_logs.csv）のテストデータ削除")
    st.caption(f"対象ファイル: `https://github.com/{GITHUB_REPO}/blob/{GITHUB_BRANCH}/{GITHUB_CSV_PATH}`")

    if gh_error:
        st.error(f"GitHubからのログ取得エラー: {gh_error}")
    elif df_gh.empty or "user_id" not in df_gh.columns:
        st.info("削除可能なログデータ（user_id）が experiment_logs.csv にありません。")
    else:
        gh_id_list = sorted(df_gh["user_id"].dropna().astype(str).unique().tolist())
        if not gh_id_list:
            st.info("削除可能な被験者IDがありません。")
        else:
            del_target = st.selectbox("削除する被験者IDを選択（GitHub CSV内）:", gh_id_list, key="del_target_gh")
            target_rows = df_gh[df_gh["user_id"].astype(str) == del_target]
            st.warning(f"被験者ID **`{del_target}`** のログは現在 **{len(target_rows)} 件** 登録されています。削除すると GitHub 上の `experiment_logs.csv` から直接削除されます。")

            with st.expander(f"削除対象（{del_target}）のログプレビューを見る"):
                st.dataframe(target_rows, use_container_width=True, hide_index=True)

            confirm_del = st.checkbox(f"本当に `{del_target}` の全ログ（{len(target_rows)}件）を GitHub CSV から削除する", key="confirm_del_gh")

            if st.button("🗑️ この被験者IDのテストデータをGitHub CSVから削除", type="primary", disabled=not confirm_del):
                try:
                    # 最新の sha を再取得して競合を防止
                    latest_df, latest_sha = fetch_github_experiment_logs_with_sha()
                    df_remaining = latest_df[latest_df["user_id"].astype(str) != del_target].copy()
                    deleted_count = len(latest_df) - len(df_remaining)

                    update_github_experiment_logs(
                        df_remaining,
                        latest_sha,
                        f"Delete test logs for user_id={del_target} ({deleted_count} rows) via admin_app"
                    )

                    # 念のためローカルSQLite側にも同IDがあれば同時に掃除
                    try:
                        cur = conn.cursor()
                        cur.execute("DELETE FROM term_logs WHERE user_id = ?", (del_target,))
                        cur.execute("DELETE FROM quiz_logs WHERE user_id = ?", (del_target,))
                        conn.commit()
                    except Exception:
                        pass

                    st.success(f"✅ 被験者ID `{del_target}` のログ（{deleted_count} 件）を GitHub の `experiment_logs.csv` から削除しました！")
                    st.rerun()
                except Exception as e:
                    st.error(f"GitHub CSV の更新に失敗しました: {e}")
                    st.info("※ `.streamlit/secrets.toml` に有効な `GITHUB_TOKEN`（repo書き込み権限）が設定されているか確認してください。")

conn.close()
