// Offline smoke tests. No browser or network dependency.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/index.html','utf8');
const elements={};
for(const m of html.matchAll(/id="([a-zA-Z0-9]+)"/g)){
  assert(!elements[m[1]]);
  elements[m[1]]={value:'',innerHTML:'',addEventListener(){},scrollIntoView(){}};
}
for(const [k,v] of Object.entries({filter:'latest',sort:'pass',tab:'original'}))elements[k].value=v;
const document={getElementById(s){return elements[s]},addEventListener(){}};
const script=html.split('<script>')[1].split('</script>')[0];
vm.runInNewContext(script+`
assert(!html.includes('AUDIT_ROWS'));
assert(html.includes('仅工具目录'));
assert.equal(visible().length,23);
assert.equal(plans.length,52);
assert.equal(selected.arm,'guarded_single');
assert.equal(selected.cost,2427);
assert.equal(plans.find(p=>p.arm==='rw_fastmcp').pass90,26);
assert.equal(plans.find(p=>p.arm==='rw_merchant').version,30);
assert.equal(selected.ext[0],133);
assert.equal(current.ext[0],53);
assert.equal(featured.length,12);
assert.equal(featured.filter(t=>t.category==='literature').length,4);
assert.equal(($('chart').innerHTML.match(/data-key=/g)||[]).length,12);
$('filter').value='related';render();
assert.equal(visible().length,featured.length);
for(const p of featured) {
  assert($('chart').innerHTML.includes(p.caption));
  assert($('chart').innerHTML.includes(fmt(p.cost)));
  if(['literature','internal'].includes(p.category))assert.equal(p.ext,null);
}
for(const p of plans){
  pick(p.id);assert.equal(selected.id,p.id);
  assert($('count').textContent.includes('90 条'));
  assert($('count').textContent.includes(fmt(p.cost)));
  for(const [t,ix,base] of [['changed',3,1729],['bare',4,3309]]){
    assert.equal(p.rows.reduce((n,r)=>n+r[ix],0),p.cost-base);
    if(p.diffs.length)assert.equal(p.diffs.reduce((n,r)=>n+r[ix===3?3:5],0),p.cost-base);
    $('tab').value=t;details();
    assert($('count').textContent.includes('显示 '+p.rows.filter(r=>r[ix]!==0).length+' 条'));
  }
  $('tab').value='failed';details();
  if(p.ext)assert($('count').textContent.includes('显示 '+(133-p.ext[0])+' 条'));
}
$('filter').value='related';$('find').value='gateway';render();
assert.equal(visible().length,1);
assert.equal(selected.arm,'rw_gateway');
console.log('Passed: both baselines, chart, drilldown, filters and totals.');
`,{document,assert,console,html});
