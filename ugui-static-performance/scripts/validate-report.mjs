import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
export function validate(report,manifest,nodes){
 const errors=[],ids=new Set(nodes.map(n=>n.id)),ev=new Set(Object.keys(manifest.evidence||{}));
 if(report.measuredDrawCalls!==null)errors.push('measuredDrawCalls must be null for static analysis');
 if(typeof report.summary!=='string'||!report.summary.trim())errors.push('summary required');
 if(!Array.isArray(report.findings))errors.push('findings array required');
 if(report.schemaVersion!==undefined&&![1,2].includes(report.schemaVersion))errors.push('Unsupported schemaVersion');
 const text=v=>typeof v==='string'&&!!v.trim();
 const seen=new Set();
 for(const f of report.findings||[]){
  if(!f.id||seen.has(f.id))errors.push('Missing/duplicate finding id');seen.add(f.id);
  if(!['batching','cpu','gc','overdraw','memory','data-quality'].includes(f.category))errors.push('Unknown category');
  if(!['confirmed','conditional','unknown'].includes(f.confidence))errors.push('Unknown confidence');
  if(!Array.isArray(f.evidenceIds)||!f.evidenceIds.length||f.evidenceIds.some(x=>!ev.has(x)))errors.push('Unknown/missing evidence');
  if(!Array.isArray(f.nodeIds)||!f.nodeIds.length||f.nodeIds.some(x=>!ids.has(x)))errors.push('Unknown/missing node');
  for(const key of ['finding','recommendation'])if(typeof f[key]!=='string'||!f[key].trim())errors.push(key+' required');
  for(const key of ['conditions','validation'])if(!Array.isArray(f[key]))errors.push(key+' array required');
  if(!Array.isArray(f.implementationSteps)||!f.implementationSteps.length||f.implementationSteps.some(s=>typeof s!=='string'||!s.trim()))errors.push('Concrete implementationSteps required');
  if(typeof f.rollback!=='string'||!f.rollback.trim())errors.push('rollback required');
  if(report.schemaVersion===2){
   for(const key of ['layoutChange','codeChange']){
    const c=f[key];
    if(!c||!['proposed','conditional','not-applicable'].includes(c.status)||!text(c.reason))errors.push(key+' status/reason required');
    if(c&&c.status!=='not-applicable')for(const field of key==='layoutChange'?['before','after']:['proposal'])if(!text(c[field]))errors.push(key+'.'+field+' required');
   }
   const c=f.codeChange;
   if(!c||!['scan-only','source-inspected'].includes(c.evidenceLevel)||!Array.isArray(c.sources))errors.push('codeChange evidenceLevel/sources required');
   if(c?.evidenceLevel==='source-inspected'&&(!Array.isArray(c.sources)||!c.sources.length||c.sources.some(s=>!s||!text(s.path)||!Number.isInteger(s.line)||s.line<1||!/^[a-f0-9]{64}$/i.test(s.sha256||'')||!text(s.observation))))errors.push('Inspected source location/hash/observation required');
   if(!Array.isArray(f.risks)||!f.risks.length)errors.push('Specific risks required');
   else for(const risk of f.risks)for(const field of ['trigger','impact','mitigation','validation','rollbackTrigger'])if(!text(risk?.[field]))errors.push('risk.'+field+' required');
  }
  const art=f.artImpact;
  if(!art||!['asset-inspected','preview-inspected','unverified'].includes(art.evidenceLevel))errors.push('artImpact evidenceLevel required');
  for(const key of ['evidence','preserve','tradeoff'])if(typeof art?.[key]!=='string'||!art[key].trim())errors.push('artImpact.'+key+' required');
 }
 if(!Array.isArray(report.targets))errors.push('targets array required');
 for(const t of report.targets||[]){
  if(!Number.isInteger(t.value)||t.value<0)errors.push('Target must be nonnegative integer');
  if(!['materialTextureGroups','sequentialBatchEstimate'].includes(t.metric))errors.push('Target metric is not static');
  if(!t.formula||!Array.isArray(t.conditions)||!t.conditions.length)errors.push('Target formula/conditions required');
  if(!Array.isArray(t.evidenceIds)||!t.evidenceIds.length||t.evidenceIds.some(x=>!ev.has(x)))errors.push('Target evidence invalid');
  if(!manifest.coverage?.effectiveInstancesResolved)errors.push('Resolve instance overrides before numeric targets');
 }
 return errors;
}
if(process.argv[1]&&import.meta.url===pathToFileURL(path.resolve(process.argv[1])).href){
 const args={};for(let i=2;i<process.argv.length;i+=2)args[process.argv[i].slice(2)]=process.argv[i+1];
 const read=async p=>JSON.parse(await fs.readFile(p,'utf8'));
 const errors=validate(await read(args.report),await read(path.join(args.scan,'manifest.json')),await read(path.join(args.scan,'nodes.json')));
 console.log(errors.length?errors.join('\n'):'Report references and static scope validated');
 process.exitCode=errors.length?1:0;
}

