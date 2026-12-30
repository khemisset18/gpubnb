import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const code = readFileSync(new URL('./auth.js',import.meta.url),'utf8');
const settle = async () => { for (let i=0;i<12;i++) await new Promise(resolve=>setImmediate(resolve)); };

// A visitor coming back from Google, with a new account whose profile is still empty.
async function backFromGoogle(next) {
  const location={ search:`?next=${encodeURIComponent(next)}`, origin:'https://site.test', href:'' };
  const calls=[];
  const element=()=>({ style:{}, addEventListener(){} });
  const window={ GPUBNB_API_URL:'/api', GPUBNB_AUTH_CONFIG:{supabaseUrl:'https://auth.test',supabaseAnonKey:'public'},
    supabase:{createClient:()=>({auth:{getSession:async()=>({data:{session:{access_token:'token'}}})}})} };
  runInNewContext(code,{ window, location, URL, URLSearchParams, document:{querySelector:element},
    fetch:async path=>{ calls.push(path); return {ok:true,json:async()=>({user:{needsOnboarding:true}})}; } });
  await settle();
  return { href:location.href, calls };
}

test('Google alone leads a new visitor back to the free rental, without wallet or profile form',async()=>{
  const page=await backFromGoogle('free-rental.html?listing=listing1');
  assert.equal(page.href,'free-rental.html?listing=listing1');
  assert.deepEqual(page.calls,['/api/auth/supabase']);
});
test('every other page still asks for the profile first',async()=>{
  assert.equal((await backFromGoogle('publish.html')).href,'onboarding.html?next=publish.html');
});
