// Compatibility for yt-cast-receiver 2.1.0 and YouTube's screenIdSecret API.
// Background: https://github.com/patrickkfkan/yt-cast-receiver/pull/13
// Apply only to the pinned release; fail the build if its source changes.
import {readFileSync, writeFileSync} from 'node:fs';
import path from 'node:path';
const base=path.resolve(process.argv[2] || 'node_modules/yt-cast-receiver');
if(JSON.parse(readFileSync(path.join(base,'package.json'),'utf8')).version!=='2.1.0')
  throw new Error('Review Lounge compatibility for the new dependency version');
function patch(file, changes) {
  const target=path.join(base,'dist/lib',file);
  let source=readFileSync(target,'utf8');
  for(const [before,after,count=1] of changes) {
    if(source.split(before).length-1!==count)throw new Error(`Unexpected dependency source in ${file}: expected ${count}, found ${source.split(before).length-1}`);
    source=source.split(before).join(after);
  }
  writeFileSync(target,source);
}
patch('Constants.js', [[
  '/api/lounge/pairing/generate_screen_id`',
  '/api/lounge/pairing/generate_screen_id?enable_screen_id_secret_generation=true`'
]]);
patch('app/BindParams.js', [[
  '        if (context.deviceId) {',
  '        this.screenId = context.screenId;\n        this.screenIdSecret = context.screenIdSecret;\n        if (context.deviceId) {'
],[
  '            loungeIdToken: this.loungeIdToken,',
  '            loungeIdToken: this.loungeIdToken,\n            screenId: this.screenId,\n            screenIdSecret: this.screenIdSecret,\n            enforce_screen_id_secret_validation: true,'
]]);
const screen='__classPrivateFieldGet(this, _Session_screen, "f")';
const bind='__classPrivateFieldGet(this, _Session_bindParams, "f")';
patch('app/Session.js', [[
  'if (storedMdxContext?.screenId) {',
  'if (storedMdxContext?.screenId && storedMdxContext?.screenIdSecret) {'
],[
  `${screen}.id = storedMdxContext.screenId;`,
  `${screen}.id = storedMdxContext.screenId;\n                ${screen}.secret = storedMdxContext.screenIdSecret;`
],[
  `if (!${screen}.id) {`,
  `if (!${screen}.id || !${screen}.secret) {`, 3
],[
  `${screen}.id = await __classPrivateFieldGet(this, _Session_instances, "m", _Session_generateScreenId).call(this);`,
  `const generated = await __classPrivateFieldGet(this, _Session_instances, "m", _Session_generateScreenId).call(this);\n                ${screen}.id = generated.screenId;\n                ${screen}.secret = generated.screenIdSecret;\n                ${bind}.updateWithMdxContext(generated);`, 2
],[
  '        const screenId = await response.text();',
  `        if (!response.ok) throw new Error('Screen registration rejected');\n        const generated = await response.json();\n        if (!generated || typeof generated.screenId !== 'string' || !generated.screenId ||\n            typeof generated.screenIdSecret !== 'string' || !generated.screenIdSecret)\n            throw new Error('Screen registration incomplete');\n        const screenId = generated.screenId;`
],[
  '        return screenId;',
  '        return generated;'
],[
  `        screenId: ${screen}.id\n`,
  `        screenId: ${screen}.id,\n        screenIdSecret: ${screen}.secret\n`
],[
  `        'device_id': ${bind}.id\n`,
  `        'device_id': ${bind}.id,\n        'screenId': ${screen}.id,\n        'screenIdSecret': ${screen}.secret,\n        'enforce_screen_id_secret_validation': 'true'\n`
]]);
const pairScreen='__classPrivateFieldGet(this, _PairingCodeRequestService_screen, "f")';
patch('app/PairingCodeRequestService.js', [[
  "        'device_id': __classPrivateFieldGet(this, _PairingCodeRequestService_bindParams, \"f\").id\n",
  `        'device_id': __classPrivateFieldGet(this, _PairingCodeRequestService_bindParams, "f").id,\n        'screenId': ${pairScreen}.id,\n        'screenIdSecret': ${pairScreen}.secret,\n        'enforce_screen_id_secret_validation': 'true'\n`
]]);
