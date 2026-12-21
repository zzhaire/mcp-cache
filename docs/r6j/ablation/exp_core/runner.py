"""Bounded task agent using a real MCP HTTP connection and benchmark oracles."""
import argparse
import hashlib
import json
import keyword
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import time
import traceback
import uuid
import requests
from ours import intent_cache
from exp_core.model import generate, input_accounting
from exp_core.settings import MODEL_BACKEND
from exp_core.runtime import Runtime, failure_result
from exp_core.access import Access
from exp_core.redaction import redact
from exp_core.read_observation import ReadObservation, fingerprint
from exp_core.methods import ARM_NAMES, METHOD_INFO, policy_sha256, resolve_arm
from exp_core.scheduler import Scheduler
from exp_core.lab.budget import FLOOR as STEP_FLOOR
from exp_core.lab.budget import resolve as resolve_step_budget
from exp_core.lab.budget import setting as step_budget_setting
from exp_core.lab.session import TaskScopes
from exp_core.lab.factors import DeliveryAudit, degrade_contract
from exp_core.lab.world import served_entry
from exp_core.scheduler_policy import apply_to_arm
from exp_core.settings import CONTRACTS, DATA, ROOT, RESULTS, SCRATCH
from related_work.gateway.retrieval import SEARCH_SPEC as GATEWAY_SEARCH_SPEC
from related_work.gateway.retrieval import SEARCH_TOOL as GATEWAY_SEARCH
from ours.disclosure import (EXPAND, disclose, expand_result, signature,
                             filtered, signature_result, warm)
from ours.publication import reasked as reasked_reads
from ours.publication import (collect_completed_writes, collect_operations,
                              collect_references,
                              ahead_item, asks_recheck, choose_prefetch, clauses,
                              collect_replacements,
                              REPLACEMENTS_PREFACE,
                              dedupe_result, publishable, version_of,
                              reference_large_repeat, about, related)

def note_ahead_recall(row):
    """The model called a read whose value the host had just fetched ahead and
    shown: the read ahead did not spare a call."""
    row["prefetch_recalled"] += 1


READS = {"cat", "diff", "du", "find", "grep", "ls", "pwd", "tail", "wc"}


def code_sha256(root=ROOT):
    """Hash all executable modules and contracts, including method definitions."""
    root = Path(root)
    paths = [root / "run", root / "pyproject.toml"]
    for package in ("exp_core", "related_work", "ours", "data"):
        paths.extend((root / package).rglob("*.py"))
    paths.extend((root / "exp_core" / "contracts").glob("*.json"))
    paths.extend((root / "ours").glob("*.schema.json"))
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        digest.update(str(path.relative_to(root)).encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


APP_TOOLS = [{
    "name": "api_call",
    "description": "Call one original AppWorld API. First explore api_docs. Example: "
        '{"app":"api_docs","api":"show_api_descriptions","arguments":{"app_name":"spotify"}}. '
        "Use show_app_descriptions with {} and show_api_doc with app_name, api_name. "
        "Get supervisor profile/passwords via supervisor APIs. "
        "Complete task via supervisor.complete_task(answer=...).",
    "parameters": {"type": "object", "properties": {
        "app": {"type": "string"}, "api": {"type": "string"},
        "arguments": {"type": "object"}}, "required": ["app", "api", "arguments"]}}]


class MCP:
    def __init__(self, port, trace):
        self.url = f"http://127.0.0.1:{port}/mcp"
        self.trace = trace
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json, text/event-stream"})
        self.metrics = {"mcp_requests": 0, "mcp_requests_catalog": 0, "request_body_bytes": 0,
                        "response_body_bytes": 0, "mcp_wait_s": 0}
        self.request_id = 0

    def rpc(self, method, params=None, control=False):
        self.request_id += 1
        body = {"jsonrpc": "2.0", "id": self.request_id, "method": method, "params": params or {}}
        data = json.dumps(body).encode()
        start = time.monotonic()
        response = self.session.post(self.url, data=data,
                                     headers={"Content-Type": "application/json"}, timeout=120)
        elapsed = time.monotonic() - start
        response.raise_for_status()
        value = response.json()
        with self.trace.open("a") as output:
            output.write(json.dumps({"kind": "mcp", "method": method, "control": control,
                                    "elapsed_s": elapsed, "request_body_bytes": len(data),
                                    "response_body_bytes": len(response.content),
                                    "request": redact(body), "response": redact(value)}) + "\n")
        if not control:
            self.metrics["mcp_requests"] += 1
            if method == "tools/call" and (params or {}).get("name") in (
                    "lab_list_tools", "lab_list_and_subscribe"):
                self.metrics["mcp_requests_catalog"] += 1
            self.metrics["request_body_bytes"] += len(data)
            self.metrics["response_body_bytes"] += len(response.content)
            self.metrics["mcp_wait_s"] += elapsed
        if "error" in value:
            raise RuntimeError(str(value["error"]))
        return value["result"]

    def initialize(self):
        result = self.rpc("initialize", {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": "mcp-smoke", "version": "0.1"}}, control=True)
        self.session.headers["MCP-Protocol-Version"] = result["protocolVersion"]
        response = self.session.post(self.url, json={
            "jsonrpc": "2.0", "method": "notifications/initialized"},
            headers={"Content-Type": "application/json"}, timeout=30)
        response.raise_for_status()

    def tool(self, name, arguments, control=False):
        result = self.rpc("tools/call", {"name": name, "arguments": arguments}, control)
        if result.get("isError"):
            raise RuntimeError(str(result.get("content")))
        if "structuredContent" in result:
            return result["structuredContent"]
        return json.loads(next(x["text"] for x in result["content"] if x["type"] == "text"))


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_server(process, port):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("MCP server failed to start")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.1):
                return
        except OSError:
            time.sleep(.1)
    raise RuntimeError("MCP server startup timed out")


def avoidable_repeat(ledger, identity, auth_epoch, data_epoch, recheck):
    """Legacy epoch filter for reproducing v1. Never sufficient for v2."""
    seen = ledger.get(identity)
    return seen is not None and seen == (auth_epoch, data_epoch) and not recheck


def readonly(dataset, name, arguments):
    if dataset == "bfcl":
        return name in READS
    return (arguments.get("app") == "api_docs" and arguments.get("api") in {
        "show_app_descriptions", "show_api_descriptions", "show_api_doc", "search_api_docs"})


def evaluate_bfcl(decoded, truth, entry, run_id):
    from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_checker import multi_turn_checker
    return multi_turn_checker(decoded, truth["ground_truth"], entry,
                              "multi_turn_base", "smoke_" + run_id)


def resolve_policy(method, override=None):
    """Resolve a method name to its executable policy; explicit overrides win."""
    try:
        policy = resolve_arm(method)
    except KeyError:
        if override is None:
            raise
        # Legacy scientist candidates use a free-form label; keep the old
        # full M1–M4 baseline and apply only the candidate's explicit fields.
        policy = resolve_arm("rw_merchant")
        policy["arm"] = method
    if override is not None:
        policy.update(override)
    # A scheduler spec (preset name, file or dict) becomes a full validated policy.
    return apply_to_arm(policy)


def active_time(task_time_s, queue_wait_s):
    """Task time with model queue wait removed; never negative."""
    return max(0.0, float(task_time_s) - float(queue_wait_s or 0))


# The Claude CLI attaches notes about the machine it runs on (today's date, the
# signed-in account's e-mail address, the working directory) to every call and
# has no switch for it. A dataset has its own dates and identities, so every
# arm is told, in the same words, that those notes are not part of the task.
RELAY_NOTE = ("" if MODEL_BACKEND != "claude" else
              "The program that relays this conversation may attach notes about its "
              "own machine (a current date, an account e-mail address, a working "
              "directory). They are not part of the task: never use them as today's "
              "date, as the user's identity or in a tool argument. Dates, names and "
              "addresses come only from the user's messages and from tool results. ")
# The Codex CLI runs the model in a read-only sandbox and offers tools of its
# own that cannot all be switched off (agents, user input). gpt-6-luna took
# them for the task's tool list in about one run in seven of the 2026-12-04
# smoke runs ("the available tools do not include ...", "this session is
# read-only") and gave up a turn it could have done, in every arm alike.
if MODEL_BACKEND == "codex":
    RELAY_NOTE = ("The program that relays this conversation runs you in a read-only "
                  "sandbox and may offer tools of its own. Neither limits the task: "
                  "every tool listed below is available in every turn through the "
                  "calls array, even when it is absent from your own tool list. ")


# Every arm is told not to repeat a read whose result the conversation already
# shows, the baseline included, so the baseline reuses a value because it was
# told to as much as because it chose to. Leaving the sentence out separates
# the two: in the vocabulary of the 2026-12-09 review the ordinary baseline,
# which carries the sentence, is B0-P, and the arm without it is B0. The option
# ``reuse_hint`` does it per run and is recorded in the row and in the run
# configuration hash, so use that; MCP_NO_REUSE_HINT=1 only moves the default
# and leaves no trace in the result, which is how the 11-30 runs were made.
REUSE_HINT = ("If a tool result for the same tool and arguments is already present "
              "in this conversation, do not call it again unless you have evidence "
              "the state changed or the user explicitly asks you to re-confirm that "
              "exact read. ")
REUSE_HINT_DEFAULT = os.environ.get("MCP_NO_REUSE_HINT") != "1"
COMPACTED = {"role": "system", "content":
             "Earlier turns are kept as question and answer only; their tool results "
             "are no longer in this conversation."}


def protocol_text(dataset, supervisor=None):
    """Benchmark protocol sentences shared by every arm."""
    if dataset == "appworld":
        return (
            " This is an AppWorld task. Read the task with api_call "
            "app=supervisor api=show_active_task. Most app APIs need a "
            "token: read supervisor.show_account_passwords, then call "
            "api_call app=<app> api=login with username and password to get "
            "access_token for that app. When every requirement is met, call "
            "api_call app=supervisor api=complete_task, with answer only if "
            "the task asks a question; do not set done before complete_task "
            "reports the task is complete.")
    if dataset == "bfcl":
        return (
            " This benchmark requires at least one real tool call in every "
            "original user turn; a turn with no tool call is invalid even when "
            "the answer looks derivable from earlier results.")
    return ""


GATEWAY_RECOMMEND = "gateway_tool_search"
GATEWAY_HOW = (
    "Available tools. The gateway recommended the tools below for this conversation; "
    "use " + GATEWAY_SEARCH + " with {\"query\": \"...\"} to find other tools by "
    "describing what you need. Its results arrive in the next message and can be "
    "called from then on.\n")


def unknown_tool_result(name, tools):
    """Error payload for a tool name outside the exposed catalog."""
    return {"error": f"Unknown tool name '{name}'. Valid tool names: "
                     + ", ".join(tool["name"] for tool in tools)}


_TOOL_FAILURE_CLAIM = re.compile(
    r"\bunsupported\b|\bnot\s+supported\b|\breturned\s+(?:an?\s+)?['\"]?error\b"
    r"|\bfailed\s+with\b|\brejected\s+the\s+request\b"
    r"|\btools?\s+(?:are|were|is|was)\s+unavailable\b", re.IGNORECASE)


def claims_tool_failure(answer):
    """True when the answer attributes an outcome to tool failure."""
    return bool(_TOOL_FAILURE_CLAIM.search(answer))


def done_correction(dataset, turn_index, original_turn_count, turn_calls, answer,
                    executed_ok, executed_failed, unknown_attempts,
                    publish_operations, grounding_corrections, protocol_corrections):
    """Correction a done answer must receive before its turn may end."""
    if (publish_operations and not executed_failed and not unknown_attempts
            and claims_tool_failure(answer) and grounding_corrections < 2):
        names = ", ".join(sorted(executed_ok)) or "(none)"
        return "grounding", (
            "Runtime execution log check: no tool call in this run returned an "
            "error, and no tool name was rejected. Tools that returned results: "
            f"{names}. Do not report a tool failure that did not occur. Continue "
            "the task with the listed tools, or finish without claiming failures.")
    if (dataset == "bfcl" and turn_index < original_turn_count and not turn_calls
            and protocol_corrections < 1):
        return "bfcl", (
            "This benchmark requires at least one real tool call in every original "
            "user turn. Answering without any tool call makes this turn invalid. "
            "Call the tool needed for this turn now, then set done=true.")
    return None, ""


def run_task(dataset, task_id, model, method, output_dir, max_steps=16, policy=None,
             delay_ms=0, jitter_ms=0, seed=20261116, case_id=None, scenario=None,
             augmented=False, case_split=None, augmentation=None,
             run_config_sha256=None, dataset_sha256=None, suite_sha256=None,
             task_sha256=None, lab_options=None):
    # One budget per user turn: the configured count, or this task's own
    # reference solution. It reads the task, never the method, so both arms of
    # a case get the same number (exp_core.lab.budget).
    step_budget = max_steps
    max_steps = resolve_step_budget(max_steps, dataset, task_id)
    # Lab experiment factors, identical for every method: how often the agent
    # framework asks for the tool list, how much of the contract hosts are
    # given, whether the agent is told not to repeat a read the conversation
    # already shows, and whether deliveries are audited against the server.
    lab_options = {"listing": "per_turn", "contract": "full", "audit": False,
                   "reuse_hint": REUSE_HINT_DEFAULT, **(lab_options or {})}
    lab = dataset == "lab"
    read_observation = ReadObservation() if lab and lab_options.get("observe_reads") else None
    if read_observation:
        lab_options["audit"] = True
    virtual = {"now": 0}  # the lab world's clock, refreshed at every decision step
    lab_clock = {"clock": lambda: virtual["now"]} if dataset == "lab" else {}
    run_id = uuid.uuid4().hex
    output_dir.mkdir(parents=True, exist_ok=True)
    trace = output_dir / f"{run_id}.jsonl"
    arm_policy = resolve_policy(method, policy)
    row = {"run_id": run_id, "case_id": case_id, "dataset": dataset,
           "task_id": task_id, "scenario": scenario, "augmented": augmented,
           "model": model, "method": method, "arm": arm_policy["arm"],
           "split": None, "status": "running",
           "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
           "cached_input_tokens": 0, "reasoning_output_tokens": 0,
           "task_success": None, "transport": "localhost Streamable HTTP",
           "model_backend": f"{MODEL_BACKEND} subprocess (includes CLI system context)",
           "max_steps_per_turn": max_steps, "step_budget": step_budget,
           "policy": arm_policy,
           "delay_ms": delay_ms, "jitter_ms": jitter_ms, "seed": seed,
           "logical_tool_calls": 0,
           "publish_events": 0, "publish_bytes": 0, "publish_results_count": 0,
           "publish_operations_count": 0, "publish_empty_state_events": 0,
           "grounding_corrections": 0, "protocol_corrections": 0, "deferred_done": 0, "unwrapped_final": 0,
           "published_results_used": 0,
           "published_only_steps": 0, "published_cache_hits": 0,
           "exact_repeat_calls": 0,
           "audit_time_s": 0.0, "repeat_version": 2, "read_calls": 0, "avoidable_repeat_reads": None,
           "necessary_repeat_reads": None, "unverified_repeat_reads": None,
           "context_dedup_saved_bytes": 0, "context_dedup_events": 0,
           "catalog_expand_calls": 0, "catalog_expand_on_call": 0,
           "catalog_expanded_tools": 0, "catalog_index_bytes": 0,
           "catalog_hidden_tools": 0,
           "large_repeat_saved_bytes": 0, "large_repeat_events": 0,
           "task_time_s": None, "active_time_s": None,
           "api_inference_requests": None,
           "inference_observability": "CLI completed turns only; underlying API requests unobserved"}
    row["run_config_sha256"] = run_config_sha256
    row["dataset_sha256"] = dataset_sha256
    row["suite_sha256"] = suite_sha256
    # This case's own task definition. The suite fingerprint covers the whole
    # selection; this one says which world *this* row ran against, so a
    # rebuilt task cannot pass for the version a table was built on.
    row["task_sha256"] = task_sha256
    row["method_info"] = METHOD_INFO.get(arm_policy["arm"], {
        "reproduction_status": "development_candidate"})
    row["policy_sha256"] = policy_sha256(arm_policy)
    row["augmented"] = bool(augmentation) or augmented
    if augmentation:
        row["augmentation_sha256"] = hashlib.sha256(augmentation.encode()).hexdigest()
    row["runtime_source_sha256"] = hashlib.sha256((ROOT / "exp_core/runtime.py").read_bytes()).hexdigest()
    row["access_contract_sha256"] = hashlib.sha256((CONTRACTS / "access.json").read_bytes()).hexdigest()
    row["execution_source_sha256"] = row["code_sha256"] = code_sha256(ROOT)
    if case_split is not None:
        row["split"] = case_split
    else:
        manifest = json.loads((DATA / "manifest.json").read_text())
        row["split"] = "dev" if task_id in manifest["datasets"][dataset]["dev"] else "heldout"
    # Two-stage disclosure state. The catalog is a host store (that is what M1
    # is), so one set serves every agent of a task, like the listing itself.
    disclosure_mode = arm_policy.get("catalog_disclosure")
    two_stage = disclosure_mode in {"two_stage", "two_stage_warm"}
    warm_start = disclosure_mode == "two_stage_warm"
    # Pure partial disclosure: a narrower listing in the preamble, and no way
    # to ask for the rest, so it spends no extra step. Calls are still checked
    # against the whole catalog -- the host does know every tool -- so a tool
    # left out costs a wrong-argument retry at worst, never the task.
    relevance = disclosure_mode == "relevance"
    # MCP Gateway (rw_gateway): the model is shown the gateway's Tool Search
    # tool and the tools it has recommended so far. The host asks it once per
    # user turn with the user's words, and the agent may ask again; every ask
    # is a request to the server. Recommended tools stay shown, as the search
    # results would stay in the conversation.
    gateway = disclosure_mode == "gateway_search"
    answer_cache = None
    row["answer_cache_hits"] = row["answer_cache_inserts"] = 0
    row["answer_cache_events"] = []
    if arm_policy.get("answer_cache"):
        if dataset != "lab":
            raise ValueError("the merchant arm runs on lab tasks only")
        from related_work.merchant.answer_cache import AnswerCache
        from related_work.models import embedder, reranker
        answer_cache = AnswerCache(embedder(), reranker())
    gateway_tools = set()
    row["gateway_searches_host"] = row["gateway_searches_agent"] = 0
    row["gateway_tools_shown"] = 0
    expanded_tools = set()
    called_tool_names = set()
    scheduler_policy = arm_policy.get("scheduler")
    client_only = (scheduler_policy or {}).get("ttl", {}).get("client_only")
    reuse_hint = REUSE_HINT
    if client_only is not None:
        from ours.client_reuse import LIVE_HINT, eligible_history
        reuse_hint = LIVE_HINT
    if scheduler_policy:
        runtime = Scheduler(scheduler_policy, disabled=arm_policy["disabled_modules"],
                            m4_failure_only=arm_policy["m4_failure_only"], seed=seed,
                            **lab_clock)
        row["scheduler_preset"] = scheduler_policy.get("preset")
        row["scheduler_policy_sha256"] = policy_sha256(scheduler_policy)
        row["scheduler_source_sha256"] = hashlib.sha256(
            (ROOT / "exp_core/scheduler.py").read_bytes()).hexdigest()
        publish_cfg = scheduler_policy["publish"]
        reference_limit = min(3, publish_cfg["max_items"])
        operation_limit = publish_cfg["max_items"]
        publish_mode = publish_cfg["mode"]
        publish_select = publish_cfg["select"]
        publish_focus = publish_cfg.get("focus", "all")
        disclose_all = publish_cfg.get("disclose_all", False)
        publish_block = publish_cfg.get("block", "append")
        publish_order = publish_cfg.get("order", "recent")
        publish_match = publish_cfg.get("match", "v1")
        publish_done = publish_cfg.get("completed_writes", "none")
        publish_covered = publish_cfg.get("covered", False)
        prefetch_cfg = scheduler_policy["prefetch"]
        skip_seen = prefetch_cfg.get("skip_seen", False)
        confirm_ahead = ((scheduler_policy.get("session") or {}).get("confirm_sign_in")
                         == "turn_ahead")
        full_max_bytes = publish_cfg["full_max_bytes"]
        ops_first = publish_cfg["ops_first"]
        failure_form = publish_cfg["failure_form"]
    else:
        runtime = Runtime(disabled=arm_policy["disabled_modules"],
                          ttl=arm_policy["ttl_seconds"],
                          m4_failure_only=arm_policy["m4_failure_only"], **lab_clock)
        reference_limit, operation_limit = 3, 20
        publish_mode, full_max_bytes, ops_first = "ref_only", 0, False
        publish_select, publish_focus, publish_block = "current_turn", "all", "append"
        disclose_all = False
        publish_match = "v1"
        publish_covered = False
        prefetch_cfg = {"enabled": False}
        skip_seen = False
        confirm_ahead = False
        failure_form = "verbatim"
    # Evaluation switch: compare every cache hit with the backend through an
    # unmetered control call. It never changes what the agent sees.
    shadow_verify = bool(scheduler_policy and arm_policy.get("eval_shadow_verify"))
    row["eval_shadow_verify"] = shadow_verify
    published_identities, used_published, seen_results = set(), set(), set()
    # Large results are handed to the model once (scheduler arms only).
    seen_large = {}
    large_repeat_min_bytes = ((arm_policy.get("scheduler") or {}).get("publish") or {}).get(
        "large_repeat_min_bytes", 0)
    visible_identities, called_identities = set(), set()
    # Version of each read result the conversation shows, and every read the
    # agent has made (for reading ahead): identity -> name, arguments, turns.
    visible_versions, read_history = {}, {}
    row["prefetch_reads"] = row["prefetch_requests"] = row["prefetch_published"] = 0
    row["sign_in_confirm_reads"] = row["sign_in_confirm_requests"] = 0
    row["prefetch_recalled"] = 0
    selector = (scheduler_policy or {}).get("publish", {}).get("intent_selector")
    if selector:
        if prefetch_cfg.get("enabled") or publish_select != "replaces_call":
            raise ValueError("intent selector requires direct publication without prefetch")
        row["selection_log"] = []
    row["renewed_reads"] = 0
    row["prefetch_skipped_seen"] = 0
    # Reading ahead pays only when it spares the agent its round of reads. With
    # ``prefetch.pause_after`` set, that many turns in a row in which the host
    # read ahead and the agent still made reads of its own pause reading ahead:
    # for one turn, then two, four, eight; a turn it did spare starts over.
    pause_after = prefetch_cfg.get("pause_after", 0)
    ahead_gate = {"misses": 0, "pause": 1, "until": -1}
    # ``prefetch.shadow_first``: reading ahead starts as a rehearsal. The host
    # only notes what it would have read; when every read the agent then makes
    # in the turn was one of those, or one the host already held a current
    # result for, reading ahead would have spared it the turn's reads, and it
    # is switched on. ``pause_after`` misses in a row switch it back to the
    # rehearsal (instead of a timed pause), which costs no request.
    shadow_first = bool(prefetch_cfg.get("shadow_first", False))
    ahead_gate["live"] = not shadow_first
    row["prefetch_shadowed"] = row["prefetch_shadow_turns"] = 0
    row["prefetch_switched_on"] = 0
    row["prefetch_paused_turns"] = 0
    # Who made each write that was applied (operation id -> agent): a write is
    # in its maker's conversation, the others have to be told.
    write_makers = {}
    # Operations the host started itself when reading ahead: their failures are
    # not something the agent attempted.
    host_operations = set()
    row["publish_completed_writes_count"] = 0
    # Ordered most-recent-first; the augmentation turn names up to three.
    recent_reads = []
    feed = None
    revision = False
    if scheduler_policy and scheduler_policy["invalidation"].get("change_feed"):
        if (not lab or lab_options["contract"] != "full" or arm_policy["server_cache_ttl"]
                or arm_policy.get("server_list_cache_ttl") or os.name != "posix"):
            raise ValueError("change_feed needs the local lab, full contract and uncached server")
        revision = scheduler_policy["invalidation"]["change_feed"] == "local_revision"
        if revision:
            from exp_core.lab.revision import RevisionFeed
            feed = RevisionFeed()
            row["transport"] += " + local revision slot"
            row["evidence_notices"] = 0
        else:
            from exp_core.lab.change_feed import ChangeFeed
            feed = ChangeFeed()
            row["transport"] += " + ordered local change pipe"
    port = free_port()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    server_log = (SCRATCH / f"server-{run_id}.log").open("w")
    launch = feed.launch if feed else subprocess.Popen
    server_command = [sys.executable, "-m", "exp_core.adapters.server", "--port", str(port),
                      "--delay-ms", str(delay_ms), "--jitter-ms", str(jitter_ms),
                      "--seed", str(seed),
                      "--response-cache-ttl", str(arm_policy["server_cache_ttl"]),
                      "--response-cache-list-ttl",
                      str(arm_policy.get("server_list_cache_ttl", 0))]
    try:
        process = launch(server_command, stdout=server_log, stderr=server_log, cwd=ROOT)
    except BaseException:
        server_log.close()
        raise
    start = time.monotonic()
    client = MCP(port, trace)
    try:
        wait_server(process, port)
        client.initialize()
        info = client.tool("benchmark_init", {
            "dataset": dataset, "task_id": task_id, "run_id": run_id}, control=True)
        setup_end = time.monotonic()
        if lab:
            # The lab server's catalog is listed at the start of every user turn,
            # as a host does at the start of every agent run (see the turn loop).
            tools, lab_catalog_version, lab_step = [], None, 0
        else:
            # Both policies use the normal one-time catalog fetch; no artificial re-listing.
            runtime.catalog(client.url, "adapter-v1", lambda: client.rpc("tools/list"))
            tools = APP_TOOLS if dataset == "appworld" else info["tools"]
        scope = f"{dataset}:{task_id}:{run_id}"
        shadow_arguments = {"shadow": True} if lab else {}

        def presented():
            # Lab: the host's sign-in tokens travel with every request.
            return {"credentials": dict(access.tokens)} if lab else {}

        def fetch_lab_catalog():
            if feed and not feed.subscribed:
                response = client.tool("lab_list_and_subscribe", presented())
                if response.pop("changeFeed", None) != feed.protocol:
                    raise RuntimeError("no synchronous change feed")
                feed.subscribed = True
                return response
            return client.tool("lab_list_tools", presented())

        def shadow_call(name, arguments):
            return client.tool("invoke", {"name": name, "arguments": arguments,
                                          **shadow_arguments, **presented()}, control=True)
        access = Access(runtime, dataset, scope,
                        lambda name, arguments: client.tool("invoke", {
                            "name": name, "arguments": arguments, **presented()}),
                        read_contract=info.get("readonly"),
                        invoke_keyed=(lambda name, arguments, key: client.tool("invoke", {
                            "name": name, "arguments": arguments, "key": key,
                            **presented()}))
                        if lab else None,
                        lab_contract=degrade_contract(info["contract"], lab_options["contract"])
                        if lab else None,
                        shadow_invoke=shadow_call if shadow_verify else None)
        def audit_call(name, arguments):
            start = time.monotonic()
            try:
                return shadow_call(name, arguments)
            finally:
                row["audit_time_s"] += time.monotonic() - start

        audit = (DeliveryAudit(audit_call, info["contract"])
                 if lab and lab_options["audit"] else None)
        row["lab_options"] = lab_options if lab else None
        turns = [[{"role": "user", "content": text}] for text in info["turns"]] if lab else \
            info["question"] if dataset == "bfcl" else [[{"role": "user", "content":
            info["instruction"] + ("\nSupervisor: " + json.dumps(info["supervisor"])
                                   if dataset == "appworld" else
                                   "\nUse JSON done=true in place of the done tool.")}]]
        if lab and info.get("instructions"):
            # Standing instructions of a rebuilt benchmark precede the first turn.
            turns[0] = [{"role": "user", "content":
                         info["instructions"] + "\n\n" + turns[0][0]["content"]}]
        original_turn_count = len(turns)
        if augmentation:
            # The extra user turn follows every original turn for all datasets.
            # The official checkers read only the original ground-truth turns or
            # the final environment state, so this turn cannot rewrite the task.
            turns = list(turns) + [[{"role": "user", "content": augmentation}]]
        if dataset == "tau2":
            row["benchmark_mode"] = info["mode"]
            row["executor"] = info["executor"]
            row["initial_oracle"] = client.tool("tau2_oracle", {}, control=True)
        # Benchmark protocol, identical for every arm: AppWorld defines
        # completion through supervisor.complete_task and requires per-app
        # login. Without these two protocol steps no AppWorld case can pass,
        # so stating them is not a hint about the task itself. BFCL requires a
        # real call in every original turn, which its checker enforces.
        protocol = protocol_text(dataset)
        executed_ok, executed_failed, unknown_attempts = set(), set(), set()
        grounding_corrections = 0
        messages, decoded = [], []
        last_block = ""
        # Lab tasks may say how the conversation is kept. "answers_only": when a
        # turn ends its tool results leave the context and only the question
        # and the answer stay, as hosts do to keep long tasks within the
        # window. "agents": several agents take turns through this one host;
        # each sees only its own conversation. Both apply to every arm alike;
        # what the host itself remembers (its caches) is the arm's business.
        compact = lab and info.get("context") == "answers_only"
        agents = info.get("agents") if lab else None
        # "parallel": groups of consecutive turns that different agents work on
        # at the same time. In every round each of them decides on what the host
        # knew when the round began, then their calls are carried out one after
        # another (a call that repeats one made in the same round is answered
        # from the cache, as a host that coalesces identical requests would).
        parallel = [list(group) for group in (info.get("parallel") or [])] if lab else []
        for group in parallel:
            if (group != list(range(group[0], group[-1] + 1)) or not agents
                    or len({agents[index] for index in group}) != len(group)):
                raise ValueError("a parallel group is consecutive turns of different agents")
        # "tasks": the turns are several tasks of one user, one after another.
        task_scopes = TaskScopes(
            scope, info.get("tasks") if lab else None,
            ((scheduler_policy or {}).get("session") or {}).get("across_tasks", "none"),
            info.get("contract") if lab else None, runtime, access)
        turn_receipts = lab and (client_only or {}).get("turn_receipts", False)
        local_profile = lab and (client_only or {}).get("local_profile", False)
        if local_profile or turn_receipts:
            from ours.turn_reads import PROFILE, decision_note, disclose_public, profile_scope
        if local_profile:
            ordinary_scope = access.scope_for
        histories, last_blocks = {}, {}
        # Reads each decision maker made itself, and the turn it first made
        # them: with an uncompacted history their results stay in its own
        # conversation, so they are not fetched ahead for it again unless the
        # user asks to check anew. A value it was only shown in a block does
        # not count: the block is not kept in the conversation (2026-12-04,
        # Haiku: counting it made the agent read again two turns later).
        seen_by = {}
        # Version of each read result an agent's own conversation shows, kept
        # across its turns while its history is not compacted: a later block
        # may then point at it ("shown_earlier") instead of restating it
        # (2026-12-04 review: it was emptied every turn, so the block restated
        # values the agent already had).
        visible_by = {}
        shared = {"messages": messages, "last_block": last_block,
                  "visible_identities": visible_identities,
                  "visible_versions": visible_versions,
                  "seen_results": seen_results, "seen_large": seen_large}
        decoded, turn_answers = [None] * len(turns), [""] * len(turns)
        lab_served = [[] for _ in turns]

        def advance_lab(world_turn):
            # A cache hit still starts a user turn. Apply time/turn events
            # before lookup, and reuse this first tick on a miss.
            nonlocal lab_step
            lab_step += 1
            state = client.tool("lab_advance", {"step": lab_step, "turn": world_turn,
                                                **presented()}, control=True)
            virtual["now"] = state["now"]
            return state

        def play(turn_index, question, world_turn):
            """One user turn, as a generator: it pauses after the agent has
            decided and again after its calls were carried out, so that turns
            of a parallel group can be interleaved."""
            nonlocal lab_step, lab_catalog_version, tools, grounding_corrections
            renderer = None
            if lab and method == "ours" and disclosure_mode == "full":
                from ours.catalog_render import Catalog
                renderer = Catalog(question[0]["content"],arm_policy.get("e2_catalog","adaptive"))
            shown_writes = set()  # one speaker and one user turn per play()
            own = bool(compact or agents)
            speaker = agents[turn_index] if agents else None
            evidence = None
            ordinal = 0
            last_successful_reads = 0
            if revision:
                evidence = feed.audience(speaker, task_scopes.current)
            # Nothing another decision maker was shown counts as visible to this
            # one. An agent's own conversation still holds the last runtime
            # block it was given: when nothing in it is current any more, that
            # agent has to be told. A compacted history holds no block.
            messages = histories.setdefault(speaker, []) if own else shared["messages"]
            visible_identities = set() if own else shared["visible_identities"]
            visible_versions = (({} if compact else visible_by.setdefault(speaker, {}))
                                if own else shared["visible_versions"])
            seen_results = set() if own else shared["seen_results"]
            seen_large = {} if own else shared["seen_large"]
            last_block = (("" if compact else last_blocks.get(speaker, "")) if own
                          else shared["last_block"])
            served_here = lab_served[turn_index]
            seen = seen_by.setdefault(speaker, {})
            turn_start = len(messages)
            if compact and messages and messages[0] is not COMPACTED:
                messages.insert(0, COMPACTED)
                turn_start += 1
            messages.extend(question)
            turn_calls = []
            # Design 4.3: only reads made in the current user turn are offered
            # before a decision, and a repeat within the turn gets a notice.
            recent_reads, turn_identities = [], set()
            # Local to this user's turn. Parallel agents and prefetches do not
            # count as a previous decision by this agent.
            recheck = asks_recheck(question[0]["content"]) or bool(re.search(
                r"\b(?:re-?confirm|confirm|once more|double[- ]check|refresh)\b",
                question[0]["content"], re.I))
            refresh_mode = (scheduler_policy or {}).get("ttl", {}).get("refresh_in_turn", "never")
            refresh_repeats = refresh_mode == "always" or (refresh_mode == "requested" and recheck)
            last_read_step = {}
            # Reads the host made ahead in this turn and the agent has not
            # asked for since; ``wrote`` marks a step that changed something.
            ahead_identities, wrote = set(), False
            # Reads ahead that failed in this turn, and whether a sign-in has
            # succeeded since: those are worth one more try, nothing else is.
            ahead_failed, signed_in = set(), False
            ahead_made = agent_read_after_ahead = False
            ahead_paused = (bool(pause_after) and not shadow_first
                            and turn_index <= ahead_gate["until"])
            ahead_shadow = shadow_first and not ahead_gate["live"]
            shadow_set, shadow_reads, shadow_uncovered = set(), 0, 0
            if ahead_shadow:
                row["prefetch_shadow_turns"] += 1
            if ahead_paused:
                row["prefetch_paused_turns"] += 1
            protocol_corrections = 0
            turn_answer = ""
            # Merchant (rw_merchant): the temporal semantic answer cache sits in
            # front of the whole agent loop. A hit answers the user turn with
            # the stored answer and the model is not called at all.
            cached_answer = None
            if answer_cache is not None:
                world = advance_lab(world_turn)
                query_time = virtual["now"]
                cached_answer, detail = answer_cache.lookup(question[0]["content"],
                                                            query_time)
                row["answer_cache_events"].append(
                    {"turn": turn_index, "hit": cached_answer is not None, **detail})
                if cached_answer is not None:
                    row["answer_cache_hits"] += 1
                    turn_answer = cached_answer
                    messages.append({"role": "assistant", "content": json.dumps(
                        {"calls": [], "done": True, "answer": cached_answer})})
            exhausted = False
            for step in range(0 if cached_answer is not None else max_steps):
                if scheduler_policy:
                    runtime.advance_step()
                if lab:
                    # World time follows the agent: events fire at turn starts.
                    if step or answer_cache is None:
                        world = advance_lab(world_turn)
                    if feed:
                        feed.drain(runtime, access.tokens)
                    changed = world["catalog_version"] != lab_catalog_version
                    if (changed and lab_catalog_version is not None and scheduler_policy
                            and not (feed and "lab" in runtime.catalog_dirty)):
                        runtime.notify_list_changed("lab")  # MCP list_changed
                    wanted = (step == 0 if lab_options["listing"] == "per_turn"
                              else lab_catalog_version is None)
                    if changed or wanted or (feed and "lab" in runtime.catalog_dirty):
                        lab_catalog_version = world["catalog_version"]
                        listing = runtime.catalog("lab", lab_catalog_version, fetch_lab_catalog)
                        if feed and not feed.subscribed:
                            raise RuntimeError("missing change subscription")
                        tools = [{"name": tool["name"], "description": tool["description"],
                                  "parameters": tool["parameters"]}
                                 for tool in listing["tools"]]
                if two_stage:
                    if warm_start:
                        warm(tools, question[0]["content"], expanded_tools)
                        row["catalog_expanded_tools"] = len(expanded_tools)
                    tool_section, row["catalog_index_bytes"] = disclose(
                        tools, expanded_tools)
                elif gateway:
                    if not lab:
                        raise ValueError("the gateway arm runs on lab tasks only")
                    if step == 0:
                        found = client.tool(GATEWAY_RECOMMEND, {
                            "query": question[0]["content"], **presented()})
                        row["gateway_searches_host"] += 1
                        gateway_tools.update(tool["name"] for tool in found["tools"])
                    shown = [tool for tool in tools if tool["name"] in gateway_tools]
                    body = json.dumps([GATEWAY_SEARCH_SPEC] + shown)
                    tool_section = GATEWAY_HOW + body
                    row["catalog_index_bytes"] = len(body)
                    row["gateway_tools_shown"] = len(shown)
                elif relevance:
                    shown, how = filtered(tools, question[0]["content"],
                                          called_tool_names)
                    body = json.dumps(shown)
                    tool_section = how + body
                    row["catalog_index_bytes"] = len(body)
                    row["catalog_hidden_tools"] = len(tools) - len(shown)
                else:
                    if renderer is not None:
                        tool_section = renderer.render(tools,access.lab_contract,set(access.tokens))
                        row["m1_hidden_sum"]=row.get("m1_hidden_sum",0)+sum(map(len,renderer.hidden.values()))
                        row["m1_narrow_sum"]=row.get("m1_narrow_sum",0)+int(renderer.clear and not renderer.widen)
                        row["m1_original_bytes"] = row.get("m1_original_bytes",0)+len(json.dumps(tools).encode())
                        row["m1_rendered_bytes"] = row.get("m1_rendered_bytes",0)+len(tool_section.encode())
                    else:
                        tool_section = "Available tools:\n" + json.dumps(tools)
                preamble = (
                    "You are a task agent. Choose only tools described below. "
                    "Never use any built-in CLI tools, Shell, filesystem or web. "
                    "The tools below are not functions you can invoke yourself: the "
                    "only way to use one is to list it in the calls array of your "
                    "JSON reply, and its result arrives in the next message. "
                    "Return JSON {calls:[{name,arguments}],done,answer}. "
                    "Reply with one bare JSON object and never wrap it in a code fence. "
                    "Only the tool results shown in this conversation are real; do not "
                    "assume a tool failed unless its own result reports an error. "
                    "Every call uses literal JSON arguments. You may call several tools "
                    "only when their arguments are already known. Do not invent results. "
                    + (reuse_hint if lab_options["reuse_hint"] else "")
                    + (decision_note(step, last_successful_reads)
                       if turn_receipts and lab_options["reuse_hint"] else "") +
                    "Messages with role 'runtime' come from the host, not from "
                    "the user. The latest runtime message replaces previous ones. "
                    "Perform the requested actions. Match prior results by entity and arguments. "
                    "Request only missing fields, changes after writes, or explicit refreshes. "
                    "Keep user-specified argument values distinct from host sessions. "
                    "After a refusal, resolve the stated cause before retrying. "
                    + RELAY_NOTE +
                    "Mark done after completing this user turn. " + tool_section
                    + protocol + "\nConversation:\n")
                block = ""
                published = []
                step_published = set()
                published_bytes = 0
                operations = []
                budget = arm_policy["publish_budget_bytes"]

                def gather_operations(remaining):
                    return collect_operations(runtime, limit=operation_limit,
                                              budget_bytes=max(0, remaining),
                                              failure_form=failure_form,
                                              skip=host_operations)

                if ops_first and arm_policy["publish_operations"]:
                    operations = gather_operations(budget)
                    budget -= sum(len(json.dumps(item, default=str).encode())
                                  for item in operations)
                done_elsewhere, done_bytes = [], 0
                if (scheduler_policy and publish_done == "others" and agents
                        and arm_policy["publish_operations"]):
                    # Before the reads, out of the same budget: a hand-over that
                    # is crowded out by read results is a write made twice.
                    # Only writes of the task at hand: what the host keeps
                    # between tasks is the session rule's business, and an
                    # action of an earlier task is not something to hold back.
                    task_now = task_scopes.current
                    theirs = {key: made for key, made in write_makers.items()
                              if made["by"] != speaker and made["task"] == task_now}
                    done_elsewhere = collect_completed_writes(
                        runtime, theirs, limit=operation_limit, budget_bytes=budget, shown=shown_writes,
                        notes={key: {"turns_ago": turn_index - made["turn"]}
                               for key, made in theirs.items()})
                    done_bytes = sum(len(json.dumps(item, default=str).encode())
                                     for item in done_elsewhere)
                    budget -= done_bytes
                # What the host remembers of one user's reads is not acted on
                # for another: after a sign-out or a change of user the reads of
                # the previous one are neither repeated nor used to rank.
                own_history = {key: record for key, record in read_history.items()
                               if record.get("subject") == access.subject_of(record["name"])}
                fresh = {}
                renew_mode = (scheduler_policy["ttl"].get("renew_reasked")
                              if scheduler_policy else False)
                if selector and step == 0 and intent_cache.needs_refresh(question[0]["content"]):
                    # Avoid both disclosure and a stale local reply, even for an
                    # indirect question which never names the original key.
                    row["renewed_reads"] += runtime.expire_reads(keep=())
                elif (step == 0 and renew_mode
                        and (renew_mode != "recheck"
                             or asks_recheck(question[0]["content"]))):
                    # Asked about again in a new user turn: a slow-class value
                    # read in an earlier turn is no longer vouched for. Reading
                    # ahead below fetches it again within its cap; otherwise the
                    # agent's own call goes to the server.
                    row["renewed_reads"] += runtime.renew(reasked_reads(
                        own_history, question[0]["content"], turn_index,
                        match=publish_match))
                retry_failed = signed_in and bool(ahead_failed)
                if (prefetch_cfg["enabled"] and not ahead_paused
                        and arm_policy["publish_read_results"]
                        and publish_select == "replaces_call"
                        and (step == 0 or (wrote and prefetch_cfg["after_write"])
                             or retry_failed)):
                    # Read ahead: repeat reads the agent made before and is about
                    # to need again, so this decision can be the answer.
                    only_failed = not (step == 0 or (wrote and prefetch_cfg["after_write"]))
                    candidates = own_history
                    if client_only is not None:
                        candidates = eligible_history(
                            own_history, question[0]["content"], client_only["prefetch"],
                            access, speaker, task_scopes.current, step, tools)
                    for identity in choose_prefetch(
                            candidates, question[0]["content"], turn_index,
                            lambda key: runtime.valid_read(key)[0],
                            prefetch_cfg["max_per_decision"],
                            follow=prefetch_cfg.get("follow", True),
                            match=publish_match,
                            # A compacted history holds none of the earlier
                            # results: what the message repeats is fetched in full.
                            recall_limit=(None if compact
                                          else prefetch_cfg.get("recall_max"))):
                        if only_failed and identity not in ahead_failed:
                            continue
                        if (skip_seen and not compact
                                and seen.get(identity, turn_index) < turn_index
                                and not asks_recheck(question[0]["content"])):
                            # This agent already got the value in an earlier turn
                            # of the conversation it still holds, and the user
                            # does not ask to check again: it answers from what
                            # it has, as it would without the host.
                            row["prefetch_skipped_seen"] += 1
                            continue
                        if runtime.valid_read(identity)[0]:
                            continue  # an earlier read of this round confirmed the sign-in
                        if ahead_shadow:
                            shadow_set.add(identity)
                            row["prefetch_shadowed"] += 1
                            continue
                        record = read_history[identity]
                        before = client.metrics["mcp_requests"]
                        ahead_operation = str(uuid.uuid4())
                        host_operations.add(ahead_operation)
                        try:
                            value = access.call(record["name"], record["arguments"],
                                                ahead_operation)
                        except Exception as error:
                            value = failure_result(error, "")
                        row["prefetch_reads"] += 1
                        ahead_made = True
                        row["prefetch_requests"] += client.metrics["mcp_requests"] - before
                        if isinstance(value, dict) and "error" in value:
                            ahead_failed.add(identity)
                            continue
                        ahead_failed.discard(identity)
                        fresh[identity] = value
                        record["fetched"] = turn_index
                    ahead_identities.update(fresh)
                if (step == 0 and confirm_ahead and arm_policy["publish_read_results"]
                        and publish_select == "replaces_call"):
                    # What was read under a sign-in is held back until the server
                    # has accepted that sign-in in this turn. Rather than leave
                    # it to the agent's first call, the host sends one read per
                    # such sign-in itself: its answer confirms the sign-in (and
                    # with it the rest) or refuses it, and is published too.
                    scopes_now = set(task_scopes.scopes())

                    def would_publish(key):
                        # The same filter the block applies below: confirm only a
                        # sign-in that holds something this turn would be shown.
                        result_scope, _, arguments = json.loads(key)
                        if key not in own_history or result_scope not in scopes_now:
                            return False
                        if publish_focus == "all":
                            return True
                        if publish_focus == "related":
                            return related(arguments, question[0]["content"],
                                           own_history[key].get("asked_with", ()),
                                           match=publish_match) is not None
                        return about(arguments, question[0]["content"])

                    for principal, keys in runtime.unconfirmed_reads().items():
                        key = next((key for key in keys if would_publish(key)), None)
                        if key is None or runtime.valid_read(key)[0]:
                            continue  # nothing to hand over, or already confirmed
                        record = read_history[key]
                        before = client.metrics["mcp_requests"]
                        confirm_operation = str(uuid.uuid4())
                        host_operations.add(confirm_operation)
                        try:
                            value = access.call(record["name"], record["arguments"],
                                                confirm_operation)
                        except Exception as error:
                            value = failure_result(error, "")
                        row["sign_in_confirm_reads"] += 1
                        row["sign_in_confirm_requests"] += (client.metrics["mcp_requests"]
                                                            - before)
                        if isinstance(value, dict) and "error" in value:
                            continue  # refused: nothing read under it is handed over
                        fresh[key] = value
                        record["fetched"] = turn_index
                        ahead_identities.add(key)
                wrote = signed_in = False
                # A read whose result carries a credential stays in the store -
                # the agent that made it is still answered from there - but is
                # never published: see ``publishable``.
                fresh = {key: value for key, value in fresh.items() if publishable(value)}
                if arm_policy["publish_read_results"]:
                    # Scope, auth and data validity and TTL are re-checked here.
                    if publish_select == "replaces_call":
                        # Only reads the model cannot see in this turn: a
                        # published value has to be able to save a call.
                        ahead = [ahead_item(read_history[key]["name"],
                                            read_history[key]["arguments"], value, full_max_bytes,
                                            disclose_all=disclose_all)
                                 for key, value in fresh.items()]
                        ahead_bytes = sum(len(json.dumps(item, default=str).encode())
                                          for item in ahead)
                        matches = (disclose_public(question[0]["content"], own_history, tools)
                                   if turn_receipts else own_history)
                        if selector:
                            published, published_bytes, identities = intent_cache.collect(
                                runtime, task_scopes.scopes(), budget, turn_identities,
                                visible_versions, operation_limit, question[0]["content"],
                                own_history, selector, row["selection_log"])
                        else:
                            published, published_bytes, identities = collect_replacements(
                                runtime, task_scopes.scopes(), budget - ahead_bytes,
                                (turn_identities - ahead_identities) | set(fresh),
                                {} if turn_receipts else visible_versions, limit=operation_limit,
                                full_max_bytes=full_max_bytes,
                                question=(question[0]["content"]
                                          if publish_focus != "all" else None),
                                history=matches if publish_focus == "related" else None,
                                order=publish_order, match=publish_match,
                                disclose_all=disclose_all)
                        if audit:
                            for key, value in fresh.items():
                                audit.referenced(read_history[key]["name"],
                                                 read_history[key]["arguments"], value)
                        row["prefetch_published"] += len(ahead)
                        published = ahead + published
                        published_bytes += ahead_bytes
                        fresh_keys = list(fresh)
                    else:
                        published, published_bytes, identities = collect_references(
                            runtime, scope, budget,
                            visible_identities, limit=reference_limit, latest=recent_reads,
                            mode=publish_mode, full_max_bytes=full_max_bytes)
                        if not recent_reads:
                            published, published_bytes, identities = [], 0, []
                    if published and audit and hasattr(runtime, "valid_read"):
                        # The "still valid" channel is a delivery too: audit it.
                        for identity in identities:
                            valid, value = runtime.valid_read(identity)
                            if valid:
                                _, ref_name, ref_arguments = json.loads(identity)
                                audit.referenced(ref_name, ref_arguments, value)
                    if publish_select == "replaces_call":
                        identities = fresh_keys + list(identities)
                    if published and publish_select == "replaces_call":
                        block += (REPLACEMENTS_PREFACE
                                  + json.dumps(published, default=str, separators=(",", ":")))
                        # Same bookkeeping as the references branch below. It
                        # used to be set only there, so for a method whose
                        # publish.select is "replaces_call" -- the frozen
                        # unified_team -- published_results_used,
                        # published_only_steps and published_cache_hits were
                        # structurally 0 however much the block was used.
                        step_published = set(identities)
                        published_identities.update(step_published)
                    elif published:
                        block += ("Runtime-validated read results for this decision "
                                  "(they do not replace any requested action):\n"
                                  + json.dumps(published, default=str))
                        step_published = set(identities)
                        published_identities.update(step_published)
                empty_state = False
                if arm_policy["publish_operations"]:
                    if not ops_first:
                        operations = gather_operations(budget if disclose_all or selector=="full" else budget - published_bytes)
                    if operations:
                        block += (
                            "\nFailed or uncertain operations already attempted under the "
                            "current authorization and data state (do not repeat them without "
                            "new evidence; uncertain entries must be reconciled before retry, "
                            "not retried directly):\n" + json.dumps(operations, default=str))
                row.setdefault("m4_delivery", []).append({
                    "turn": turn_index, "step": step,
                    "completed": len(done_elsewhere), "exceptions": len(operations)})
                if done_elsewhere:
                    block += (
                        "\nWrites another session or agent of this user completed earlier in "
                        "this task through this host ('turns_ago': how many user turns back). "
                        "They are listed so that work handed over is not done a second time. "
                        "They are not a reason to skip an action the user is asking for now: "
                        "if the current message asks for one of them as a new action, perform "
                        "it:\n"
                        + json.dumps(done_elsewhere, default=str, separators=(",", ":")))
                if evidence:
                    notice = evidence.notice(access, turn_index, step_published,
                                             task_scopes.scopes())
                    if notice:
                        row["evidence_notices"] += 1
                        block += "\n" + notice
                block = block.strip()
                tail = []
                if publish_block == "tail":
                    # The block is said after the conversation and is not kept
                    # in it: what was sent before stays word for word the same
                    # (a provider's prompt cache keeps matching it), and a
                    # conversation never carries more than the current block.
                    if block:
                        tail = [{"role": "runtime", "content": block}]
                        if block != last_block:
                            row["publish_events"] += 1
                            row["publish_bytes"] += len(block.encode())
                            row["publish_results_count"] += len(published)
                            row["publish_operations_count"] += len(operations)
                            row["publish_completed_writes_count"] += len(done_elsewhere)
                            row["publish_empty_state_events"] += bool(empty_state)
                    last_block = block
                elif not block and last_block:
                    block = ("No earlier read result is confirmed as current any more; "
                             "disregard earlier runtime messages.")
                if publish_block != "tail" and block != last_block:
                    # Design 4.3: a new block only when what is published changed.
                    last_block = block
                    if publish_block == "replace":
                        # The latest runtime message replaces the earlier ones:
                        # take them out instead of leaving them to be re-read.
                        messages[:] = [message for message in messages
                                       if message.get("role") != "runtime"]
                    messages.append({"role": "runtime", "content": block})
                    row["publish_events"] += 1
                    row["publish_bytes"] += len(block.encode())
                    row["publish_results_count"] += len(published)
                    row["publish_operations_count"] += len(operations)
                    row["publish_completed_writes_count"] += len(done_elsewhere)
                    row["publish_empty_state_events"] += bool(empty_state)
                context = preamble + json.dumps(messages + tail)
                observation_context = None
                if read_observation:
                    observation_context = read_observation.decision(
                        turn=turn_index, step=step, speaker=speaker,
                        task=task_scopes.current, compact=compact,
                        recheck=recheck,
                        published=dict(zip(identities, published)) if published else {},
                        cache_versions={key: fingerprint(value) for key, value in
                                        runtime.iter_valid_reads()}
                        if hasattr(runtime, "iter_valid_reads") else {})
                model_options = {}
                if lab and getattr(generate, "accepts_lab_turn", False) is True:
                    model_options["lab_turn"] = turn_index
                if lab and lab_options.get("repair_cli_arguments") and MODEL_BACKEND == "claude":
                    model_options["tool_schemas"] = {tool["name"]: tool["parameters"] for tool in tools}
                response, usage = generate(model, context, trace, **model_options)
                if lab and MODEL_BACKEND == "claude":
                    from exp_core.output_envelope import unwrap
                    normalized = unwrap(response, {tool["name"] for tool in tools})
                    row["unwrapped_final"] += int(normalized is not response)
                    response = normalized
                # A nonempty call batch cannot know its results. Deliver them
                # once before accepting an answer. The raw event stays in trace.
                if response["done"] and response["calls"]:
                    row["deferred_done"] += 1
                    response = {**response, "done": False, "answer": ""}
                row["model_calls"] += 1
                for key in ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_output_tokens"):
                    row[key] += usage.get(key) or 0
                messages.append({"role": "assistant", "content": json.dumps(response)})
                yield  # decided; the calls are carried out when this turn is resumed
                calls = response["calls"]
                last_successful_reads = 0
                if local_profile:
                    # The turn can be suspended while another speaker runs.
                    # Bind the owner at dispatch, after the yield.
                    access.scope_for = lambda tool: (
                        profile_scope(scope, task_scopes.current, speaker)
                        if tool == PROFILE else ordinary_scope(tool))
                step_called, literals = set(), []
                for call in calls:
                    name, arguments = call["name"], call["arguments"]
                    ordinal += 1
                    if not all(k.isidentifier() and not keyword.iskeyword(k) for k in arguments):
                        raise ValueError("Tool parameter name is not a valid literal keyword")
                    # A two-stage disclosure answer is the host talking about its
                    # own catalog: it runs nothing, so it reaches neither the
                    # world nor the audit and counts as no read.
                    host_only, no_news = False, False
                    if gateway and name == GATEWAY_SEARCH:
                        # A real request to the gateway's Tool Search; it
                        # reaches no world tool, so it is not a task call.
                        host_only = True
                        found = client.tool(GATEWAY_RECOMMEND, {
                            "query": str(arguments.get("query", "")), **presented()})
                        row["gateway_searches_agent"] += 1
                        gateway_tools.update(tool["name"] for tool in found["tools"])
                        result = {"tools": found["tools"]}
                    elif renderer is not None and name == EXPAND and renderer.hidden:
                        host_only=True
                        result=renderer.expand(arguments.get("group"))
                        row["catalog_expand_calls"]+=1
                    elif renderer is not None and any(name in names for names in renderer.hidden.values()):
                        host_only=True
                        renderer.opened.add(name)
                        result=signature_result(tools, expanded_tools, name)
                        row["catalog_expand_on_call"]+=1
                    elif two_stage and name == EXPAND:
                        host_only = True
                        # Served from the listing the host already holds: no
                        # server request, and the agent pays only this step.
                        result = expand_result(tools, expanded_tools,
                                               arguments.get("names"))
                        row["catalog_expand_calls"] += 1
                        row["catalog_expanded_tools"] = len(expanded_tools)
                    elif (two_stage and name not in expanded_tools
                          and signature(tools, name) is not None):
                        host_only = True
                        result = signature_result(tools, expanded_tools, name)
                        row["catalog_expand_on_call"] += 1
                        row["catalog_expanded_tools"] = len(expanded_tools)
                    elif name not in {tool["name"] for tool in tools}:
                        row["logical_tool_calls"] += 1
                        result = unknown_tool_result(name, tools)
                        unknown_attempts.add(name)
                    else:
                        row["logical_tool_calls"] += 1
                        called_tool_names.add(name)
                        # Host generates UUID v4; internal retries keep this identity.
                        operation_id = str(uuid.uuid4())
                        identity = json.dumps([access.scope_for(name), name, arguments],
                                              sort_keys=True)
                        step_called.add(identity)
                        repeated_in_turn = identity in turn_identities
                        if ahead_shadow and access.readonly(name, arguments):
                            shadow_reads += 1
                            if not (identity in shadow_set
                                    or runtime.valid_read(identity)[0]):
                                shadow_uncovered += 1
                        turn_identities.add(identity)
                        if identity in called_identities:
                            row["exact_repeat_calls"] += 1
                        called_identities.add(identity)
                        observed_read = None
                        # Count reads by the actual contract even when the Host
                        # receives degraded metadata or cannot cache strict reads.
                        spec = info["contract"].get(name, {}) if lab else {}
                        is_read = (spec.get("kind") == "read" if lab else access.readonly(name, arguments))
                        if refresh_repeats and is_read:
                            read_key = (identity, access.subject_of(name))
                            if last_read_step.get(read_key, step) < step:
                                # Evict only this entry. The requested call itself
                                # fetches the new value, with normal authorization.
                                row["renewed_reads"] += runtime.renew(
                                    [identity], classes=("slow", "volatile"))
                        if is_read:
                            row["read_calls"] += 1
                            if read_observation:
                                observed_read = read_observation.before(
                                    observation_context, identity=identity,
                                    subject=access.subject_of(name), name=name, arguments=arguments,
                                    truth=audit.truth, fresh_class=spec.get("fresh_class"),
                                    epochs=(runtime.auth_epoch, runtime.data_epoch, lab_catalog_version),
                                    world_step=lab_step, now=virtual["now"])
                        m2_before = runtime.stats.get("M2_hits", 0)
                        hits_before = sum(runtime.stats[key]
                                          for key in ("M1_hits", "M2_hits", "M4_hits"))
                        requests_before = client.metrics["mcp_requests"]
                        try:
                            result = access.call(name, arguments, operation_id)
                        except Exception as error:
                            result = failure_result(error, operation_id)
                        if observed_read is not None:
                            read_observation.after(
                                observed_read, result,
                                server_requests=client.metrics["mcp_requests"] - requests_before,
                                m2_hit=runtime.stats.get("M2_hits", 0) > m2_before,
                                end_epochs=(runtime.auth_epoch, runtime.data_epoch, lab_catalog_version))
                        if isinstance(result, dict) and "error" in result:
                            executed_failed.add(name)
                        else:
                            executed_ok.add(name)
                        # The result is now part of the visible conversation.
                        visible_identities.add(identity)
                        if identity in ahead_identities:
                            note_ahead_recall(row)
                        ahead_identities.discard(identity)
                        failed = isinstance(result, dict) and "error" in result
                        if renderer is not None:
                            renderer.record(name,arguments,result)
                        if evidence and is_read and not failed and publishable(result):
                            meta = access._lab_meta(name, arguments, access.lab_contract[name])
                            evidence.remember(identity, name, access.subject_of(name),
                                              meta,
                                              turn_index, ordinal)
                        if refresh_repeats and is_read and not failed:
                            last_read_step[read_key] = step
                        if access.readonly(name, arguments):
                            agent_read_after_ahead |= ahead_made
                            if not failed:
                                last_successful_reads += 1
                                visible_versions[identity] = version_of(result)
                                seen.setdefault(identity, turn_index)
                                earlier = read_history.get(identity, {})
                                read_history[identity] = {
                                    "name": name, "arguments": arguments, "asked": turn_index,
                                    "subject": access.subject_of(name),
                                    **({"speaker": speaker, "task": task_scopes.current,
                                        "safe_preview": publishable(result) and publishable(arguments)}
                                       if client_only is not None else {}),
                                    "fetched": earlier.get("fetched", -9),
                                    # The parts of the user messages this read was
                                    # asked under: a later message that repeats one
                                    # is taken to want the read again.
                                    "asked_with": (earlier.get("asked_with", [])
                                                   if earlier.get("asked") == turn_index
                                                   else (earlier.get("asked_with", [])
                                                         + clauses(question[0]["content"],
                                                                   publish_match))[-12:])}
                        elif not failed:
                            kind = access.lab_contract.get(name, {}).get("kind") if lab else None
                            # A sign-in changes nothing that was read; it only
                            # makes reads ahead that failed worth another try.
                            # Outside the lab the contract does not say what a
                            # non-read call is, so it counts as a write.
                            if kind in ("login", "logout"):
                                signed_in = kind == "login"
                            elif not lab or kind == "write":
                                wrote = True
                            if kind == "write":
                                write_makers[operation_id] = {
                                    "by": speaker, "task": task_scopes.current,
                                    "turn": turn_index}
                        catalog_read = (dataset == "appworld"
                                        and readonly(dataset, name, arguments))
                        if catalog_read:
                            recent = ("catalog", json.dumps(
                                [scope, arguments], sort_keys=True))
                        elif access.readonly(name, arguments):
                            recent = ("result", identity)
                        else:
                            recent = None
                        if recent is not None:
                            recent_reads = [item for item in recent_reads if item != recent]
                            recent_reads.insert(0, recent)
                            del recent_reads[5:]
                        from_cache = sum(runtime.stats[key] for key in (
                            "M1_hits", "M2_hits", "M4_hits")) > hits_before
                        if from_cache:
                            if identity in published_identities:
                                used_published.add(identity)
                        no_news = (repeated_in_turn and from_cache
                                   and arm_policy["publish_read_results"])
                        literals.append(name + "(" + ", ".join(
                            f"{k}={v!r}" for k, v in arguments.items()) + ")")
                    payload = {"name": name, "result": result}
                    if name in {tool["name"] for tool in tools} and no_news:
                        # Same read, same turn, state unchanged: say so (design 4.3).
                        payload["note"] = ("same call as earlier in this turn and the state "
                                           "it reads has not changed: no new information")
                        row["repeat_notices"] = row.get("repeat_notices", 0) + 1
                    if lab and not host_only:
                        served_here.append(served_entry(name, arguments, result, step=lab_step))
                    if audit and not host_only and name in {tool["name"] for tool in tools}:
                        audit.delivered(name, arguments, result, reached_server=(
                            client.metrics["mcp_requests"] > requests_before))
                    if lab and not host_only:
                        # Tell the world the call is over, cached or not, so that
                        # events tied to it fire at the same point for every method.
                        client.tool("lab_note", {"name": name, **presented()}, control=True)
                        if feed:
                            feed.drain(runtime, access.tokens)
                    if arm_policy["context_dedup"]:
                        content, saved, duplicated = dedupe_result(payload, seen_results)
                        if duplicated:
                            row["context_dedup_events"] += 1
                            row["context_dedup_saved_bytes"] += saved
                    else:
                        content, saved = reference_large_repeat(
                            name, arguments, result, seen_large, large_repeat_min_bytes)
                        if saved:
                            row["large_repeat_events"] += 1
                            row["large_repeat_saved_bytes"] += saved
                        if "note" in payload and "result" in content:
                            content = {**content, "note": payload["note"]}
                    # The trace below always keeps the full result.
                    messages.append({"role": "tool", "content": json.dumps(
                        content, default=str)})
                    with trace.open("a") as output:
                        output.write(json.dumps({"kind": "action", "turn": turn_index,
                                                "step": step, "name": name,
                                                "arguments": redact(arguments), "result": redact(result),
                                                "runtime_stats": runtime.stats}, default=str) + "\n")
                if step_published and not step_called:
                    # The model answered this decision entirely from published
                    # state: one reference each replaced a network request.
                    row["published_results_used"] += len(step_published)
                    row["published_only_steps"] += 1
                if literals:
                    turn_calls.append(literals)
                yield  # calls carried out
                if response["done"]:
                    correction, text = done_correction(
                        dataset, turn_index, original_turn_count, turn_calls,
                        response["answer"], executed_ok, executed_failed,
                        unknown_attempts, arm_policy["publish_operations"],
                        grounding_corrections, protocol_corrections)
                    if correction is None:
                        turn_answer = str(response.get("answer", ""))
                        break
                    messages.append({"role": "user", "content": text})
                    if correction == "grounding":
                        grounding_corrections += 1
                        row["grounding_corrections"] += 1
                    else:
                        protocol_corrections += 1
                        row["protocol_corrections"] += 1
                    continue
            else:
                if cached_answer is None:
                    row["budget_exhausted"] = exhausted = True
            if (answer_cache is not None and cached_answer is None and not exhausted
                    and turn_answer):
                row["answer_cache_inserts"] += answer_cache.insert(
                    question[0]["content"], turn_answer, query_time)
            if shadow_first:
                if ahead_shadow:
                    if shadow_reads and shadow_set and not shadow_uncovered:
                        ahead_gate.update(live=True, misses=0)
                        row["prefetch_switched_on"] += 1
                elif ahead_made and agent_read_after_ahead:
                    ahead_gate["misses"] += 1
                    if pause_after and ahead_gate["misses"] >= pause_after:
                        ahead_gate.update(live=False, misses=0)
                elif ahead_made:
                    ahead_gate["misses"] = 0
            elif pause_after and ahead_made:
                if agent_read_after_ahead:
                    ahead_gate["misses"] += 1
                    if ahead_gate["misses"] >= pause_after:
                        ahead_gate["until"] = turn_index + ahead_gate["pause"]
                        ahead_gate.update(misses=0, pause=min(ahead_gate["pause"] * 2, 8))
                else:
                    ahead_gate.update(misses=0, pause=1)
            decoded[turn_index] = turn_calls
            turn_answers[turn_index] = turn_answer
            if compact:
                messages[turn_start:] = [*question, {"role": "assistant", "content": json.dumps(
                    {"calls": [], "done": True, "answer": turn_answer})}]
            if own:
                last_blocks[speaker] = last_block
            else:
                shared["last_block"] = last_block

        finished, turn_index = object(), 0
        while turn_index < len(turns):
            group = next((g for g in parallel if g[0] == turn_index), [turn_index])
            task_scopes.enter(turn_index)
            players = [play(index, turns[index], group[-1]) for index in group]
            while players:
                players = [player for player in players if next(player, finished) is not finished]
            if scheduler_policy:
                runtime.end_turn()
            turn_index = group[-1] + 1
        row["task_time_s"] = time.monotonic() - setup_end
        if lab:
            oracle = client.tool("lab_oracle", {"answers": turn_answers,
                                                "served": lab_served}, control=True)
            row["task_success"] = oracle["success"]
            row["turn_answers"] = turn_answers
            row["oracle"] = oracle
            if audit:
                row["delivery"] = {**audit.stats, "stale": audit.stale}
        elif dataset in {"appworld", "tau2"}:
            oracle = client.tool(dataset + "_oracle", {}, control=True)
            row["task_success"] = oracle["success"]
        else:
            entry = next(x for x in json.loads((ROOT / "data/bfcl-tasks.json").read_text())
                         if x["id"] == task_id)
            truth = json.loads((ROOT / "data/bfcl-oracle.json").read_text())[task_id]
            oracle = evaluate_bfcl(decoded, truth, entry, run_id)
            row["task_success"] = oracle["valid"]
        row["oracle"] = oracle
        row["status"] = "completed"
    except Exception as error:
        row["status"] = "error"
        row["error"] = str(error)
        row["traceback"] = traceback.format_exc()
    finally:
        if read_observation:
            observed = row["read_observation"] = read_observation.result()
            for field in ("necessary_repeat_reads", "unverified_repeat_reads", "repeat_counts",
                          "verified_repeat_reads", "visible_verified_reads", "repeat_read_calls"):
                row[field] = observed[field]
            if not observed["unverified_repeat_reads"]:
                row["avoidable_repeat_reads"] = observed["verified_repeat_reads"]
        try:
            row["server_cache"] = client.tool("server_cache_stats", {}, control=True)
        except Exception as error:
            row["server_cache"] = {"error": str(error)}
        try:
            client.tool("benchmark_close", {}, control=True)
        except Exception:
            pass
        if feed:
            feed.close()
            row["change_notifications"] = feed.sequence
            row["change_bytes"] = feed.size
            if revision:
                from exp_core.lab.revision import HEADER
                row["revision_checks"] = feed.checks
                row["revision_header_bytes_read"] = feed.checks * HEADER.size
                row["revision_resets"] = feed.resets
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        server_log.close()
        row["total_time_s"] = time.monotonic() - start
        trace_records = ([json.loads(line) for line in trace.read_text().splitlines()
                          if line.strip()] if trace.exists() else [])
        model_records = [record for record in trace_records
                         if record.get("kind") == "model"]
        row["model_attempts"] = len(model_records)
        row["model_process_failures"] = sum(1 for record in model_records
                                            if record.get("error"))
        row["model_retries"] = sum(1 for record in trace_records
                                   if record.get("kind") == "model_retry")
        row.update(input_accounting(model_records))
        # The sentence that tells an arm not to repeat a read the conversation
        # already shows. It sets what the baseline is (B0 vs B0-P), so it is
        # the denominator of every saving this row takes part in -- and the
        # 12-09 rows do not carry it, which makes theirs undecidable now.
        row["reuse_hint"] = bool(lab_options["reuse_hint"])
        row["harness_queue_wait_s"] = sum(record.get("queue_wait_s", 0) for record in model_records)
        row["published_cache_hits"] = len(used_published)
        # Shadow checks are measurement, not method work: exclude their time.
        row["shadow_time_s"] = runtime.stats.get("shadow_time_s", 0.0)
        if row["task_time_s"] is not None:
            row["active_time_s"] = active_time(
                row["task_time_s"], row["harness_queue_wait_s"] + row["shadow_time_s"] + row["audit_time_s"])
        row.update(client.metrics)
        row["runtime"] = runtime.stats
        row["cli_completed_turns"] = row["model_calls"]
        row["M1"] = {"directory_fetches": runtime.stats["M1_lookups"] - runtime.stats["M1_hits"],
                     "cache_hits": runtime.stats["M1_hits"],
                     "note": ("the host lists the tools once per user turn and on every "
                              "announced change; these lookups come from the runner, "
                              "not from the model") if lab else
                     "normal tools/list plus original api_docs calls, no forced re-listing"}
        row["M3"] = {"status": "issuer_verified_AppWorld_login_reuse" if dataset == "appworld"
                     else "lab_server_issues_sessions" if lab
                     else "no_credential_issuer_in_this_task",
                     "cache_hits": runtime.stats["M3_hits"]}
        row["M4"] = {"operations": runtime.operation_audit()}
        if scheduler_policy:
            row["scheduler_usage"] = runtime.usage()
            checks = runtime.stats["shadow_checks"]
            row["stale_hits"] = {
                "shadow_checks": checks, "shadow_stale": runtime.stats["shadow_stale"],
                "stale_hit_rate": (runtime.stats["shadow_stale"] / checks) if checks else None,
                "sampled_verifications": runtime.stats["M2_verifications"],
                "sampled_stale": runtime.stats["M2_verify_stale"]}
        if lab and row["status"] == "completed":
            from exp_core.lab.judge import score_row
            row["score"] = score_row(row)
            row["task_success"] = bool(row["score"]["passed"])
        (output_dir / f"{run_id}.result.json").write_text(json.dumps(row, indent=2, default=str))
    print(json.dumps({k: row.get(k) for k in [
        "run_id", "dataset", "task_id", "model", "method", "status",
        "task_success", "model_calls", "input_tokens", "output_tokens", "error"]}), flush=True)
    return row


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=["bfcl", "appworld", "tau2", "lab"],
                        required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--model", default="DeepSeek-V4.1-Flash")
    parser.add_argument("--method", choices=[*ARM_NAMES, "fixed"], default="bare")
    parser.add_argument("--max-steps", type=step_budget_setting, default=STEP_FLOOR)
    parser.add_argument("--output", type=Path, default=RESULTS / "tasks")
    parser.add_argument("--delay-ms", type=float, default=0)
    parser.add_argument("--jitter-ms", type=float, default=0)
    args = parser.parse_args(argv)
    row = run_task(args.dataset, args.task, args.model, args.method, args.output, args.max_steps,
                   delay_ms=args.delay_ms, jitter_ms=args.jitter_ms)
    return 0 if row["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
