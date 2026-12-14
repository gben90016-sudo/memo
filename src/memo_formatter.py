"""メモ整形・Markdown解析・日時変換ユーティリティ。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

DEFAULT_QUICK_TAGS: list[str] = [
    "ToDo・予定",
    "銘柄メモ",
    "半導体",
    "決算",
    "アイデア",
    "URL",
    "マクロ",
    "読書・動画",
]

MOBILE_UPLOADS_BRANCH = "mobile-uploads"
JST = timezone(timedelta(hours=9))
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")
_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n(.*)|\Z)", re.DOTALL)
_WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\[\]]+?)\]\]")
_ATTACHED_IMAGE_RE = re.compile(r"-\s*添付画像:\s*`([^`]+)`\s*\(branch:\s*`([^`]+)`\)")
_EMBED_IMAGE_RE = re.compile(r"!\[\[([^\[\]]+?)\]\]")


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


def build_issue_title(
    text: str,
    tags: list[str] | None = None,
    image_count: int = 0,
    max_len: int = 42,
) -> str:
    """メモ本文とタグ・添付枚数から GitHub Issue 用の簡潔なタイトルを生成する。"""
    has_text = bool(text and text.strip())
    if not has_text and image_count <= 0:
        raise ValueError("メモ内容が空です。")

    if has_text:
        lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
        base = lines[0]

        if _is_single_url(base):
            if len(lines) >= 2:
                base = lines[1]
            else:
                host = urlparse(base).netloc
                base = f"URLメモ ({host})" if host else "URLメモ"
    else:
        base = "写真メモ" if image_count == 1 else f"写真メモ ({image_count}枚)"

    cleaned_tags = _clean_tags(tags)
    prefix = f"[{cleaned_tags[0]}] " if cleaned_tags else ""
    title = f"{prefix}{base}"

    if max_len > 1 and len(title) > max_len:
        return title[: max_len - 1] + "…"
    return title


def build_issue_body(
    text: str,
    tags: list[str] | None = None,
    image_paths: list[str] | None = None,
    image_branch: str = MOBILE_UPLOADS_BRANCH,
    now_jst: datetime | None = None,
) -> str:
    """obsidian-mobile-memo スキル互換の Issue 本文を生成する。"""
    clean_text = (text or "").strip()
    clean_images = [p.strip() for p in (image_paths or []) if p and p.strip()]

    if not clean_text and not clean_images:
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
    for img_path in clean_images:
        meta_lines.append(f"- 添付画像: `{img_path}` (branch: `{image_branch}`)")
    meta_lines.append("- 送信元: Vault Chat Memo (スマホWebアプリ)")
    meta_lines.append(f"- 送信日時 (JST): {ts.strftime('%Y-%m-%d %H:%M')}")

    body_text = clean_text if clean_text else "（画像メモ）"
    return f"{body_text}\n\n---\n" + "\n".join(meta_lines)


def extract_attached_images(issue_body: str) -> list[tuple[str, str]]:
    """Issue 本文のメタ情報から添付画像 (path, branch) の一覧を抽出する。"""
    if not issue_body:
        return []
    results: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in _ATTACHED_IMAGE_RE.finditer(issue_body):
        pair = (match.group(1).strip(), match.group(2).strip())
        if pair[0] and pair[1] and pair not in seen:
            seen.add(pair)
            results.append(pair)
    return results


def extract_embedded_images(markdown_text: str) -> list[str]:
    """Markdown 内の ![[画像ファイル]] 埋め込みから画像名一覧を重複なしで抽出する。"""
    if not markdown_text:
        return []
    results: list[str] = []
    seen: set[str] = set()
    for match in _EMBED_IMAGE_RE.finditer(markdown_text):
        target = match.group(1).split("|", 1)[0].strip()
        if target and target.lower().endswith(_IMAGE_EXTS) and target not in seen:
            seen.add(target)
            results.append(target)
    return results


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


def is_canceled_issue(issue: dict[str, Any]) -> bool:
    """送信取り消し（state='closed' かつ state_reason='not_planned'）された Issue か判定する。"""
    return issue.get("state") == "closed" and issue.get("state_reason") == "not_planned"


_META_LINE_PREFIXES = (
    "- タグ:",
    "- 添付画像:",
    "- 送信元:",
    "- 送信日時 (JST):",
)


def extract_display_memo(
    issue_body: str,
    fallback_title: str = "",
    has_images: bool = False,
) -> str:
    """チャット表示用に Issue 本文から自動付与メタデータを除いたメモ本文を取り出す。"""
    normalized = (issue_body or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    content = normalized

    sep = "\n---\n"
    sep_idx = normalized.rfind(sep)
    if sep_idx != -1:
        tail = normalized[sep_idx + len(sep) :].strip()
        tail_lines = [line.strip() for line in tail.splitlines() if line.strip()]
        if tail_lines and all(
            any(line.startswith(prefix) for prefix in _META_LINE_PREFIXES)
            for line in tail_lines
        ):
            content = normalized[:sep_idx].strip()

    if content == "（画像メモ）" and has_images:
        return ""
    if not content and not has_images:
        return fallback_title.strip()
    return content


def count_pending_issues(issues: list[dict[str, Any]]) -> int:
    """PC取込待ち（state='open'）のメモ件数を返す。"""
    return sum(1 for item in issues if item.get("state") == "open")


def merge_issues(
    all_issues: list[dict[str, Any]],
    open_issues: list[dict[str, Any]] | None = None,
    optimistic_issues: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """全件・未取込・送信直後の一時リストを number で重複排除し降順で統合する。"""
    merged: dict[int, dict[str, Any]] = {}

    for item in optimistic_issues or []:
        num = item.get("number")
        if num is not None:
            merged[int(num)] = item

    for item in open_issues or []:
        num = item.get("number")
        if num is not None:
            merged[int(num)] = item

    for item in all_issues:
        num = item.get("number")
        if num is not None:
            merged[int(num)] = item

    return sorted(merged.values(), key=lambda x: int(x.get("number") or 0), reverse=True)
