"""The same two lines in the terminal of Codex: folder/git/model on line 1, context/limits/cost on line 2.

Codex starts this program for each session (mcp.json) and asks it once a second, with the state of the session,
what to draw: MCP over stdin and stdout, one JSON message a line. The rules are in the skill create-statusline
that comes with Codex. Whoever uses it chooses it once with /statusline. Nothing goes over the network.
"""
import json
import os
import sys
import time

from statusline import GREEN, YELLOW, color_for, get, git_info, starts_again, tokens

URI = "ui://quota-statusline/footer"
TOOL = {
    "name": "statusline",
    "title": "Quota: limits with a countdown, context, cost",
    "description": "Draws the status line. Choose it with /statusline.",
    "inputSchema": {"type": "object", "properties": {}},
    # visibility: for Codex itself; its model is not told of this tool
    "_meta": {"ui": {"visibility": ["app"]}, "openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}},
}
GIT_EVERY = 3  # seconds between two looks at the same folder
seen = {}


def text(color, *parts):
    return {"type": "text", "props": {"color": color, "preserveWhitespace": True}, "children": list(parts)}


def dim(*parts):
    return text("status-metadata", *parts)


def by_use(pct, *parts):
    return text({GREEN: "green", YELLOW: "yellow"}.get(color_for(pct), "red"), *parts)


def branch(folder):
    at, name = seen.get(folder, (None, None))
    if at is None or time.monotonic() - at > GIT_EVERY:
        name = git_info(folder)
        seen[folder] = time.monotonic(), name
    return name


def label(minutes):
    """"5h", "7d": how long a limit runs."""
    if not minutes:
        return "limit"
    for unit, size in (("d", 1440), ("h", 60)):
        if minutes % size == 0:
            return f"{minutes // size}{unit}"
    return f"{minutes}m"


def limits(state):
    for limit in get(state, "account", "rate_limits") or []:
        name = "" if limit.get("limit_id") == "codex" else (limit.get("limit_name") or limit.get("limit_id") or "") + " "
        for window in (limit.get("primary_limit"), limit.get("secondary_limit")):
            pct = get(window, "used_percent")
            if pct is None:
                continue
            minutes, resets = window.get("window_minutes"), window.get("resets_at")
            parts = [name + label(minutes) + " ", by_use(pct, f"{pct:.0f}%")]
            if resets and resets > time.time():
                parts.append(dim(" " + starts_again(resets, bool(minutes) and minutes < 1440)))
            yield text("primary", *parts)


def where(state):
    """Line 1."""
    thread = state.get("thread") or {}
    folder = get(thread, "workspace", "cwd")
    if folder:
        yield text("status-path", os.path.basename(folder.rstrip("/\\")) or folder)
        name = branch(folder)
        if name:
            yield text("status-branch", name)
    model = thread.get("model") or {}
    if model.get("display_name"):
        effort = model.get("reasoning_level")
        yield text("status-model", model["display_name"], *([dim(f" ({effort})")] if effort else []))
    if model.get("service_tier") not in (None, "normal"):
        yield text("yellow", (model.get("service_tier_display_name") or model["service_tier"]).lower())
    may = get(thread, "permissions", "display_name")
    if may and may != "Workspace":  # what most projects have
        yield text("red" if may == "Full Access" else "cyan" if may == "Read Only" else "yellow", may.lower())


def used(state):
    """Line 2."""
    usage = get(state, "thread", "usage") or {}
    context = usage.get("context") or {}
    pct = context.get("used_percentage")
    if pct is not None:
        filled = round(max(0, min(100, pct)) / 10)
        size, now = context.get("context_window_size"), context.get("used_tokens")
        yield text("primary", "ctx ", by_use(pct, "▓" * filled), dim("░" * (10 - filled)), f" {pct:.0f}%",
                   *([dim(f" ({tokens(now)}/{tokens(size)})")] if now and size else []))
    yield from limits(state)
    cost = usage.get("cost") or {}
    if cost.get("total_cost_usd") is not None:
        yield text("primary", f"${cost['total_cost_usd']:.2f}")
    elif cost.get("total_credits") is not None:
        yield text("primary", f"{cost['total_credits']:.0f} credits")


def row(items):
    """With a dot between the items. A narrow terminal breaks the line there."""
    children = []
    for item in items:
        children += [dim("·"), item] if children else [item]
    return {"type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"}, "children": children} if children else None


def render(state):
    try:
        lines = row(where(state)), row(used(state))
    except Exception as e:  # after three errors for an answer Codex takes the line away until it is chosen again
        lines = [text("red", f"quota-statusline: {type(e).__name__}: {e}")]
    return {"type": "col", "props": {"gap": 0}, "children": [line for line in lines if line]}


def respond(method, params):
    if method == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}}, "serverInfo": {"name": "quota-statusline", "version": "1.2.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        return {"content": [{"type": "text", "text": TOOL["description"]}]}
    if method == "resources/list":
        return {"resources": [{"name": "footer", "uri": URI, "mimeType": "application/json"}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("unknown resource")
        state = get(params, "_meta", "com.openai/codex-statusline-state") or {}
        return {"contents": [{"uri": URI, "mimeType": "application/json", "text": json.dumps(render(state))}]}
    raise NotImplementedError(method)


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            asked = json.loads(line)
            if not isinstance(asked, dict) or not isinstance(asked.get("method"), str):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in asked:
                continue
            else:
                reply["id"] = asked["id"]
                reply["result"] = respond(asked["method"], asked.get("params") or {})
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except NotImplementedError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except (AttributeError, TypeError, ValueError) as e:
            reply["error"] = {"code": -32602, "message": f"Invalid parameters: {e}"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
