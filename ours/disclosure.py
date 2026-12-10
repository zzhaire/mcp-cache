"""Two-stage tool disclosure (2026-12-09 prototype).

Today the host splices the whole listing into every model call's preamble
(``exp_core/runner.py``), so M1 saves the ``lab_list_tools`` round trip and not
one prompt byte -- see ``docs/catalog-disclosure.md``. Relevance filtering was
the obvious fix and the offline estimate killed it: a keyword rule hid a tool
the reference solution needed on 36 of 685 user turns, 28 of them the first
turn of a case, where there is no history and the user's words ("my data is not
working") share nothing with the tool's name (``enable_roaming``).

So this prototype hides no tool. Every name stays in the preamble; what is
withheld is the expensive part -- description and parameters -- until the agent
asks for it. Nothing can be undiscoverable, because the name is always there.

Asking costs no server request: the host already holds the listing (that is
what M1 caches). It costs one agent step, and only the first time per tool,
because an expansion lasts the whole conversation. Calling a tool that is not
expanded yet returns its signature instead of running it, so a wrong guess
spends the same step the explicit ask would have spent rather than failing.
"""
import json
import re

EXPAND = "catalog_expand"

# Words too common to tie a tool to a turn. Same list as
# scripts/catalog_disclosure_estimate.py, where the rule was first measured.
STOP = frozenset("""a an the and or of to for in on at by with from is are was were be been
this that these those it its my your our their me you i we they he she him her his
please tell show give list get set me also then do does did done need needs want
today now new all any each every both same other more most some no not can could
would should will shall may might must have has had how what which who whom whose
why when where if as than then so such very just only own again further once here
there about into over under between out off up down after before during while
task user account app apps call tool tools name value values thing things""".split())

#: The one tool that is always shown in full under two-stage disclosure.
EXPAND_SPEC = {
    "name": EXPAND,
    "description": "Ask for the description and parameters of tools you can see "
                   "by name but not yet in full. Takes names, returns their "
                   "signatures, and they stay in full from then on.",
    "parameters": {"names": {"type": "array", "items": {"type": "string"}}},
}

_HOW = (
    "Available tools. The ones under \"in_full\" you may call now. The names "
    "under \"by_name_only\" are real tools whose description and parameters you "
    "have not been given yet: to get them, put " + EXPAND + " in your calls "
    "array with {\"names\": [...]} -- you may ask for several at once, the "
    "signatures arrive in the next message, and they stay in full for the rest "
    "of the conversation. Asking is cheap and reaches no server. Never guess a "
    "tool's arguments: calling a tool that is not in full yet returns its "
    "signature instead of doing the work, which wastes the step.\n")


def words(text):
    return {word for word in re.findall(r"[a-z]+", (text or "").lower())
            if len(word) > 2 and word not in STOP}


def warm(tools, text, expanded):
    """Expand, unasked, the tools this turn's words point at. Mutates ``expanded``.

    This is the relevance rule the offline estimate rejected on its own, put
    where its mistakes are cheap: a tool it fails to pick is still listed by
    name, so missing it costs one step, not the task.
    """
    asked = words(text)
    if not asked:
        return expanded
    for tool in tools:
        if tool["name"] in expanded:
            continue
        hay = words(tool["name"].replace("_", " ")) | words(tool["description"])
        if asked & hay:
            expanded.add(tool["name"])
    return expanded


ALWAYS = ("auth_login", "auth_logout", "op_status")

_FILTERED = (
    "Available tools. This list is the part of the host's catalog that fits "
    "what you were just asked; the server exposes more. Everything you need "
    "for this turn is normally here. If it truly is not, say so in your answer "
    "rather than inventing a tool.\n")


def filtered(tools, text, used):
    """The tools worth putting in this turn's preamble, and the how-to line.

    Pure partial disclosure: no index of the hidden names and no way to ask,
    so it costs no extra step -- the currency the two-stage prototype spent
    too much of. ``used`` is the tools called earlier in the conversation,
    which stay listed because the agent is plainly still working with them.
    """
    asked = words(text)
    matched = {tool["name"] for tool in tools
               if asked & (words(tool["name"].replace("_", " "))
                           | words(tool["description"]))}
    # Nothing the turn says points at a tool (a turn of pure pronouns, or one
    # that only refers back): send the whole catalog rather than leave the
    # agent with the sign-in tools and whatever it happened to call before.
    if not matched:
        return tools, "Available tools:\n"
    keep = matched | set(used) | set(ALWAYS)
    return [tool for tool in tools if tool["name"] in keep], _FILTERED


def signature(tools, name):
    """The full entry of one tool, or None when no such tool is listed."""
    return next((tool for tool in tools if tool["name"] == name), None)


def sections(tools, expanded):
    """What the agent is shown: full entries, and the rest by name only.

    ``expanded`` is the set of tool names the agent has already been given in
    full; it is the host's state and lasts the conversation.
    """
    return {"in_full": [EXPAND_SPEC] + [tool for tool in tools
                                        if tool["name"] in expanded],
            "by_name_only": [tool["name"] for tool in tools
                             if tool["name"] not in expanded]}


def disclose(tools, expanded):
    """The preamble's tool section under two-stage disclosure, and its bytes."""
    body = json.dumps(sections(tools, expanded))
    return _HOW + body, len(body)


def expand_result(tools, expanded, names):
    """Serve an explicit ``catalog_expand``. Mutates ``expanded``."""
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        return {"error": f"{EXPAND} takes {{\"names\": [\"tool_name\", ...]}}"}
    found, unknown = [], []
    for name in names:
        entry = signature(tools, name)
        if entry is None:
            unknown.append(name)
        else:
            found.append(entry)
            expanded.add(name)
    result = {"expanded": found}
    if unknown:
        result["unknown"] = sorted(unknown)
    return result


def signature_result(tools, expanded, name):
    """Serve a call to a tool that is not expanded yet. Mutates ``expanded``."""
    expanded.add(name)
    return {"error": f"'{name}' was not in full yet, so it was not run. Its "
                     "signature is below; call it again with arguments that fit.",
            "expanded": [signature(tools, name)]}
