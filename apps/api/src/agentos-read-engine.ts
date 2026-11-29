import { Resolver } from 'node:dns/promises';
import { Agent, request } from 'node:https';
import { isIP } from 'node:net';
import { checkServerIdentity } from 'node:tls';
import { z } from 'zod';

const maxBytes=131072;
const approvedReadAgent=new Agent({keepAlive:false});
export const providerBearerToken=z.string().min(8).max(2048).regex(/^[A-Za-z0-9._~+/\-]+=*$/)
  .refine(token=>!token.startsWith('gpubnb_agentos_'));
const endpointSchema=z.object({
  id:z.string().regex(/^[a-z][a-z0-9-]{0,39}$/),
  label:z.string().trim().min(1).max(100),
  url:z.string().max(1000),
  type:z.enum(['document','json']),
}).strict();
export type ReadEndpoint=z.infer<typeof endpointSchema>;
export class AgentosReadError extends Error {
  constructor(public readonly code:string){super(code);}
}

function safeTarget(raw:string):URL{
  let target:URL;
  try{target=new URL(raw);}catch{throw new AgentosReadError('invalid_read_endpoint');}
  const host=target.hostname;
  if(target.protocol!=='https:'||target.username||target.password||target.port||target.search||target.hash||
    !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(host)||
    /\.(?:localhost|local|internal|onion|test|invalid|example|lan|home|arpa)$/.test(host)||
    isIP(host)!==0||raw!==target.href)
    throw new AgentosReadError('invalid_read_endpoint');
  return target;
}
export function parseReadEndpoints(raw:string):ReadEndpoint[]{
  let decoded:unknown;
  try{decoded=JSON.parse(raw);}catch{throw new AgentosReadError('invalid_read_endpoint_registry');}
  const result=z.array(endpointSchema).max(30).safeParse(decoded);
  if(!result.success||new Set(result.data.map(e=>e.id)).size!==result.data.length)
    throw new AgentosReadError('invalid_read_endpoint_registry');
  for(const entry of result.data)safeTarget(entry.url);
  return result.data;
}
// Conservative IPv4-only policy. IPv6 and special-use ranges fail closed.
// Network-level egress controls remain necessary on deployments where public
// addresses may be internally routed.
export function isPublicReadAddress(ip:string):boolean{
  if(isIP(ip)!==4)return false;
  const [a,b,c]=ip.split('.').map(Number);
  if(a===undefined||b===undefined||c===undefined)return false;
  return !(a===0||a===10||a===127||a>=224||
    (a===100&&b>=64&&b<=127)||(a===169&&b===254)||
    (a===172&&b>=16&&b<=31)||(a===192&&b===168)||
    (a===192&&b===0&&(c===0||c===2))||(a===192&&b===88&&c===99)||
    (a===198&&(b===18||b===19))||(a===198&&b===51&&c===100)||
    (a===203&&b===0&&c===113)||ip==='168.63.129.16');
}
export type ReadResponse={contentType:string;text:string;bytes:number};
type Resolve=(hostname:string)=>Promise<string[]>;
type Transport=(target:URL,address:string,type:ReadEndpoint['type'])=>Promise<ReadResponse>;
async function resolvePublic(host:string){
  const resolver=new Resolver({timeout:2000,tries:1});
  return resolver.resolve4(host);
}
export function decodeReadBody(type:ReadEndpoint['type'],status:number|undefined,headers:Record<string,string|string[]|undefined>,body:Buffer):ReadResponse{
  if(status!==200)throw new AgentosReadError('read_upstream_status');
  const contentType=typeof headers['content-type']==='string'?headers['content-type'].split(';')[0]!.trim().toLowerCase():'';
  const json=contentType==='application/json'||/^application\/[a-z0-9.+-]+\+json$/.test(contentType);
  if(type==='json'?!json:!['text/plain','text/html'].includes(contentType))
    throw new AgentosReadError('read_unsupported_content_type');
  if(headers['content-encoding']!==undefined&&headers['content-encoding']!=='identity')
    throw new AgentosReadError('read_unsupported_encoding');
  const length=headers['content-length'];
  if(length!==undefined&&(typeof length!=='string'||!/^\d+$/.test(length)||Number(length)>maxBytes||Number(length)!==body.length))
    throw new AgentosReadError('read_invalid_size');
  if(body.length>maxBytes)throw new AgentosReadError('read_invalid_size');
  let text:string;
  try{text=new TextDecoder('utf-8',{fatal:true}).decode(body);if(type==='json')JSON.parse(text);}
  catch{throw new AgentosReadError('read_invalid_body');}
  return {contentType,text,bytes:body.length};
}
async function httpsTransport(target:URL,address:string,type:ReadEndpoint['type'],bearerToken?:string):Promise<ReadResponse>{
  return new Promise((resolve,reject)=>{
    // Connect directly to the vetted IP (no second DNS lookup). Preserve TLS
    // SNI and certificate verification for the configured hostname.
    const req=request({
      protocol:'https:',hostname:address,port:443,servername:target.hostname,
      checkServerIdentity:(_host,cert)=>checkServerIdentity(target.hostname,cert),
      rejectUnauthorized:true,agent:approvedReadAgent,family:4,method:'GET',path:target.pathname,
      signal:AbortSignal.timeout(6000),
      headers:{host:target.hostname,accept:type==='json'?'application/json':'text/plain, text/html','accept-encoding':'identity','user-agent':'GPUbnb-AgentOS-Read/1',
        ...(bearerToken===undefined?{}:{authorization:'Bearer '+bearerToken})},
    },res=>{
      const rejectResponse=(code:string)=>{reject(new AgentosReadError(code));res.destroy();};
      res.on('error',()=>reject(new AgentosReadError('read_transport_failed')));
      res.on('aborted',()=>reject(new AgentosReadError('read_transport_failed')));
      if(res.statusCode!==200){rejectResponse('read_upstream_status');return;}
      const len=res.headers['content-length'];
      if(len!==undefined&&(!/^\d+$/.test(len)||Number(len)>maxBytes)){rejectResponse('read_invalid_size');return;}
      if(res.headers['content-encoding']!==undefined&&res.headers['content-encoding']!=='identity'){rejectResponse('read_unsupported_encoding');return;}
      const chunks:Buffer[]=[];let total=0;
      res.on('data',(chunk:Buffer)=>{
        total+=chunk.length;
        if(total>maxBytes){rejectResponse('read_invalid_size');return;}
        chunks.push(chunk);
      });
      res.on('end',()=>{
        try{resolve(decodeReadBody(type,res.statusCode,res.headers,Buffer.concat(chunks)));}
        catch(error){reject(error);}
      });
    });
    req.on('error',()=>reject(new AgentosReadError('read_transport_failed')));
    req.end();
  });
}
export async function readApprovedEndpoint(endpoint:ReadEndpoint,resolve:Resolve=resolvePublic,transport:Transport=httpsTransport):Promise<ReadResponse>{
  const target=safeTarget(endpoint.url);
  let addresses:string[];
  try{addresses=await resolve(target.hostname);}catch{throw new AgentosReadError('read_dns_failed');}
  if(!addresses.length||addresses.length>32||addresses.some(ip=>!isPublicReadAddress(ip)))
    throw new AgentosReadError('read_address_denied');
  return transport(target,addresses[0]!,endpoint.type);
}

export async function readApprovedConnector(endpoint:ReadEndpoint,bearerToken:string):Promise<ReadResponse>{
  if(endpoint.type!=='json'||!providerBearerToken.safeParse(bearerToken).success){
    throw new AgentosReadError('connector_credential_unavailable');
  }
  return readApprovedEndpoint(endpoint,resolvePublic,(target,address,type)=>httpsTransport(target,address,type,bearerToken));
}
