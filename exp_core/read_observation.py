"""Passive, opt-in observations of model-issued reads (not Host prefetch/retries).

Rates use read calls as their denominator. Conditions describe visible evidence,
not the model's motivation or whether the whole call was unnecessary.
"""
import hashlib
import json
from collections import Counter

from exp_core.scheduler_policy import resolve


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
                                     separators=(',', ':')).encode()).hexdigest()


def has_omissions(value):
    if isinstance(value, dict):
        return '_omitted' in value or any(has_omissions(v) for v in value.values())
    return isinstance(value, list) and any(has_omissions(v) for v in value)


# One comparison policy for every arm, even ones with no read store.
REFERENCE_TTL = resolve("unified_team")["ttl"]


def repeat_reason(old, event):
    """Classify completed read attempts. Only verified matches are avoidable."""
    if old is None:
        return "first"
    if old["failed"]:
        return "retry_after_failure"
    if event["failed"]:
        return "current_failure"
    if event["same_decision_repeat"]:
        return "same_decision"
    if old["incomplete"] or event["incomplete"]:
        return "incomplete"
    if event["explicit_recheck"]:
        return "explicit_recheck"
    if (old["epochs"] != event["epochs"] or old["epoch_changed_during_call"]
            or event["epoch_changed_during_call"]):
        return "epoch_changed"
    fresh = event["fresh_class"]
    if fresh in ("strict", "volatile"):
        return "fresh_read_required"
    if event["truth_status"] == "unauthorized":
        return "unauthorized"
    if event["server_value_changed"] or event["returned_value_changed"]:
        return "value_changed"
    if (not event["epochs"] or fresh not in ("slow", "static")
            or old["fresh_class"] != fresh or old["now"] is None or event["now"] is None
            or old["world_step"] is None or event["world_step"] is None):
        return "unknown"
    ttl = REFERENCE_TTL[fresh]
    if (event["now"] - old["now"] >= REFERENCE_TTL["wall_clock_cap_s"]
            or (ttl is not None and event["world_step"] - old["world_step"] >= ttl)):
        return "expired"
    if (event["truth_status"] != "measured" or event["server_value_changed"] is not False
            or event["returned_value_changed"] is not False):
        return "unknown"
    return "verified"


class ReadObservation:
    def __init__(self):
        self.events = []
        self.previous = {}
        self.visible = {}
        self.turns = {}
        self.decisions = 0

    def decision(self, *, turn, step, speaker, task, compact, recheck,
                 published, cache_versions):
        # The runner removes a compacted turn's tool messages. Other agents
        # have independent conversations, even when their Host is shared.
        if compact and self.turns.get(speaker) != turn:
            self.visible[speaker] = {}
        self.turns[speaker] = turn
        self.decisions += 1
        return {'decision': self.decisions, 'turn': turn, 'step': step,
                'speaker': speaker, 'task': task, 'history_compacted': compact,
                'explicit_recheck': recheck,
                '_visible': dict(self.visible.get(speaker, {})),
                '_published': published, '_cache': cache_versions}

    def before(self, context, *, identity, subject, name, arguments, truth=None,
               epochs=None, fresh_class=None, world_step=None, now=None):
        key = fingerprint([subject, identity])
        old = self.previous.get(key)
        item = context['_published'].get(identity)
        event = {k: v for k, v in context.items() if not k.startswith('_')}
        event.update(tool=name, read_key=key, scope_key=fingerprint(json.loads(identity)[0]),
                     repeat=old is not None, epochs=epochs, now=now, world_step=world_step,
                     fresh_class=fresh_class,
                     tool_result_visible=bool(old and not old["failed"] and
                                              context["_visible"].get(key) == old["version"]),
                     published=item is not None,
                     published_form=('history_reference' if item and item.get('shown_earlier')
                                     else 'values_with_omissions' if item and has_omissions(item)
                                     else 'values' if item else 'none'),
                     host_cache_valid=identity in context['_cache'],
                     previous_failed=old['failed'] if old else None,
                     cross_agent=(old['speaker'] != context['speaker']) if old else None,
                     cross_task=(old['task'] != context['task']) if old else None,
                     same_decision_repeat=(old['decision'] == context['decision']) if old else False,
                     turns_since_last_read=context['turn'] - old['turn'] if old else None,
                     truth_status='not_measured', server_value_changed=None,
                     returned_value_changed=None)
        # Evaluation truth is fetched AFTER the model has decided and is never
        # shown to it or used to update the Host. A failure remains unknown.
        if old and not old['failed'] and truth is not None:
            try:
                payload = truth(name, arguments)
                if payload.get('ok'):
                    event['truth_status'] = 'measured'
                    event['server_value_changed'] = fingerprint(payload['value']) != old['version']
                else:
                    event['truth_status'] = payload.get('error_code') or 'unavailable'
            except Exception:
                event['truth_status'] = 'check_failed'
        return event

    def after(self, event, result, *, server_requests, m2_hit, end_epochs=None):
        old = self.previous.get(event['read_key'])
        failed = isinstance(result, dict) and 'error' in result
        version = fingerprint(result)
        if old and not old['failed'] and not failed:
            event['returned_value_changed'] = version != old['version']
        event.update(failed=failed, server_requests=server_requests, m2_hit=m2_hit)
        event.update(incomplete=has_omissions(result),
                     epoch_changed_during_call=end_epochs is not None and event["epochs"] != end_epochs)
        event["repeat_reason"] = repeat_reason(old, event)
        self.events.append(event)
        stored = {**event, "version": version}
        if m2_hit and not failed:
            # A cache hit cannot renew the lifetime of the fetched value.
            known = old and not old["failed"] and old["version"] == version
            for key in ("world_step", "now"):
                stored[key] = old[key] if known else None
        self.previous[event["read_key"]] = stored
        if not failed:
            self.visible.setdefault(event['speaker'], {})[event['read_key']] = version

    def result(self):
        repeated = [e for e in self.events if e['repeat']]
        counts = Counter(e["repeat_reason"] for e in repeated)
        return {"schema_version": 2, "repeat_counts": dict(counts),
                "verified_repeat_reads": counts["verified"],
                "visible_verified_reads": sum(e["repeat_reason"] == "verified"
                                              and e["tool_result_visible"] for e in repeated),
                "unverified_repeat_reads": counts["unknown"],
                "necessary_repeat_reads": sum(n for reason, n in counts.items()
                                              if reason not in ("verified", "unknown", "same_decision")),
                'denominator': 'model_issued_read_calls',
                'decisions': self.decisions, 'read_calls': len(self.events),
                'repeat_read_calls': len(repeated),
                'repeat_read_rate': len(repeated) / len(self.events) if self.events else None,
                'repeat_server_requests': sum(e['server_requests'] for e in repeated),
                'repeat_m2_hits': sum(e['m2_hit'] for e in repeated),
                'repeat_truth_status': dict(Counter(e['truth_status'] for e in repeated)),
                'events': self.events}
