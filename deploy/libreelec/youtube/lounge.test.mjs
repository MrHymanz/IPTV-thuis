// Offline protocol tests: only synthetic IDs/tokens, no YouTube or video requests.
import test from 'node:test';
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const base=path.resolve(process.env.IPTV_CAST_TEST_PACKAGE || 'node_modules/yt-cast-receiver');
const load=async file=>(await import(pathToFileURL(path.join(base,'dist/lib',file)))).default;
const BindParams=await load('app/BindParams.js');
const Session=await load('app/Session.js');
const Pairing=await load('app/PairingCodeRequestService.js');

test('all bind request types send the screen secret with validation enabled',()=>{
 const p=new BindParams({deviceId:'device',screenName:'test',screenApp:'test',theme:'cl'});
 p.updateWithMdxContext({screenId:'test-screen',screenIdSecret:'test-secret'});
 p.updateWithLoungeToken({loungeToken:'test-token'});
 p.SID='test-sid';p.gsessionid='test-session';
 for(const kind of ['initSession','rpc','sendMessage']){
  const q=new URLSearchParams(p.toQueryString(kind));
  assert.equal(q.get('screenId'),'test-screen');
  assert.equal(q.get('screenIdSecret'),'test-secret');
  assert.equal(q.get('enforce_screen_id_secret_validation'),'true');
 }
});

test('legacy stored screen IDs are replaced; generated secret reaches bind and DIAL pairing',async()=>{
 const original=globalThis.fetch, timer=globalThis.setTimeout;
 const requests=[];
 globalThis.setTimeout=()=>0;
 globalThis.fetch=async (address,options={})=>{
  const u=new URL(address);requests.push({u,body:options.body});
  if(u.pathname.endsWith('/generate_screen_id')){
   assert.equal(u.searchParams.get('enable_screen_id_secret_generation'),'true');
   return Response.json({screenId:'new-screen',screenIdSecret:'new-secret'});
  }
  if(u.pathname.endsWith('/get_lounge_token_batch'))
   return Response.json({screens:[{screenId:'new-screen',loungeToken:'test-token'}]});
  if(u.pathname.endsWith('/register_pairing_code'))return new Response('OK');
  if(u.pathname.endsWith('/bind'))throw new Error('Fixture stops before opening RPC');
  throw new Error('Unexpected request in offline fixture');
 };
 try {
  const logger={debug(){},warn(){},error(){},info(){}};
  const dataStore={async get(){return {screenId:'old-screen'};},async set(){}};
  const session=new Session({screenName:'test',screenApp:'test',logger,dataStore});
  session.sendMessage=async()=>false; // No player state messages in this startup fixture.
  await assert.rejects(session.begin());
  const bind=requests.find(r=>r.u.pathname.endsWith('/bind'));
  assert.ok(bind);
  assert.equal(bind.u.searchParams.get('screenIdSecret'),'new-secret');
  assert.equal(bind.u.searchParams.get('enforce_screen_id_secret_validation'),'true');
  await session.registerPairingCode('fixture-code');
  const pair=requests.find(r=>r.u.pathname.endsWith('/register_pairing_code'));
  assert.equal(pair.body.get('screenIdSecret'),'new-secret');
  assert.equal(pair.body.get('screenId'),'new-screen');
  assert.equal(pair.body.get('enforce_screen_id_secret_validation'),'true');
 } finally {globalThis.fetch=original;globalThis.setTimeout=timer;}
});

test('manual TV-code request authenticates the screen too',async()=>{
 const original=globalThis.fetch;
 let body;
 globalThis.fetch=async (_url,options)=>{body=options.body;return new Response('123 456 789');};
 const pairing=new Pairing({id:'test-screen',secret:'test-secret',name:'test',app:'test'},
                          {loungeIdToken:'test-token',id:'test-device'});
 try {
  const received=new Promise((resolve,reject)=>{pairing.once('response',resolve);pairing.once('error',reject);});
  pairing.start();
  assert.equal(await received,'123 456 789');
  assert.equal(body.get('screenIdSecret'),'test-secret');
  assert.equal(body.get('enforce_screen_id_secret_validation'),'true');
 } finally {pairing.stop();globalThis.fetch=original;}
});

test('screen registration without a secret fails before binding',async()=>{
 const original=globalThis.fetch;
 let bindings=0;
 globalThis.fetch=async address=>{
  const u=new URL(address);
  if(u.pathname.endsWith('/generate_screen_id'))return Response.json({screenId:'legacy-screen'});
  bindings++;throw new Error('No requests allowed without a screen secret');
 };
 try {
  const session=new Session({screenName:'test',screenApp:'test',logger:{debug(){},warn(){},error(){},info(){}}});
  session.sendMessage=async()=>false;
  await assert.rejects(session.begin());
  assert.equal(bindings,0);
 } finally {globalThis.fetch=original;}
});
