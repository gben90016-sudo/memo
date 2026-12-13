"""memo_formatter と config の単体テスト。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.config import load_config, verify_password
from src.memo_formatter import (
    build_issue_body,
    build_issue_title,
    extract_wikilinks,
    format_jst_timestamp,
    split_frontmatter,
)


def test_build_issue_title_normal_and_with_tag() -> None:
    assert build_issue_title("サンプル企業Aの製品構成を調べる") == "サンプル企業Aの製品構成を調べる"
    assert (
        build_issue_title("サンプル企業Aの製品構成を調べる", tags=["半導体", "銘柄メモ"])
        == "[半導体] サンプル企業Aの製品構成を調べる"
    )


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


def test_build_issue_title_rejects_empty() -> None:
    with pytest.raises(ValueError):
        build_issue_title("   \n  ")


def test_build_issue_body_includes_metadata_and_jst() -> None:
    dt = datetime(2026, 12, 13, 14, 5, tzinfo=timezone.utc)  # JST 23:05
    body = build_issue_body("技術メモの整理", tags=["半導体", "メモ"], now_jst=dt)
    assert body.startswith("技術メモの整理\n\n---\n")
    assert "- タグ: 半導体, メモ" in body
    assert "- 送信元: Vault Chat Memo (スマホWebアプリ)" in body
    assert "- 送信日時 (JST): 2026-12-13 23:05" in body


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
