"""Conservative offline recheck of entity-bound roaming fields; preserve raw grades."""
import re

VALUE = r'yes|no|true|false|on|off|enabled|disabled|not enabled|not disabled'
POSITIVE = {'yes', 'true', 'on', 'enabled', 'not disabled'}


def roaming_values(text, line_id):
    values = set()
    column = None
    for line in text.splitlines():
        line = line.strip().replace('**', '').replace('`', '').lower()
        if '|' in line:
            cells = [cell.strip() for cell in line.strip('|').split('|')]
            headers = [i for i,v in enumerate(cells) if re.fullmatch(r'(?:data )?roaming(?: enabled| status)?\??',v)]
            if headers:
                column = headers[0]
                continue
            if column is not None and column < len(cells) and any(
                    re.fullmatch(r'(?:line )?' + line_id, cell) for cell in cells):
                val = cells[column]
                if re.fullmatch(VALUE, val):
                    values.add(val in POSITIVE)
            continue
        column = None
        # Only take one line's own list entry and an explicitly named state.
        if not re.match(r'^(?:[-*]\s*)?(?:line\s+)?' + line_id + r'\b',line):
            continue
        if set(re.findall(r'\bl\d{4}\b',line)) != {line_id}:
            continue
        for match in re.finditer(r'\b(?:data )?roaming(?: status)?(?:\s+is|\s*[:=])?\s+(' + VALUE + r')(?=[.;,]|$)',line):
            values.add(match[1] in POSITIVE)
    return values


def audit(row):
    result = {}
    for check in row['oracle']['overlay']['checks']:
        match = re.fullmatch(r'answer turn (\d+) (L\d+) roaming',check['check'])
        if not match or not isinstance(check['want'], bool):
            continue
        turn, entity = match.groups()
        observed = roaming_values(row['turn_answers'][int(turn)],entity.lower())
        if len(observed)==1:
            code = 'verified_correct' if check['want'] in observed else 'verified_wrong'
        else:
            code = 'unresolved'
        result[check['check']] = {'raw_ok':check['ok'],'offline':code}
    return result
