// New experimental composition. Planned electrical quantities and measured
// position remain separate. No design approval, access or energisation claim.
import {currentA} from './current-from-power.mjs';
import {createDirectWalk} from './tools/satnav/walk/direct.mjs';
import * as compass from './tools/satnav/vendor/9698781539e549deaa6ecaa4a2b34610c1f9fd29/nav/compass.mjs';
import * as maths from './tools/satnav/vendor/9698781539e549deaa6ecaa4a2b34610c1f9fd29/vendor/grid-distance-maths/src/geodesy.mjs';
import {readFileSync} from 'node:fs';

export function inspectCircuitAtWaypoint(input) {
  const {target,fix,nowMs,apparentPowerVa,voltageV,phases}=input;
  if (!Array.isArray(target)||target.length!==2||!target.every(Number.isFinite)||
      Math.abs(target[0])>180||Math.abs(target[1])>90||!Number.isFinite(nowMs)||
      !['single','three'].includes(phases)) throw new RangeError('invalid target, clock or phase');
  const planned=currentA({apparentPowerVa,voltageV,phases});
  if (!Number.isFinite(planned.value)||planned.value<=0) throw new RangeError('invalid result');
  const walk=createDirectWalk(maths,compass);
  walk.setTargets([{id:'circuit-visit',coordinate:target}]);
  const location=walk.locate(fix,nowMs);
  return {planned:{currentA:planned.value,unit:'A',basis:'stated apparent power and voltage'},
          measuredPosition:{status:location.status,distanceM:location.distanceM??null},
          approval:'NOT_ASSESSED'};
}
const inputs=JSON.parse(readFileSync(0,'utf8'));
console.log(JSON.stringify(inputs.map(input=>{
  try {return {ok:true,result:inspectCircuitAtWaypoint(input)};}
  catch(e) {return {ok:false,reason:e.name};}
})));
