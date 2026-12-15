"""Vault Chat Memo: スマホ専用チャット風メモ＆Obsidianビューア。"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from src.config import AppConfig, load_config, verify_password
from src.github_client import GitHubAPIError, GitHubMemoClient
from src.image_utils import ALLOWED_IMAGE_EXTENSIONS, build_upload_image_path, prepare_image_for_upload
from src.memo_formatter import (
    DEFAULT_QUICK_TAGS,
    MOBILE_UPLOADS_BRANCH,
    build_issue_body,
    build_issue_title,
    count_pending_issues,
    extract_attached_images,
    extract_display_memo,
    extract_embedded_images,
    extract_wikilinks,
    format_jst_timestamp,
    is_canceled_issue,
    merge_issues,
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


@st.cache_data(ttl=30, show_spinner=False)
def fetch_open_memo_issues(repo: str, _token: str) -> list[dict]:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.list_memo_issues(state="open", per_page=100, label="mobile-memo")


@st.cache_data(ttl=60, show_spinner=False)
def fetch_issue_comments(repo: str, issue_number: int, _token: str) -> list[dict]:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.list_issue_comments(issue_number=issue_number)


@st.cache_data(ttl=60, show_spinner=False)
def fetch_vault_files(repo: str, _token: str) -> list[dict[str, str]]:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.list_vault_markdown_files(prefix="vault/", branch="main")


@st.cache_data(ttl=120, show_spinner=False)
def fetch_vault_image_index(repo: str, _token: str) -> dict[str, str]:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.list_vault_image_files(prefix="vault/", branch="main")


@st.cache_data(ttl=60, show_spinner=False)
def fetch_note_content(repo: str, path: str, _token: str) -> str:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.get_file_content(path=path, branch="main")


@st.cache_data(ttl=120, show_spinner=False)
def fetch_binary_file(repo: str, path: str, branch: str, _token: str) -> bytes:
    client = GitHubMemoClient(token=_token, repo=repo)
    return client.get_file_bytes(path=path, branch=branch)


def _clear_all_caches() -> None:
    fetch_memo_issues.clear()
    fetch_open_memo_issues.clear()
    fetch_issue_comments.clear()
    fetch_vault_files.clear()
    fetch_vault_image_index.clear()
    fetch_note_content.clear()
    fetch_binary_file.clear()


def _load_merged_issues(config: AppConfig) -> tuple[list[dict], str | None]:
    """サーバー側の全件・未取込一覧と直前送信メモを統合して返す。"""
    try:
        all_issues = fetch_memo_issues(config.github_repo, config.github_token)
        open_issues = fetch_open_memo_issues(config.github_repo, config.github_token)
    except GitHubAPIError as exc:
        optimistic = list(st.session_state.get("optimistic_issues", []))
        return merge_issues([], None, optimistic), exc.message

    server_numbers = {
        int(item["number"])
        for item in (all_issues + open_issues)
        if item.get("number") is not None
    }
    optimistic = list(st.session_state.get("optimistic_issues", []))
    remaining_optimistic = [
        item
        for item in optimistic
        if item.get("number") is not None and int(item["number"]) not in server_numbers
    ]
    st.session_state["optimistic_issues"] = remaining_optimistic

    return merge_issues(all_issues, open_issues, remaining_optimistic), None


def _get_pending_issues(issues: list[dict]) -> list[dict]:
    """PC未取込（state='open'）のメモを新しい順のまま抽出する。"""
    return [item for item in issues if item.get("state") == "open"]


def _format_pending_preview(issue: dict, max_len: int = 36) -> str:
    """未取込メモの1行プレビュー文字列を生成する。"""
    title = str(issue.get("title") or "").strip()
    body = str(issue.get("body") or "").strip()
    has_images = bool(extract_attached_images(body))
    raw_text = extract_display_memo(
        body,
        fallback_title=title,
        has_images=has_images,
    )
    single_line = " ".join(raw_text.split())
    if not single_line:
        preview = "📷 写真メモ" if has_images else "(無題)"
    else:
        preview = single_line

    if max_len > 1 and len(preview) > max_len:
        return preview[: max_len - 1] + "…"
    return preview


def _render_pending_bottom_bar(pending_issues: list[dict]) -> None:
    """未取込メモがあるときのみ画面下部へ固定バーを表示する。"""
    pending_count = len(pending_issues)
    if pending_count <= 0:
        return

    target = st.bottom if hasattr(st, "bottom") else st
    with target:
        with st.container(
            border=True,
            horizontal=True,
            vertical_alignment="center",
            horizontal_alignment="distribute",
            gap="xsmall",
            wrap=False,
            key="pending_sticky_bar",
        ):
            st.badge(
                f"PC未取込 {pending_count}件",
                icon=":material/schedule:",
                color="orange",
            )
            with st.container(
                horizontal=True,
                vertical_alignment="center",
                gap="xsmall",
                width="content",
                wrap=False,
            ):
                with st.popover("一覧", icon=":material/list:", key="pending_list_popover"):
                    st.markdown(f"**PC未取込のメモ（{pending_count} 件）**")
                    st.caption("PC で Antigravity に「スマホメモ取り込んで」と送ると取り込まれます。")
                    for item in pending_issues[:10]:
                        num = item.get("number", 0)
                        created_str = format_jst_timestamp(str(item.get("created_at", "")))
                        preview = _format_pending_preview(item)
                        ts_part = f"（{created_str}）" if created_str else ""
                        st.markdown(f"- **#{num}**{ts_part} {preview}")
                    if pending_count > 10:
                        st.caption(f"ほか {pending_count - 10} 件の未取込メモがあります。")

                if st.button(
                    "",
                    icon=":material/refresh:",
                    key="bottom_refresh_btn",
                    help="未取込メモの状況を最新化",
                ):
                    st.session_state.pop("optimistic_issues", None)
                    _clear_all_caches()
                    st.rerun()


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
            submitted = st.form_submit_button("ロック解除", width="stretch", type="primary")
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

        if st.button("🔄 最新データを再取得", width="stretch"):
            st.session_state.pop("optimistic_issues", None)
            _clear_all_caches()
            st.rerun()

        st.toggle("🚫 取り消し済みメモも表示", value=False, key="show_canceled_issues")

        if config.app_password and st.session_state.get("authenticated", False):
            if st.button("🔒 ロック（ログアウト）", width="stretch"):
                st.session_state["authenticated"] = False
                st.rerun()

        st.divider()
        st.markdown(
            """
            **💻 PCへの取り込み方法**
            1. この画面から音声入力・メモ・写真を送信（🟡 PC取込待ち）
            2. PC で Antigravity を開き「**スマホメモ取り込んで**」と送信
            3. メモ送信日のデイリーノート（`2_殴り書き/YYYY-MM-DD.md`）の「適当メモ」「今日のToDo・予定」に整理され、写真も添付されます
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


def _render_attached_images(config: AppConfig, body: str) -> None:
    attached = extract_attached_images(body)
    for img_path, img_branch in attached:
        try:
            img_bytes = fetch_binary_file(config.github_repo, img_path, img_branch, config.github_token)
            st.image(img_bytes, width=320, alt=f"メモ添付画像: {Path(img_path).name}")
        except GitHubAPIError:
            st.caption(f"📷 添付画像: `{img_path}`（取得不可）")


def _render_chat_mode(
    config: AppConfig,
    issues: list[dict],
    load_error: str | None = None,
) -> None:
    if "last_sent_msg" in st.session_state:
        st.success(st.session_state.pop("last_sent_msg"))

    selected_tags = _select_tags()

    if load_error:
        st.error(load_error)

    show_canceled = bool(st.session_state.get("show_canceled_issues", False))
    canceled_count = sum(1 for item in issues if is_canceled_issue(item))
    filtered_issues = issues if show_canceled else [item for item in issues if not is_canceled_issue(item)]

    col1, col2 = st.columns([2, 1])
    with col1:
        hidden_note = f"（取り消し済 {canceled_count} 件非表示）" if canceled_count > 0 and not show_canceled else ""
        st.caption(f"受信箱の履歴（{len(filtered_issues)} 件）{hidden_note}")
    with col2:
        show_all = st.toggle("全件表示", value=False, key="show_all_issues")

    visible_desc = filtered_issues if show_all else filtered_issues[:15]
    visible_chrono = list(reversed(visible_desc))

    if not visible_chrono:
        st.info("まだ送信されたメモはありません。下の入力欄からメモや写真を送ってみましょう！")
    else:
        recent_threshold = max(0, len(visible_chrono) - 5)
        for idx, issue in enumerate(visible_chrono):
            number = issue.get("number", 0)
            state = issue.get("state", "open")
            canceled = is_canceled_issue(issue)
            if state == "open":
                badge = "🟡 PC取込待ち"
            elif canceled:
                badge = "🚫 取り消し済"
            else:
                badge = "✅ PC反映済"
            created_str = format_jst_timestamp(str(issue.get("created_at", "")))
            title = str(issue.get("title", "(無題)"))
            body = str(issue.get("body") or "").strip()
            comments_count = int(issue.get("comments", 0) or 0)

            has_visible_images = (not canceled) and bool(extract_attached_images(body))
            display_text = extract_display_memo(
                body,
                fallback_title=title,
                has_images=has_visible_images,
            )

            with st.chat_message("user"):
                st.caption(f"#{number} ・ {badge} ・ {created_str}")
                if display_text:
                    st.markdown(display_text)
                if not canceled:
                    _render_attached_images(config, body)

                if state == "open":
                    confirm_key = f"confirm_cancel_{number}"
                    if st.session_state.get(confirm_key, False):
                        st.warning("このメモの送信を取り消しますか？（PCへは取り込まれず、添付写真も削除されます）")
                        c_yes, c_no = st.columns(2)
                        with c_yes:
                            if st.button("✅ 取り消す", key=f"btn_confirm_cancel_{number}", type="primary", width="stretch"):
                                try:
                                    client = GitHubMemoClient(token=config.github_token, repo=config.github_repo)
                                    client.cancel_memo_issue(int(number))
                                    for img_path, img_branch in extract_attached_images(body):
                                        if img_branch == MOBILE_UPLOADS_BRANCH:
                                            try:
                                                client.delete_file(
                                                    path=img_path,
                                                    message=f"cancel: remove {img_path}",
                                                    branch=img_branch,
                                                )
                                            except GitHubAPIError:
                                                pass
                                    st.session_state.pop(confirm_key, None)
                                    st.session_state["optimistic_issues"] = [
                                        item
                                        for item in st.session_state.get("optimistic_issues", [])
                                        if int(item.get("number") or 0) != int(number)
                                    ]
                                    _clear_all_caches()
                                    st.session_state["last_sent_msg"] = f"メモ #{number} の送信を取り消しました。"
                                    st.rerun()
                                except GitHubAPIError as exc:
                                    st.error(f"取り消しに失敗しました: {exc.message}")
                        with c_no:
                            if st.button("やめる", key=f"btn_abort_cancel_{number}", width="stretch"):
                                st.session_state.pop(confirm_key, None)
                                st.rerun()
                    else:
                        if st.button("🗑️ 送信を取り消す", key=f"btn_cancel_{number}"):
                            st.session_state[confirm_key] = True
                            st.rerun()
                elif canceled:
                    if st.button("↩️ 取り込み待ちに戻す", key=f"btn_reopen_{number}"):
                        try:
                            client = GitHubMemoClient(token=config.github_token, repo=config.github_repo)
                            client.reopen_memo_issue(int(number))
                            _clear_all_caches()
                            st.session_state["last_sent_msg"] = f"メモ #{number} を取り込み待ちに戻しました。"
                            st.rerun()
                        except GitHubAPIError as exc:
                            st.error(f"復元に失敗しました: {exc.message}")

            if state == "closed" and not canceled and comments_count > 0:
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

    prompt = st.chat_input(
        "音声入力・メモ・URL・写真を送信...",
        key="memo_chat_input",
        accept_file="multiple",
        file_type=list(ALLOWED_IMAGE_EXTENSIONS),
    )
    if prompt is not None:
        raw_text = prompt if isinstance(prompt, str) else str(getattr(prompt, "text", "") or "")
        raw_files = [] if isinstance(prompt, str) else list(getattr(prompt, "files", []) or [])

        try:
            client = GitHubMemoClient(token=config.github_token, repo=config.github_repo)
            uploaded_paths: list[str] = []
            for uploaded in raw_files:
                prepared_bytes, ext = prepare_image_for_upload(uploaded.getvalue(), uploaded.name)
                upload_path = build_upload_image_path(ext)
                client.upload_binary_file(
                    path=upload_path,
                    content_bytes=prepared_bytes,
                    message=f"upload: {upload_path}",
                    branch=MOBILE_UPLOADS_BRANCH,
                )
                uploaded_paths.append(upload_path)

            title = build_issue_title(raw_text, selected_tags, image_count=len(uploaded_paths))
            body = build_issue_body(
                raw_text,
                selected_tags,
                image_paths=uploaded_paths,
                image_branch=MOBILE_UPLOADS_BRANCH,
            )
            created = client.create_memo_issue(title=title, body=body)
            optimistic = list(st.session_state.get("optimistic_issues", []))
            optimistic.append(created)
            st.session_state["optimistic_issues"] = optimistic
            _clear_all_caches()
            issue_num = created.get("number", "")
            img_note = f"（写真 {len(uploaded_paths)}枚添付）" if uploaded_paths else ""
            st.session_state["last_sent_msg"] = (
                f"メモ #{issue_num} {img_note}を GitHub へ送信しました（PC で自動取込待ち）。"
            )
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
            placeholder="キーワード...",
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

    embedded_images = extract_embedded_images(raw_content)
    if embedded_images:
        try:
            image_index = fetch_vault_image_index(config.github_repo, config.github_token)
        except GitHubAPIError:
            image_index = {}

        matched_images = []
        for img_ref in embedded_images:
            name_only = Path(img_ref).name
            if img_ref in image_index:
                matched_images.append((name_only, image_index[img_ref]))
            elif name_only in image_index:
                matched_images.append((name_only, image_index[name_only]))

        if matched_images:
            st.divider()
            st.markdown("**🖼️ ノート内の添付画像**")
            for caption, repo_img_path in matched_images:
                try:
                    img_bytes = fetch_binary_file(config.github_repo, repo_img_path, "main", config.github_token)
                    st.image(img_bytes, caption=caption, width="stretch", alt=f"ノート内の画像: {caption}")
                except GitHubAPIError:
                    st.caption(f"📷 `{caption}` を読み込めませんでした。")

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
                    if st.button(f"📄 {link_name}", key=f"jump_{selected_path}_{idx}", width="stretch"):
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

    merged_issues, load_err = _load_merged_issues(config)
    pending_issues = _get_pending_issues(merged_issues)
    pending_count = count_pending_issues(merged_issues)
    col_status, col_refresh = st.columns([3, 1], vertical_alignment="center")
    with col_status:
        if pending_count > 0:
            st.warning(f"PC未取込のメモ：**{pending_count} 件**", icon=":material/schedule:")
        else:
            st.success("PC未取込のメモ：**0 件**", icon=":material/check_circle:")
    with col_refresh:
        if st.button("🔄 更新", key="top_refresh_btn", width="stretch"):
            st.session_state.pop("optimistic_issues", None)
            _clear_all_caches()
            st.rerun()

    _render_pending_bottom_bar(pending_issues)

    mode = _select_mode()

    if mode == "💬 メモ送信":
        _render_chat_mode(config, merged_issues, load_err)
    else:
        _render_vault_viewer(config)


if __name__ == "__main__":
    main()
