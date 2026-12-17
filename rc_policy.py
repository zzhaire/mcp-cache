"""Explicit, opt-in development arms. No changes to the default profile."""
def arm_for(label):
    baseline={'B0':'bare','B0-P':'bare','Full Static Cache':'strong','B1':'rw_openai',
              'B2':'rw_fastmcp','B3':'rw_gateway','B4':'rw_merchant'}
    if label in baseline:
        return baseline[label],None
    if label=='B5-Hierarchical':
        return 'rw_hierarchical',None
    modes={'Full-Disclose':'full','Full':'full','Recent':'recent','Fixed-partial':'fixed',
           'Question-rule':'question','None':'none','Adaptive':'scoped','R1':'adaptive'}
    if label not in {*modes,'Ours','Both','Cache-only','Disclose-only','Neither','No-M1','No-M2','No-M3','No-M4'}:
        raise ValueError(label)
    publish={'read_results':label not in ('Cache-only','Neither','No-M2','None'),
             'operations':label=='Ours','serve_hits':label not in ('Disclose-only','Neither','No-M2'),
             'intent_selector':modes.get(label,'scoped')}
    cfg={'scheduler':{'base':'unified_team','overrides':{'publish':publish,
         'session':{'confirm_sign_in':'turn'},'ttl':{'refresh_in_turn':'requested'},
         'prefetch':{'enabled':False}}}}
    if label.startswith('No-'):
        cfg['disabled_modules']=[label[3:]]
    return 'ours',cfg
