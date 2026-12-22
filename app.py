"""Vault Chat Memo: スマホ専用チャット風メモ＆Obsidianビューア。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests
import streamlit as st

from src.config import AppConfig, load_config
from src.github_client import GitHubAPIError, GitHubMemoClient
from src.image_utils import ALLOWED_IMAGE_EXTENSIONS, build_upload_image_path, prepare_image_for_upload
from src.memo_formatter import (
    DEFAULT_QUICK_TAGS,
    MOBILE_UPLOADS_BRANCH,
    build_issue_body,
    build_issue_title,
    extract_attached_images,
    extract_display_memo,
    extract_embedded_images,
    extract_wikilinks,
    format_jst_timestamp,
    is_canceled_issue,
    merge_issues,
    split_frontmatter,
)

OPTIMISTIC_TTL_SECONDS = 30.0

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


@st.cache_resource
def _get_http_session() -> requests.Session:
    """GitHub API 通信用の HTTP コネクションプールを共有する。"""
    return requests.Session()


def _create_client(config: AppConfig) -> GitHubMemoClient:
    return GitHubMemoClient(
        token=config.github_token,
        repo=config.github_repo,
        session=_get_http_session(),
    )


@st.cache_data(ttl=60, show_spinner=False, refresh_mode="background")
def fetch_memo_issues(repo: str, _token: str) -> list[dict]:
    client = GitHubMemoClient(token=_token, repo=repo, session=_get_http_session())
    return client.list_memo_issues(state="all", per_page=50, label="mobile-memo")


@st.cache_data(ttl=30, show_spinner=False, refresh_mode="background")
def fetch_open_memo_issues(repo: str, _token: str) -> list[dict]:
    client = GitHubMemoClient(token=_token, repo=repo, session=_get_http_session())
    return client.list_memo_issues(state="open", per_page=100, label="mobile-memo")


@st.cache_data(ttl=60, show_spinner=False)
def fetch_issue_comments(repo: str, issue_number: int, _token: str) -> list[dict]:
    client = GitHubMemoClient(token=_token, repo=repo, session=_get_http_session())
    return client.list_issue_comments(issue_number=issue_number)


@st.cache_data(ttl=60, show_spinner=False)
def fetch_vault_files(repo: str, _token: str) -> list[dict[str, str]]:
    client = GitHubMemoClient(token=_token, repo=repo, session=_get_http_session())
    return client.list_vault_markdown_files(prefix="vault/", branch="main")


@st.cache_data(ttl=120, show_spinner=False)
def fetch_vault_image_index(repo: str, _token: str) -> dict[str, str]:
    client = GitHubMemoClient(token=_token, repo=repo, session=_get_http_session())
    return client.list_vault_image_files(prefix="vault/", branch="main")


@st.cache_data(ttl=60, show_spinner=False)
def fetch_note_content(repo: str, path: str, _token: str) -> str:
    client = GitHubMemoClient(token=_token, repo=repo, session=_get_http_session())
    return client.get_file_content(path=path, branch="main")


@st.cache_data(ttl=600, max_entries=100, show_spinner=False)
def fetch_binary_file(repo: str, path: str, branch: str, _token: str) -> bytes:
    client = GitHubMemoClient(token=_token, repo=repo, session=_get_http_session())
    return client.get_file_bytes(path=path, branch=branch)


def _clear_issue_caches() -> None:
    fetch_memo_issues.clear()
    fetch_open_memo_issues.clear()


def _clear_all_caches() -> None:
    _clear_issue_caches()
    fetch_issue_comments.clear()
    fetch_vault_files.clear()
    fetch_vault_image_index.clear()
    fetch_note_content.clear()
    fetch_binary_file.clear()


def _load_issues(
    config: AppConfig,
    *,
    include_closed: bool = False,
) -> tuple[list[dict], str | None]:
    """未取込一覧（必要時のみ全件一覧）と期限内の直前送信メモを統合して返す。"""
    now = time.monotonic()
    optimistic = list(st.session_state.get("optimistic_issues", []))
    live_optimistic = [
        item
        for item in optimistic
        if item.get("number") is not None and now < float(item.get("_optimistic_until", 0.0))
    ]

    try:
        open_issues = fetch_open_memo_issues(config.github_repo, config.github_token)
        all_issues = (
            fetch_memo_issues(config.github_repo, config.github_token)
            if include_closed
            else []
        )
    except GitHubAPIError as exc:
        st.session_state["optimistic_issues"] = live_optimistic
        return merge_issues([], None, live_optimistic), exc.message

    server_numbers = {
        int(item["number"])
        for item in (all_issues + open_issues)
        if item.get("number") is not None
    }
    remaining_optimistic = [
        item
        for item in live_optimistic
        if int(item["number"]) not in server_numbers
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


def _render_top_status(slot: Any, pending_count: int) -> None:
    """上部ステータス行（未取込件数と更新ボタン）を予約スロットへ描画する。"""
    with slot:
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


def _render_pending_bottom_bar(slot: Any, pending_issues: list[dict]) -> None:
    """未取込メモがあるときのみ画面下部の予約スロットへ固定バーを表示する。"""
    pending_count = len(pending_issues)
    if pending_count <= 0:
        slot.empty()
        return

    with slot.container(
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


def _check_required_config(config: AppConfig) -> None:
    """必須 GitHub 接続設定のみを確認する（パスワード画面は廃止済み）。"""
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


def _render_attached_images(config: AppConfig, attached: list[tuple[str, str]]) -> None:
    for img_path, img_branch in attached:
        try:
            img_bytes = fetch_binary_file(config.github_repo, img_path, img_branch, config.github_token)
            st.image(img_bytes, width=320, alt=f"メモ添付画像: {Path(img_path).name}")
        except GitHubAPIError:
            st.caption(f"📷 添付画像: `{img_path}`（取得不可）")


def _handle_chat_submit(config: AppConfig, prompt: Any, selected_tags: list[str]) -> None:
    """送信されたテキスト・画像を GitHub へ登録して即時反映する。"""
    raw_text = prompt if isinstance(prompt, str) else str(getattr(prompt, "text", "") or "")
    raw_files = [] if isinstance(prompt, str) else list(getattr(prompt, "files", []) or [])

    try:
        client = _create_client(config)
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
        optimistic.append(
            {
                **created,
                "_optimistic_until": time.monotonic() + OPTIMISTIC_TTL_SECONDS,
            }
        )
        st.session_state["optimistic_issues"] = optimistic
        _clear_issue_caches()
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


def _render_chat_history(
    config: AppConfig,
    issues: list[dict],
    load_error: str | None = None,
    *,
    show_ingested: bool = False,
    show_canceled: bool = False,
    caption_slot: Any = None,
) -> None:
    if load_error:
        st.error(load_error)

    history_mode = show_ingested or show_canceled
    filtered_issues = [
        item
        for item in issues
        if item.get("state") == "open"
        or (is_canceled_issue(item) and show_canceled)
        or (item.get("state") == "closed" and not is_canceled_issue(item) and show_ingested)
    ]

    if caption_slot is not None:
        if history_mode:
            caption_slot.caption(f"受信箱の履歴（{len(filtered_issues)} 件）")
        else:
            caption_slot.caption(f"PC取込待ち（{len(filtered_issues)} 件）")

    show_all = False
    if history_mode and len(filtered_issues) > 15:
        show_all = st.toggle("全件表示", value=False, key="show_all_issues")

    visible_desc = filtered_issues if (not history_mode or show_all) else filtered_issues[:15]
    visible_chrono = list(reversed(visible_desc))

    if not visible_chrono:
        if history_mode:
            st.info("表示対象のメモはありません。")
        else:
            st.info("未取込のメモはありません。下の入力欄からすぐ送信できます！")
        return

    for issue in visible_chrono:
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

        attached_images = [] if canceled else extract_attached_images(body)
        display_text = extract_display_memo(
            body,
            fallback_title=title,
            has_images=bool(attached_images),
        )

        with st.chat_message("user"):
            st.caption(f"#{number} ・ {badge} ・ {created_str}")
            if display_text:
                st.markdown(display_text)
            if attached_images:
                img_exp = st.expander(
                    f"添付写真を表示（{len(attached_images)}枚）",
                    icon=":material/image:",
                    type="compact",
                    on_change="rerun",
                    key=f"img_exp_{number}",
                )
                if img_exp.open:
                    with img_exp:
                        _render_attached_images(config, attached_images)

            if state == "open":
                confirm_key = f"confirm_cancel_{number}"
                if st.session_state.get(confirm_key, False):
                    st.warning("このメモの送信を取り消しますか？（PCへは取り込まれず、添付写真も削除されます）")
                    c_yes, c_no = st.columns(2)
                    with c_yes:
                        if st.button("✅ 取り消す", key=f"btn_confirm_cancel_{number}", type="primary", width="stretch"):
                            try:
                                client = _create_client(config)
                                client.cancel_memo_issue(int(number))
                                for img_path, img_branch in attached_images:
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
                                _clear_issue_caches()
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
                        client = _create_client(config)
                        client.reopen_memo_issue(int(number))
                        _clear_issue_caches()
                        st.session_state["last_sent_msg"] = f"メモ #{number} を取り込み待ちに戻しました。"
                        st.rerun()
                    except GitHubAPIError as exc:
                        st.error(f"復元に失敗しました: {exc.message}")

        if state == "closed" and not canceled and comments_count > 0:
            report_exp = st.expander(
                f"#{number} のPC反映レポートを見る",
                icon=":material/description:",
                type="compact",
                on_change="rerun",
                key=f"report_exp_{number}",
            )
            if report_exp.open:
                with report_exp:
                    try:
                        comments = fetch_issue_comments(config.github_repo, int(number), config.github_token)
                        if comments:
                            st.markdown(str(comments[-1].get("body", "")).strip())
                        else:
                            st.caption("反映レポートはありません。")
                    except GitHubAPIError:
                        st.caption("反映レポートを取得できませんでした。")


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
    _check_required_config(config)
    _render_sidebar(config)

    st.title("💬 Vault Chat Memo")

    status_slot = st.container()
    mode = _select_mode()
    pending_bottom_slot = st.bottom.empty() if hasattr(st, "bottom") else st.empty()

    if mode == "💬 メモ送信":
        if "last_sent_msg" in st.session_state:
            st.success(st.session_state.pop("last_sent_msg"))

        selected_tags = _select_tags()
        prompt = st.chat_input(
            "音声入力・メモ・URL・写真を送信...",
            key="memo_chat_input",
            accept_file="multiple",
            file_type=list(ALLOWED_IMAGE_EXTENSIONS),
        )
        if prompt is not None:
            _handle_chat_submit(config, prompt, selected_tags)

        col_cap, col_hist = st.columns([2, 1], vertical_alignment="center")
        with col_cap:
            caption_slot = st.empty()
        with col_hist:
            show_ingested = st.toggle("取込済みも表示", value=False, key="show_ingested_issues")

        show_canceled = bool(st.session_state.get("show_canceled_issues", False))
        merged_issues, load_err = _load_issues(
            config,
            include_closed=(show_ingested or show_canceled),
        )
        pending_issues = _get_pending_issues(merged_issues)

        _render_top_status(status_slot, len(pending_issues))
        _render_pending_bottom_bar(pending_bottom_slot, pending_issues)
        _render_chat_history(
            config,
            merged_issues,
            load_err,
            show_ingested=show_ingested,
            show_canceled=show_canceled,
            caption_slot=caption_slot,
        )
    else:
        merged_issues, _ = _load_issues(config, include_closed=False)
        pending_issues = _get_pending_issues(merged_issues)

        _render_top_status(status_slot, len(pending_issues))
        _render_pending_bottom_bar(pending_bottom_slot, pending_issues)
        _render_vault_viewer(config)


if __name__ == "__main__":
    main()
