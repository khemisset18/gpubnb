import {createHash} from 'node:crypto';
import {z} from 'zod';

export const localOperations=['normalize-text','sha256','json-validate','word-count','keywords'] as const;
export type LocalOperation=typeof localOperations[number];
export const localSkillInput=z.object({operation:z.enum(localOperations),text:z.string().max(8000)}).strict();
export type LocalSkillInput=z.infer<typeof localSkillInput>;
export const evaluationInput=z.object({
  baseline:z.enum(localOperations),candidate:z.enum(localOperations),
  cases:z.array(z.object({text:z.string().max(1000),expected:z.string().max(1000)}).strict()).min(1).max(20),
}).strict();
const words=(text:string)=>text.normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().match(/[\p{L}\p{N}]+/gu)??[];
export function executeLocalSkill(input:LocalSkillInput):string{
  // Closed set of deterministic, CPU-bounded data transformations. No shell,
  // dynamic code, file system, external service, credentials or network access.
  switch(input.operation){
    case 'normalize-text':return input.text.normalize('NFC').replace(/\s+/gu,' ').trim();
    case 'sha256':return createHash('sha256').update(input.text,'utf8').digest('hex');
    case 'json-validate':try{JSON.parse(input.text);return 'valid';}catch{return 'invalid';}
    case 'word-count':return String(words(input.text).length);
    case 'keywords':{
      const counts=new Map<string,number>();
      for(const token of words(input.text).filter(w=>w.length>=3&&w.length<=80))counts.set(token,(counts.get(token)??0)+1);
      return [...counts].sort((a,b)=>b[1]-a[1]||(a[0]<b[0]?-1:a[0]>b[0]?1:0)).slice(0,10).map(([term])=>term).join(', ');
    }
  }
}
export function evaluateLocalSkills(input:z.infer<typeof evaluationInput>){
  const cases=input.cases.map(({text,expected},index)=>({
    index:index+1,baselinePassed:executeLocalSkill({operation:input.baseline,text})===expected,
    candidatePassed:executeLocalSkill({operation:input.candidate,text})===expected,
  }));
  const baselinePassed=cases.filter(x=>x.baselinePassed).length;
  const candidatePassed=cases.filter(x=>x.candidatePassed).length;
  return {method:'exact_match',total:cases.length,baselinePassed,candidatePassed,delta:candidatePassed-baselinePassed,cases};
}
export function rankMemory<T extends {id:string;title:string;payload:unknown}>(rows:T[],query:string){
  const terms=[...new Set(words(query))].slice(0,30);
  if(!terms.length)return [];
  const matches=rows.map(row=>{
    const payload=row.payload&&typeof row.payload==='object'?row.payload as Record<string,unknown>:{};
    const title=new Set(words(row.title));
    const body=new Set(words([payload.content,payload.tags,payload.category].filter(x=>typeof x==='string').join(' ')));
    const score=terms.reduce((n,term)=>n+(title.has(term)?3:0)+(body.has(term)?1:0),0);
    return {row,score};
  }).filter(x=>x.score>0);
  return matches.sort((a,b)=>b.score-a.score||(a.row.id<b.row.id?-1:a.row.id>b.row.id?1:0)).slice(0,10);
}
