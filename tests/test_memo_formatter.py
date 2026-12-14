"""memo_formatter と config の単体テスト。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.config import load_config, verify_password
from src.memo_formatter import (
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


def test_build_issue_title_normal_and_with_tag() -> None:
    assert build_issue_title("サンプル企業Aの製品構成を調べる") == "サンプル企業Aの製品構成を調べる"
    assert (
        build_issue_title("サンプル企業Aの製品構成を調べる", tags=["半導体", "銘柄メモ"])
        == "[半導体] サンプル企業Aの製品構成を調べる"
    )


def test_build_issue_title_photo_only_and_empty_error() -> None:
    assert build_issue_title("", image_count=1) == "写真メモ"
    assert build_issue_title("   ", tags=["ToDo・予定"], image_count=3) == "[ToDo・予定] 写真メモ (3枚)"
    with pytest.raises(ValueError):
        build_issue_title("   \n  ", image_count=0)


def test_build_issue_title_truncates_long_text() -> None:
    long_text = "あ" * 60
    title = build_issue_title(long_text, max_len=20)
    assert len(title) == 20
    assert title.endswith("…")


def test_build_issue_title_url_handling() -> None:
    assert (
        build_issue_title("https://example.com/articles/123")
        == "URLメモ (example.com)"
    )
    assert (
        build_issue_title("https://example.com/articles/123\n半導体パッケージの新記事", tags=["URL"])
        == "[URL] 半導体パッケージの新記事"
    )


def test_build_issue_body_includes_metadata_images_and_jst() -> None:
    dt = datetime(2026, 12, 13, 14, 5, tzinfo=timezone.utc)  # JST 23:05
    body = build_issue_body(
        "技術メモの整理",
        tags=["半導体", "メモ"],
        image_paths=["images/2026-12-13_230500_a1b2.jpg"],
        now_jst=dt,
    )
    assert body.startswith("技術メモの整理\n\n---\n")
    assert "- タグ: 半導体, メモ" in body
    assert "- 添付画像: `images/2026-12-13_230500_a1b2.jpg` (branch: `mobile-uploads`)" in body
    assert "- 送信元: Vault Chat Memo (スマホWebアプリ)" in body
    assert "- 送信日時 (JST): 2026-12-13 23:05" in body

    image_only_body = build_issue_body("", image_paths=["images/sample.png"], now_jst=dt)
    assert image_only_body.startswith("（画像メモ）\n\n---\n")


def test_extract_attached_and_embedded_images() -> None:
    issue_body = (
        "メモ本文\n\n---\n"
        "- 添付画像: `images/2026-12-13_230500_a1b2.jpg` (branch: `mobile-uploads`)\n"
        "- 添付画像: `images/2026-12-13_230501_c3d4.png` (branch: `mobile-uploads`)\n"
    )
    assert extract_attached_images(issue_body) == [
        ("images/2026-12-13_230500_a1b2.jpg", "mobile-uploads"),
        ("images/2026-12-13_230501_c3d4.png", "mobile-uploads"),
    ]

    md = "画像 ![[photo_1.jpg|300]] と ![[diagram.png]] とリンク [[ノートA]]、重複 ![[photo_1.jpg]]"
    assert extract_embedded_images(md) == ["photo_1.jpg", "diagram.png"]


def test_split_frontmatter() -> None:
    md_with_fm = "---\r\ndate: 2026-12-13\r\ntags: [半導体]\r\n---\r\n\r\n# 見出し\r\n本文です"
    fm, body = split_frontmatter(md_with_fm)
    assert fm == "date: 2026-12-13\ntags: [半導体]"
    assert body == "# 見出し\n本文です"

    md_without_fm = "# 通常のノート\n本文のみ"
    fm2, body2 = split_frontmatter(md_without_fm)
    assert fm2 == ""
    assert body2 == md_without_fm


def test_extract_wikilinks_variants_and_image_exclusion() -> None:
    text = (
        "[[企業A]] と [[技術B|別名]] と [[企業C#決算]] を確認。\n"
        "重複の [[企業A]] と画像 ![[chart.png]] と自リンク [[#見出し]] は除外。"
    )
    assert extract_wikilinks(text) == ["企業A", "技術B", "企業C"]


def test_format_jst_timestamp() -> None:
    assert format_jst_timestamp("2026-12-13T13:11:06Z") == "2026/12/13 22:11"
    assert format_jst_timestamp("invalid-date") == "invalid-date"


def test_config_and_password_verification() -> None:
    cfg_default = load_config(
        secrets={"GITHUB_TOKEN": "sec_tok", "APP_PASSWORD": "1234"},
        env={"GITHUB_TOKEN": "env_tok", "LOCAL_DEV_MODE": "0"},
        allow_gh_cli=False,
    )
    assert cfg_default.github_token == "sec_tok"
    assert cfg_default.token_source == "secrets"
    assert cfg_default.github_repo == ""
    assert verify_password("1234", cfg_default.app_password) is True
    assert verify_password("9999", cfg_default.app_password) is False
    assert verify_password("", cfg_default.app_password) is False

    cfg_with_repo = load_config(
        secrets={"GITHUB_TOKEN": "sec_tok", "GITHUB_REPO": "owner/vault-repo"},
        env={},
        allow_gh_cli=False,
    )
    assert cfg_with_repo.github_repo == "owner/vault-repo"


def test_is_canceled_issue() -> None:
    assert is_canceled_issue({"state": "open", "state_reason": None}) is False
    assert is_canceled_issue({"state": "closed", "state_reason": "completed"}) is False
    assert is_canceled_issue({"state": "closed", "state_reason": "not_planned"}) is True


def test_extract_display_memo() -> None:
    dt = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)
    full_body = build_issue_body(
        "見出し\n---\nメモ本体の区切り線",
        tags=["半導体"],
        image_paths=["images/2026-12-14_100000_ab12.png"],
        now_jst=dt,
    )
    assert extract_display_memo(full_body, fallback_title="[半導体] 見出し", has_images=True) == (
        "見出し\n---\nメモ本体の区切り線"
    )

    image_only = build_issue_body("", image_paths=["images/2026-12-14_100000_ab12.png"], now_jst=dt)
    assert extract_display_memo(image_only, fallback_title="写真メモ", has_images=True) == ""

    assert extract_display_memo("", fallback_title="タイトルのみ", has_images=False) == "タイトルのみ"


def test_count_pending_and_merge_issues() -> None:
    all_issues = [
        {"number": 2, "state": "closed", "state_reason": "completed"},
        {"number": 1, "state": "closed", "state_reason": "not_planned"},
    ]
    open_issues = [
        {"number": 10, "state": "open", "title": "未取込A"},
    ]
    optimistic_issues = [
        {"number": 10, "state": "closed", "title": "古いローカル状態"},
        {"number": 11, "state": "open", "title": "送信直後B"},
    ]

    merged = merge_issues(all_issues, open_issues=open_issues, optimistic_issues=optimistic_issues)
    assert [item["number"] for item in merged] == [11, 10, 2, 1]
    assert merged[1]["state"] == "open"
    assert count_pending_issues(merged) == 2
