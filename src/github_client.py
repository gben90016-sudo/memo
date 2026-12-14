"""GitHub REST API クライアント（メモ Issue 送受信・画像アップロード＆Vault 閲覧）。"""

from __future__ import annotations

import base64
import urllib.parse
from typing import Any

import requests

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")
_EXCLUDED_SEGMENTS = {".obsidian", ".trash", ".git"}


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
            "Cache-Control": "no-cache",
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

    def cancel_memo_issue(self, issue_number: int) -> dict[str, Any]:
        """PC取込待ちのメモ Issue を送信取り消し（not_planned でクローズ）にする。"""
        resp = self._request(
            "PATCH",
            f"/repos/{self.repo}/issues/{issue_number}",
            json_body={"state": "closed", "state_reason": "not_planned"},
        )
        return resp.json()

    def reopen_memo_issue(self, issue_number: int) -> dict[str, Any]:
        """取り消し済みのメモ Issue を PC取込待ち（open）に戻す。"""
        resp = self._request(
            "PATCH",
            f"/repos/{self.repo}/issues/{issue_number}",
            json_body={"state": "open", "state_reason": "reopened"},
        )
        return resp.json()

    def delete_file(
        self,
        path: str,
        message: str,
        branch: str = "mobile-uploads",
    ) -> bool:
        """指定ブランチ上のファイルを削除する（main ブランチの削除は禁止）。"""
        if branch.strip() == "main":
            raise ValueError("main ブランチのファイルは削除できません。")

        encoded_path = urllib.parse.quote(path.lstrip("/"), safe="/")
        try:
            meta_resp = self._request(
                "GET",
                f"/repos/{self.repo}/contents/{encoded_path}",
                params={"ref": branch},
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return False
            raise

        meta = meta_resp.json()
        sha = str(meta.get("sha", "")) if isinstance(meta, dict) else ""
        if not sha:
            return False

        self._request(
            "DELETE",
            f"/repos/{self.repo}/contents/{encoded_path}",
            json_body={"message": message, "sha": sha, "branch": branch},
        )
        return True

    def ensure_branch(self, branch: str, base_branch: str = "main") -> None:
        """対象ブランチが存在しなければ base_branch から作成する。"""
        encoded_branch = urllib.parse.quote(branch, safe="")
        try:
            self._request("GET", f"/repos/{self.repo}/git/ref/heads/{encoded_branch}")
            return
        except GitHubAPIError as exc:
            if exc.status_code != 404:
                raise

        encoded_base = urllib.parse.quote(base_branch, safe="")
        base_resp = self._request("GET", f"/repos/{self.repo}/git/ref/heads/{encoded_base}")
        base_data = base_resp.json()
        sha = str(base_data["object"]["sha"])
        self._request(
            "POST",
            f"/repos/{self.repo}/git/refs",
            json_body={"ref": f"refs/heads/{branch}", "sha": sha},
        )

    def upload_binary_file(
        self,
        path: str,
        content_bytes: bytes,
        message: str,
        branch: str = "mobile-uploads",
    ) -> dict[str, Any]:
        """指定ブランチへバイナリファイル（画像等）をアップロードする。"""
        try:
            self.ensure_branch(branch)
            encoded_path = urllib.parse.quote(path.lstrip("/"), safe="/")
            b64_content = base64.b64encode(content_bytes).decode("ascii")
            resp = self._request(
                "PUT",
                f"/repos/{self.repo}/contents/{encoded_path}",
                json_body={
                    "message": message,
                    "content": b64_content,
                    "branch": branch,
                },
            )
            return resp.json()
        except GitHubAPIError as exc:
            if exc.status_code == 403:
                raise GitHubAPIError(
                    403,
                    "写真アップロードには GitHub トークンの `Contents`（目次）権限を **読み取りと書き込み（Read and write）** に設定する必要があります。",
                ) from exc
            raise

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

        files: list[dict[str, str]] = []
        for entry in tree:
            if not isinstance(entry, dict) or entry.get("type") != "blob":
                continue
            path = str(entry.get("path", ""))
            if prefix_norm and not path.startswith(prefix_norm):
                continue
            if not path.lower().endswith(".md"):
                continue
            if any(seg in _EXCLUDED_SEGMENTS for seg in path.split("/")):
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

    def list_vault_image_files(
        self,
        prefix: str = "vault/",
        branch: str = "main",
    ) -> dict[str, str]:
        """Git Trees API で Vault 内の画像ファイルの {ファイル名: フルパス} 辞書を取得する。"""
        encoded_branch = urllib.parse.quote(branch, safe="")
        resp = self._request(
            "GET",
            f"/repos/{self.repo}/git/trees/{encoded_branch}",
            params={"recursive": "1"},
        )
        data = resp.json()
        tree = data.get("tree", []) if isinstance(data, dict) else []

        prefix_norm = prefix if (not prefix or prefix.endswith("/")) else f"{prefix}/"
        candidates: list[str] = []
        for entry in tree:
            if not isinstance(entry, dict) or entry.get("type") != "blob":
                continue
            path = str(entry.get("path", ""))
            if prefix_norm and not path.startswith(prefix_norm):
                continue
            if not path.lower().endswith(_IMAGE_EXTS):
                continue
            if any(seg in _EXCLUDED_SEGMENTS for seg in path.split("/")):
                continue
            candidates.append(path)

        candidates.sort(
            key=lambda p: (0 if "/01_画像・添付ファイル/" in p else 1, p)
        )
        index: dict[str, str] = {}
        for path in candidates:
            filename = path.rsplit("/", 1)[-1]
            if filename not in index:
                index[filename] = path
        return index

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

    def get_file_bytes(self, path: str, branch: str = "main") -> bytes:
        """リポジトリ内の指定ファイルをバイナリバイト列として取得する。"""
        encoded_path = urllib.parse.quote(path.lstrip("/"), safe="/")
        resp = self._request(
            "GET",
            f"/repos/{self.repo}/contents/{encoded_path}",
            params={"ref": branch},
            accept="application/vnd.github.raw+json",
        )
        return resp.content
