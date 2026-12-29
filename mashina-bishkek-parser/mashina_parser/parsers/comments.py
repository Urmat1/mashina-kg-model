"""Parse the ``comments`` endpoint into Comment records — defensively.

Comments are rare on mashina.kg (none in a ~700-ad recon sample), so the exact
shape of one comment object was not observed when this was written.  The parser
therefore reads the usual field names, follows nested replies whatever they are
called, and **always** keeps the untouched object in ``raw`` — if the guess about
a field name is wrong, nothing is lost, and the fix is one line here.
"""

from __future__ import annotations

import json
from typing import Any

from ..models import Comment
from ..utils import clean_text

_TEXT_KEYS = ("text", "content", "body", "message", "comment")
_REPLY_KEYS = ("replies", "children", "answers")


def parse_comments(items: list[Any], listing_id: int) -> list[Comment]:
    out: list[Comment] = []

    def visit(node: Any, parent: str | None) -> None:
        if not isinstance(node, dict):
            return
        cid = node.get("id")
        comment_id = str(cid) if cid is not None else f"{listing_id}:{len(out)}"
        user = node.get("user") or node.get("author") or {}
        author = None
        if isinstance(user, dict):
            author = user.get("name") or user.get("username") or user.get("full_name")
        author = author or node.get("author_name") or node.get("user_name")
        raw = {k: v for k, v in node.items() if k not in _REPLY_KEYS}
        out.append(Comment(
            comment_id=comment_id,
            listing_id=listing_id,
            parent_id=str(node.get("parent_id")) if node.get("parent_id") is not None else parent,
            text=clean_text(next((node[k] for k in _TEXT_KEYS if node.get(k)), None)),
            author_name=clean_text(author),
            created_at=node.get("created_at"),
            raw=json.dumps(raw, ensure_ascii=False, default=str),
        ))
        for key in _REPLY_KEYS:
            for child in node.get(key) or []:
                visit(child, comment_id)

    for item in items or []:
        visit(item, None)
    return out
