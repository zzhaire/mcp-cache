"""Tool-level adaptation of Begum et al., https://www.mdpi.com/2504-4990/8/2/30.
Map TTL classes to this lab's static/slow/volatile contracts. Enforce identity
isolation and dependency-tag invalidation. No workflow or cross-user caching.
"""
from exp_core.policies import make_policy
POLICY=make_policy('rw_hierarchical','B5-Hierarchical','Tool-level adaptation',('M1','M3','M4'))
POLICY['scheduler']={'base':'fixed_rules','overrides':{
    'invalidation':{'granularity':'resource'},'ttl':{'static':3600,'slow':60,'volatile':0}}}
INFO={'name':'hierarchical','method_id':'B5-Hierarchical','reproduction_status':'partial_adaptation',
      'source':'https://www.mdpi.com/2504-4990/8/2/30','scope':'Tool-only, class TTL and dependency invalidation'}
