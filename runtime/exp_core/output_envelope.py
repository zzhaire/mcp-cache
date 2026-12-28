"""Transport-only normalization. The original event and usage are retained."""
def unwrap(msg, names):
    if 'StructuredOutput' in names or not isinstance(msg,dict):
        return msg
    calls=msg.get('calls')
    if not isinstance(calls,list) or len(calls)!=1 or not isinstance(calls[0],dict):
        return msg
    outer=calls[0]
    inner=outer.get('arguments')
    if (outer.get('name')!='StructuredOutput' or not isinstance(inner,dict)
        or set(inner)!={'calls','done','answer'} or inner['done'] is not True
        or inner['calls']!=[] or not isinstance(inner['answer'],str)
        or not inner['answer'].strip() or msg.get('answer','') not in ('',inner['answer'])):
        return msg
    return inner
