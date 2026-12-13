"""GitHub REST API クライアント（メモ Issue 送受信＆Vault 閲覧）。"""

from __future__ import annotations

import urllib.parse
from typing import Any

import requests


class GitHubAPIError(Exception):
    """GitHub API 呼び出し時のエラー。"""

    def __init__(self, status_code: int | None, message: str) -> None:
        self.status_code = status_code
        self.message = message
        super().__init__(message)


class GitHubMemoClient:
    """GitHub の Obsidian Vault 連携リポジトリを操作するクライアント。"""

    BASE_URL = "https://api.github.com"

    def __init__(
        self,
        token: str,
        repo: str,
        session: requests.Session | None = None,
        timeout: int = 15,
    ) -> None:
        if not token or not token.strip():
            raise ValueError("GitHub トークンが設定されていません。")
        if not repo or "/" not in repo:
            raise ValueError("リポジトリ名は 'owner/repo' 形式で指定してください。")

        self.token = token.strip()
        self.repo = repo.strip()
        self.session = session or requests.Session()
        self.timeout = timeout

    def _headers(self, accept: str = "application/vnd.github+json") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "vault-chat-memo",
        }

    def _handle_error(self, resp: requests.Response) -> None:
        detail = ""
        try:
            payload = resp.json()
            if isinstance(payload, dict) and payload.get("message"):
                detail = str(payload["message"])
        except Exception:
            detail = (resp.text or "").strip()[:200]

        status = resp.status_code
        if status == 401:
            msg = "GitHub 認証エラー (401): トークンが無効か期限切れです。"
        elif status == 403:
            msg = "GitHub 権限エラー (403): トークンの権限（Issues / Contents）またはAPI回数制限を確認してください。"
        elif status == 404:
            msg = f"対象が見つかりません (404): リポジトリ '{self.repo}' または指定パスを確認してください。"
        else:
            msg = f"GitHub API エラー ({status})"

        if detail:
            msg = f"{msg} [{detail}]"
        raise GitHubAPIError(status_code=status, message=msg)

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        accept: str = "application/vnd.github+json",
    ) -> requests.Response:
        url = f"{self.BASE_URL}{endpoint}"
        try:
            resp = self.session.request(
                method=method,
                url=url,
                headers=self._headers(accept=accept),
                params=params,
                json=json_body,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise GitHubAPIError(None, f"GitHub への通信に失敗しました: {exc}") from exc

        if not (200 <= resp.status_code < 300):
            self._handle_error(resp)
        return resp

    def create_memo_issue(
        self,
        title: str,
        body: str,
        labels: list[str] | None = None,
    ) -> dict[str, Any]:
        """スマホメモ受信用の Issue を作成する。"""
        payload = {
            "title": title,
            "body": body,
            "labels": labels if labels is not None else ["mobile-memo"],
        }
        resp = self._request("POST", f"/repos/{self.repo}/issues", json_body=payload)
        return resp.json()

    def list_memo_issues(
        self,
        state: str = "all",
        per_page: int = 30,
        label: str = "mobile-memo",
    ) -> list[dict[str, Any]]:
        """mobile-memo ラベル付き Issue 一覧を取得する（PR は除外）。"""
        params: dict[str, Any] = {
            "state": state,
            "per_page": per_page,
            "sort": "created",
            "direction": "desc",
        }
        if label:
            params["labels"] = label

        resp = self._request("GET", f"/repos/{self.repo}/issues", params=params)
        items = resp.json()
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, dict) and "pull_request" not in item]

    def list_issue_comments(self, issue_number: int) -> list[dict[str, Any]]:
        """指定 Issue のコメント一覧を取得する。"""
        resp = self._request(
            "GET",
            f"/repos/{self.repo}/issues/{issue_number}/comments",
            params={"per_page": 30},
        )
        items = resp.json()
        return items if isinstance(items, list) else []

    def list_vault_markdown_files(
        self,
        prefix: str = "vault/",
        branch: str = "main",
    ) -> list[dict[str, str]]:
        """Git Trees API で Vault 内の Markdown ファイル一覧を取得する。"""
        encoded_branch = urllib.parse.quote(branch, safe="")
        resp = self._request(
            "GET",
            f"/repos/{self.repo}/git/trees/{encoded_branch}",
            params={"recursive": "1"},
        )
        data = resp.json()
        tree = data.get("tree", []) if isinstance(data, dict) else []

        prefix_norm = prefix if (not prefix or prefix.endswith("/")) else f"{prefix}/"
        excluded_segments = {".obsidian", ".trash", ".git"}

        files: list[dict[str, str]] = []
        for entry in tree:
            if not isinstance(entry, dict) or entry.get("type") != "blob":
                continue
            path = str(entry.get("path", ""))
            if prefix_norm and not path.startswith(prefix_norm):
                continue
            if not path.lower().endswith(".md"):
                continue
            if any(seg in excluded_segments for seg in path.split("/")):
                continue

            rel_path = path[len(prefix_norm) :] if prefix_norm else path
            parts = rel_path.split("/")
            folder = parts[0] if len(parts) > 1 else "(ルート)"
            name = parts[-1]
            stem = name[:-3] if name.lower().endswith(".md") else name

            files.append(
                {
                    "path": path,
                    "rel_path": rel_path,
                    "folder": folder,
                    "name": name,
                    "stem": stem,
                }
            )

        files.sort(key=lambda item: (item["folder"], item["rel_path"]))
        return files

    def get_file_content(self, path: str, branch: str = "main") -> str:
        """リポジトリ内の指定ファイル内容を UTF-8 テキストとして取得する。"""
        encoded_path = urllib.parse.quote(path.lstrip("/"), safe="/")
        resp = self._request(
            "GET",
            f"/repos/{self.repo}/contents/{encoded_path}",
            params={"ref": branch},
            accept="application/vnd.github.raw+json",
        )
        resp.encoding = "utf-8"
        return resp.text
