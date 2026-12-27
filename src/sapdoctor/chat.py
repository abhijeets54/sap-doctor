"""sap-doctor chat: SAP Doctor without Claude Desktop, in a terminal, with your own access to a model.

The conversation only grows: nothing in it is changed or left out later, which some models check.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, replace

from . import __version__
from .app import Doctor
from .approval import Approvals, in_terminal
from .errors import DoctorError, ReadFailed, Refused
from .settings import Settings
from .tools import INSTRUCTIONS, TOOLS, answer, outcome, run, wrong_arguments

SYSTEM = INSTRUCTIONS + """
You talk to the user in a terminal, so write short plain text without Markdown and without tables. Say the cause first.
Here the user reads and decides a fix as soon as you call doctor_propose_fix or doctor_extend_fix. Their decision is in the next
answer of doctor_start_fix or doctor_fix_step."""
STEPS = 60                              # tool calls for one message of the user, then the user is asked
# These write short notes between their steps when they are asked to.
WITH_NOTES = ("claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5", "claude-mythos-5")
LOST = "NO_ANSWER"
PAUSES = 10                             # how often a search of the model may go on after a pause
# Claude's own web search. It opens only pages that it found, or that the user named; never an address that was read in SAP.
WEB = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 8, "allowed_callers": ["direct"]},
       {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 6, "max_content_tokens": 20000, "allowed_callers": ["direct"],
        "url_sources": {"client_tool_results": {"type": "none"}}}]


@dataclass
class Call:
    id: str
    name: str
    args: dict | None                   # None: the model wrote something that is no JSON


class Claude:
    """Claude, through Anthropic's own package."""

    def __init__(self, own: dict):
        try:
            import anthropic
        except ImportError:
            raise Refused("NO_PACKAGE", f"For Claude, install Anthropic's package once:  \"{sys.executable}\" -m pip install anthropic"
                          ) from None
        self.api, self.model, self.messages = anthropic, own.get("model") or "claude-opus-5-6", []
        key = os.environ.get(own.get("key_from") or "ANTHROPIC_API_KEY")
        self.client = anthropic.Anthropic(**{k: v for k, v in (("api_key", key), ("base_url", own.get("address"))) if v})
        self.tools = [{"name": n, "description": d, "input_schema": s, "eager_input_streaming": True} for n, (d, s, _) in tools().items()] + (WEB if own.get("look_up") else [])
        self.more = {"output_config": {"effort": own["effort"]}} if own.get("effort") else {}
        self.betas = ["server-side-fallback-2026-07-01"]
        if self.model.startswith(WITH_NOTES):
            self.more["thinking"] = {"type": "adaptive", "display": "updates"}
            self.betas.append("thinking-display-updates-2026-08-18")

    def hear(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def give(self, answers: list[tuple[Call, dict]]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call.id, "is_error": got["isError"], "content": [self._part(p) for p in got["content"]]}
            for call, got in answers]})

    @staticmethod
    def _part(part: dict) -> dict:
        return part if part["type"] == "text" else {
            "type": "image", "source": {"type": "base64", "media_type": part["mimeType"], "data": part["data"]}}

    def think(self, say) -> list[Call]:
        """One answer of the model. Its text goes to say() as it arrives; what it wants to do comes back."""
        api, unread, pauses = self.api, 0, 0
        while True:
            said = False
            try:
                with self.client.beta.messages.stream(
                        model=self.model, max_tokens=64000, system=SYSTEM, tools=self.tools, messages=self.messages,
                        cache_control={"type": "ephemeral"}, fallbacks="default", betas=self.betas, **self.more) as stream:
                    for event in stream:
                        words = getattr(event, event.type, "") if event.type in ("text", "thinking") else ""
                        if words:
                            say(words)
                            said = True
                        elif event.type == "content_block_stop":
                            if said:
                                say("\n")
                                said = False
                            if event.content_block.type == "server_tool_use":            # the user sees what goes out
                                self._searches(event.content_block, say)
                    done = stream.get_final_message()
                calls = self._understood(done)
                if done.stop_reason != "pause_turn":
                    return calls
                pauses += 1                                      # the search goes on where it stopped
                if pauses > PAUSES:
                    raise ReadFailed(LOST, "The search on the web does not end. Type new to start again; the open case is kept.")
            except TypeError as exc:
                if "authentication" not in str(exc):
                    raise
                raise Refused("NO_KEY", "There is no access to Claude yet. Sign in once with  ant auth login  or put a key into the "
                                        "environment variable ANTHROPIC_API_KEY.") from None
            except ValueError:                                   # a tool call that is no JSON: ask for the same answer again
                unread += 1
                if unread == 3:
                    raise ReadFailed(LOST, "Claude's answer could not be read. Say it again.") from None
            except (api.AuthenticationError, api.PermissionDeniedError) as exc:
                raise ReadFailed(LOST, f"Claude did not accept your key: {exc.message}") from None
            except api.NotFoundError:
                raise ReadFailed(LOST, f"There is no model {self.model} for your key. Change it under [chat] in the settings.") from None
            except api.RateLimitError:
                raise ReadFailed(LOST, "Too many requests for your key. Wait a minute, then say it again.") from None
            except api.APIStatusError as exc:
                off = " To work without the web, set look_up = false under [reading] in the settings." \
                    if re.search(r"web.?(search|fetch)", str(exc.message)) else ""
                raise ReadFailed(LOST, f"Claude answered with an error: {exc.message}{off}") from None
            except api.APIConnectionError:
                raise ReadFailed(LOST, "Claude cannot be reached. Check the internet connection, then say it again.") from None

    @staticmethod
    def _searches(block, say) -> None:
        asked = block.input or {}
        say(f"[{block.name.replace('_', ' ')}: {asked.get('query') or asked.get('url') or ''}]\n")

    def _understood(self, done) -> list[Call]:
        if done.stop_reason == "refusal":
            if isinstance(self.messages[-1]["content"], str):
                self.messages.pop()
            raise ReadFailed(LOST, "Claude declined to answer this. Say it in another way, or type new to start again.")
        if done.stop_reason == "model_context_window_exceeded":
            raise ReadFailed(LOST, "This conversation is too long. Type new to start again; the open case is kept.")
        self.messages.append({"role": "assistant", "content": done.content})
        whole = done.stop_reason == "tool_use"                   # any other end may have cut a call off in the middle
        return [Call(b.id, b.name, dict(b.input) if whole and isinstance(b.input, dict) else None)
                for b in done.content if b.type == "tool_use"]


class Compatible:
    """Every service with the same interface as OpenAI's chat completions, also a model on your own computer."""

    def __init__(self, own: dict):
        if not own.get("address") or not own.get("model"):
            raise Refused("NO_ADDRESS", "Under [chat] in the settings, give the address of the service, such as "
                                        "\"http://localhost:11434/v1\", and the model.")
        self.url, self.model = own["address"].rstrip("/") + "/chat/completions", own["model"]
        self.key = os.environ.get(own.get("key_from") or "", "")
        self.messages = [{"role": "system", "content": SYSTEM}]
        self.tools = [{"type": "function", "function": {"name": n, "description": d, "parameters": s}} for n, (d, s, _) in tools().items()]

    def hear(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def give(self, answers: list[tuple[Call, dict]]) -> None:
        for call, got in answers:
            text = "\n".join(p["text"] if p["type"] == "text" else "(a picture, which cannot be shown here)" for p in got["content"])
            self.messages.append({"role": "tool", "tool_call_id": call.id, "content": text})

    def think(self, say) -> list[Call]:
        body = json.dumps({"model": self.model, "messages": self.messages, "tools": self.tools}).encode()
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {self.key}"} if self.key else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url, body, headers), timeout=900) as reply:
                message = json.load(reply)["choices"][0]["message"]
        except urllib.error.HTTPError as exc:
            raise ReadFailed(LOST, f"The model answered with error {exc.code}: {exc.read(500).decode('utf-8', 'replace')}") from None
        except (OSError, ValueError, LookupError, TypeError) as exc:
            raise ReadFailed(LOST, f"No answer from {self.url}: {exc}") from None
        wanted = message.get("tool_calls") or []
        self.messages.append({"role": "assistant", "content": message.get("content") or "", **({"tool_calls": wanted} if wanted else {})})
        if message.get("content"):
            say(message["content"] + "\n")
        return [Call(c["id"], c["function"]["name"], self._read(c["function"].get("arguments"))) for c in wanted]

    @staticmethod
    def _read(arguments) -> dict | None:
        try:
            found = json.loads(arguments or "{}") if not isinstance(arguments, dict) else arguments
        except ValueError:
            return None
        return found if isinstance(found, dict) else None


def tools() -> dict:
    """Everything except waiting: here an answer may take as long as it needs."""
    return {n: t for n, t in TOOLS.items() if n != "doctor_wait"}


class Here(Approvals):
    """The user is already in front of this terminal, so a fix is shown and decided right here."""
    ask_user = staticmethod(input)

    def ask(self, plan: dict, case: dict) -> str:
        if super().ask(plan, case) == "away":
            return "away"
        print("\n" + "=" * 100)
        while in_terminal(self, plan["id"], self.ask_user):
            print("Type YES or NO.")
        print("=" * 100)
        return "here"


class Conversation:
    def __init__(self, doctor: Doctor, new_model, say=None):
        self.doctor, self.new_model, self.model = doctor, new_model, new_model()
        self.say = say or (lambda text: print(text, end="", flush=True))

    def work(self, text: str, ask=input) -> None:
        """Everything between a message of the user and the moment when it is their turn again."""
        self.model.hear(text)
        steps = 0
        while calls := self.model.think(self.say):
            answers, stopped = [], False
            for call in calls:
                try:
                    answers.append((call, answer({"error": "STOPPED", "message": "The user stopped the work."}, True) if stopped
                                    else self.do(call)))
                except KeyboardInterrupt:                    # every call needs an answer, or the conversation cannot go on
                    stopped = True
                    answers.append((call, answer({"error": "STOPPED", "message": "The user stopped this. SAP may still have done it."},
                                                 True)))
            self.model.give(answers)
            if stopped:
                raise KeyboardInterrupt
            steps += len(calls)
            if steps >= STEPS:
                if ask(f"\n{steps} steps so far. Go on? [Enter: yes, n: no] ").strip().casefold().startswith("n"):
                    return
                steps = 0

    def do(self, call: Call) -> dict:
        if call.name not in tools():
            return answer({"error": "UNKNOWN_TOOL", "message": f"There is no tool {call.name}."}, True)
        wrong = "the arguments were cut off or are no JSON" if call.args is None else wrong_arguments(call.name, call.args)
        if wrong:
            return answer({"error": "BAD_ARGUMENTS", "message": wrong}, True)
        self.say(f"[{call.name.removeprefix('doctor_').replace('_', ' ')}]\n")
        return outcome(call.name, lambda: run(self.doctor, call.name, call.args))


def chat(settings: Settings, ask=input, link=None) -> int:
    from .cli import Progress
    own = {**settings.chat, "look_up": settings.look_up}
    kind = Compatible if own.get("provider") == "openai" else Claude
    settings = replace(settings, approval="terminal")
    doctor = Doctor(settings, link)
    doctor.fixer.approvals, doctor.fixer.patience, doctor.notes = Here(settings), 0, Progress()
    try:
        talk = Conversation(doctor, lambda: kind(own))
        print(f"SAP Doctor {__version__} with {talk.model.model}. What SAP shows is sent to this model.\n"
              "Say what went wrong, for example: Look at my SAP screen. What is wrong?\n"
              "Ctrl+C stops the work, new starts a new conversation, exit ends it.")
        while True:
            text = ask("\nYou: ").strip()
            if text.casefold() in ("exit", "quit"):
                return 0
            if text.casefold() == "new":
                talk = Conversation(doctor, lambda: kind(own))
                print("New conversation. An open case is kept.")
            elif text:
                try:
                    talk.work(text, ask)
                except DoctorError as exc:
                    print(f"\n{exc}")
                except KeyboardInterrupt:
                    print("\nStopped.")
    finally:
        doctor.close()
