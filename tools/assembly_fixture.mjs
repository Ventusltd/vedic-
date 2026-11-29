// Experimental conventional AI baseline, not production or an additional maths instrument.
import assert from 'node:assert/strict';
import {createDirectWalk} from './tools/satnav/walk/direct.mjs';
import * as compass from './tools/satnav/vendor/9698781539e549deaa6ecaa4a2b34610c1f9fd29/nav/compass.mjs';
import * as maths from './tools/satnav/vendor/9698781539e549deaa6ecaa4a2b34610c1f9fd29/vendor/grid-distance-maths/src/geodesy.mjs';

const target = [0,0];
const now = 20000;
const rad = Math.PI/180;
// Independent spherical vector angle and tangent projection, only for this comparison.
function baseline(fix) {
  if (!fix || ![fix.longitude,fix.latitude,fix.accuracyM,fix.timestampMs].every(Number.isFinite)
      || Math.abs(fix.longitude)>180 || Math.abs(fix.latitude)>90 || fix.accuracyM<0
      || fix.accuracyM>30 || now-fix.timestampMs<0 || now-fix.timestampMs>10000) return {status:'waiting'};
  const p=fix.latitude*rad, l=fix.longitude*rad;
  const u=[Math.cos(p)*Math.cos(l),Math.cos(p)*Math.sin(l),Math.sin(p)];
  const metres=6378137*Math.atan2(Math.hypot(u[1],u[2]),u[0]);
  if (metres+fix.accuracyM<=15) return {status:'complete'};
  const heading=metres<=fix.accuracyM?null:(Math.atan2(-Math.sin(l),-Math.sin(p)*Math.cos(l))/rad+360)%360;
  return {status:'guiding',distanceM:metres,bearingDeg:heading};
}
const fix=(longitude,latitude,accuracyM=3,timestampMs=now)=>({longitude,latitude,accuracyM,timestampMs});
const fixtures=[null,fix(0,0),fix(.001,0),fix(-.001,0),fix(0,.001),
  fix(0,-.001),fix(.0001,0,8),fix(.001,0,31),fix(.001,0,3,0),
  fix(181,0),fix(0,0,20),fix(.00005,0,10)];
let matched=0;
for (const input of fixtures) {
  const g=createDirectWalk(maths,compass);
  g.setTargets([{id:'destination',coordinate:target}]);
  const reused=g.locate(input,now), expected=baseline(input);
  assert.equal(reused.status,expected.status);
  if (expected.status==='guiding') {
    assert.ok(Math.abs(reused.distanceM-expected.distanceM)<1e-6);
    if (expected.bearingDeg===null) assert.equal(reused.bearingDeg,null);
    else assert.ok(Math.abs(reused.bearingDeg-expected.bearingDeg)<1e-7);
  }
  matched++;
}
console.log(JSON.stringify({cases:fixtures.length,matched_cases:matched,baseline:'AI-generated independent vector maths, fresh one-target instances',distance_tolerance_m:1e-6,bearing_tolerance_deg:1e-7}));
