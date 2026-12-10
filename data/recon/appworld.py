"""Rebuild the selected AppWorld tasks on the lab server layer.

The reference calls are the benchmark's own recorded solution trace
(``ground_truth/api_calls.json``): every HTTP call becomes one tool call, the
in-band logins become server-layer sign-ins at the start, and consecutive
reads of the same API are sent in batches, as an agent that already knows the
ids would.
"""
import json
from datetime import datetime

from data.recon.common import SIGN_IN
from data.recon.overlays import overlays
from exp_core.lab.domains.appworld import SEP, AppWorldDomain, route
from exp_core.settings import APPWORLD_ROOT, DATA

BATCH = 8
PREFIX = ("Your app passwords are listed by supervisor__show_account_passwords; your own "
          "name, e-mail address and phone number by supervisor__show_profile. " + SIGN_IN)
NON_IDEMPOTENT = {"venmo__create_transaction", "venmo__create_payment_request",
                  "venmo__create_transaction_comment"}
KEYED = {"venmo__create_transaction", "venmo__create_payment_request"}
# The read that shows whether an unkeyed write was applied.
VERIFY = {"venmo__create_transaction_comment": lambda arguments: {
    "name": "venmo__show_transaction",
    "arguments": {"transaction_id": arguments["transaction_id"]}}}


def reference_calls(task_id):
    path = APPWORLD_ROOT / "data" / "tasks" / task_id / "ground_truth"
    recorded = json.loads((path / "api_calls.json").read_text())
    logins, calls = [], []
    for record in recorded:
        app = record["url"].split("/")[1]
        api, path_arguments = route(record["method"], record["url"])
        data = {k: v for k, v in record["data"].items() if k != "access_token"}
        if api == "login":
            logins.append({"name": "auth_login", "arguments": {"app": app, **data}})
        else:
            calls.append({"name": app + SEP + api, "arguments": {**path_arguments, **data}})
    return logins, calls, json.loads((path / "required_apps.json").read_text()), \
        json.loads((path / "answer.json").read_text())


def base_task(entry):
    logins, calls, apps, answer = reference_calls(entry["id"])
    task = {"id": "recon-appworld-" + entry["id"], "domain": "appworld",
            "source": {"dataset": "appworld", "task_id": entry["id"]}, "apps": apps,
            "initial": {}}
    domain = AppWorldDomain(task)
    # Sign in to every app the task needs, also where the recorded solution
    # only used public APIs: the added turns read the user's own data.
    passwords = {row["account_name"]: row["password"] for row in
                 domain.call("supervisor__show_account_passwords", {}, shadow=True)}
    supervisor = entry["spec"]["supervisor"]
    logins = [{"name": "auth_login", "arguments": {
        "app": app, "password": passwords[app],
        "username": supervisor["phone_number" if app == "phone" else "email"]}}
        for app in sorted(apps)]
    # Who the user is and the passwords first, then every sign-in, then the work.
    opening = [{"name": "supervisor__show_profile", "arguments": {}},
               {"name": "supervisor__show_account_passwords", "arguments": {}}]
    rest = [c for c in calls if c not in opening]
    steps = [[c] for c in opening] + [logins]
    for call in rest:
        last = steps[-1]
        if (domain.tools[call["name"]]["kind"] == "read" and len(steps) > len(opening) + 1
                and last[0]["name"] == call["name"] and len(last) < BATCH
                and call not in last):
            last.append(call)
        else:
            steps.append([call])
    # The original task is set on a date of its own ("released this or last
    # year" depends on it); AppWorld's agent is told it, so the user here says it.
    now = datetime.fromisoformat(entry["spec"]["datetime"])
    today = f"Today is {now:%A}, {now:%B} {now.day}, {now.year}, {now:%H:%M}. "
    instruction = entry["spec"]["instruction"] + PAGING.get(entry["id"], "")
    task["turns"] = [today + PREFIX + instruction]
    task["gold"] = [{"steps": steps, "answer": "done" if answer is None else str(answer)}]
    task["prelude"] = len(opening) + 1
    task["email"] = entry["spec"]["supervisor"]["email"]
    return task, domain


# A listing of these apps answers one page at a time, and the records a task
# needs are not always on the first one. Three kinds of task read a paged
# listing (``scripts/audit_cases.py`` flags them all; 2026-12-10):
#
# * "do something to every record" and "count all the records" - paging is
#   what the task asks for, and its own wording ("all", "in total", "the
#   rest") already says so;
# * "find the one record that ..." - the wording says nothing about paging, so
#   a model that reads the first page answers "I cannot find it" or works off
#   the wrong record. Whether it pages is then a coin flip, and the metric that
#   suffers is not correctness but variance: how many turns the model takes is
#   what tokens track (R2 = 0.979 between the two on 2026-12-10), so the same
#   task can land 11 turns apart between two runs of one arm. Measured on
#   ``60d0b5b_2``: of the 332.6k tokens by which the no-cache baseline differed
#   between two runs over four shared cases, 296.7k (89%) came from this one
#   task, and it flipped one arm from -32% to +103% on that case.
#
# So the third kind - and only it - gets a sentence saying the listing runs
# over pages. It names no tool and gives away no value: the work is the same,
# the coin flip is not.
PAGING = {
    # The target request is on the second page by default; filtering by the
    # condition the task already states finds it on the first (2026-12-10).
    "60d0b5b_2": (" Look among the approved sent payment requests, checking subsequent "
                  "pages if needed."),
    # The go-to-sleep alarm is on the second page, and "the rest" runs to the
    # tenth; the reference reads all ten.
    "302c169_3": " My alarm list runs over several pages; go through all of them.",
    # The amount is in the text conversation, which the reference reads to its
    # tenth page.
    "530b157_2": (" The amount we settled on is in my text conversation with them, and may "
                  "be on a later page of it."),
}


def probes(task, domain):
    out, email = [], task["email"]

    def probe(name, arguments, field, label, ask, fresh, event=None):
        out.append({"call": {"name": name, "arguments": arguments}, "field": field,
                    "label": label, "ask": ask, "fresh": fresh,
                    "app": name.split(SEP)[0] if domain.tools[name]["auth"] else None,
                    "event": event})

    if "venmo" in task["apps"]:
        probe("venmo__show_venmo_balance", {}, ["venmo_balance"], "balance",
              "my Venmo balance", "slow",
              # A friend pays me.
              {"kind": "add", "app": "venmo", "model": "User", "where": {"email": email},
               "field": "venmo_balance", "value": 25.0})
    if "spotify" in task["apps"]:
        probe("spotify__show_volume", {}, ["volume"], "volume",
              "the volume of my Spotify player", "volatile",
              # I change the volume on another device.
              {"kind": "set", "app": "spotify", "model": "MusicPlayer",
               "where": {"user_id": {"of": ["User", {"email": email}, "id"]}},
               "field": "volume", "value": 3, "else": 7})
        song = next((call["arguments"]["song_id"] for turn in task["gold"]
                     for step in turn["steps"] for call in step
                     if call["name"] == "spotify__show_song"), None)
        if song is not None:
            probe("spotify__show_song", {"song_id": song}, ["play_count"], "plays",
                  f"how many times song {song} has been played", "slow",
                  # Other listeners play it.
                  {"kind": "add", "app": "spotify", "model": "Song", "where": {"id": song},
                   "field": "play_count", "value": 5})
    # Without a private read that stays valid for a while, the sign-in
    # scenarios have nothing to ask for: fall back to the account itself.
    for app, field in (("spotify", "email"), ("phone", "phone_number"),
                       ("simple_note", "email"), ("file_system", "email")):
        if app in task["apps"] and not any(p["fresh"] == "slow" and p["app"] for p in out):
            probe(f"{app}__show_account", {}, [field], "account",
                  f"the {field.replace('_', ' ')} of my {app.replace('_', ' ')} account", "slow")
    return out


def groups(task, domain):
    """Spotify values asked for indirectly: the songs of one playlist and one
    album in the user's library. The agent reads the library to find the
    playlist or album, then each song; the same song reads answer every group
    about those songs. The team families' write likes a song of the playlist
    (its like count is asked for afterwards)."""
    if "spotify" not in task["apps"]:
        return [], None
    login = next((c["arguments"] for turn in task["gold"] for step in turn["steps"]
                  for c in step if c["name"] == "auth_login"
                  and c["arguments"].get("app") == "spotify"), None)
    if login is None:
        return [], None
    try:
        domain.login("spotify", login.get("username") or task["email"], login["password"])
        playlists = domain.call("spotify__show_playlist_library", {}, shadow=True) or []
        albums = domain.call("spotify__show_album_library", {}, shadow=True) or []
        liked = {s.get("song_id") for s in
                 domain.call("spotify__show_liked_songs", {}, shadow=True) or []}
    except Exception:  # noqa: BLE001 - no library: no groups
        return [], None
    out, songs_of = [], {}

    def songs(name, label, kind, via, ids):
        def group(key, field, what, ask):
            return {"key": f"{kind}-{key}", "ask": f"{ask} of each song in {name}", "via": via,
                    "items": [{"call": {"name": "spotify__show_song", "arguments": {"song_id": i}},
                               "field": [field], "label": f"{label} song {i} {what}",
                               "fresh": "slow", "app": None} for i in ids]}
        songs_of[kind] = ids
        return [group("plays", "play_count", "plays", "the play count"),
                group("duration", "duration", "seconds", "the duration in seconds"),
                group("likes", "like_count", "likes", "the like count")]

    playlist = next((p for p in playlists if 3 <= len(p.get("song_ids") or [])), None)
    if playlist:
        out += songs(f"my Spotify playlist \"{playlist['title']}\"", "playlist", "playlist",
                     [{"name": "spotify__show_playlist_library", "arguments": {}}],
                     playlist["song_ids"][:8])
    album = next((a for a in albums if 3 <= len(a.get("song_ids") or [])
                  and (not playlist or not set(a["song_ids"]) & set(playlist["song_ids"]))),
                 None)
    if album:
        out += songs(f"the album \"{album['title']}\" in my Spotify library", "album", "album",
                     [{"name": "spotify__show_album_library", "arguments": {}}],
                     album["song_ids"][:8])
    if len(out) < 4:
        return [], None
    target = next((i for i in songs_of.get("playlist", []) if i not in liked), None)
    write = None
    if target is not None and "spotify__like_song" in domain.tools:
        write = {"text": f"Like song {target} on Spotify.", "group": "playlist-likes",
                 "steps": [[{"name": "spotify__like_song", "arguments": {"song_id": target}}]]}
    return out, write


def refusable(task, domain):
    """Requests of the user's own apps that the service refuses because the
    state does not allow them (added 2026-12-09, for the ``refused_retry``
    family): unliking a song that was never liked, taking a song out of a
    playlist it is not in, deleting a file that is not there, dropping a
    friend who is not one, or acting on an id that is not the user's any more.

    Nothing of this is applied, so the same request is refused again whenever
    it is sent - which is what the family needs. Only the candidates the
    reference run actually sees refused are kept (``data/recon/overlays.py``),
    so a guess that the environment happens to allow is dropped.
    """
    logins = {c["arguments"]["app"]: c["arguments"] for turn in task["gold"]
              for step in turn["steps"] for c in step if c["name"] == "auth_login"}
    out = []

    def read(name, arguments=None):
        try:
            return domain.call(name, arguments or {}, shadow=True) or []
        except Exception:  # noqa: BLE001 - nothing to read: no candidate
            return []

    def spare(rows, key):
        """An id of this kind that is not the user's (one past the largest)."""
        ids = [row[key] for row in rows if isinstance(row, dict) and row.get(key)]
        return max(ids) + 7 if ids else None

    for app, login in sorted(logins.items()):
        try:
            domain.login(app, login.get("username") or task["email"], login["password"])
        except Exception:  # noqa: BLE001 - cannot sign in: no candidate for this app
            continue
        if app == "spotify":
            liked = {s.get("song_id") for s in read("spotify__show_liked_songs")}
            playlists = read("spotify__show_playlist_library")
            playlist = next((p for p in playlists if p.get("song_ids")), None)
            if playlist:
                never = next((s for s in playlist["song_ids"] if s not in liked), None)
                if never is not None:
                    out.append({"name": "spotify__unlike_song", "arguments": {"song_id": never}})
                outside = next((s for s in range(1, 1000)
                                if s not in playlist["song_ids"]), None)
                if outside is not None:
                    out.append({"name": "spotify__remove_song_from_playlist",
                                "arguments": {"playlist_id": playlist["playlist_id"],
                                              "song_id": outside}})
        if app == "phone":
            alarm = spare(read("phone__show_alarms"), "alarm_id")
            if alarm is not None:
                out.append({"name": "phone__delete_alarm", "arguments": {"alarm_id": alarm}})
            contact = spare(read("phone__search_contacts"), "contact_id")
            if contact is not None:
                out.append({"name": "phone__delete_contact",
                            "arguments": {"contact_id": contact}})
        if app == "venmo":
            out.append({"name": "venmo__remove_friend",
                        "arguments": {"user_email": "not.a.friend@example.com"}})
        if app == "simple_note":
            note = spare(read("simple_note__search_notes"), "note_id")
            if note is not None:
                out.append({"name": "simple_note__delete_note", "arguments": {"note_id": note}})
        if app == "file_system":
            out.append({"name": "file_system__delete_file",
                        "arguments": {"file_path": "~/Documents/no-such-report-2026.txt"}})
    return [c for c in out if c["name"] in domain.tools]


def build():
    from data.recon.common import reference
    entries = json.loads((DATA / "appworld-tasks.json").read_text())
    manifest = json.loads((DATA / "manifest.json").read_text())["datasets"]["appworld"]
    tasks, cases = [], []
    for entry in entries:
        base, domain = base_task(entry)
        own = reference({**{k: v for k, v in base.items() if k != "prelude"}, "events": []})
        errors = len(own["errors"])  # errors of the original trace itself
        writes = [(t, s, call["name"]) for t, turn in enumerate(base["gold"])
                  for s, step in enumerate(turn["steps"]) for call in step
                  if domain.tools.get(call["name"], {}).get("kind") == "write"]
        split = "dev" if entry["id"] in manifest["dev"] else "heldout"
        team, write = groups(base, domain)
        built = overlays(base, probes(base, domain), writes, NON_IDEMPOTENT, errors,
                         keyed=KEYED, verify=VERIFY, groups=team, team_write=write,
                         refusable=refusable(base, domain))
        print(f"  {entry['id']}: {len(base['gold'][0]['steps'])} steps, "
              f"{own['logical_calls']} calls, {errors} errors in the original trace, "
              f"{len(built)} cases", flush=True)
        for task in built:
            tasks.append(task)
            cases.append({"case_id": task["id"], "dataset": "lab", "task_id": task["id"],
                          "scenario": task["family"], "split": split,
                          "source_dataset": "appworld", "source_task_id": entry["id"],
                          "augmented": False, "augmentation": None})
    return tasks, cases
