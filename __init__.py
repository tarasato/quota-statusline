"""quota-statusline in Hermes Agent: your limits with each answer, and the command /quota. No other agent reads this file.

Hermes draws its own status bar with the model, the context and the cost, and takes no lines from a plugin. So only the
limits are added here, the way Hermes lets a plugin say something: `hermes chat --tui` keeps that in its status bar, the
classic terminal prints it with the answer.
"""
import threading
import time

from .statusline import starts_again

EVERY = 60  # seconds between two questions to the provider
PATIENCE = 2  # seconds that an answer waits for its provider; the classic terminal prints nothing that comes later
MOST_SESSIONS = 100
SHORT = {"Session": "5h", "Current session": "5h", "Weekly": "7d", "Current week": "7d"}
HELP = """/quota: how much of your limits is used, and when they start again
/quota off, /quota on: whether they are shown with each answer in a terminal"""


def limits(account):
    """Of each limit what is used, "5h 42%", and when it starts again, "↻ 14:33 (2h 13m 05s)"."""
    for window in account.windows if account else ():
        if window.used_percent is not None:
            label = SHORT.get(window.label) or window.label.removesuffix(" week")  # "Opus week"
            resets = window.reset_at.timestamp() if window.reset_at else 0
            yield f"{label} {window.used_percent:.0f}%", starts_again(resets, label == "5h") if resets > time.time() else ""


def register(ctx):
    sessions = {}  # the turn, the provider and the program of each session
    answers = {}  # when a provider answered, and what
    asking = {}  # the thread that asks a provider

    def ask(provider):
        from agent.account_usage import fetch_account_usage
        said = fetch_account_usage(provider, read_only=True)
        answers[provider] = time.monotonic(), said

    def refresh(provider, patience=None):
        """What the provider says, asked again when that is older than a minute. Waits no longer than told."""
        at, _ = answers.get(provider, (None, None))
        t = asking.get(provider)
        if not (t and t.is_alive()) and (at is None or time.monotonic() - at > EVERY):
            t = asking[provider] = threading.Thread(target=ask, args=(provider,), daemon=True)
            t.start()
        if t:
            t.join(patience)
        return answers.get(provider, (None, None))[1]

    def wanted(program):
        return program in ("cli", "tui") and not ctx.state.get("off")

    def show(provider, program):
        known = list(limits(refresh(provider, PATIENCE)))
        words = [f"{used} {again}".strip() for used, again in known]
        if program == "tui":  # a narrow place that stays as it is: the times come last, and without what is left of them
            words = [used for used, _ in known] + list(dict.fromkeys(again.split(" (")[0] for _, again in known if again))
        if words:
            ctx.post_message(" · ".join(words))

    def requested(session_id="", turn_id="", provider="", platform="", **_):
        turn, *_ = sessions.pop(session_id, (None,))
        sessions[session_id] = turn_id, provider, platform
        if len(sessions) > MOST_SESSIONS:
            del sessions[next(iter(sessions))]
        if turn != turn_id and wanted(platform):  # while the model works, because some providers need seconds
            refresh(provider, 0)

    def answered(session_id="", **_):
        _, provider, program = sessions.get(session_id, ("", "", ""))
        if wanted(program):
            show(provider, program)

    def quota(typed="", session_id="", **_):
        _, provider, program = sessions.get(session_id, ("", "", ""))
        word = typed.strip().lower()
        if word in ("on", "off"):
            ctx.state.set("off", word == "off")
            if program == "tui":  # at once, and "ready" is what stands there without this plugin
                show(provider, program) if word == "on" else ctx.post_message("ready")
            return "Your limits are shown with each answer in a terminal." if word == "on" else "No longer shown. /quota still tells you."
        if word:
            return HELP
        if not provider:  # nothing asked yet
            from hermes_cli.config import load_config_readonly
            provider = (load_config_readonly().get("model") or {}).get("provider") or "auto"
        said = refresh(provider)
        if not said:
            return f"Hermes knows no limits for the provider {provider}. /usage shows what it counted itself."
        known = [f"{used} {again}".strip() for used, again in limits(said)]
        return "\n".join(filter(None, [" · ".join(filter(None, (provider, said.plan))), *known, *said.details, said.unavailable_reason]))

    ctx.register_hook("pre_api_request", requested)
    ctx.register_hook("post_llm_call", answered)
    ctx.register_command("quota", quota, description="Your limits: how much is used, and when they start again", args_hint="on | off")
