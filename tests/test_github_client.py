"""GitHubMemoClient の単体テスト（Session モック使用）。"""

from __future__ import annotations

import base64
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.github_client import GitHubAPIError, GitHubMemoClient


def _mock_response(
    status_code: int = 200,
    json_data: Any = None,
    text_data: str = "",
    content_bytes: bytes = b"",
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.text = text_data
    resp.content = content_bytes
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
    assert call_kwargs["headers"]["Cache-Control"] == "no-cache"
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


def test_ensure_branch_creates_when_missing() -> None:
    session = MagicMock()
    session.request.side_effect = [
        _mock_response(404, {"message": "Not Found"}),
        _mock_response(200, {"object": {"sha": "abc123"}}),
        _mock_response(201, {"ref": "refs/heads/mobile-uploads"}),
    ]
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)
    client.ensure_branch("mobile-uploads")

    assert session.request.call_count == 3
    post_kwargs = session.request.call_args_list[2].kwargs
    assert post_kwargs["method"] == "POST"
    assert post_kwargs["json"] == {"ref": "refs/heads/mobile-uploads", "sha": "abc123"}


def test_upload_binary_file_and_403_message() -> None:
    session = MagicMock()
    session.request.side_effect = [
        _mock_response(200, {"ref": "refs/heads/mobile-uploads"}),
        _mock_response(201, {"content": {"path": "images/test.jpg"}}),
    ]
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)
    res = client.upload_binary_file("images/test.jpg", b"\xff\xd8\xff", "upload: test")

    assert res["content"]["path"] == "images/test.jpg"
    put_kwargs = session.request.call_args_list[1].kwargs
    assert put_kwargs["method"] == "PUT"
    assert put_kwargs["json"]["content"] == base64.b64encode(b"\xff\xd8\xff").decode("ascii")
    assert put_kwargs["json"]["branch"] == "mobile-uploads"

    session_403 = MagicMock()
    session_403.request.side_effect = [
        _mock_response(200, {"ref": "refs/heads/mobile-uploads"}),
        _mock_response(403, {"message": "Resource not accessible by personal access token"}),
    ]
    client_403 = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session_403)
    with pytest.raises(GitHubAPIError) as exc_info:
        client_403.upload_binary_file("images/test.jpg", b"123", "upload: test")
    assert exc_info.value.status_code == 403
    assert "Contents" in exc_info.value.message


def test_list_vault_markdown_and_image_files() -> None:
    tree_payload = {
        "tree": [
            {"type": "tree", "path": "vault/10_ノート保管庫"},
            {"type": "blob", "path": "README.md"},
            {"type": "blob", "path": "vault/.obsidian/workspace.md"},
            {"type": "blob", "path": "vault/.trash/old.png"},
            {"type": "blob", "path": "vault/01_画像・添付ファイル/pic.png"},
            {"type": "blob", "path": "vault/10_ノート保管庫/サンプルノート.md"},
            {"type": "blob", "path": "vault/2_殴り書き/2026-12-13_メモ.md"},
        ]
    }
    session = MagicMock()
    session.request.return_value = _mock_response(200, tree_payload)
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)
    files = client.list_vault_markdown_files()

    assert [f["path"] for f in files] == [
        "vault/10_ノート保管庫/サンプルノート.md",
        "vault/2_殴り書き/2026-12-13_メモ.md",
    ]
    assert files[0]["folder"] == "10_ノート保管庫"
    assert files[0]["stem"] == "サンプルノート"
    assert files[0]["rel_path"] == "10_ノート保管庫/サンプルノート.md"

    images = client.list_vault_image_files()
    assert images == {"pic.png": "vault/01_画像・添付ファイル/pic.png"}


def test_get_file_content_and_bytes() -> None:
    session = MagicMock()
    resp = _mock_response(200, text_data="# サンプルノート\n内容", content_bytes=b"\x89PNG")
    session.request.return_value = resp
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)

    content = client.get_file_content("vault/10_ノート保管庫/サンプルノート.md")
    assert content == "# サンプルノート\n内容"
    assert resp.encoding == "utf-8"

    call_kwargs = session.request.call_args.kwargs
    assert "%E3%82%B5%E3%83%B3%E3%83%97%E3%83%AB%E3%83%8E%E3%83%BC%E3%83%88.md" in call_kwargs["url"]
    assert call_kwargs["headers"]["Accept"] == "application/vnd.github.raw+json"

    raw_bytes = client.get_file_bytes("images/test.png", branch="mobile-uploads")
    assert raw_bytes == b"\x89PNG"
    assert session.request.call_args.kwargs["params"] == {"ref": "mobile-uploads"}


@pytest.mark.parametrize("status_code", [401, 403, 404])
def test_error_responses_raise_github_api_error(status_code: int) -> None:
    session = MagicMock()
    session.request.return_value = _mock_response(status_code, {"message": "error"})
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)

    with pytest.raises(GitHubAPIError) as exc_info:
        client.list_memo_issues()
    assert exc_info.value.status_code == status_code


def test_cancel_and_reopen_memo_issue() -> None:
    session = MagicMock()
    session.request.side_effect = [
        _mock_response(200, {"number": 5, "state": "closed", "state_reason": "not_planned"}),
        _mock_response(200, {"number": 5, "state": "open", "state_reason": "reopened"}),
    ]
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)

    canceled = client.cancel_memo_issue(5)
    assert canceled["state_reason"] == "not_planned"
    cancel_kwargs = session.request.call_args_list[0].kwargs
    assert cancel_kwargs["method"] == "PATCH"
    assert cancel_kwargs["url"] == "https://api.github.com/repos/owner/repo/issues/5"
    assert cancel_kwargs["json"] == {"state": "closed", "state_reason": "not_planned"}

    reopened = client.reopen_memo_issue(5)
    assert reopened["state"] == "open"
    reopen_kwargs = session.request.call_args_list[1].kwargs
    assert reopen_kwargs["method"] == "PATCH"
    assert reopen_kwargs["json"] == {"state": "open", "state_reason": "reopened"}


def test_delete_file_behavior_and_main_branch_guard() -> None:
    session = MagicMock()
    session.request.side_effect = [
        _mock_response(200, {"sha": "sha_abc"}),
        _mock_response(200, {"commit": {"sha": "del_123"}}),
        _mock_response(404, {"message": "Not Found"}),
    ]
    client = GitHubMemoClient(token="tok_123", repo="owner/repo", session=session)

    assert client.delete_file("images/sample.png", "cancel: remove image", branch="mobile-uploads") is True
    del_kwargs = session.request.call_args_list[1].kwargs
    assert del_kwargs["method"] == "DELETE"
    assert del_kwargs["json"] == {
        "message": "cancel: remove image",
        "sha": "sha_abc",
        "branch": "mobile-uploads",
    }

    assert client.delete_file("images/missing.png", "cancel", branch="mobile-uploads") is False

    with pytest.raises(ValueError):
        client.delete_file("vault/note.md", "bad", branch="main")
