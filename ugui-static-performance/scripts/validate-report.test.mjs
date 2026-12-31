import test from 'node:test';
import assert from 'node:assert/strict';
import {validate} from './validate-report.mjs';
const manifest={evidence:{E1:{}},coverage:{effectiveInstancesResolved:true}};
const nodes=[{id:'N1'}];
const valid=()=>({measuredDrawCalls:null,summary:'Static finding',findings:[{id:'R1',nodeIds:['N1'],evidenceIds:['E1'],category:'cpu',confidence:'conditional',finding:'Text raycast enabled',recommendation:'Check handlers',artImpact:{evidenceLevel:'unverified',evidence:'Serialized only',preserve:'Input coverage',tradeoff:'Visual state not verified'},implementationSteps:['Disable only decorative text raycast'],rollback:'Restore if input changes',conditions:[],validation:['Check input']}],targets:[]});
test('accept referenced static finding',()=>assert.deepEqual(validate(valid(),manifest,nodes),[]));
test('reject invented node or evidence',()=>{const r=valid();r.findings[0].nodeIds=['fake'];r.findings[0].evidenceIds=['fake'];assert.equal(validate(r,manifest,nodes).length,2);});
test('reject measured draw call in static report',()=>{const r=valid();r.measuredDrawCalls=12;assert.ok(validate(r,manifest,nodes).length);});
test('reject recommendation without art evidence or implementation',()=>{const r=valid();delete r.findings[0].artImpact;r.findings[0].implementationSteps=[];assert.ok(validate(r,manifest,nodes).length>=2);});
test('suppress targets with unresolved instances',()=>{const r=valid();r.targets=[{value:6,metric:'materialTextureGroups',formula:'1+2+3',conditions:['single page'],evidenceIds:['E1']}];assert.deepEqual(validate(r,manifest,nodes),[]);assert.ok(validate(r,{...manifest,coverage:{effectiveInstancesResolved:false}},nodes).length);});


const v2=()=>{const r=valid();r.schemaVersion=2;Object.assign(r.findings[0],{
 layoutChange:{status:'not-applicable',reason:'Only hit flags'},
 codeChange:{status:'conditional',reason:'Handlers not inspected',evidenceLevel:'scan-only',sources:[],proposal:'Check event ownership'},
 risks:[{trigger:'Label handles input',impact:'Input lost',mitigation:'Retain hit surface',validation:'Exercise click/drag',rollbackTrigger:'Lost input'}]
});return r;};
test('accept v2 proposal',()=>assert.deepEqual(validate(v2(),manifest,nodes),[]));
test('reject missing structural advice and risks',()=>{const r=v2();delete r.findings[0].layoutChange;r.findings[0].risks=[];assert.equal(validate(r,manifest,nodes).length,2);});
test('require proposed layout before/after',()=>{const r=v2();r.findings[0].layoutChange.status='proposed';assert.equal(validate(r,manifest,nodes).length,2);});
test('require inspected source provenance',()=>{const r=v2();r.findings[0].codeChange.evidenceLevel='source-inspected';assert.ok(validate(r,manifest,nodes).length);r.findings[0].codeChange.sources=[{path:'UI.cs',line:12,sha256:'a'.repeat(64),observation:'Handler on text'}];assert.deepEqual(validate(r,manifest,nodes),[]);});
test('require risk verification and rollback',()=>{const r=v2();delete r.findings[0].risks[0].validation;delete r.findings[0].risks[0].rollbackTrigger;assert.equal(validate(r,manifest,nodes).length,2);});
