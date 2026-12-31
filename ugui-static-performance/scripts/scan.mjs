import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
import {resolveOutput} from './output-path.mjs';

const opts={};
for(let i=2;i<process.argv.length;i+=2){if(!process.argv[i].startsWith('--')||!process.argv[i+1])throw Error('Expected --key value');opts[process.argv[i].slice(2)]=process.argv[i+1];}
for(const k of ['project','target','server'])if(!opts[k])throw Error('Missing --'+k);
const project=path.resolve(opts.project), target=path.resolve(project,opts.target), out=resolveOutput(project,target,opts.out);
const inside=(base,p)=>{const r=path.relative(base,p);return r===''||(!r.startsWith('..'+path.sep)&&r!=='..'&&!path.isAbsolute(r));};
if(!inside(project,target))throw Error('Target must be inside project');
await fs.access(path.join(project,'ProjectSettings'));
const req=createRequire(path.join(path.resolve(opts.server),'package.json'));
const {Client}=req('@modelcontextprotocol/sdk/client/index.js');
const {StdioClientTransport}=req('@modelcontextprotocol/sdk/client/stdio.js');
const YAML=req('yaml');
await fs.mkdir(path.dirname(out),{recursive:true});
await fs.mkdir(out); await fs.mkdir(path.join(out,'raw'));
const client=new Client({name:'ugui-static-performance',version:'1.0.0'});
const transport=new StdioClientTransport({command:process.execPath,args:[path.join(path.resolve(opts.server),'dist/index.js')],stderr:'inherit'});
const nodes=[],findings=[],gaps=[],deps={},hashes={},evidence={};
const json=(x)=>JSON.stringify(x,(_,v)=>typeof v==='bigint'?String(v):v,2);
const write=(name,x)=>fs.writeFile(path.join(out,name),typeof x==='string'?x:json(x),'utf8');
const relative=p=>path.relative(project,p).replaceAll('\\','/');
let serial=0;
function ev(file,fileID){const id='E'+String(++serial).padStart(5,'0');evidence[id]={file,fileID};return id;}
function finding(rule,n,message){findings.push({id:'F'+String(findings.length+1).padStart(4,'0'),rule,nodeIds:[n.id],evidenceIds:[n.evidence],message});}
async function* walk(p){for(const e of await fs.readdir(p,{withFileTypes:true})){if(e.isSymbolicLink())continue;const q=path.join(p,e.name);if(e.isDirectory())yield*walk(q);else yield q;}}
async function call(name,args){const r=await client.callTool({name,arguments:args});if(r.isError)throw Error(name+': '+json(r));return (r.content||[]).filter(c=>c.type==='text').map(c=>c.text).join('\n');}
let cache={};
try{
 await client.connect(transport);
 await write('raw/init.txt',await call('init_unity_project',{projectPath:project}));
 try{cache=JSON.parse(await fs.readFile(path.join(project,'.unity-mcp-cache.json'),'utf8')).assets||{};}catch{gaps.push('GUID cache unavailable');}
 const resolve=g=>{const a=cache[g];if(!a)return null;const p=a.path;if(!p||p==='Built-in')return {...a,absolute:null};return {...a,absolute:path.isAbsolute(p)?p:path.join(project,p.startsWith('Assets')?p:path.join('Assets',p))};};
 const pkg=path.join(project,'Library/PackageCache');
 try{for await(const p of walk(pkg)){if(!p.endsWith('.cs.meta'))continue;const s=await fs.readFile(p,'utf8'),g=s.match(/^guid:\s*(\w+)/m)?.[1];if(g&&!cache[g])cache[g]={name:path.basename(p,'.cs.meta'),type:'MonoScript',path:p.slice(0,-5)};}}catch{gaps.push('Package script metadata unavailable');}
 const st=await fs.stat(target),dir=st.isDirectory()?target:path.dirname(target);
 await write('raw/browse.txt',await call('browse_unity_project',{projectPath:project,subPath:path.relative(path.join(project,'Assets'),dir).replaceAll('\\','/'),depth:1}));
 await write('raw/list.txt',await call('list_unity_assets',{directory:dir,type:'prefab',recursive:true,limit:10000}));
 const queue=[];
 if(st.isFile()){if(!target.endsWith('.prefab'))throw Error('Target must be prefab');queue.push(target);}else for await(const p of walk(target))if(p.endsWith('.prefab'))queue.push(p);
 if(!queue.length)throw Error('No prefabs');
 const roots=[...queue],seen=new Set();
 while(queue.length){
  const p=queue.shift();if(seen.has(p))continue;seen.add(p);
  const raw=await fs.readFile(p,'utf8'),rel=relative(p);hashes[rel]=crypto.createHash('sha256').update(raw).digest('hex');
  const tag=crypto.createHash('sha256').update(rel).digest('hex').slice(0,16);
  await write('raw/'+tag+'.mcp.txt',await call('parse_unity_file',{filePath:p,config:{preset:'standard',includeDefaultValues:true,includeNullReferences:true,includeDisabledObjects:true}}));
  const blocks=new Map();
  for(const m of raw.replaceAll('\r\n','\n').matchAll(/--- !u!(\d+) &(-?\d+)[^\n]*\n([\s\S]*?)(?=\n--- !u!|$)/g)){
   try{const d=YAML.parse(m[3],{intAsBigInt:true});blocks.set(m[2],{type:Number(m[1]),data:Object.values(d)[0]});}
   catch(e){gaps.push(rel+': YAML block '+m[2]+': '+e.message);}
  }
  const transforms=new Map(),gos=new Map(),components=new Map();
  for(const [id,b] of blocks){
   if(b.type===1001){gaps.push(rel+': unresolved effective PrefabInstance '+id+'; source scanned separately');}
   if(b.type===1)gos.set(id,b.data);
   const go=String(b.data.m_GameObject?.fileID??'');
   if([4,224].includes(b.type)&&go)transforms.set(id,{...b.data,go});
   if(go){if(!components.has(go))components.set(go,[]);components.get(go).push({fileID:id,classID:b.type,type:b.type===114?(resolve(b.data.m_Script?.guid)?.name||'UnresolvedScript'):({222:'CanvasRenderer',223:'Canvas',224:'RectTransform',4:'Transform',198:'ParticleSystem',199:'ParticleSystemRenderer',95:'Animator'}[b.type]||String(b.type)),fields:b.data});}
  }
  const goTransform=new Map([...transforms].map(([id,t])=>[t.go,id]));
  function hierarchy(go,visited=new Set()){
   if(visited.has(go))return {path:'<cycle>',active:null,canvas:null};
   visited.add(go);const g=gos.get(go),t=transforms.get(goTransform.get(go)),parent=String(t?.m_Father?.fileID??'0');
   const ownCanvas=(components.get(go)||[]).find(c=>c.classID===223)?.fileID;
   if(parent==='0')return {path:g?.m_Name||'<unknown>',active:g?Number(g.m_IsActive)!==0:null,canvas:ownCanvas||null};
   const pt=transforms.get(parent);
   if(!pt)return {path:'<unresolved-parent>/'+(g?.m_Name||go),active:null,canvas:ownCanvas||null};
   const h=hierarchy(pt.go,visited);return {path:h.path+'/'+g.m_Name,active:Number(g.m_IsActive)===0?false:h.active,canvas:ownCanvas||h.canvas};
  }
  for(const [go,g] of gos){
   const h=hierarchy(go),t=transforms.get(goTransform.get(go)),cs=components.get(go)||[];
   const n={id:rel+':'+go,prefab:rel,fileID:go,path:h.path,activeInHierarchy:h.active,canvasId:h.canvas,evidence:ev(rel,go),transform:t||null,components:cs};
   nodes.push(n);
   for(const c of cs){
    if(c.type==='UnresolvedScript')finding('DATA-001',n,'Component script GUID unresolved; not proof of Missing Script');
    if(c.type==='TextMeshProUGUI'&&Number(c.fields.m_RaycastTarget)===1)finding('RAY-001',n,'Text RaycastTarget enabled; check event dependencies');
    if(c.type==='UIParticle'&&Number(c.fields.m_MeshSharing)===0)finding('FX-001',n,'UIParticle mesh sharing disabled; evaluate compatibility');
   }
  }
  for(const g of new Set([...raw.matchAll(/guid:\s*([a-f0-9]{32})/gi)].map(m=>m[1]))){
   if(deps[g])continue;
   const a=resolve(g);deps[g]={guid:g,name:a?.name||null,path:a?.absolute?relative(a.absolute):null,evidence:ev(a?.absolute?relative(a.absolute):rel,g),atlasCandidates:[]};
   if(!a?.absolute){if(!a)gaps.push('Unresolved GUID '+g);continue;}
   if(!inside(project,a.absolute)){gaps.push('External dependency not read: '+a.absolute);continue;}
   if(a.absolute.endsWith('.prefab'))queue.push(a.absolute);
   if(/\.(mat|asset|controller|anim)$/.test(a.absolute)){
    try{const text=await fs.readFile(a.absolute,'utf8');hashes[relative(a.absolute)]=crypto.createHash('sha256').update(text).digest('hex');
     deps[g].summary=text.split(/\r?\n/).filter(l=>/^  m_(Shader|AtlasPopulationMode|AtlasWidth|AtlasHeight|IsMultiAtlasTexturesEnabled|FallbackFontAssetTable|CustomRenderQueue|ValidKeywords|ShaderKeywords):|^  - (OUTLINE_ON|UNDERLAY_ON|MASK_ON)$|^    - _(OutlineWidth|OutlineColor|FaceColor):/.test(l));
     deps[g].references=[...new Set([...text.matchAll(/guid:\s*([a-f0-9]{32})/gi)].map(m=>m[1]))];
    }catch(e){gaps.push('Dependency read failed '+relative(a.absolute));}
   }
  }
 }
 for await(const p of walk(path.join(project,'Assets'))){
  if(!p.endsWith('.spriteatlas')&&!p.endsWith('.spriteatlasv2'))continue;
  const text=await fs.readFile(p,'utf8');hashes[relative(p)]=crypto.createHash('sha256').update(text).digest('hex');
  const refs=new Set([...text.matchAll(/guid:\s*([a-f0-9]{32})/gi)].map(m=>m[1]));
  const folders=[];
  for(const g of refs){const a=resolve(g);if(a?.absolute&&inside(project,a.absolute))try{if((await fs.stat(a.absolute)).isDirectory())folders.push(a.absolute);}catch{}}
  for(const [g,d] of Object.entries(deps)){const a=resolve(g);if(refs.has(g)||(a?.absolute&&folders.some(f=>inside(f,a.absolute))))d.atlasCandidates.push(relative(p));}
 }
 gaps.push('Actual atlas pages, runtime material instances, particle geometry and dynamic glyphs are not verified.');
 await write('nodes.json',nodes);await write('dependencies.json',deps);await write('findings.json',findings);
 await write('manifest.json',{schemaVersion:1,project,target,rootPrefabs:roots.map(relative),scannedPrefabs:[...seen].map(relative),createdAt:new Date().toISOString(),measuredDrawCalls:null,hashes,evidence,gaps:[...new Set(gaps)],coverage:{effectiveInstancesResolved:!gaps.some(x=>x.includes('PrefabInstance')),atlasPagesVerified:false,runtimeStateVerified:false}});
 const md=['# UGUI 静态扫描事实','实际 Draw Call：未采样。节点为各资产直接序列化节点，依赖 prefab 单独列出，不能累加为实际实例。','## 数据缺口',...[...new Set(gaps)].map(x=>'- '+x),'## 节点清单','|证据|资源|节点|激活|Canvas|组件|','|---|---|---|---|---|---|'];
 const esc=x=>String(x??'unknown').replaceAll('|','\\|').replaceAll('\n',' ');
 for(const n of nodes)md.push('|'+[n.evidence,n.prefab,n.path,n.activeInHierarchy,n.canvasId,n.components.map(c=>c.type).join(', ')].map(esc).join('|')+'|');
 md.push('## 规则发现',...findings.map(f=>'- '+f.id+' '+f.evidenceIds.join(',')+' '+f.message),'## 模型任务','结合 nodes/dependencies 逐节点解释材质、字体、图集、交互及特效问题。引用 evidence ID；未知状态保留未知。生成 report.json 并验证后输出 performance-report.html。');
 await write('analysis-input.md',md.join('\n'));
 console.log(json({output:out,prefabs:seen.size,nodes:nodes.length,findings:findings.length,gaps:new Set(gaps).size}));
}catch(e){await write('failure.json',{error:String(e),gaps,hashes});throw e;}
finally{await client.close();}

