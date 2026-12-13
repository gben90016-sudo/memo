"""メモ整形・Markdown解析・日時変換ユーティリティ。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

DEFAULT_QUICK_TAGS: list[str] = [
    "銘柄メモ",
    "半導体",
    "決算",
    "アイデア",
    "URL",
    "マクロ",
    "読書・動画",
]

JST = timezone(timedelta(hours=9))
_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n(.*)|\Z)", re.DOTALL)
_WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\[\]]+?)\]\]")


def _clean_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        t = tag.strip()
        if t and t not in seen:
            seen.add(t)
            cleaned.append(t)
    return cleaned


def _is_single_url(line: str) -> bool:
    return (line.startswith("http://") or line.startswith("https://")) and (" " not in line)


def build_issue_title(text: str, tags: list[str] | None = None, max_len: int = 42) -> str:
    """メモ本文とタグから GitHub Issue 用の簡潔なタイトルを生成する。"""
    if not text or not text.strip():
        raise ValueError("メモ内容が空です。")

    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
    base = lines[0]

    if _is_single_url(base):
        if len(lines) >= 2:
            base = lines[1]
        else:
            host = urlparse(base).netloc
            base = f"URLメモ ({host})" if host else "URLメモ"

    cleaned_tags = _clean_tags(tags)
    prefix = f"[{cleaned_tags[0]}] " if cleaned_tags else ""
    title = f"{prefix}{base}"

    if max_len > 1 and len(title) > max_len:
        return title[: max_len - 1] + "…"
    return title


def build_issue_body(
    text: str,
    tags: list[str] | None = None,
    now_jst: datetime | None = None,
) -> str:
    """obsidian-mobile-memo スキル互換の Issue 本文を生成する。"""
    if not text or not text.strip():
        raise ValueError("メモ内容が空です。")

    if now_jst is None:
        ts = datetime.now(JST)
    elif now_jst.tzinfo is None:
        ts = now_jst.replace(tzinfo=JST)
    else:
        ts = now_jst.astimezone(JST)

    cleaned_tags = _clean_tags(tags)
    meta_lines: list[str] = []
    if cleaned_tags:
        meta_lines.append(f"- タグ: {', '.join(cleaned_tags)}")
    meta_lines.append("- 送信元: Vault Chat Memo (スマホWebアプリ)")
    meta_lines.append(f"- 送信日時 (JST): {ts.strftime('%Y-%m-%d %H:%M')}")

    return f"{text.strip()}\n\n---\n" + "\n".join(meta_lines)


def split_frontmatter(markdown_text: str) -> tuple[str, str]:
    """先頭の YAML フロントマターと本文を分離して返す。"""
    if not markdown_text:
        return "", ""

    normalized = markdown_text.replace("\r\n", "\n").replace("\r", "\n")
    match = _FRONTMATTER_RE.match(normalized)
    if not match:
        return "", markdown_text

    frontmatter = match.group(1).strip("\n")
    body = (match.group(2) or "").lstrip("\n")
    return frontmatter, body


def extract_wikilinks(markdown_text: str) -> list[str]:
    """画像埋め込み ![[...]] を除き [[ノート名]] のターゲット一覧を重複なしで返す。"""
    if not markdown_text:
        return []

    results: list[str] = []
    seen: set[str] = set()
    for match in _WIKILINK_RE.finditer(markdown_text):
        raw = match.group(1)
        target = raw.split("|", 1)[0].split("#", 1)[0].strip()
        if target and target not in seen:
            seen.add(target)
            results.append(target)
    return results


def format_jst_timestamp(iso_str: str) -> str:
    """ISO8601 文字列（UTC等）を JST の 'YYYY/MM/DD HH:mm' 形式に変換する。"""
    if not iso_str or not iso_str.strip():
        return ""

    cleaned = iso_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"

    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return iso_str

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(JST).strftime("%Y/%m/%d %H:%M")
