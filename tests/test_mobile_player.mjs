import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
const source=readFileSync(new URL('../mijntv/web/mobile.js',import.meta.url),'utf8');
const recovery=source.slice(source.indexOf('function playerDiagnostic('),source.indexOf('function renderPlayerLanguages('));
function fixture(state={ready:true,state:'playing',native_vod:true}){
  const calls={diagnostics:[],status:0,attached:0,restarts:0,cleared:0,heartbeat:0};
  const context={player:{token:'private-session-token',kind:'episode',native_vod:true},playerGeneration:1,recovering:false,restarting:false,clientReloaded:false,
    video:{error:{code:2},readyState:0,networkState:3},$ :()=>({open:true}),
    api:async(path,data)=>{if(path.endsWith('/diagnostic')){calls.diagnostics.push(data);return {};}calls.status++;return state;},
    handlePlayerState:()=>false,position:()=>125,clearVideo:()=>{calls.cleared++;},
    attachVideo:()=>{calls.attached++;},setInterval:()=>{calls.heartbeat++;return 1;},checkPlayer:()=>{},
    restartPlayer:()=>{calls.restarts++;}};
  vm.createContext(context);vm.runInContext(recovery,context);
  return {context,calls};
}
test('browser transport failure reattaches a ready VOD without switching provider source',async()=>{
  const {context,calls}=fixture();
  await context.recoverPlayer('network failure');
  assert.equal(calls.attached,1);assert.equal(calls.restarts,0);assert.equal(calls.heartbeat,1);
  assert.equal(context.player.initial_position,125);
  assert.deepEqual(calls.diagnostics.map(d=>d.event),['video_error','reload']);
  assert.equal(context.recovering,false);
});
test('a second browser failure uses bounded normal source recovery',async()=>{
  const {context,calls}=fixture();
  await context.recoverPlayer('first');await context.recoverPlayer('second');
  assert.equal(calls.attached,1);assert.equal(calls.restarts,1);
});
test('a browser-induced pause does not discard a ready provider stream',async()=>{
  const {context,calls}=fixture({ready:true,state:'paused',native_vod:true});
  await context.recoverPlayer('paused after network error');
  assert.equal(calls.attached,1);assert.equal(calls.restarts,0);
});
test('an unavailable backend is not mistaken for a healthy browser session',async()=>{
  const {context,calls}=fixture({ready:false,state:'loading'});
  await context.recoverPlayer('failure');
  assert.equal(calls.attached,0);assert.equal(calls.restarts,1);
});
test('a late response cannot reopen a player which has been closed',async()=>{
  const {context,calls}=fixture();let resolve;
  context.api=path=>path.endsWith('/diagnostic')?Promise.resolve({}):new Promise(r=>resolve=r);
  const pending=context.recoverPlayer('failure');context.playerGeneration=2;context.player=null;
  resolve({ready:true,state:'playing'});await pending;
  assert.equal(calls.attached,0);assert.equal(calls.restarts,0);
});
test('concurrent Safari errors do not cause duplicate reloads',async()=>{
  const {context,calls}=fixture();
  await Promise.all([context.recoverPlayer('first'),context.recoverPlayer('second')]);
  assert.equal(calls.status,1);assert.equal(calls.attached,1);
});
test('programmatic video clearing suppresses stale error and pause callbacks until attachment',()=>{
  const body=source.slice(source.indexOf('function clearVideo()'),source.indexOf('function setPlayerStage('));
  const context={attaching:false,playerTimer:1,heartbeat:1,hls:null,origin:1,preview:1,lastPause:false,
    clearTimeout:()=>{},clearInterval:()=>{},video:{pause:()=>{},removeAttribute:()=>{},load:()=>{}}};
  vm.createContext(context);vm.runInContext(body,context);context.clearVideo();
  assert.equal(context.attaching,true);assert.equal(context.origin,null);
});
