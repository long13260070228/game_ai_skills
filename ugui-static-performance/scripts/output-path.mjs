import path from 'node:path';
import crypto from 'node:crypto';

export function resolveOutput(project,target,explicitOut){
 if(explicitOut)return path.resolve(explicitOut);
 const name=path.basename(target).replace(/\.prefab$/i,'').replace(/[^\p{L}\p{N}_.-]+/gu,'_')||'target';
 const stamp=new Date().toISOString().replace(/[-:.]/g,'');
 return path.join(project,'Output','ugui-static-performance',`${name}-${stamp}-${crypto.randomBytes(4).toString('hex')}`);
}
