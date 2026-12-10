import json
import unittest

from exp_core.model import repaired_native_calls
from scripts.field_pilot import select_fields


class TrialChecks(unittest.TestCase):
    def test_repair_preserves_identity_and_batch(self):
        schema = {'type':'object','properties':{'value':{'type':'number'}},'required':['value']}
        tools = {'write':schema}
        original = [{'name':'write','arguments':{'arguments':'{"value": 12}'}}]
        corrected = {'done':False,'calls':[{'name':'write','arguments':{'value':12}}]}
        self.assertEqual(repaired_native_calls(original,corrected,tools),corrected['calls'])
        for candidate in ([{'name':'write','arguments':{'value':13}}],corrected['calls']*2,
                          [{'name':'other','arguments':{'value':12}}],[]):
            self.assertIsNone(repaired_native_calls(original,{'done':False,'calls':candidate},tools))

    def test_object_selection_preserves_ambiguous_membership_and_scope(self):
        key=lambda s,n,a:json.dumps([s,n,a])
        catalog=[(key('task','spotify__search_playlists',{'query':'same'}),
                  [{'title':'Same','playlist_id':i,'song_ids':[i],'owner':{'name':str(i)}} for i in (2,3)])]
        for i in (2,3,4):
            catalog.append((key('task','spotify__show_song',{'song_id':i}),
                            {'song_id':i,'title':'track','duration':25,'play_count':1,'unused':'x'}))
        catalog.append((key('other','spotify__show_song',{'song_id':2}),{'song_id':2,'duration':999}))
        class Snapshot:
            supports_meta=True
            def iter_valid_reads(self):return iter(catalog)
        items,size,ids=select_fields(Snapshot(),'task',8192,set(),{},24,full_max_bytes=1024,
                                      question='duration of each song in my playlist "Same"',history={})
        self.assertLessEqual(size,8192)
        self.assertEqual({json.loads(i)[0] for i in ids},{'task'})
        parent=next(i for i in items if i['call']=='spotify__search_playlists')
        self.assertEqual(len(parent['values']['matching_records']),2)
        tracks=[i['values'] for i in items if i['call']=='spotify__show_song']
        self.assertEqual({i['song_id'] for i in tracks},{2,3})
        self.assertTrue(all(i['duration']==25 and 'unused' not in i for i in tracks))
