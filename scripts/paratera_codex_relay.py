"""Codex against Paratera through a local relay (the C3 group, second form:
Codex + DeepSeek-V4.1-Flash). Launched by scripts/paratera_codex_relay.sh,
which is what `codex_cli` points at.

Why a relay. With every feature the framework can disable switched off,
Codex still sends one tool of its own on every request, ``request_user_input``
(seen on the wire 2026-12-12; no feature flag removes it). A non-empty tool
list puts DeepSeek-V4.1-Flash in tool-calling mode: it calls the *task* tools,
which exist only as text in the prompt, as native functions; Codex answers
each with ``unsupported call`` inside its own loop, never shows the call to
the framework, and after a few refusals the model writes that the environment
is broken. In the first 267 calls of the plain Codex smoke that was 23
unusable replies and 9 timeouts.

So the relay sits between Codex and Paratera and removes that one tool from
each request (and ``tool_choice`` / ``parallel_tool_calls`` once no tool is
left). Nothing else in the request changes -- Codex's own instructions and its
``text.format`` JSON schema go through untouched -- and the response is
streamed back byte for byte. This puts the group where the other two already
are: the CLI offers the model no tool of its own that it could execute, and
task tools go in ``calls``.

The relay also undoes one Codex-only encoding. ``exp_core.model.strict_schema``
asks the Codex backend for each call's ``arguments`` as a JSON-encoded
*string*, because OpenAI strict structured output rejects free-form objects;
``decode_arguments`` turns the string back into an object. Paratera serves
DeepSeek, which has no strict mode, so the encoding buys nothing here and
costs calls: in the first 32 relayed calls DeepSeek wrote that string as
``""`` or ``status="success",answer="0.0"`` three times, and the run errored.
So in the request's ``text.format`` schema that one property is put back to
``{"type": "object"}`` and ``strict`` is turned off -- the answer shape the
Claude Code and OpenCode groups are already asked for. ``decode_arguments``
accepts an object as it is. Recorded as ``schema_arguments_as_object`` in the
``relay_tools_removed`` event.

Without a tool channel DeepSeek may write its native call markup as text, as
in the OpenCode group; the same conservative conversion applies
(``paratera_opencode.dsml_calls``) and is marked with a
``dsml_calls_converted`` event. One ``relay_tools_removed`` event records what
the relay took out. Living in scripts/, none of this changes code_sha256.
"""
import http.client
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paratera_opencode import dsml_calls, load_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REMOVE = {"request_user_input"}
HOP = {"host", "content-length", "connection", "transfer-encoding",
       "accept-encoding", "keep-alive", "proxy-connection", "upgrade"}
removed_names = []
schema_rewrites = []


def arguments_as_object(body):
    """Put the string-encoded ``arguments`` back to an object (module doc)."""
    fmt = (body.get("text") or {}).get("format")
    if not isinstance(fmt, dict) or fmt.get("type") != "json_schema":
        return body
    try:
        item = fmt["schema"]["properties"]["calls"]["items"]
        current = item["properties"]["arguments"]
    except (KeyError, TypeError):
        return body
    if current.get("type") != "string":
        return body
    body = json.loads(json.dumps(body))
    fmt = body["text"]["format"]
    fmt["schema"]["properties"]["calls"]["items"]["properties"]["arguments"] = {
        "type": "object", "description": "Literal arguments of the call"}
    fmt["strict"] = False
    schema_rewrites.append(1)
    return body


def strip_tools(body):
    body = arguments_as_object(body)
    tools = body.get("tools")
    if not isinstance(tools, list):
        return body
    kept = [t for t in tools if (t.get("name") or (t.get("function") or {}).get("name")) not in REMOVE]
    removed_names.extend(t.get("name") or (t.get("function") or {}).get("name")
                         for t in tools if t not in kept)
    body = dict(body)
    if kept:
        body["tools"] = kept
    else:
        for key in ("tools", "tool_choice", "parallel_tool_calls"):
            body.pop(key, None)
    return body


def make_handler(upstream):
    target = urlsplit(upstream)

    class Relay(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _forward(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            if raw and not self.headers.get("Content-Encoding"):
                try:
                    raw = json.dumps(strip_tools(json.loads(raw))).encode()
                except ValueError:
                    pass
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            headers["Content-Length"] = str(len(raw))
            connection = http.client.HTTPSConnection(target.hostname, target.port or 443,
                                                     timeout=290)
            connection.request(self.command, target.path.rstrip("/") + self.path,
                               body=raw or None, headers=headers)
            response = connection.getresponse()
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() not in HOP:
                    self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = response.read1(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
            self.close_connection = True
            connection.close()

        do_POST = do_GET = _forward

        def log_message(self, *args):
            pass

    return Relay


def main(argv):
    secrets = load_env(ROOT / "configs" / "paratera.env")
    # Paratera's root; the request path Codex sends already starts with /v1.
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(secrets["PARATERA_BASE_URL"]))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1"
    binary = os.environ.get("PARATERA_CODEX_BIN", str(Path.home() / ".local" / "bin" / "codex"))
    if argv[:1] == ["exec"]:
        argv = ["exec",
                "-c", 'model_provider="paratera"',
                "-c", 'model_providers.paratera.name="paratera"',
                "-c", f'model_providers.paratera.base_url="{base}"',
                "-c", 'model_providers.paratera.env_key="PARATERA_API_KEY"',
                "-c", 'model_providers.paratera.wire_api="responses"',
                *argv[1:]]
    env = {**os.environ, "PARATERA_API_KEY": secrets["PARATERA_API_KEY"]}
    process = subprocess.run([binary, *argv], env=env, stdout=subprocess.PIPE)
    server.shutdown()
    out = sys.stdout
    for line in process.stdout.decode("utf-8", "replace").splitlines(keepends=True):
        try:
            event = json.loads(line) if line.startswith("{") else None
        except ValueError:
            event = None
        item = (event or {}).get("item") or {}
        if event and item.get("type") == "agent_message":
            calls = dsml_calls(item.get("text") or "")
            if calls is not None:
                item["text"] = json.dumps({"calls": calls, "done": False, "answer": ""},
                                          ensure_ascii=False)
                out.write(json.dumps(event, ensure_ascii=False) + "\n")
                out.write(json.dumps({"type": "dsml_calls_converted", "count": len(calls)}) + "\n")
                continue
        if event and event.get("type") == "turn.completed":
            out.write(json.dumps({"type": "relay_tools_removed",
                                  "names": sorted(set(n for n in removed_names if n)),
                                  "requests": len(removed_names),
                                  "schema_arguments_as_object": len(schema_rewrites)}) + "\n")
        out.write(line)
    out.flush()
    return process.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
