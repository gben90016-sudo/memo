"""Vault Chat Memo の Streamlit AppTest UI テスト。"""

from __future__ import annotations

import io
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import patch

import streamlit as st
from PIL import Image
from streamlit.testing.v1 import AppTest

from src.config import AppConfig

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _make_dummy_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(37, 99, 235)).save(buf, format="PNG")
    return buf.getvalue()


def _make_memo_body(text: str, image_paths: list[str] | None = None) -> str:
    body_text = text if text else "（画像メモ）"
    lines = []
    for p in image_paths or []:
        lines.append(f"- 添付画像: `{p}` (branch: `mobile-uploads`)")
    lines.append("- 送信元: Vault Chat Memo (スマホWebアプリ)")
    lines.append("- 送信日時 (JST): 2026-12-15 11:00")
    return f"{body_text}\n\n---\n" + "\n".join(lines)


@contextmanager
def _mocked_app(
    *,
    repo: str,
    all_issues: list[dict[str, Any]],
    open_issues: list[dict[str, Any]],
    app_password: str = "",
    local_dev_mode: bool = True,
) -> Iterator[tuple[AppTest, dict[str, list[Any]]]]:
    st.cache_data.clear()
    st.cache_resource.clear()
    png_bytes = _make_dummy_png_bytes()
    call_log: dict[str, list[Any]] = {
        "list_calls": [],
        "binary_calls": [],
        "comment_calls": [],
    }

    class FakeGitHubMemoClient:
        def __init__(self, token: str, repo: str, **_: Any) -> None:
            self.token = token
            self.repo = repo

        def list_memo_issues(
            self,
            state: str = "all",
            per_page: int = 30,
            label: str = "mobile-memo",
        ) -> list[dict[str, Any]]:
            call_log["list_calls"].append(state)
            if state == "open":
                return list(open_issues)
            return list(all_issues)

        def list_issue_comments(self, issue_number: int) -> list[dict[str, Any]]:
            call_log["comment_calls"].append(issue_number)
            return [{"body": f"Issue #{issue_number} を反映しました。"}]

        def list_vault_markdown_files(
            self,
            prefix: str = "vault/",
            branch: str = "main",
        ) -> list[dict[str, str]]:
            return [
                {
                    "path": "vault/10_ノート保管庫/サンプルノート.md",
                    "rel_path": "10_ノート保管庫/サンプルノート.md",
                    "folder": "10_ノート保管庫",
                    "name": "サンプルノート.md",
                    "stem": "サンプルノート",
                }
            ]

        def list_vault_image_files(
            self,
            prefix: str = "vault/",
            branch: str = "main",
        ) -> dict[str, str]:
            return {}

        def get_file_content(self, path: str, branch: str = "main") -> str:
            return "# サンプルノート\n\n閲覧モードのテスト本文です。"

        def get_file_bytes(self, path: str, branch: str = "main") -> bytes:
            call_log["binary_calls"].append((path, branch))
            return png_bytes

    fake_config = AppConfig(
        github_token="test_token",
        github_repo=repo,
        app_password=app_password,
        token_source="secrets",
        local_dev_mode=local_dev_mode,
    )

    with (
        patch("src.config.load_config", return_value=fake_config),
        patch("src.github_client.GitHubMemoClient", FakeGitHubMemoClient),
    ):
        yield AppTest.from_file(APP_PATH, default_timeout=10), call_log


def _sample_pending_issues() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    open_102 = {
        "number": 102,
        "state": "open",
        "state_reason": None,
        "title": "[半導体] HBM供給動向",
        "body": _make_memo_body("1行目のメモ\n2行目のメモ"),
        "created_at": "2026-12-15T01:30:00Z",
        "comments": 0,
    }
    open_101 = {
        "number": 101,
        "state": "open",
        "state_reason": None,
        "title": "写真メモ",
        "body": _make_memo_body("", image_paths=["images/2026-12-15_100000_ab12.png"]),
        "created_at": "2026-12-15T01:00:00Z",
        "comments": 0,
    }
    closed_100 = {
        "number": 100,
        "state": "closed",
        "state_reason": "completed",
        "title": "反映済みメモ",
        "body": _make_memo_body("反映済み本文"),
        "created_at": "2026-12-14T12:00:00Z",
        "comments": 1,
    }
    return [open_102, open_101, closed_100], [open_102, open_101]


def test_pending_only_default_lightweight_fetch_and_bottom_bar() -> None:
    all_issues, open_issues = _sample_pending_issues()

    with _mocked_app(
        repo="owner/vault-ui-chat",
        all_issues=all_issues,
        open_issues=open_issues,
    ) as (at, call_log):
        at.run()
        assert not at.exception

        # 初期表示は未取込 (state='open') の1回のみ・画像/コメント取得は0回
        assert call_log["list_calls"] == ["open"]
        assert call_log["binary_calls"] == []
        assert call_log["comment_calls"] == []

        assert any("PC未取込のメモ：**2 件**" in w.value for w in at.main.warning)
        main_captions = "\n".join(c.value for c in at.main.caption)
        assert "#102" in main_captions
        assert "#101" in main_captions
        assert "#100" not in main_captions

        bottom_bar = at.get_by_key("pending_sticky_bar")
        assert bottom_bar is not None
        assert any("PC未取込 2件" in md.value for md in at.bottom.markdown)

        popover = at.get_by_key("pending_list_popover")
        popover_md = "\n".join(md.value for md in popover.markdown)
        assert "**PC未取込のメモ（2 件）**" in popover_md
        assert "**#102**" in popover_md
        assert "1行目のメモ 2行目のメモ" in popover_md
        assert "**#101**" in popover_md
        assert "📷 写真メモ" in popover_md

        assert len(at.bottom.chat_input) == 1
        assert at.bottom.button(key="bottom_refresh_btn") is not None

        at.bottom.button(key="bottom_refresh_btn").click().run()
        assert not at.exception
        assert any("PC未取込 2件" in md.value for md in at.bottom.markdown)


def test_show_ingested_toggle_loads_closed_issues_and_reports() -> None:
    all_issues, open_issues = _sample_pending_issues()

    with _mocked_app(
        repo="owner/vault-ui-history",
        all_issues=all_issues,
        open_issues=open_issues,
    ) as (at, call_log):
        at.run()
        assert not at.exception
        assert "all" not in call_log["list_calls"]

        at.toggle(key="show_ingested_issues").set_value(True).run()
        assert not at.exception
        assert "all" in call_log["list_calls"]
        assert call_log["comment_calls"] == []

        main_captions = "\n".join(c.value for c in at.main.caption)
        assert "#100" in main_captions
        assert at.get_by_key("report_exp_100") is not None

        at.session_state["report_exp_100"] = True
        at.run()
        assert not at.exception
        assert call_log["comment_calls"] == [100]
        main_md = "\n".join(md.value for md in at.main.markdown)
        assert "Issue #100 を反映しました。" in main_md


def test_attached_image_lazy_loads_only_when_expander_opened() -> None:
    all_issues, open_issues = _sample_pending_issues()

    with _mocked_app(
        repo="owner/vault-ui-lazy-img",
        all_issues=all_issues,
        open_issues=open_issues,
    ) as (at, call_log):
        at.run()
        assert not at.exception
        assert call_log["binary_calls"] == []
        assert at.get_by_key("img_exp_101") is not None

        at.session_state["img_exp_101"] = True
        at.run()
        assert not at.exception
        assert call_log["binary_calls"] == [("images/2026-12-15_100000_ab12.png", "mobile-uploads")]


def test_pending_bottom_bar_remains_visible_in_vault_viewer_mode() -> None:
    all_issues, open_issues = _sample_pending_issues()

    with _mocked_app(
        repo="owner/vault-ui-viewer",
        all_issues=all_issues,
        open_issues=open_issues,
    ) as (at, _):
        at.run()
        assert not at.exception

        at.get_by_key("mode_segmented").set_value("📚 ノート閲覧").run()
        assert not at.exception

        main_md = "\n".join(md.value for md in at.main.markdown)
        assert "サンプルノート.md" in main_md

        assert at.get_by_key("pending_sticky_bar") is not None
        assert any("PC未取込 2件" in md.value for md in at.bottom.markdown)
        assert at.bottom.button(key="bottom_refresh_btn") is not None


def test_pending_bottom_bar_hidden_when_zero_pending() -> None:
    closed_only = [
        {
            "number": 50,
            "state": "closed",
            "state_reason": "completed",
            "title": "完了メモ",
            "body": _make_memo_body("完了済み"),
            "created_at": "2026-12-14T12:00:00Z",
            "comments": 0,
        }
    ]

    with _mocked_app(
        repo="owner/vault-ui-zero",
        all_issues=closed_only,
        open_issues=[],
    ) as (at, _):
        at.run()
        assert not at.exception
        assert any("PC未取込のメモ：**0 件**" in s.value for s in at.main.success)
        assert any("未取込のメモはありません。" in info.value for info in at.main.info)

        bottom_button_keys = [b.key for b in at.bottom.button]
        assert "bottom_refresh_btn" not in bottom_button_keys
        assert not any("PC未取込" in md.value for md in at.bottom.markdown)
        assert len(at.bottom.chat_input) == 1

        at.get_by_key("mode_segmented").set_value("📚 ノート閲覧").run()
        assert not at.exception
        assert [b.key for b in at.bottom.button] == []
        assert not any("PC未取込" in md.value for md in at.bottom.markdown)


def test_pending_popover_truncates_after_ten_items() -> None:
    open_issues = [
        {
            "number": num,
            "state": "open",
            "state_reason": None,
            "title": f"メモ{num}",
            "body": _make_memo_body(f"未取込テキスト{num}"),
            "created_at": "2026-12-15T01:00:00Z",
            "comments": 0,
        }
        for num in range(12, 0, -1)
    ]

    with _mocked_app(
        repo="owner/vault-ui-many",
        all_issues=open_issues,
        open_issues=open_issues,
    ) as (at, _):
        at.run()
        assert not at.exception
        assert any("PC未取込 12件" in md.value for md in at.bottom.markdown)

        popover = at.get_by_key("pending_list_popover")
        popover_md = "\n".join(md.value for md in popover.markdown)
        for num in range(12, 2, -1):
            assert f"**#{num}**" in popover_md
        assert "**#2**" not in popover_md
        assert "**#1**" not in popover_md
        assert any(
            "ほか 2 件の未取込メモがあります。" in cap.value
            for cap in popover.caption
        )


def test_password_gate_removed_even_when_app_password_is_set() -> None:
    all_issues, open_issues = _sample_pending_issues()

    with _mocked_app(
        repo="owner/vault-ui-no-auth",
        all_issues=all_issues,
        open_issues=open_issues,
        app_password="secret-password",
        local_dev_mode=False,
    ) as (at, _):
        at.run()
        assert not at.exception
        assert len(at.main.text_input) == 0
        assert len(at.bottom.chat_input) == 1
        assert any("PC未取込のメモ：**2 件**" in w.value for w in at.main.warning)
