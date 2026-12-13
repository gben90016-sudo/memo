"""アプリケーション設定・認証ヘルパー。"""

from __future__ import annotations

import hmac
import os
import subprocess
from dataclasses import dataclass
from typing import Any, Mapping

DEFAULT_GITHUB_REPO = ""


@dataclass(frozen=True)
class AppConfig:
    """アプリ実行に必要な設定値。"""

    github_token: str
    github_repo: str
    app_password: str
    token_source: str
    local_dev_mode: bool


def read_streamlit_secrets() -> dict[str, str]:
    """Streamlit の secrets.toml / Cloud Secrets を安全に読み取る。"""
    try:
        import streamlit as st

        return {str(k): str(v) for k, v in st.secrets.items()}
    except Exception:
        return {}


def _read_gh_cli_token() -> str:
    """ローカル開発時のみ GitHub CLI (`gh auth token`) からトークンを取得する。"""
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        return ""
    return ""


def load_config(
    secrets: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    allow_gh_cli: bool = True,
) -> AppConfig:
    """Secrets -> 環境変数 -> (ローカル開発時のみ) gh CLI の優先順で設定を読み込む。"""
    secrets_map = secrets if secrets is not None else read_streamlit_secrets()
    env_map = env if env is not None else os.environ

    local_dev_mode = str(env_map.get("LOCAL_DEV_MODE", "")).strip() == "1"

    secret_token = str(secrets_map.get("GITHUB_TOKEN", "") or "").strip()
    env_token = str(env_map.get("GITHUB_TOKEN", "") or "").strip()

    github_token = ""
    token_source = "none"
    if secret_token:
        github_token = secret_token
        token_source = "secrets"
    elif env_token:
        github_token = env_token
        token_source = "env"
    elif local_dev_mode and allow_gh_cli:
        cli_token = _read_gh_cli_token()
        if cli_token:
            github_token = cli_token
            token_source = "gh-cli"

    github_repo = (
        str(secrets_map.get("GITHUB_REPO", "") or "").strip()
        or str(env_map.get("GITHUB_REPO", "") or "").strip()
        or DEFAULT_GITHUB_REPO
    )

    app_password = (
        str(secrets_map.get("APP_PASSWORD", "") or "").strip()
        or str(env_map.get("APP_PASSWORD", "") or "").strip()
    )

    return AppConfig(
        github_token=github_token,
        github_repo=github_repo,
        app_password=app_password,
        token_source=token_source,
        local_dev_mode=local_dev_mode,
    )


def verify_password(input_password: str, expected_password: str) -> bool:
    """定数時間比較でアクセスパスワードを照合する。"""
    if not expected_password or not input_password:
        return False
    return hmac.compare_digest(
        input_password.encode("utf-8"),
        expected_password.encode("utf-8"),
    )
