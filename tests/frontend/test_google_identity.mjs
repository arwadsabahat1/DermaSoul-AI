import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const frontend=fileURLToPath(new URL('../../frontend/',import.meta.url));
const require=createRequire(path.join(frontend,'package.json'));
const ts=require('typescript');
const source=fs.readFileSync(path.join(frontend,'src/lib/googleIdentity.ts'),'utf8');
const compiled=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;

function harness(initialGoogle) {
  let now=0,nextId=0;
  const timers=new Map(), scripts=[];
  const window={google:initialGoogle,
    setTimeout(callback,delay){const id=++nextId;timers.set(id,{callback,due:now+delay});return id;},
    clearTimeout(id){timers.delete(id);},
  };
  const document={createElement(){return {remove(){this.removed=true;}};},head:{appendChild(script){scripts.push(script);}}};
  const context={exports:{},window,document,Promise,Error};
  vm.runInNewContext(compiled,context);
  async function flush(){for(let i=0;i<10;i++)await Promise.resolve();}
  async function advance(ms){
    const target=now+ms;
    for(;;){
      const pending=[...timers].filter(([,timer])=>timer.due<=target).sort((a,b)=>a[1].due-b[1].due)[0];
      if(!pending)break;
      const [id,timer]=pending;now=timer.due;timers.delete(id);timer.callback();await flush();
    }
    now=target;await flush();
  }
  const sdk={initialize(){},renderButton(){}};
  function succeed(index=scripts.length-1){window.google={accounts:{id:sdk}};scripts[index].onload?.();}
  function fail(index=scripts.length-1){scripts[index].onerror?.();}
  return {load:context.exports.loadGoogleIdentity,scripts,timers,window,sdk,succeed,fail,advance,flush};
}

let checks=0;
{
  const sdk={initialize(){},renderButton(){}};
  const h=harness({accounts:{id:sdk}});
  assert.equal(await h.load(),sdk);assert.equal(h.scripts.length,0);checks++;
}
{
  const h=harness();const first=h.load(),second=h.load();
  assert.equal(first,second);assert.equal(h.scripts.length,1);
  h.succeed();assert.equal(await first,h.sdk);assert.equal(await second,h.sdk);assert.equal(h.timers.size,0);checks++;
}
{
  const h=harness();let rejected=false;
  const pending=h.load();pending.catch(()=>{rejected=true;});
  await h.advance(16000);
  assert.equal(rejected,false);assert.equal(h.scripts.length,1);
  h.succeed();assert.equal(await pending,h.sdk);checks++;
}
{
  const h=harness();const pending=h.load();h.fail();await h.flush();await h.advance(750);
  assert.equal(h.scripts.length,2);assert.equal(h.scripts[0].removed,true);
  h.succeed();assert.equal(await pending,h.sdk);checks++;
}
{
  const h=harness();const pending=h.load();const rejected=assert.rejects(pending,/browser could not reach Google/);
  h.fail();await h.flush();await h.advance(750);h.fail();await rejected;
  assert.equal(h.scripts.length,2);assert.equal(h.timers.size,0);
  const retry=h.load();assert.equal(h.scripts.length,3);h.succeed();assert.equal(await retry,h.sdk);checks++;
}
{
  const h=harness();const pending=h.load();const rejected=assert.rejects(pending,/took too long/);
  await h.advance(30000);await h.advance(750);assert.equal(h.scripts.length,2);
  await h.advance(30000);await rejected;
  assert.equal(h.scripts.length,2);assert.equal(h.timers.size,0);checks++;
}
{
  const h=harness({maps:{}});const pending=h.load();
  assert.equal(h.scripts.length,1);h.succeed();assert.equal(await pending,h.sdk);checks++;
}
{
  const h=harness();const pending=h.load();const oldError=h.scripts[0].onerror;
  h.succeed();assert.equal(await pending,h.sdk);oldError();await h.advance(60000);
  assert.equal(h.scripts.length,1);assert.equal(await h.load(),h.sdk);checks++;
}
console.log(`Google identity loader: ${checks} checks passed (cached/concurrent loading, slow response, automatic/manual retry, bounded timeout, partial namespace and late events).`);
