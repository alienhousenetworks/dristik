"""Slack: OAuth v2 app installation into a workspace, channel discovery and message delivery.

Each installation is one workspace (install again to add another). Alerts, approval requests, workflow failures and
scheduled reports are delivered to channels chosen in subscriptions (see app.enterprise_integrations.alerts). Slack returns
HTTP 200 with ``ok: false`` for most errors, so every response is checked.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.enterprise_integrations.framework import Check, Ctx, OAuthApp, Provider, ProviderError, Record, register

API = "https://slack.com/api"
AUTH_ERRORS = {"invalid_auth", "not_authed", "token_revoked", "account_inactive", "token_expired", "no_permission"}


class Slack(Provider):
    key = "slack"
    label = "Slack"
    category = "collaboration"
    description = "Alerts, approval requests, workflow notifications and scheduled reports in your Slack channels."
    docs_url = "https://api.slack.com/authentication/oauth-v2"
    hosts = ("slack.com",)
    oauth = OAuthApp(authorize_url="https://slack.com/oauth/v2/authorize", token_url=f"{API}/oauth.v2.access",
                     scopes=("chat:write", "chat:write.public", "channels:read", "groups:read", "team:read"), scope_sep=",",
                     client_id_env="SLACK_CLIENT_ID", client_secret_env="SLACK_CLIENT_SECRET")
    entities = ()
    operations = (("install", "Install the app into a workspace (OAuth v2)"), ("channels", "List public and private channels the app can see"),
                  ("post_message", "Post alerts, approvals and reports"), ("revoke", "Uninstall: revoke the bot token"))
    default_interval_min = 1440

    def account_from_token(self, token: Dict[str, Any]) -> Dict[str, Any]:
        team = token.get("team") or {}
        return {"id": team.get("id"), "name": team.get("name"), "bot_user_id": token.get("bot_user_id"), "app_id": token.get("app_id")}

    def credentials_from_token(self, token: Dict[str, Any], prev: Dict[str, Any]) -> Dict[str, Any]:
        out = super().credentials_from_token(token, prev)
        if token.get("expires_in"):  # token rotation enabled on the app
            out["_expires_in"] = int(token["expires_in"])
        return out

    async def call(self, ctx: Ctx, method: str, *, get: bool = False, **payload: Any) -> Dict[str, Any]:
        if get:
            res = await ctx.request("GET", f"{API}/{method}", params=payload)
        else:
            res = await ctx.request("POST", f"{API}/{method}", json=payload, headers={"Content-Type": "application/json; charset=utf-8"})
        if not isinstance(res, dict) or not res.get("ok"):
            err = (res or {}).get("error", "unknown_error") if isinstance(res, dict) else "unknown_error"
            if err in AUTH_ERRORS:
                raise ProviderError("auth", f"Slack rejected the token ({err}).")
            if err in ("ratelimited",):
                raise ProviderError("rate_limit", "Slack rate limit reached.", retry_after=30)
            if err in ("channel_not_found", "not_in_channel", "is_archived", "missing_scope", "restricted_action"):
                raise ProviderError("permission", f"Slack refused the request ({err}).")
            raise ProviderError("invalid", f"Slack error: {err}.")
        return res

    async def authenticate(self, ctx: Ctx) -> Dict[str, Any]:
        r = await self.call(ctx, "auth.test")
        return {"id": r.get("team_id"), "name": r.get("team"), "url": r.get("url"), "bot_user_id": r.get("user_id")}

    async def validate(self, ctx: Ctx) -> List[Check]:
        granted = set(ctx.conn.get("scopes") or [])
        checks = [Check("chat:write granted", "chat:write" in granted or not granted, "The app can post messages." if "chat:write" in granted
                        else "chat:write was not granted; reinstall the app.")]
        checks.append(Check("channel listing", "channels:read" in granted or not granted, "Public channels can be listed." if "channels:read" in granted
                            else "channels:read was not granted; channel pickers will be empty.", required=False))
        return checks

    async def discover(self, ctx: Ctx) -> Dict[str, Any]:
        channels, cursor = [], None
        for _ in range(20):
            params: Dict[str, Any] = {"types": "public_channel,private_channel", "exclude_archived": "true", "limit": 200}
            if cursor:
                params["cursor"] = cursor
            try:
                r = await self.call(ctx, "conversations.list", get=True, **params)
            except ProviderError as exc:
                if exc.kind == "permission":
                    return {"channels": [], "note": str(exc)}
                raise
            channels += [{"id": c["id"], "name": c.get("name"), "is_private": bool(c.get("is_private")), "is_member": bool(c.get("is_member"))}
                         for c in r.get("channels") or []]
            cursor = (r.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        return {"channels": sorted(channels, key=lambda c: c["name"] or "")}

    async def sync(self, ctx: Ctx, since: Optional[str], until: str) -> List[Record]:
        disc = await self.discover(ctx)  # keeps the channel list current; Slack has no data to import
        from app.enterprise_integrations import store

        store.update("ig_connections", "connection_id", ctx.conn["connection_id"], {"discovery_json": store.j(disc)})
        return []

    async def post(self, ctx: Ctx, channel: str, text: str, blocks: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"channel": channel, "text": text[:3000], "unfurl_links": False, "unfurl_media": False}
        if blocks:
            payload["blocks"] = blocks
        r = await self.call(ctx, "chat.postMessage", **payload)
        return {"ts": r.get("ts"), "channel": r.get("channel")}

    async def revoke(self, ctx: Ctx) -> bool:
        try:
            await self.call(ctx, "auth.revoke", get=True)
            return True
        except ProviderError:
            return False


register(Slack())
