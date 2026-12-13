"""Vault Chat Memo: スマホ専用チャット風メモ＆Obsidianビューア。"""

from __future__ import annotations

import streamlit as st

from src.config import AppConfig, load_config, verify_password
from src.github_client import GitHubAPIError, GitHubMemoClient
from src.memo_formatter import (
    DEFAULT_QUICK_TAGS,
    build_issue_body,
    build_issue_title,
    extract_wikilinks,
    format_jst_timestamp,
    split_frontmatter,
)

st.set_page_config(
    page_title="Vault Chat Memo",
    page_icon="💬",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# モバイル画面で見やすいように余白とボタン幅を調整
st.markdown(
    """
    <style>
    .block-container {
        padding-top: 1.2rem;
        padding-bottom: 5rem;
        max-width: 720px;
    }
    .stButton > button {
        border-radius: 999px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=30, show_spinner=False)
def fetch_memo_issues(repo: str, _token: str) -> list[dict]:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.list_memo_issues(state="all", per_page=50, label="mobile-memo")


@st.cache_data(ttl=60, show_spinner=False)
def fetch_issue_comments(repo: str, issue_number: int, _token: str) -> list[dict]:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.list_issue_comments(issue_number=issue_number)


@st.cache_data(ttl=60, show_spinner=False)
def fetch_vault_files(repo: str, _token: str) -> list[dict[str, str]]:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.list_vault_markdown_files(prefix="vault/", branch="main")


@st.cache_data(ttl=60, show_spinner=False)
def fetch_note_content(repo: str, path: str, _token: str) -> str:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.get_file_content(path=path, branch="main")


def _clear_all_caches() -> None:
    fetch_memo_issues.clear()
    fetch_issue_comments.clear()
    fetch_vault_files.clear()
    fetch_note_content.clear()


def _render_auth_gate(config: AppConfig) -> None:
    """アクセス制御および必須設定チェックを行う。"""
    if not config.app_password and not config.local_dev_mode:
        st.error("セキュリティ保護のため、Streamlit Secrets に `APP_PASSWORD` を設定してください。")
        st.info(
            "クラウド公開時は第三者からの閲覧・書き込みを防ぐため、`APP_PASSWORD` の設定が必須です。\n\n"
            "ローカル開発時のみ `start_local.ps1`（`LOCAL_DEV_MODE=1`）でパスワード省略起動できます。"
        )
        st.stop()

    if config.app_password and not st.session_state.get("authenticated", False):
        st.title("🔒 Vault Chat Memo")
        st.caption("スマホ専用メモ＆Obsidianビューア")
        with st.form("login_form", clear_on_submit=False):
            pw = st.text_input("アクセスPIN / パスワード", type="password", placeholder="パスワードを入力")
            submitted = st.form_submit_button("ロック解除", use_container_width=True, type="primary")
        if submitted:
            if verify_password(pw, config.app_password):
                st.session_state["authenticated"] = True
                st.rerun()
            else:
                st.error("パスワードが正しくありません。")
        st.stop()

    if not config.github_token or not config.github_repo:
        missing = []
        if not config.github_token:
            missing.append("`GITHUB_TOKEN`")
        if not config.github_repo:
            missing.append("`GITHUB_REPO`")
        st.error(f"必要な設定が不足しています: {', '.join(missing)}")
        st.markdown(
            "Streamlit Cloud の **Settings → Secrets**（またはローカルの `.streamlit/secrets.toml`）に以下を設定してください：\n"
            "```toml\n"
            'GITHUB_TOKEN = "github_pat_..."\n'
            'GITHUB_REPO = "your-username/your-vault-repo"\n'
            'APP_PASSWORD = "任意のパスワード"\n'
            "```"
        )
        st.stop()


def _render_sidebar(config: AppConfig) -> None:
    with st.sidebar:
        st.subheader("⚙️ 接続ステータス")
        st.caption(f"リポジトリ: `{config.github_repo}`")
        st.caption(f"認証元: `{config.token_source}`")
        if config.local_dev_mode:
            st.info("ローカル開発モードで起動中")

        if st.button("🔄 最新データを再取得", use_container_width=True):
            _clear_all_caches()
            st.rerun()

        if config.app_password and st.session_state.get("authenticated", False):
            if st.button("🔒 ロック（ログアウト）", use_container_width=True):
                st.session_state["authenticated"] = False
                st.rerun()

        st.divider()
        st.markdown(
            """
            **💻 PCへの取り込み方法**
            1. この画面から音声入力やメモを送信（🟡 PC取込待ち）
            2. PC で Antigravity を開き「**スマホメモ取り込んで**」と送信
            3. 清書・`[[ウィキリンク]]` 付与されて PC の Obsidian へ保存され、こちらにも **✅ PC反映済** として戻ります
            """
        )


def _select_mode() -> str:
    options = ["💬 メモ送信", "📚 ノート閲覧"]
    if hasattr(st, "segmented_control"):
        selected = st.segmented_control(
            "モード切替",
            options,
            default=st.session_state.get("app_mode", options[0]),
            label_visibility="collapsed",
            key="mode_segmented",
        )
        if selected in options:
            st.session_state["app_mode"] = selected
        return st.session_state.get("app_mode", options[0])

    selected = st.radio(
        "モード切替",
        options,
        horizontal=True,
        label_visibility="collapsed",
        key="mode_radio",
    )
    st.session_state["app_mode"] = selected
    return selected


def _select_tags() -> list[str]:
    if hasattr(st, "pills"):
        selected = st.pills(
            "タグ（任意・複数選択可）",
            DEFAULT_QUICK_TAGS,
            selection_mode="multi",
            key="memo_quick_tags",
        )
        return list(selected) if selected else []

    return st.multiselect(
        "タグ（任意・複数選択可）",
        DEFAULT_QUICK_TAGS,
        key="memo_multi_tags",
    )


def _render_chat_mode(config: AppConfig) -> None:
    if "last_sent_msg" in st.session_state:
        st.success(st.session_state.pop("last_sent_msg"))

    selected_tags = _select_tags()

    try:
        issues = fetch_memo_issues(config.github_repo, config.github_token)
    except GitHubAPIError as exc:
        st.error(exc.message)
        issues = []

    col1, col2 = st.columns([2, 1])
    with col1:
        st.caption(f"受信箱の履歴（全 {len(issues)} 件）")
    with col2:
        show_all = st.toggle("全件表示", value=False, key="show_all_issues")

    visible_desc = issues if show_all else issues[:15]
    visible_chrono = list(reversed(visible_desc))

    if not visible_chrono:
        st.info("まだ送信されたメモはありません。下の入力欄から音声入力やメモを送ってみましょう！")
    else:
        recent_threshold = max(0, len(visible_chrono) - 5)
        for idx, issue in enumerate(visible_chrono):
            number = issue.get("number", 0)
            state = issue.get("state", "open")
            badge = "🟡 PC取込待ち" if state == "open" else "✅ PC反映済"
            created_str = format_jst_timestamp(str(issue.get("created_at", "")))
            title = str(issue.get("title", "(無題)"))
            body = str(issue.get("body") or "").strip()
            comments_count = int(issue.get("comments", 0) or 0)

            with st.chat_message("user"):
                st.caption(f"#{number} ・ {badge} ・ {created_str}")
                st.markdown(f"**{title}**")
                if body:
                    st.markdown(body)

            if state == "closed" and comments_count > 0:
                if idx >= recent_threshold:
                    try:
                        comments = fetch_issue_comments(config.github_repo, int(number), config.github_token)
                        if comments:
                            latest_comment = str(comments[-1].get("body", "")).strip()
                            with st.chat_message("assistant"):
                                st.caption(f"PC側 Antigravity 反映レポート (#{number})")
                                st.markdown(latest_comment)
                    except GitHubAPIError:
                        pass
                else:
                    report_key = f"load_report_{number}"
                    if st.session_state.get(report_key, False):
                        try:
                            comments = fetch_issue_comments(config.github_repo, int(number), config.github_token)
                            if comments:
                                with st.chat_message("assistant"):
                                    st.caption(f"PC側 Antigravity 反映レポート (#{number})")
                                    st.markdown(str(comments[-1].get("body", "")).strip())
                        except GitHubAPIError:
                            pass
                    else:
                        if st.button(f"✅ #{number} のPC反映レポートを見る", key=f"btn_report_{number}"):
                            st.session_state[report_key] = True
                            st.rerun()

    prompt = st.chat_input("音声入力やメモ・URLを送信...")
    if prompt is not None:
        try:
            title = build_issue_title(prompt, selected_tags)
            body = build_issue_body(prompt, selected_tags)
            client = GitHubMemoClient(token=config.github_token, repo=config.github_repo)
            created = client.create_memo_issue(title=title, body=body)
            fetch_memo_issues.clear()
            issue_num = created.get("number", "")
            st.session_state["last_sent_msg"] = f"メモ #{issue_num} を GitHub へ送信しました（PC で自動取込待ち）。"
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))
        except GitHubAPIError as exc:
            st.error(f"送信に失敗しました: {exc.message}")


def _build_stem_index(md_files: list[dict[str, str]]) -> dict[str, str]:
    """ノート名（拡張子なし）からパスを引く辞書を作成（10_ノート保管庫を優先）。"""
    index: dict[str, str] = {}
    prioritized = sorted(
        md_files,
        key=lambda f: (0 if f["folder"] == "10_ノート保管庫" else 1, f["rel_path"]),
    )
    for item in prioritized:
        stem = item["stem"]
        if stem not in index:
            index[stem] = item["path"]
    return index


def _render_vault_viewer(config: AppConfig) -> None:
    st.caption("PC の Obsidian Vault（GitHub ミラー）を安全に読み取り専用で閲覧できます。")

    try:
        md_files = fetch_vault_files(config.github_repo, config.github_token)
    except GitHubAPIError as exc:
        st.error(exc.message)
        return

    if not md_files:
        st.info("Vault 内に表示可能な Markdown ノートが見つかりませんでした。")
        return

    base_folders = ["すべて", "10_ノート保管庫", "2_殴り書き", "成果物", "0_テンプレート"]
    found_folders = sorted({f["folder"] for f in md_files})
    folder_options = base_folders + [fld for fld in found_folders if fld not in base_folders]

    col_f, col_q = st.columns([1, 1.5])
    with col_f:
        selected_folder = st.selectbox(
            "フォルダ",
            folder_options,
            key="note_folder_filter",
        )
    with col_q:
        search_query = st.text_input(
            "🔍 ノート検索",
            placeholder="銘柄・キーワード...",
            key="note_search_query",
        ).strip().lower()

    filtered = [
        f
        for f in md_files
        if (selected_folder == "すべて" or f["folder"] == selected_folder)
        and (not search_query or search_query in f["rel_path"].lower())
    ]

    if not filtered:
        st.warning("条件に一致するノートがありません。")
        return

    path_list = [f["path"] for f in filtered]
    label_map = {f["path"]: f["rel_path"] for f in filtered}

    default_index = 0
    desired_path = st.session_state.get("selected_note_path")
    if desired_path in path_list:
        default_index = path_list.index(desired_path)

    selected_path = st.selectbox(
        f"ノート選択（{len(filtered)} 件）",
        path_list,
        index=default_index,
        format_func=lambda p: label_map.get(p, p),
        key="note_selectbox",
    )
    st.session_state["selected_note_path"] = selected_path

    try:
        raw_content = fetch_note_content(config.github_repo, selected_path, config.github_token)
    except GitHubAPIError as exc:
        st.error(exc.message)
        return

    frontmatter, body = split_frontmatter(raw_content)

    st.divider()
    st.markdown(f"### 📄 `{label_map.get(selected_path, selected_path)}`")

    if frontmatter:
        with st.expander("📋 メタデータ (Frontmatter)", expanded=False):
            st.code(frontmatter, language="yaml")

    if body.strip():
        st.markdown(body)
    else:
        st.info("このノートはまだ中身が空（0バイトの種ノート）です。")

    wikilinks = extract_wikilinks(raw_content)
    if wikilinks:
        stem_index = _build_stem_index(md_files)
        resolved = [(name, stem_index[name]) for name in wikilinks if name in stem_index]
        unresolved = [name for name in wikilinks if name not in stem_index]

        st.divider()
        if resolved:
            st.markdown("**🔗 関連ノートへジャンプ (`[[ウィキリンク]]`)**")
            cols = st.columns(min(3, len(resolved)))
            for idx, (link_name, target_path) in enumerate(resolved):
                with cols[idx % len(cols)]:
                    if st.button(f"📄 {link_name}", key=f"jump_{selected_path}_{idx}", use_container_width=True):
                        st.session_state["note_folder_filter"] = "すべて"
                        st.session_state["note_search_query"] = ""
                        st.session_state["selected_note_path"] = target_path
                        st.rerun()
        if unresolved:
            st.caption("未作成のリンク: " + ", ".join(f"`[[{u}]]`" for u in unresolved))


def main() -> None:
    config = load_config()
    _render_auth_gate(config)
    _render_sidebar(config)

    st.title("💬 Vault Chat Memo")
    mode = _select_mode()

    if mode == "💬 メモ送信":
        _render_chat_mode(config)
    else:
        _render_vault_viewer(config)


if __name__ == "__main__":
    main()
