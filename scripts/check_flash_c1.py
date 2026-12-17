from flash_c1 import decode
import json
tag='｜｜DSML｜｜ '
def wrap(v):return '<'+tag+'calls>'+v+'</calls>'
obj={'name':'tool','arguments':{'x':0}}
assert decode(wrap(json.dumps(obj)))==[obj]
assert decode(wrap(json.dumps([obj,obj])))==[obj,obj]
assert decode(f'<{tag}invoke name="x">{{"foo":1}}</{tag}invoke>')==[{'name':'x','arguments':{'foo':1}}]
for v in ['','[]','{}','{"name":"x","arguments":[]}', '{"name":"x","arguments":{},"name":"y"}','[{},null]','{"name":"x","arguments":{"x":NaN}}',json.dumps(obj)+'{}',json.dumps(dict(obj,done=True))]:
    assert decode(wrap(v)) is None,v
for v in ['prose'+wrap(json.dumps(obj)),wrap(json.dumps(obj))+'extra',wrap(json.dumps(obj))[:-3],'<'+tag+'invoke name="x">bad</'+tag+'invoke>']:
    assert decode(v) is None,v
print('16 interface checks OK')
