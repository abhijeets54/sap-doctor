"""The chat in the terminal, with a pretended model behind HTTP: one that speaks OpenAI's interface, and Claude's."""
import contextlib
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from sapdoctor import chat, services
from sapdoctor.settings import Settings
from tests.company import REQUEST
from tests.test_fixes import HELP, Fixing

try:
    import anthropic
except ImportError:
    anthropic = None


class Model(HTTPServer):
    """Answers with the turns of a script. A turn is a text, a list of (tool, arguments), or an error number."""

    def __init__(self, script, speak):
        self.script, self.speak, self.asked, self.headers, self.paths = list(script), speak, [], [], []
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class Answer(BaseHTTPRequestHandler):
    def do_POST(self):
        model = self.server
        model.paths.append(self.path)
        model.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        model.headers.append(dict(self.headers))
        turn = model.script.pop(0)
        kind, body = ("application/json", json.dumps({"error": {"message": "no", "type": "x"}}).encode()) if isinstance(turn, int) \
            else ("application/json", json.dumps(turn[1]).encode()) if isinstance(turn, tuple) else model.speak(turn, len(model.asked))
        self.send_response(turn if isinstance(turn, int) else turn[0] if isinstance(turn, tuple) else 200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def like_openai(turn, n) -> tuple[str, bytes]:
    message = {"role": "assistant", "content": turn if isinstance(turn, str) else None}
    if isinstance(turn, list):
        message["tool_calls"] = [{"id": f"c{n}-{i}", "type": "function", "function": {
            "name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}} for i, (name, args) in enumerate(turn)]
    return "application/json", json.dumps({"choices": [{"message": message}]}).encode()


def like_responses(turn, n) -> tuple[str, bytes]:
    output = [{"type": "reasoning", "id": f"r{n}", "encrypted_content": "secret", "summary": []}]
    if isinstance(turn, dict):
        output += [{"type": "web_search_call", "id": f"w{n}", "status": "completed", "action": {
            "type": "search", "queries": [turn["query"]], "sources": [{"type": "url", "url": HELP["url"] + "?utm_source=openai"}]}}]
        turn = turn["then"]
    if isinstance(turn, str):
        output += [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": turn, "annotations": []}]}]
    else:
        output += [{"type": "function_call", "id": f"f{n}{i}", "call_id": f"c{n}-{i}", "name": name, "arguments": json.dumps(args)}
                   for i, (name, args) in enumerate(turn)]
    return "application/json", json.dumps({"status": "completed", "output": output}).encode()


def like_claude(turn, n) -> tuple[str, bytes]:
    blocks = [({"type": "thinking", "thinking": "", "signature": ""}, [{"type": "thinking_delta", "thinking": "I look first."},
                                                                      {"type": "signature_delta", "signature": "s"}])]
    if isinstance(turn, dict):                                                 # a search that pauses
        blocks += [({"type": "server_tool_use", "id": f"srvtoolu_{n}", "name": "web_search", "input": {}},
                    [{"type": "input_json_delta", "partial_json": json.dumps(turn)}]),
                   ({"type": "web_search_tool_result", "tool_use_id": f"srvtoolu_{n}", "content": [
                       {"type": "web_search_result", "url": HELP["url"], "title": HELP["title"], "encrypted_content": "x"}]}, [])]
    elif isinstance(turn, str):
        blocks.append(({"type": "text", "text": ""}, [{"type": "text_delta", "text": t} for t in (turn[:9], turn[9:])]))
    else:
        blocks += [({"type": "tool_use", "id": f"toolu_{n}_{i}", "name": name, "input": {}},
                    [{"type": "input_json_delta", "partial_json": args if isinstance(args, str) else json.dumps(args)}])
                   for i, (name, args) in enumerate(turn)]
    events = [{"type": "message_start", "message": {
        "id": f"msg_{n}", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": [], "stop_reason": None,
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}}]
    for i, (block, deltas) in enumerate(blocks):
        events += [{"type": "content_block_start", "index": i, "content_block": block},
                   *({"type": "content_block_delta", "index": i, "delta": d} for d in deltas), {"type": "content_block_stop", "index": i}]
    events += [{"type": "message_delta", "delta": {"stop_reason": "refusal" if turn == "REFUSED" else
                                                   "pause_turn" if isinstance(turn, dict) else
                                                   "end_turn" if isinstance(turn, str) else "tool_use", "stop_sequence": None},
                "usage": {"output_tokens": 9}}, {"type": "message_stop"}]
    return "text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


class Talking(Fixing):
    look_up = True

    def talk(self, script, *typed, speak=like_openai, **own) -> str:
        """Everything that the terminal shows while the user types these lines."""
        self.model = Model(script, speak)
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        lines = [*typed, "exit"]

        def ask(question=""):
            print(question, end="")
            line = lines.pop(0)
            if isinstance(line, type):
                raise line
            return line
        own = {"provider": "openai", "address": self.model.address, "model": "local", **own}
        settings = Settings(self.tmp, change_systems=("S4D/100",), chat=own, look_up=self.look_up)
        out, self.slept = io.StringIO(), []
        with mock.patch.object(services.send, "__defaults__", (None, None, self.slept.append, 900)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.object(chat.Here, "ask_user", staticmethod(ask)):
            self.assertEqual(chat.chat(settings, ask, self.link), 0)
        self.assertEqual((lines, self.model.script), ([], []), out.getvalue())
        return out.getvalue()

    def result(self, request: int, back: int = 1) -> dict:
        return json.loads(self.model.asked[request]["messages"][-back]["content"])

    FIX = {"what": "Open period 12/2026 in variant 1000", "retest": "Post the invoice again", "undo": "Set it back to 011",
           "transactions": ["OB52"], "transport": REQUEST, "sources": [HELP], "entries": [
               {"action": "change", "table": "T001B", "key": Fixing.PERIOD, "values": {"TOPE1": "012"}, "sources": {"TOPE1": "user"}}]}

    def fixing(self) -> list:
        return [[("doctor_propose_fix", self.FIX)], [("doctor_start_fix", {})],
                [("doctor_fix_step", {"then": "press", "button": "Position..."})],
                [("doctor_fix_step", {"fill": {"SVALD-VALUE[0]": "1000"}, "then": "enter"})],
                [("doctor_fix_step", {"fill": {"TOPE1[0]": "012"}, "then": "save"})], [("doctor_fix_step", {"then": "transport"})],
                [("doctor_check_fix", {})], "The period is open now."]


class WithAnyModel(Talking):
    FIX = {**{k: v for k, v in Talking.FIX.items() if k != "sources"}, "no_sources": "This service has no web search"}

    def test_from_the_question_to_the_fix(self):
        self.period_case()
        self.doc.close()
        text = self.talk(self.fixing(), "Open the period, please.", "maybe", "YES")
        self.assertIn("SAP system   S4D/100", text)
        self.assertIn("Type YES or NO.", text)
        self.assertIn("The period is open now.", text)
        self.assertEqual(next(r for r in self.rows("T001B") if r["BUKRS"] == "1000" and r["MKOAR"] == "+")["TOPE1"], "012")
        self.assertIn("The user has read this fix and decided", self.result(1)["next_step"])
        self.assertTrue(self.result(7)["cause_gone"])
        names = [t["function"]["name"] for t in self.model.asked[0]["tools"]]
        self.assertEqual(("doctor_wait" in names, len(names)), (False, 21))

    def test_a_no_is_a_no(self):
        self.period_case()
        self.doc.close()
        self.talk([[("doctor_propose_fix", self.FIX)], [("doctor_start_fix", {})], "Then I stop."], "Fix it", "no")
        self.assertEqual(self.result(2)["status"], "rejected")
        self.assertEqual(self.typed(), [])

    def test_two_calls_at_once_and_wrong_ones(self):
        self.talk([[("doctor_status", {}), ("doctor_guide", {"area": "finance"})], [("doctor_magic", {}), ("doctor_status", "{no")],
                   [("doctor_read_tables", {"table": "T001"})], "Done."], "Hello")
        self.assertEqual([m["role"] for m in self.model.asked[1]["messages"]], ["system", "user", "assistant", "tool", "tool"])
        self.assertEqual([self.result(2, 2)["error"], self.result(2)["error"], self.result(3)["error"]],
                         ["UNKNOWN_TOOL", "BAD_ARGUMENTS", "BAD_ARGUMENTS"])

    def test_the_service_fails(self):
        text = self.talk([500, "Here I am."], "Hello", "", "Hello again")
        self.assertIn("error 500", text)
        self.assertIn("Here I am.", text)

    def test_the_user_stops_the_work(self):
        self.period_case()
        self.doc.close()
        text = self.talk([[("doctor_propose_fix", self.FIX), ("doctor_status", {})], "Fine."], "Fix it", KeyboardInterrupt, "What now?")
        self.assertIn("Stopped.", text)
        self.assertEqual([m["role"] for m in self.model.asked[1]["messages"]][2:], ["assistant", "tool", "tool", "user"])

    def test_a_new_conversation_and_the_key(self):
        with mock.patch.dict("os.environ", {"MY_KEY": "k1"}):
            self.talk(["One.", "Two."], "a", "new", "b", key_from="MY_KEY")
        self.assertEqual([len(a["messages"]) for a in self.model.asked], [2, 2])
        self.assertEqual(self.model.headers[0]["Authorization"], "Bearer k1")


    def test_a_page_from_memory_is_refused(self):
        self.period_case()
        self.doc.close()
        self.talk([[("doctor_propose_fix", super().FIX)], "I have no page."], "Fix it")
        self.assertEqual(self.result(1)["error"], "BAD_SOURCE")
        self.assertIn("You have no web search", self.model.asked[0]["messages"][0]["content"])

    def test_it_waits_at_a_limit_but_not_for_a_day(self):
        busy = {"error": {"message": "Slow down", "details": [{"retryDelay": "34.5s"}]}}
        day = {"error": {"message": "Quota", "details": [{"quotaId": "GenerateRequestsPerDayPerProject"}, {"retryDelay": "20s"}]}}
        text = self.talk([(429, busy), "Here.", (429, day), 503, 503, 503, (400, [{"error": {"message": "Please pass a valid API key"}}])],
                         "a", "b", "c", "d")
        self.assertEqual(self.slept, [35.5, 5.0, 5.0])
        for part in "waiting 36 seconds", "Here.", "The limit of your key is reached", "error 503", "did not accept your key":
            self.assertIn(part, text)

    def test_the_notes_of_a_model_go_back_unchanged(self):
        extra = {"google": {"thought_signature": "abc"}}
        call = {"id": "1", "type": "function", "extra_content": extra, "function": {"name": "doctor_status", "arguments": "{}"}}
        self.talk([(200, {"choices": [{"message": {"content": None, "tool_calls": [call], "reasoning_content": "r", "audio": None}}]}), "Ok."], "a")
        self.assertEqual(self.model.asked[1]["messages"][2], {"role": "assistant", "content": "", "tool_calls": [call], "reasoning_content": "r"})

    def test_an_answer_of_another_kind(self):
        self.assertIn("does not know", self.talk([(200, {"choices": []})], "a"))


class WithOtherServices(Talking):
    """OpenAI, Gemini and OpenRouter, each at its own address in real life."""

    def talk(self, script, *typed, service, speak=like_openai, **own) -> str:
        real = services.which
        with mock.patch.dict("os.environ", {"MY_KEY": "k"}), mock.patch.object(chat, "which", lambda own: service), \
                mock.patch.object(services, "which", lambda own: service if own.get("provider") == "openai" else real(own)):
            return super().talk(script, *typed, speak=speak, key_from="MY_KEY", **own)

    def test_openai(self):
        self.period_case()
        self.doc.close()
        script = self.fixing()
        script[0] = {"query": "SAP F5 201", "then": script[0]}
        text = self.talk(script, "Open the period, please.", "YES", service="openai", speak=like_responses)
        self.assertIn("[web search: SAP F5 201]\n", text)
        self.assertIn(HELP["url"], text)                                                        # in the approval
        self.assertIn("The period is open now.", text)
        self.assertEqual(set(self.model.paths), {"/responses"})
        first, second = self.model.asked[:2]
        self.assertEqual((first["store"], first["tools"][-1], len(first["tools"])), (False, {"type": "web_search"}, 22))
        self.assertEqual([i.get("type", "user") for i in second["input"]],
                         ["user", "reasoning", "web_search_call", "function_call", "function_call_output"])
        self.assertEqual(second["input"][-1]["call_id"], "c1-0")

    def test_gemini_searches_in_a_request_of_its_own(self):
        self.period_case()
        self.doc.close()
        found = {"steps": [{"type": "thought", "signature": "s"}, {"type": "model_output", "content": [
            {"type": "text", "text": "OB52 opens it.", "annotations": [{"type": "url_citation", "url": HELP["url"], "title": "help.sap.com"}]}]}]}
        text = self.talk([[("web_search", {"query": "SAP F5 201"})], (200, found), [("web_search", {})], *self.fixing()], "Open it", "YES", service="gemini")
        self.assertIn("[web search: SAP F5 201]\n", text)
        self.assertEqual((self.model.asked[1]["tools"], self.model.paths[1]), ([{"type": "google_search"}], "/interactions"))
        self.assertEqual(self.model.headers[1]["X-Goog-Api-Key"], "k")
        got = json.loads(self.model.asked[2]["messages"][-1]["content"])
        self.assertEqual((got["answer"], got["pages"]), ("OB52 opens it.", [{"title": "help.sap.com", "url": HELP["url"]}]))
        self.assertIn(HELP["url"], text)
        self.assertIn("The period is open now.", text)

    def test_openrouter(self):
        page = {"type": "url_citation", "url_citation": {"url": HELP["url"], "title": "SAP Help"}}
        found = {"choices": [{"message": {"content": "OB52.", "annotations": [page]}}]}
        self.talk([[("web_search", {"query": "x"})], (200, found), "Ok."], "a", service="openrouter")
        self.assertEqual(self.model.asked[1]["tools"], [{"type": "openrouter:web_search"}])
        self.assertEqual(self.result(2)["pages"], [{"title": "SAP Help", "url": HELP["url"]}])

    def test_no_search_if_the_user_switched_it_off(self):
        self.look_up = False
        for service, speak in ("openai", like_responses), ("gemini", like_openai):
            self.talk(["Hi."], "a", service=service, speak=speak)
            self.assertNotIn("web_search", json.dumps(self.model.asked[0]["tools"]))

    def test_which_service_and_which_key(self):
        for own, service in (({}, "anthropic"), ({"provider": "openai"}, "openai"), ({"provider": "openai", "address": "http://localhost:1/v1"}, "other"),
                             ({"provider": "openai", "address": "https://api.openai.com/v1"}, "openai"), ({"provider": "gemini"}, "gemini")):
            self.assertEqual(services.which(own), service)
        with self.assertRaises(services.Refused):
            services.which({"provider": "magic"})
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "secret"}), self.assertRaises(services.Refused):
            chat.Responses({"provider": "openai", "key_from": "ANTHROPIC_API_KEY"})


@unittest.skipUnless(anthropic, "needs the package anthropic")
class WithClaude(Talking):
    CLAUDE = {"provider": "anthropic", "model": "claude-opus-5-6", "effort": "medium", "key_from": "TEST_KEY"}

    def talk(self, script, *typed, **own) -> str:
        with mock.patch.dict("os.environ", {"TEST_KEY": "k"}):
            return super().talk(script, *typed, speak=like_claude, **{**self.CLAUDE, **own})

    def test_from_the_question_to_the_fix(self):
        self.period_case()
        self.doc.close()
        text = self.talk(self.fixing(), "Open the period, please.", "YES")
        self.assertIn("I look first.\n", text)
        self.assertIn("The period is open now.\n", text)
        first, second = self.model.asked[:2]
        self.assertEqual((first["fallbacks"], first["output_config"], first["thinking"]["display"]), ("default", {"effort": "medium"}, "updates"))
        self.assertEqual(second["messages"][:1], first["messages"])                       # the conversation only grows
        self.assertEqual([b["type"] for b in second["messages"][1]["content"]], ["thinking", "tool_use"])
        self.assertEqual(second["messages"][2]["content"][0]["tool_use_id"], "toolu_1_0")
        self.assertEqual(next(r for r in self.rows("T001B") if r["BUKRS"] == "1000" and r["MKOAR"] == "+")["TOPE1"], "012")

    def test_a_picture_is_shown_to_claude(self):
        self.talk([[("doctor_look_at_screen", {"window": 1, "picture": True})], "I see."], "Look")
        self.assertEqual(self.model.asked[1]["messages"][-1]["content"][0]["content"][-1]["source"]["media_type"], "image/png")

    def test_what_goes_wrong_is_said_and_the_chat_goes_on(self):
        text = self.talk([401, 404, "REFUSED", "Good."], "a", "b", "c", "d")
        for part in "did not accept your key", "There is no model claude-opus-5-6", "declined to answer", "Good.":
            self.assertIn(part, text)
        self.assertEqual([m["content"] for m in self.model.asked[3]["messages"]], ["a", "b", "d"])

    def test_it_searches_the_web_and_goes_on_after_a_pause(self):
        text = self.talk([{"query": "SAP F5 201"}, "OB52 opens it."], "Look it up")
        self.assertIn("[web search: SAP F5 201]\n", text)
        self.assertIn("OB52 opens it.", text)
        first, second = self.model.asked
        self.assertEqual([m["role"] for m in second["messages"]], ["user", "assistant"])                # resumed without a new message
        self.assertEqual([b["type"] for b in second["messages"][1]["content"]], ["thinking", "server_tool_use", "web_search_tool_result"])
        web = [t for t in first["tools"] if t["name"].startswith("web_")]
        self.assertEqual([t["allowed_callers"] for t in web], [["direct"], ["direct"]])
        self.assertEqual(web[1]["url_sources"], {"client_tool_results": {"type": "none"}})             # no address that was read in SAP

    def test_a_search_that_never_ends(self):
        self.assertIn("does not end", self.talk([{"query": "x"}] * (chat.PAUSES + 1), "Look it up"))

    def test_no_web_search_if_the_user_switched_it_off(self):
        self.look_up = False
        self.talk(["Hi."], "Hello")
        self.assertFalse([t for t in self.model.asked[0]["tools"] if t["name"].startswith("web_")])

    def test_other_models_get_only_what_they_know(self):
        self.talk(["Hi."], "Hello", model="claude-haiku-4-5", effort="")
        self.assertFalse({"thinking", "output_config"} & set(self.model.asked[0]))


del Fixing, Talking


if __name__ == "__main__":
    unittest.main()
