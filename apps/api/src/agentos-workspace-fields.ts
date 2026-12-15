// Field definitions adapted from AgentOS_Workspaces_16/app/catalog.py.
import { z } from 'zod';

type Field = { name: string; label: string; type: 'text'|'textarea'|'number'|'select'; maxLength?: number; required?: boolean; options?: string[]; min?: number; integer?: boolean };
const text = (name:string,label:string,maxLength=120,required=false):Field => ({name,label,type:maxLength>500?'textarea':'text',maxLength,required});
const choice = (name:string,label:string,...options:string[]):Field => ({name,label,type:'select',options});
const number = (name:string,label:string,min=0,integer=false):Field => ({name,label,type:'number',min,integer});
export const workspaceFields: Readonly<Record<string, readonly Field[]>> = {
  code:[text('repository','Dépôt Git'),choice('language','Langage','Python','JavaScript','TypeScript','Rust','Go','Autre'),text('runtime','Image de runtime'),text('branch','Branche'),text('command','Commande souhaitée',1000),choice('status','État déclaré','à configurer','prêt','archivé')],
  browser:[text('url','Site cible',500),text('task','Instruction',2000),choice('permission','Autorisation souhaitée','lecture seule','actions avec confirmation'),choice('status','État déclaré','à préparer','autorisé','terminé')],
  memory:[text('content','Contenu de la mémoire',8000,true),choice('category','Catégorie','fait','procédure','préférence','résultat','leçon'),text('tags','Tags séparés par des virgules')],
  skills:[text('instructions','Instructions',6000,true),text('tool','Outil souhaité'),text('version','Version'),choice('status','État déclaré','en test','validé','désactivé')],
  evolution:[text('hypothesis','Hypothèse',2500,true),text('metric','Métrique'),text('baseline','Résultat de référence'),text('candidate','Nouvelle approche'),number('score','Score mesuré',-1e12),choice('status','État déclaré','proposé','en test','validé','rejeté')],
  training:[text('model','Modèle'),text('dataset','Dataset'),choice('recipe','Méthode','fine-tuning','LoRA','QLoRA','training','évaluation'),number('epochs','Époques',1,true),text('gpu','GPU demandé'),choice('status','État déclaré','planifié','en attente','en cours','terminé','échec')],
  multiagent:[text('objective','Mission collective',2500),text('agents','Agents et rôles',2500),choice('strategy','Stratégie','séquentielle','parallèle','superviseur'),choice('status','État déclaré','brouillon','prêt','terminé')],
  files:[text('description','Description',3000),choice('category','Catégorie','dataset','livrable','référence','autre')],
  automation:[text('task','Mission à déclencher',2000),choice('trigger','Déclencheur','manuel','horaire','quotidien','webhook'),text('schedule','Planification (UTC)'),choice('status','État déclaré','brouillon','prêt','suspendu')],
  models:[text('provider','Fournisseur'),text('model','Nom du modèle'),number('context','Contexte (tokens)',1,true),text('notes','Notes',1800)],
  tools:[text('provider','Service'),text('base_url','URL de API',500),text('scopes','Autorisations souhaitées'),choice('status','État déclaré','à connecter','configuré','désactivé')],
  compute:[text('provider','Pool / fournisseur'),text('gpu','Modèle GPU'),number('vram','VRAM (Go)'),number('cpu','vCPU',0,true),number('ram','RAM (Go)'),number('hourly_rate','Tarif EUR/heure'),choice('status','État déclaré','catalogue','disponible','maintenance')],
  observability:[choice('severity','Sévérité','info','warning','critical'),text('source','Source'),text('details','Détails',2500),choice('status','État déclaré','ouvert','surveillé','résolu')],
  deploy:[text('artifact','Application / modèle'),choice('environment','Environnement','dev','staging','production'),text('endpoint','URL de service',500),text('version','Version'),choice('status','État déclaré','prévu','en validation','actif','rollback')],
  budgets:[text('scope','Portée (agent / projet)'),number('ceiling','Plafond EUR'),choice('approval','Approbation souhaitée','actions sensibles','toutes les actions','aucune action externe'),choice('network','Accès réseau souhaité','bloqué','liste autorisée','contrôlé'),choice('status','État déclaré','brouillon','approuvé','suspendu')],
};
export function fieldsFor(space:string): readonly Field[] | undefined {
  return Object.hasOwn(workspaceFields,space) ? workspaceFields[space] : undefined;
}
export function parseWorkspacePayload(space:string, raw:unknown): Record<string,string|number> | null {
  const fields=fieldsFor(space);
  if(!fields) return null;
  const shape:Record<string,z.ZodType<string|number|undefined>>={};
  for(const field of fields) {
    if(field.type==='number'){
      let schema=z.number().finite().min(field.min??0).max(1e12);
      if(field.integer) schema=schema.int();
      shape[field.name]=schema.optional();
    }else if(field.type==='select'){
      shape[field.name]=z.enum(field.options as [string,...string[]]).optional();
    }else{
      const schema=z.string().trim().min(field.required?1:0).max(field.maxLength??120);
      shape[field.name]=field.required?schema:schema.optional();
    }
  }
  const parsed=z.object(shape).strict().safeParse(raw);
  if(!parsed.success) return null;
  return Object.fromEntries(Object.entries(parsed.data).filter((entry):entry is [string,string|number]=>entry[1]!==undefined));
}
export const workspaceMode = (space:string) =>
  space==='missions'?'COLLABORATION':space==='files'?'PRIVATE_FILES':space==='observability'?'ACTIVITY_AND_RECORDS':'PRIVATE_RECORDS';
export const runtimePending = (space:string) =>
  ['code','browser','skills','evolution','training','multiagent','automation','models','tools','compute','deploy','budgets'].includes(space);
