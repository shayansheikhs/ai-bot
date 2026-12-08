// Run: node tests/test_dashboard_isolation.js
// Isolated DOM/canvas contract test; not a browser screenshot test.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '..', 'web');
const css = fs.readFileSync(path.join(root, 'agent_floor.css'), 'utf8');
assert.match(css, /grid-template-areas:"hdr hdr" "policy policy" "telemetry telemetry" "side main"/);
const src = fs.readFileSync(path.join(root, 'heatmap_view.js'), 'utf8');
let paints = 0, calls = 0;
const labelsDrawn = [];
const ctx = new Proxy({}, { get: (_, key) => {
  if (key === 'fillRect') return () => paints++;
  if (key === 'fillText') return (txt, x, y) => labelsDrawn.push({ txt, x, y });
  return () => {};
}});
const canvas = { parentElement: {clientWidth:800,clientHeight:520}, getContext:()=>ctx, width:800, height:520 };
const status = {textContent:''};
const elements = {'hm-canvas':canvas,'hm-upd':status};
let release;
const hanging = new Promise(r=>{release=r});
const document = {getElementById:id=>elements[id] || null, addEventListener(){}, querySelectorAll:()=>[]};
const window = {devicePixelRatio:1};
const sandbox = {document,window,AbortController,setTimeout,clearTimeout,setInterval,fetch:async(url)=>{
  calls++;
  if(url.includes('/api/heatmap?')) return {ok:true,json:async()=>({
    ok:true,tf:'15m',candles:[{open:100,close:101,high:102,low:99}],price_min:99,price_max:102,
    liquidity_walls:[
      {label:'BSL Pool', price:101.00, kind:'BUY_SIDE', strength:'HIGH'},
      {label:'Swing High', price:101.02, kind:'BUY_SIDE', strength:'MED'}
    ],
    validation:{data_source:'TEST FIXTURE'}
  })};
  if(url==='/api/comex_orderflow') return {ok:false,status:503};
  if(url==='/api/backtest_reports') return hanging;
  return {ok:true,json:async()=>({ok:true})};
}};
vm.runInNewContext(src,sandbox);
(async()=>{
  window.renderHeatmapView(true);
  window.renderHeatmapView(true);
  await new Promise(r=>setTimeout(r,20));
  assert(paints>0, 'chart renders before slow ancillary report finishes');
  assert.equal(calls,11,'same-timeframe duplicate refresh is suppressed');
  assert.match(status.textContent,/COMEX/,'optional endpoint failure displayed');
  const wallLabels = labelsDrawn.filter(l => /BSL Pool|Swing High/.test(l.txt));
  assert.equal(wallLabels.length, 2, 'both liquidity wall labels drawn');
  assert(Math.abs(wallLabels[1].y - wallLabels[0].y) >= 10, 'close liquidity wall labels must not overlap vertically');
  release({ok:true,json:async()=>({ok:true})});
  await new Promise(r=>setTimeout(r,20));
  console.log('PASS: grid rows, independent chart rendering, duplicate refresh, failure status, wall label separation');
})().catch(e=>{console.error(e);process.exitCode=1});
