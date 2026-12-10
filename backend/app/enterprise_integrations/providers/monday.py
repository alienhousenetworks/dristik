"""monday.com: turn Dristik findings into tracked marketing tasks.

OAuth (or a personal API token) → board discovery (columns, groups, people) → create items with status, assignee
and due date → read back their status → push Dristik workflow outcomes to linked items. Column mapping is detected
from column types per board and can be overridden. monday.com tokens do not expire, so there is no refresh.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from app.enterprise_integrations import store
from app.enterprise_integrations.framework import Check, Ctx, Field_, OAuthApp, Provider, ProviderError, Record, register

API = "https://api.monday.com/v2"
API_VERSION = "2024-10"


class Monday(Provider):
    key = "monday"
    label = "monday.com"
    category = "collaboration"
    description = "Create trackable tasks from findings, alerts and opportunities; assign owners and due dates; keep status in sync."
    docs_url = "https://developer.monday.com/api-reference/"
    hosts = ("api.monday.com", "auth.monday.com")
    oauth = OAuthApp(authorize_url="https://auth.monday.com/oauth2/authorize", token_url="https://auth.monday.com/oauth2/token",
                     scopes=("me:read", "boards:read", "boards:write", "users:read"), client_id_env="MONDAY_CLIENT_ID",
                     client_secret_env="MONDAY_CLIENT_SECRET")
    credential_fields = (Field_("access_token", "Personal API token", help="Profile → Developers → My access tokens."),)
    entities = ("task",)
    operations = (("boards", "Discover boards, groups, columns and users"), ("create_item", "Create an item for a finding"),
                  ("status", "Update the item's status column"), ("assign", "Set the people column"), ("due_date", "Set the date column"),
                  ("sync_back", "Read item status, owner and due date back into Dristik"),
                  ("workflow_results", "Update linked items when a Dristik workflow run finishes"))
    default_interval_min = 60

    def headers(self, creds: Dict[str, Any]) -> Dict[str, str]:
        return {"Authorization": creds.get("access_token", ""), "API-Version": API_VERSION, "Content-Type": "application/json"}

    async def refresh(self, ctx: Ctx) -> Optional[Dict[str, Any]]:
        return None

    async def gql(self, ctx: Ctx, query: str, variables: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        res = await ctx.request("POST", API, json={"query": query, "variables": variables or {}})
        if isinstance(res, dict) and (res.get("errors") or res.get("error_code") or res.get("error_message")):
            errs = res.get("errors") or [{"message": res.get("error_message"), "extensions": {"code": res.get("error_code")}}]
            first = errs[0] if isinstance(errs, list) and errs else {}
            code = str(((first.get("extensions") or {}).get("code")) or res.get("error_code") or "")
            msg = str(first.get("message") or res.get("error_message") or code)
            if "Complexity" in code or "RATE" in code.upper() or "rate limit" in msg.lower():
                retry = (first.get("extensions") or {}).get("retry_in_seconds") or 60
                raise ProviderError("rate_limit", f"monday.com rate limit: {msg}", retry_after=float(retry))
            if code in ("UserUnauthorizedException", "Unauthorized") or "not authenticated" in msg.lower():
                raise ProviderError("auth", f"monday.com rejected the token: {msg}")
            if "permission" in msg.lower() or code in ("ResourceNotFoundException", "InvalidBoardIdException"):
                raise ProviderError("permission", f"monday.com refused: {msg}")
            raise ProviderError("invalid", f"monday.com error: {msg}")
        return (res or {}).get("data") or {}

    async def authenticate(self, ctx: Ctx) -> Dict[str, Any]:
        d = await self.gql(ctx, "query { me { id name email account { id name slug } } }")
        me = d.get("me") or {}
        acc = me.get("account") or {}
        return {"id": acc.get("id"), "name": acc.get("name"), "slug": acc.get("slug"), "user_id": me.get("id"), "user_name": me.get("name")}

    async def discover(self, ctx: Ctx) -> Dict[str, Any]:
        boards: List[Dict[str, Any]] = []
        for page in range(1, 11):
            d = await self.gql(ctx, "query ($page: Int!) { boards(limit: 50, page: $page, state: active) { id name board_kind "
                                    "columns { id title type } groups { id title } } }", {"page": page})
            got = d.get("boards") or []
            boards += [{"id": str(b["id"]), "name": b.get("name"), "kind": b.get("board_kind"),
                        "columns": [{"id": c["id"], "title": c.get("title"), "type": c.get("type")} for c in b.get("columns") or []],
                        "groups": [{"id": g["id"], "title": g.get("title")} for g in b.get("groups") or []]} for b in got]
            if len(got) < 50:
                break
        users: List[Dict[str, Any]] = []
        try:
            d = await self.gql(ctx, "query { users(limit: 500) { id name email enabled } }")
            users = [{"id": str(u["id"]), "name": u.get("name")} for u in d.get("users") or [] if u.get("enabled", True)]
        except ProviderError as exc:
            if exc.kind != "permission":
                raise
        return {"boards": boards, "users": users}

    async def validate(self, ctx: Ctx) -> List[Check]:
        granted = set(ctx.conn.get("scopes") or [])
        out = []
        if granted:
            out.append(Check("boards:write granted", "boards:write" in granted, "Items can be created." if "boards:write" in granted
                             else "boards:write was not granted; tasks cannot be created. Reconnect and approve it."))
        return out

    @staticmethod
    def mapping(board: Dict[str, Any], override: Optional[Dict[str, str]] = None) -> Dict[str, Optional[str]]:
        def first(*types: str) -> Optional[str]:
            return next((c["id"] for c in board.get("columns") or [] if c.get("type") in types), None)

        m = {"status": first("status", "color"), "people": first("people", "multiple-person"), "date": first("date"),
             "text": first("long_text", "long-text", "text"), "link": first("link")}
        for k, v in (override or {}).items():
            if k in m and v in {c["id"] for c in board.get("columns") or []}:
                m[k] = v
        return m

    def column_values(self, m: Dict[str, Optional[str]], *, status: Optional[str] = None, assignee: Optional[str] = None,
                      due: Optional[str] = None, text: Optional[str] = None, url: Optional[str] = None) -> Dict[str, Any]:
        cv: Dict[str, Any] = {}
        if status and m["status"]:
            cv[m["status"]] = {"label": status}
        if assignee and m["people"]:
            cv[m["people"]] = {"personsAndTeams": [{"id": int(assignee), "kind": "person"}]}
        if due and m["date"]:
            cv[m["date"]] = {"date": due[:10]}
        if text and m["text"]:
            cv[m["text"]] = {"text": text[:2000]}
        if url and m["link"]:
            cv[m["link"]] = {"url": url, "text": "Open in Dristik"}
        return cv

    async def create_item(self, ctx: Ctx, board_id: str, group_id: Optional[str], name: str, column_values: Dict[str, Any]) -> str:
        d = await self.gql(ctx, "mutation ($board: ID!, $group: String, $name: String!, $cv: JSON) { create_item(board_id: $board, group_id: $group, "
                                "item_name: $name, column_values: $cv, create_labels_if_missing: true) { id } }",
                           {"board": board_id, "group": group_id, "name": name[:255], "cv": json.dumps(column_values)})
        item = (d.get("create_item") or {}).get("id")
        if not item:
            raise ProviderError("invalid", "monday.com did not return the new item.")
        return str(item)

    async def update_item(self, ctx: Ctx, board_id: str, item_id: str, column_values: Dict[str, Any]) -> None:
        if not column_values:
            return
        await self.gql(ctx, "mutation ($board: ID!, $item: ID!, $cv: JSON!) { change_multiple_column_values(board_id: $board, item_id: $item, "
                            "column_values: $cv, create_labels_if_missing: true) { id } }",
                       {"board": board_id, "item": item_id, "cv": json.dumps(column_values)})

    async def sync(self, ctx: Ctx, since: Optional[str], until: str) -> List[Record]:
        links = store.select("SELECT * FROM ig_task_links WHERE connection_id=? AND org_id=?", (ctx.conn["connection_id"], ctx.conn["org_id"]))
        recs: List[Record] = []
        for i in range(0, len(links), 50):
            batch = links[i:i + 50]
            d = await self.gql(ctx, "query ($ids: [ID!]) { items(ids: $ids) { id name state updated_at column_values { id type text } } }",
                               {"ids": [x["item_id"] for x in batch]})
            found = {str(it["id"]): it for it in d.get("items") or []}
            for link in batch:
                it = found.get(link["item_id"])
                if it is None:
                    store.update("ig_task_links", "link_id", link["link_id"], {"status": "deleted in monday.com", "last_synced_at": store.now()})
                    continue
                cols = {c["type"]: c.get("text") for c in it.get("column_values") or []}
                status = cols.get("status") or cols.get("color")
                assignee = cols.get("people") or cols.get("multiple-person")
                due = cols.get("date")
                store.update("ig_task_links", "link_id", link["link_id"], {"status": status or it.get("state"), "assignee": assignee,
                                                                           "due_date": due or None, "last_synced_at": store.now()})
                recs.append(Record("task", str(it["id"]), {"name": it.get("name"), "state": it.get("state"), "status": status, "assignee": assignee,
                                                           "due_date": due, "board_id": link["board_id"], "source_kind": link["source_kind"],
                                                           "source_id": link["source_id"]}, occurred_at=it.get("updated_at")))
        return recs


register(Monday())
