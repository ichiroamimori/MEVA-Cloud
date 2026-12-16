/* Shared Canvas motion rendering; no page controls or playback state. */
(()=>{
"use strict";
  function quatRotateWxyz(qx,qy,qz,q){
    const w=q[0], x=q[1], y=q[2], z=q[3];
    const vx=qx, vy=qy, vz=qz;
    const tx=2*(y*vz-z*vy), ty=2*(z*vx-x*vz), tz=2*(x*vy-y*vx);
    return [
      vx + w*tx + (y*tz-z*ty),
      vy + w*ty + (z*tx-x*tz),
      vz + w*tz + (x*ty-y*tx)
    ];
  }

  function resizeCanvas(canvas){
    const r = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(r.width * dpr));
    const h = Math.max(1, Math.round(r.height * dpr));
    if(canvas.width !== w || canvas.height !== h){canvas.width=w;canvas.height=h}
    return {ctx:canvas.getContext("2d"), w, h, dpr};
  }

  function makeProjector(bin,frameIndex,kind,w,h,options={}){
    const names=kind==="retarget"?bin.header.link_names:bin.header.segment_names;
    const arr=kind==="retarget"?bin.arrays.link_pos:bin.arrays.segment_pos;
    const quat=kind==="retarget"?bin.arrays.link_quat:bin.arrays.segment_quat;
    const count=names.length;
    const mode=options.viewMode || "follow_front";
    const angle=Number(options.angle)||0;
    const turn=v=>[Math.cos(angle)*v[0]-Math.sin(angle)*v[1],Math.sin(angle)*v[0]+Math.cos(angle)*v[1],v[2]];
    const idx=new Map(names.map((n,i)=>[n,i]));

    const pelvisName=kind==="retarget"?"pelvis":"Pelvis";
    const pi=idx.get(pelvisName) ?? 0;
    const pb=(frameIndex*count+pi)*3;
    const pelvis=[arr[pb],arr[pb+1],arr[pb+2]];
    const qb=(frameIndex*count+pi)*4;
    const pq=quat ? [quat[qb],quat[qb+1],quat[qb+2],quat[qb+3]] : [1,0,0,0];

    function rawPoint(j,fi=frameIndex){
      const b=(fi*count+j)*3;return [arr[b],arr[b+1],arr[b+2]];
    }
    function dot(a,b){ return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
    function norm(v){ const n=Math.hypot(v[0],v[1],v[2])||1; return [v[0]/n,v[1]/n,v[2]/n]; }
    function cross(a,b){ return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]; }

    // Pelvis-local views use heading only (yaw-like alignment), not full pitch/roll,
    // so sagittal/frontal/transverse remain intuitive body planes.
    const up=[0,0,1];
    let forward=quatRotateWxyz(1,0,0,pq);
    forward=[forward[0],forward[1],0];
    if(Math.hypot(forward[0],forward[1])<1e-8) forward=[1,0,0];
    forward=norm(forward);
    let left=cross(up,forward);
    left=norm(left);

    function pelvisCoords(p){
      const d=[p[0]-pelvis[0],p[1]-pelvis[1],p[2]-pelvis[2]];
      return [dot(d,forward), dot(d,left), dot(d,up)];
    }
    function pelvisVector(v){
      return [dot(v,forward), dot(v,left), dot(v,up)];
    }
    function coords(p){
      if(mode==="pelvis_sagittal"||mode==="pelvis_frontal"||mode==="pelvis_transverse"){
        const pc=pelvisCoords(p);
        if(mode==="pelvis_sagittal") return [pc[0],pc[2]];
        if(mode==="pelvis_frontal") return [pc[1],pc[2]];
        return [pc[0],pc[1]];
      }
      if(mode==="world_xy") return [p[0],p[1]];
      const v=turn(p); return [v[0],v[2]];
    }

    let pts=[];
    const jointArr = kind==="meva" ? bin.arrays.joint_pos : null;
    const jointCount = kind==="meva" ? (bin.header.joint_names||[]).length : 0;
    function rawJointPoint(j,fi=frameIndex){
      const b=(fi*jointCount+j)*3;return [jointArr[b],jointArr[b+1],jointArr[b+2]];
    }
    if(mode==="world_xy"){
      const stride=Math.max(1,Math.floor(bin.header.frame_count/500));
      for(let fi=0;fi<bin.header.frame_count;fi+=stride){
        for(let j=0;j<count;j++) pts.push(coords(rawPoint(j,fi)));
        if(jointArr) for(let j=0;j<jointCount;j++) pts.push(coords(rawJointPoint(j,fi)));
      }
    }else{
      for(let j=0;j<count;j++) pts.push(coords(rawPoint(j)));
      if(jointArr) for(let j=0;j<jointCount;j++) pts.push(coords(rawJointPoint(j)));
    }
    let minU=Math.min(...pts.map(p=>p[0])),maxU=Math.max(...pts.map(p=>p[0]));
    let minV=Math.min(...pts.map(p=>p[1])),maxV=Math.max(...pts.map(p=>p[1]));
    let du=Math.max(maxU-minU,.4),dv=Math.max(maxV-minV,.7);
    const s=Math.min((w*.78)/du,(h*.76)/dv);
    const cu=(minU+maxU)/2,cv=(minV+maxV)/2;
    const cx=w*.5,cy=h*.52;
    function projectWorld(p){
      const uv=coords(p);
      return [cx+(uv[0]-cu)*s,cy-(uv[1]-cv)*s];
    }
    function projectVector(v){
      let vv=v;
      if(mode==="pelvis_sagittal"||mode==="pelvis_frontal"||mode==="pelvis_transverse") vv=pelvisVector(v);
      if(mode==="pelvis_sagittal") return [vv[0]*s,-vv[2]*s];
      if(mode==="pelvis_frontal") return [vv[1]*s,-vv[2]*s];
      if(mode==="pelvis_transverse") return [vv[0]*s,-vv[1]*s];
      if(mode==="world_xy") return [vv[0]*s,-vv[1]*s];
      vv=turn(vv); return [vv[0]*s,-vv[2]*s];
    }
    return {projectWorld,projectVector,rawPoint,idx,names,count,pelvis,mode,s};
  }


window.MevaMotionProjection={quatRotateWxyz,resizeCanvas,makeProjector};
})();
