"""GitHubMemoClient の単体テスト（Session モック使用）。"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from src.github_client import GitHubAPIError, GitHubMemoClient


def _mock_response(
    status_code: int = 200,
    json_data: Any = None,
    text_data: str = "",
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.text = text_data
    return resp


def test_create_memo_issue_posts_expected_payload() -> None:
    session = MagicMock()
    session.request.return_value = _mock_response(
        201,
        {"number": 2, "title": "[半導体] メモ", "state": "open"},
    )
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)
    created = client.create_memo_issue("[半導体] メモ", "本文")

    assert created["number"] == 2
    call_kwargs = session.request.call_args.kwargs
    assert call_kwargs["method"] == "POST"
    assert call_kwargs["url"] == "https://api.github.com/repos/owner/repo/issues"
    assert call_kwargs["headers"]["Authorization"] == "Bearer tok_123"
    assert call_kwargs["json"] == {
        "title": "[半導体] メモ",
        "body": "本文",
        "labels": ["mobile-memo"],
    }


def test_list_memo_issues_excludes_pull_requests() -> None:
    session = MagicMock()
    session.request.return_value = _mock_response(
        200,
        [
            {"number": 1, "title": "メモ1", "state": "closed"},
            {"number": 2, "title": "PR", "pull_request": {"url": "..."}},
        ],
    )
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)
    issues = client.list_memo_issues()

    assert len(issues) == 1
    assert issues[0]["number"] == 1


def test_list_vault_markdown_files_filters_and_parses() -> None:
    session = MagicMock()
    session.request.return_value = _mock_response(
        200,
        {
            "tree": [
                {"type": "tree", "path": "vault/10_ノート保管庫"},
                {"type": "blob", "path": "README.md"},
                {"type": "blob", "path": "vault/.obsidian/workspace.md"},
                {"type": "blob", "path": "vault/01_画像・添付ファイル/pic.png"},
                {"type": "blob", "path": "vault/10_ノート保管庫/サンプルノート.md"},
                {"type": "blob", "path": "vault/2_殴り書き/2026-12-13_メモ.md"},
            ]
        },
    )
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)
    files = client.list_vault_markdown_files()

    assert [f["path"] for f in files] == [
        "vault/10_ノート保管庫/サンプルノート.md",
        "vault/2_殴り書き/2026-12-13_メモ.md",
    ]
    assert files[0]["folder"] == "10_ノート保管庫"
    assert files[0]["stem"] == "サンプルノート"
    assert files[0]["rel_path"] == "10_ノート保管庫/サンプルノート.md"


def test_get_file_content_encodes_japanese_path_and_sets_raw_header() -> None:
    session = MagicMock()
    resp = _mock_response(200, text_data="# サンプルノート\n内容")
    session.request.return_value = resp
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)

    content = client.get_file_content("vault/10_ノート保管庫/サンプルノート.md")
    assert content == "# サンプルノート\n内容"
    assert resp.encoding == "utf-8"

    call_kwargs = session.request.call_args.kwargs
    assert "%E3%82%B5%E3%83%B3%E3%83%97%E3%83%AB%E3%83%8E%E3%83%BC%E3%83%88.md" in call_kwargs["url"]
    assert call_kwargs["headers"]["Accept"] == "application/vnd.github.raw+json"


@pytest.mark.parametrize("status_code", [401, 403, 404])
def test_error_responses_raise_github_api_error(status_code: int) -> None:
    session = MagicMock()
    session.request.return_value = _mock_response(status_code, {"message": "error"})
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)

    with pytest.raises(GitHubAPIError) as exc_info:
        client.list_memo_issues()
    assert exc_info.value.status_code == status_code
