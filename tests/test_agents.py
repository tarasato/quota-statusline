"""The status line in Codex and in Hermes Agent, without either of them: what they would ask, and what comes back."""
import datetime, importlib.util, json, os, re, subprocess, sys, tempfile, time, types, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def words(tree):
    """The text of a drawn line, with the spaces that Codex puts between its parts."""
    if isinstance(tree, str):
        return tree
    parts = [words(child) for child in tree["children"]]
    return "\n".join(parts) if tree["type"] == "col" else (" " if tree["type"] == "row" else "").join(parts)


def colors(tree):
    if isinstance(tree, str):
        return
    if tree["type"] == "text":
        yield words(tree), tree["props"]["color"]
    for child in tree["children"]:
        yield from colors(child)


class Manifests(unittest.TestCase):
    def test_one_version_everywhere(self):
        found = [json.loads(read(".claude-plugin/plugin.json"))["version"], json.loads(read("plugin.json"))["version"],
                 re.search(r"^version: (.+)$", read("plugin.yaml"), re.M).group(1), re.search(r'"version": "([\d.]+)"\}', read("codex_statusline.py")).group(1)]
        self.assertEqual(len(set(found)), 1, found)


class Codex(unittest.TestCase):
    def ask(self, *questions):
        server = json.loads(read("mcp.json"))["mcpServers"]["quota-statusline"]
        asked = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}) + "\n" for i, (m, p) in enumerate(questions))
        r = subprocess.run([server["command"], *server["args"]], cwd=ROOT, input=asked + '{"jsonrpc":"2.0","method":"notifications/initialized"}\n',
                           capture_output=True, text=True, timeout=20, check=True)
        answers = [json.loads(line) for line in r.stdout.splitlines()]
        self.assertEqual([a["id"] for a in answers], list(range(len(questions))))
        return answers

    def draw(self, state):
        tool = self.ask(("tools/list", {}))[0]["result"]["tools"][0]
        self.assertEqual(tool["_meta"]["ui"]["visibility"], ["app"])
        (entry,) = tool["_meta"]["openai/ui"]["entrypoints"]
        self.assertEqual(entry["type"], "statusline")
        answer = self.ask(("resources/read", {"uri": entry["resourceUri"], "_meta": {"com.openai/codex-statusline-state": state}}))[0]
        (content,) = answer["result"]["contents"]
        self.assertEqual((content["uri"], content["mimeType"]), (entry["resourceUri"], "application/json"))
        return json.loads(content["text"])

    def test_two_lines(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as folder:
            shop = os.path.join(folder, "my shop")
            subprocess.run(["git", "init", "-q", "-b", "main", shop], check=True)
            drawn = self.draw({
                "account": {"rate_limits": [
                    {"limit_id": "codex", "limit_name": None, "primary_limit": {"used_percent": 42.4, "window_minutes": 300, "resets_at": now + 7985.5},
                     "secondary_limit": {"used_percent": 86, "window_minutes": 10080, "resets_at": now + 3 * 86400 + 4000.5}},
                    {"limit_id": "other", "limit_name": "Fast model", "primary_limit": {"used_percent": 3, "window_minutes": None, "resets_at": now - 5}, "secondary_limit": None}]},
                "thread": {"model": {"display_name": "gpt-5.5-codex", "reasoning_level": "high", "service_tier": "fast"}, "workspace": {"cwd": shop},
                           "usage": {"context": {"context_window_size": 200000, "used_tokens": 48000, "used_percentage": 24}, "cost": {"total_cost_usd": 1.234}},
                           "permissions": {"display_name": "Full Access"}}})
        first, second = words(drawn).split("\n")
        self.assertEqual(first, "my shop · main · gpt-5.5-codex (high) · fast · full access")
        self.assertRegex(second, r"^ctx ▓▓░░░░░░░░ 24% \(48k/200k\) · 5h 42% ↻ \d\d:\d\d \(2h 13m 0\ds\) · 7d 86% ↻ \w+ \d\d \(3d 01h 06m \d\ds\) · Fast model limit 3% · \$1\.23$")
        seen = dict(colors(drawn))
        self.assertEqual([seen[k] for k in ("42%", "86%", "3%", "full access", "fast")], ["green", "red", "green", "red", "yellow"])

    def test_nothing_known_and_nonsense(self):
        self.assertEqual(words(self.draw({})), "")
        self.assertIn("quota-statusline: ", words(self.draw({"thread": {"model": "a name"}})))

    def test_errors_do_not_end_it(self):
        answers = self.ask(("initialize", {}), ("no/such", {}), ("resources/read", {"uri": "ui://another"}), ("ping", {}))
        self.assertEqual([a.get("error", {}).get("code") for a in answers], [None, -32601, -32602, None])


class Hermes(unittest.TestCase):
    def setUp(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        window = lambda label, pct, **left: types.SimpleNamespace(label=label, used_percent=pct, reset_at=now + datetime.timedelta(**left, milliseconds=500) if left else None)
        self.said = {"openai-codex": types.SimpleNamespace(plan="Pro", details=("Credits balance: $5.00",), unavailable_reason=None,
                                                           windows=(window("Session", 42.4, seconds=7985), window("Weekly", 86, days=3, seconds=4000), window("Another", None)))}
        self.asked, self.posted, self.state, self.hooks, self.commands, self.slow = [], [], {}, {}, {}, 0

        def fetch_account_usage(provider, *, read_only):
            self.asked.append(provider)
            time.sleep(self.slow)
            return self.said.get(provider)

        self.stand_in("agent", types.ModuleType("agent"))
        self.stand_in("agent.account_usage", types.SimpleNamespace(fetch_account_usage=fetch_account_usage))
        self.stand_in("hermes_cli", types.ModuleType("hermes_cli"))
        self.stand_in("hermes_cli.config", types.SimpleNamespace(load_config_readonly=lambda: {"model": {"provider": "openai-codex"}}))
        spec = importlib.util.spec_from_file_location("quota_plugin", os.path.join(ROOT, "__init__.py"), submodule_search_locations=[ROOT])
        plugin = importlib.util.module_from_spec(spec)
        self.stand_in("quota_plugin", plugin)
        spec.loader.exec_module(plugin)
        self.plugin = plugin
        plugin.register(types.SimpleNamespace(
            post_message=self.posted.append, state=types.SimpleNamespace(get=self.state.get, set=self.state.__setitem__),
            register_hook=self.hooks.__setitem__, register_command=lambda name, handler, **_: self.commands.__setitem__(name, handler)))

    def stand_in(self, name, module):
        before = sys.modules.get(name)
        sys.modules[name] = module
        self.addCleanup(lambda: sys.modules.pop(name) if before is None else sys.modules.__setitem__(name, before))

    def answer(self, platform, provider="openai-codex", session="s1", requests=1, each=0):
        turn = object()
        for n in range(requests):
            self.hooks["pre_api_request"](session_id=session, turn_id=turn, provider=provider, platform=platform, model="m", api_call_count=n)
            time.sleep(each)
        self.hooks["post_llm_call"](session_id=session, platform=platform, assistant_response="Done.")

    def quota(self, typed="", session="s1"):
        return self.commands["quota"](typed, session_id=session, platform="local", source=None)

    def test_with_each_answer_in_a_terminal(self):
        self.answer("cli")
        self.assertRegex(self.posted.pop(), r"^5h 42% ↻ \d\d:\d\d \(2h 13m 0\ds\) · 7d 86% ↻ \w+ \d\d \(3d 01h 06m \d\ds\)$")
        self.answer("tui", session="s2")
        self.assertRegex(self.posted.pop(), r"^5h 42% · 7d 86% · ↻ \d\d:\d\d · ↻ \w+ \d\d$")
        self.assertEqual(self.asked, ["openai-codex"])  # the second time it was still known

    def test_a_slow_provider(self):
        self.slow, self.plugin.PATIENCE = .5, .1
        started = time.monotonic()
        self.answer("cli")
        self.assertLess(time.monotonic() - started, .4)  # the answer does not wait for it
        self.assertEqual(self.posted, [])
        time.sleep(.6)
        self.answer("cli")
        self.assertEqual(len(self.posted), 1)
        self.plugin.EVERY = .4
        time.sleep(.5)
        self.said["openai-codex"].windows[0].used_percent = 50
        self.answer("cli", requests=3, each=.2)  # asked while the model works
        self.assertIn("5h 50%", self.posted[1])

    def test_when_it_is_asked(self):
        self.slow = .1
        self.answer("cli")
        self.assertEqual((len(self.asked), len(self.posted)), (1, 1))  # so long an answer waits
        self.slow, self.plugin.EVERY = 0, .05
        time.sleep(.06)
        self.answer("cli", requests=6, each=.06)
        self.assertEqual(len(self.asked), 3)  # at the start of a turn and at its end, not with each request

    def test_other_names(self):
        week = self.said["openai-codex"].windows[1]
        self.said["claude"] = types.SimpleNamespace(plan=None, details=(), unavailable_reason=None, windows=[
            types.SimpleNamespace(label=label, used_percent=pct, reset_at=week.reset_at) for label, pct in (("Current session", 1), ("Current week", 2), ("Fable week", 3))])
        self.answer("tui", provider="claude")
        self.assertRegex(self.posted.pop(), r"^5h 1% · 7d 2% · Fable 3% · ↻ \d\d:\d\d · ↻ \w+ \d\d$")

    def test_not_elsewhere(self):
        for platform in ("desktop", "telegram", "subagent", "cron", ""):
            self.answer(platform)
        self.answer("cli", provider="custom")
        self.hooks["post_llm_call"](session_id="never seen", platform="cli")
        self.assertEqual(self.posted, [])

    def test_off_and_on(self):
        self.answer("tui")
        self.posted.clear()
        self.assertIn("No longer", self.quota("off"))
        self.assertEqual(self.posted, ["ready"])
        self.answer("tui")
        self.assertEqual(len(self.posted), 1)
        self.quota(" ON ")
        self.assertIn("7d 86%", self.posted[-1])
        self.answer("cli", session="s2")
        self.assertEqual(len(self.posted), 3)

    def test_the_command(self):
        first, *limits, credits = self.quota(session="before the first answer").split("\n")
        self.assertEqual((first, credits), ("openai-codex · Pro", "Credits balance: $5.00"))
        self.assertRegex("|".join(limits), r"^5h 42% ↻ \d\d:\d\d \(2h 13m 0\ds\)\|7d 86% ↻ \w+ \d\d \(3d 01h 06m \d\ds\)$")
        self.assertIn("/quota off", self.quota("what"))
        self.answer("cli", provider="custom")
        self.assertIn("no limits for the provider custom", self.quota())

    def test_many_sessions_are_not_kept(self):
        for n in range(300):
            self.hooks["pre_api_request"](session_id=str(n), turn_id=n, provider="custom", platform="desktop")
        kept = dict(zip(self.hooks["pre_api_request"].__code__.co_freevars, self.hooks["pre_api_request"].__closure__))["sessions"].cell_contents
        self.assertEqual((len(kept), "299" in kept, "0" in kept), (100, True, False))


unittest.main()
