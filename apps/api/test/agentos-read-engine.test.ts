import assert from 'node:assert/strict';
import test from 'node:test';
import {AgentosReadError,decodeReadBody,isPublicReadAddress,parseReadEndpoints,readApprovedEndpoint} from '../src/agentos-read-engine.js';

const endpoint={id:'docs',label:'Docs',url:'https://docs.example.com/page',type:'document' as const};
test('reader registry only accepts fixed canonical HTTPS endpoints, unique IDs and no secrets',()=>{
  assert.deepEqual(parseReadEndpoints(JSON.stringify([endpoint])),[endpoint]);
  assert.deepEqual(parseReadEndpoints('[]'),[]);
  for(const url of [
    'http://docs.example.com/page','https://docs.example.com:8443/page','https://a:b@docs.example.com/page',
    'https://docs.example.com/page?token=secret','https://docs.example.com/page#x','https://127.0.0.1/',
    'https://[::1]/','https://localhost/','https://service.internal/','https://service.local/',
    'https://docs.example.com./page','https://DOCS.example.com/page',
  ])assert.throws(()=>parseReadEndpoints(JSON.stringify([{...endpoint,url}])),AgentosReadError,url);
  assert.throws(()=>parseReadEndpoints(JSON.stringify([endpoint,endpoint])),AgentosReadError);
  assert.throws(()=>parseReadEndpoints(JSON.stringify([{...endpoint,headers:{authorization:'secret'}}])),AgentosReadError);
  assert.throws(()=>parseReadEndpoints('not json'),AgentosReadError);
});
test('public IP policy denies special-use and mixed DNS results before transport; pins accepted IPv4',async()=>{
  for(const ip of ['0.0.0.0','10.1.2.3','100.64.0.1','127.1.2.3','169.254.169.254','172.31.0.1','192.168.1.1','192.0.0.1','192.0.2.1','192.88.99.1','198.18.0.1','198.51.100.1','203.0.113.1','224.1.1.1','240.0.0.1','255.255.255.255','168.63.129.16','::1','::ffff:127.0.0.1','not-ip'])assert.equal(isPublicReadAddress(ip),false,ip);
  assert.equal(isPublicReadAddress('8.8.8.8'),true);
  let calls=0;
  const transport=async(target:URL,ip:string,type:'document'|'json')=>{
    calls++;assert.equal(target.hostname,'docs.example.com');assert.equal(target.pathname,'/page');assert.equal(ip,'8.8.8.8');assert.equal(type,'document');
    return {contentType:'text/plain',text:'hello',bytes:5};
  };
  for(const addresses of [[],['127.0.0.1'],['8.8.8.8','10.0.0.1'],['::1']])await assert.rejects(readApprovedEndpoint(endpoint,async()=>addresses,transport),/read_address_denied/);
  await assert.rejects(readApprovedEndpoint(endpoint,async()=>{throw Error('private DNS detail')},transport),/read_dns_failed/);
  assert.equal(calls,0);
  assert.equal((await readApprovedEndpoint(endpoint,async host=>{assert.equal(host,'docs.example.com');return ['8.8.8.8'];},transport)).text,'hello');
  assert.equal(calls,1);
});
test('reader rejects redirects, oversized/compressed responses, unsupported content, malformed UTF-8 and JSON',()=>{
  const text=Buffer.from('hello'),headers={'content-type':'text/plain','content-length':'5'};
  assert.deepEqual(decodeReadBody('document',200,headers,text),{contentType:'text/plain',text:'hello',bytes:5});
  const html='<script>alert(1)</script>';
  assert.equal(decodeReadBody('document',200,{'content-type':'text/html'},Buffer.from(html)).text,html);
  assert.equal(decodeReadBody('json',200,{'content-type':'application/problem+json'},Buffer.from('{"ok":true}')).text,'{"ok":true}');
  for(const status of [201,301,302,307,308,401,404,500])assert.throws(()=>decodeReadBody('document',status,headers,text),/read_upstream_status/);
  assert.throws(()=>decodeReadBody('document',200,{'content-type':'image/png'},text),/read_unsupported_content_type/);
  assert.throws(()=>decodeReadBody('json',200,headers,text),/read_unsupported_content_type/);
  assert.throws(()=>decodeReadBody('document',200,{...headers,'content-encoding':'gzip'},text),/read_unsupported_encoding/);
  assert.throws(()=>decodeReadBody('document',200,{...headers,'content-length':'131073'},text),/read_invalid_size/);
  assert.throws(()=>decodeReadBody('document',200,{...headers,'content-length':'4'},text),/read_invalid_size/);
  assert.throws(()=>decodeReadBody('document',200,{'content-type':'text/plain'},Buffer.alloc(131073)),/read_invalid_size/);
  assert.throws(()=>decodeReadBody('document',200,{'content-type':'text/plain'},Buffer.from([255])),/read_invalid_body/);
  assert.throws(()=>decodeReadBody('json',200,{'content-type':'application/json'},text),/read_invalid_body/);
});
