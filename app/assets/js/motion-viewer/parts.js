/* Shared Canvas motion rendering; no page controls or playback state. */
(()=>{
"use strict";
  const headMarkers=new WeakMap();
  function drawHead(ctx,pose,part,projectWorld,projectVector,color){
    const local=part.local_center||[0,0,0];
    const rotated=quatRotateWxyz(...local,pose.quat);
    const centerWorld=pose.origin.map((v,i)=>v+rotated[i]);
    const center=projectWorld(centerWorld),radius=Number(part.radius_m)||.05;
    // Orthographic screen basis, independent of the head's orientation.
    const axes=[[1,0,0],[0,1,0],[0,0,1]].map(projectVector);
    const right=axes.map(v=>v[0]),up=axes.map(v=>-v[1]);
    const scale=Math.hypot(...right),upScale=Math.hypot(...up);
    if(!scale||!upScale)return;
    const r=right.map(v=>v/scale),u=up.map(v=>v/upScale);
    const view=[r[1]*u[2]-r[2]*u[1],r[2]*u[0]-r[0]*u[2],r[0]*u[1]-r[1]*u[0]];
    const screenRadius=Math.max(3,scale*radius);
    if(part.connect_to_body){
      const origin=projectWorld(pose.origin);
      ctx.strokeStyle=color;ctx.lineWidth=5;ctx.beginPath();ctx.moveTo(...origin);ctx.lineTo(...center);ctx.stroke();
    }
    ctx.fillStyle=colorWithAlpha(color,.12);ctx.beginPath();ctx.arc(...center,screenRadius,0,Math.PI*2);ctx.fill();
    const forward=quatRotateWxyz(...(part.direction_local||[1,0,0]),pose.quat);
    const length=Math.hypot(...forward)||1,dot=a=>a.reduce((sum,v,i)=>sum+v*forward[i],0)/length;
    const facing=[dot(r),dot(u),dot(view)];
    let cache=headMarkers.get(ctx);
    if(!cache){
      const canvas=document.createElement('canvas');
      cache={canvas,ctx:canvas.getContext('2d'),size:0};headMarkers.set(ctx,cache);
    }
    // Reuse a small texture per output Canvas; no per-frame DOM allocation.
    const size=Math.max(24,Math.min(192,Math.ceil(screenRadius*2)));
    if(size!==cache.size){
      cache.canvas.width=size;cache.canvas.height=size;cache.size=size;
      cache.image=cache.ctx.createImageData(size,size);
    }
    const image=cache.image;image.data.fill(0);
    const rgb=parseInt(color.slice(1),16),red=Math.round(((rgb>>16)&255)*.55),green=Math.round(((rgb>>8)&255)*.55),blue=Math.round((rgb&255)*.55);
    const threshold=Math.cos(.38),softness=1.5/size;
    for(let y=0;y<size;y++)for(let x=0;x<size;x++){
      const nx=(x+.5)/size*2-1,ny=1-(y+.5)/size*2,squared=nx*nx+ny*ny;
      if(squared>1)continue;
      // Only the visible hemisphere is sampled, so the back marker is hidden.
      const nz=Math.sqrt(1-squared),d=nx*facing[0]+ny*facing[1]+nz*facing[2];
      const alpha=Math.max(0,Math.min(1,(d-threshold)/softness+.5));
      if(!alpha)continue;
      const offset=(y*size+x)*4;
      image.data[offset]=red;image.data[offset+1]=green;image.data[offset+2]=blue;image.data[offset+3]=Math.round(alpha*255);
    }
    cache.ctx.putImageData(image,0,0);
    ctx.drawImage(cache.canvas,center[0]-screenRadius,center[1]-screenRadius,screenRadius*2,screenRadius*2);
    ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath();ctx.arc(...center,screenRadius,0,Math.PI*2);ctx.stroke();
  }
const {quatRotateWxyz}=window.MevaMotionProjection;
  function colorWithAlpha(hex,alpha){
    const n=parseInt(hex.slice(1),16);
    return `rgba(${(n>>16)&255},${(n>>8)&255},${n&255},${alpha})`;
  }

  function drawFootTriangle(ctx,base,ankle,color){
    if(!ankle||base.length<2)return;
    let ends=[base[0],base[1]], longest=-1;
    for(let i=0;i<base.length;i++)for(let j=i+1;j<base.length;j++){
      const length=Math.hypot(base[i][0]-base[j][0],base[i][1]-base[j][1]);
      if(length>longest){longest=length;ends=[base[i],base[j]];}
    }
    ctx.strokeStyle=color;ctx.lineWidth=1.5;
    ctx.beginPath();ctx.moveTo(...ends[0]);ctx.lineTo(...ankle);ctx.lineTo(...ends[1]);ctx.closePath();ctx.stroke();
  }

  function drawFootPlate(ctx,origin,q,projectVector,scale,color,ankle=null){
    const ex=projectVector(quatRotateWxyz(1,0,0,q));
    const ez=projectVector(quatRotateWxyz(0,0,1,q));
    // Segment origin sits slightly heelward, like the G1 foot cue.
    const rear=.030, front=.105, half=.045;
    const p1=[origin[0]-ex[0]*rear-ez[0]*half,origin[1]-ex[1]*rear-ez[1]*half];
    const p2=[origin[0]+ex[0]*front-ez[0]*half,origin[1]+ex[1]*front-ez[1]*half];
    const p3=[origin[0]+ex[0]*front+ez[0]*half,origin[1]+ex[1]*front+ez[1]*half];
    const p4=[origin[0]-ex[0]*rear+ez[0]*half,origin[1]-ex[1]*rear+ez[1]*half];
    ctx.fillStyle=colorWithAlpha(color,.18);ctx.strokeStyle=color;ctx.lineWidth=1.5;
    ctx.beginPath();ctx.moveTo(...p1);ctx.lineTo(...p2);ctx.lineTo(...p3);ctx.lineTo(...p4);ctx.closePath();ctx.fill();ctx.stroke();
    // The triangle spans the plate center and ends at the anatomical ankle.
    const center=[origin[0]+ex[0]*(front-rear)/2,origin[1]+ex[1]*(front-rear)/2];
    const base=[
      center.map((v,i)=>v-ex[i]*.075),center.map((v,i)=>v+ex[i]*.075),
      center.map((v,i)=>v-ez[i]*.060),center.map((v,i)=>v+ez[i]*.060)
    ];
    drawFootTriangle(ctx,base,ankle,color);
  }

  function drawHandTriangle(ctx,origin,q,projectVector,isLeft,color){
    // MEVA Hand local frame: wrist -> fingers = -Y.
    // In the source CSV, the radial (thumb) side is +X for BOTH hands; the
    // left/right mirroring is carried by the segment orientation itself.
    const finger3=quatRotateWxyz(0,-1,0,q);
    const thumb3=quatRotateWxyz(1,0,0,q);

    const finger=projectVector(finger3);
    const thumb=projectVector(thumb3);
    const L=.115,W=.065;

    const thumbCorner=[
      origin[0]+finger[0]*L*.88+thumb[0]*W,
      origin[1]+finger[1]*L*.88+thumb[1]*W
    ];
    const otherCorner=[
      origin[0]+finger[0]*L*.88-thumb[0]*W,
      origin[1]+finger[1]*L*.88-thumb[1]*W
    ];

    ctx.fillStyle=colorWithAlpha(color,.18);
    ctx.strokeStyle=color;
    ctx.lineWidth=1.5;
    ctx.beginPath();
    ctx.moveTo(...origin);
    ctx.lineTo(...thumbCorner);
    ctx.lineTo(...otherCorner);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    ctx.strokeStyle=color;
    ctx.lineWidth=3;
    ctx.lineCap="round";
    ctx.beginPath();
    ctx.moveTo(...thumbCorner);
    ctx.lineTo(
      thumbCorner[0]+thumb[0]*.045,
      thumbCorner[1]+thumb[1]*.045
    );
    ctx.stroke();
  }


  function drawG1Foot(ctx,origin,q,projectVector,color){
    // G1 sole is local XY, 30 mm below the ankle body origin.
    const ex=projectVector(quatRotateWxyz(1,0,0,q));
    const ey=projectVector(quatRotateWxyz(0,1,0,q));
    const down=projectVector(quatRotateWxyz(0,0,-.03,q));
    const center=origin.map((v,i)=>v+down[i]+ex[i]*.035);
    const base=[
      center.map((v,i)=>v-ex[i]*.085),center.map((v,i)=>v+ex[i]*.085),
      center.map((v,i)=>v-ey[i]*.030),center.map((v,i)=>v+ey[i]*.030)
    ];
    ctx.fillStyle=colorWithAlpha(color,.14);ctx.strokeStyle=color;ctx.lineWidth=1.5;
    const corners=[[-.085,-.030],[.085,-.030],[.085,.030],[-.085,.030]]
      .map(([x,y])=>center.map((v,i)=>v+ex[i]*x+ey[i]*y));
    ctx.beginPath();ctx.moveTo(...corners[0]);
    for(const point of corners.slice(1))ctx.lineTo(...point);
    ctx.closePath();ctx.fill();ctx.stroke();
    drawFootTriangle(ctx,base,origin,color);
  }

  function convexHull2D(points){
    if(points.length<=2)return points;
    const sorted=[...points].sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
    const cross=(o,a,b)=>(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]);
    const lower=[];
    for(const point of sorted){
      while(lower.length>=2&&cross(lower.at(-2),lower.at(-1),point)<=0)lower.pop();
      lower.push(point);
    }
    const upper=[];
    for(const point of [...sorted].reverse()){
      while(upper.length>=2&&cross(upper.at(-2),upper.at(-1),point)<=0)upper.pop();
      upper.push(point);
    }
    lower.pop();upper.pop();
    return lower.concat(upper);
  }

  function drawRobotFootSupport(ctx,bin,frameIndex,projectWorld,color,sideFilter=null){
    const positions=bin.arrays.foot_support_point_pos;
    const metadata=bin.header.foot_support_points;
    if(!positions||!Array.isArray(metadata)||metadata.length<2)return false;
    const pointCount=metadata.length;
    let drew=false;
    for(const side of ["left","right"]){
      if(sideFilter && !sideFilter.has(side))continue;
      const indices=[];
      metadata.forEach((point,index)=>{
        if(String(point.side||"").toLowerCase()===side)indices.push(index);
      });
      if(indices.length<2)continue;
      const projected=indices.map(index=>{
        const offset=(frameIndex*pointCount+index)*3;
        return projectWorld([
          positions[offset],positions[offset+1],positions[offset+2]
        ]);
      });
      const hull=convexHull2D(projected);
      if(hull.length<2)continue;
      ctx.fillStyle=colorWithAlpha(color,.14);
      ctx.strokeStyle=color;
      ctx.lineWidth=2;
      ctx.beginPath();ctx.moveTo(...hull[0]);
      for(const point of hull.slice(1))ctx.lineTo(...point);
      if(hull.length>=3){ctx.closePath();ctx.fill()}
      ctx.stroke();
      const body=metadata[indices[0]].body;
      if(body==="left_ankle_roll_link"||body==="right_ankle_roll_link"){
        const bodyIndex=(bin.header.link_names||[]).indexOf(body);
        const linkPositions=bin.arrays.link_pos;
        if(bodyIndex>=0&&linkPositions){
          const offset=(frameIndex*bin.header.link_names.length+bodyIndex)*3;
          const ankle=projectWorld(Array.from(linkPositions.slice(offset,offset+3)));
          drawFootTriangle(ctx,projected,ankle,color);
        }
      }
      drew=true;
    }
    return drew;
  }

  function drawManifestRobotParts(ctx,bin,frameIndex,projectWorld,projectVector,idx,count,color){
    const skeleton=bin.header.robot_skeleton;
    const positions=bin.arrays.link_pos;
    const quaternions=bin.arrays.link_quat;
    if(!skeleton||!Array.isArray(skeleton.parts)||!positions||!quaternions)return false;

    function bodyPose(name){
      const bodyIndex=idx.get(String(name));
      if(bodyIndex==null)return null;
      const pb=(frameIndex*count+bodyIndex)*3;
      const qb=(frameIndex*count+bodyIndex)*4;
      return {
        origin:[positions[pb],positions[pb+1],positions[pb+2]],
        quat:[quaternions[qb],quaternions[qb+1],quaternions[qb+2],quaternions[qb+3]]
      };
    }
    function localWorld(pose,local=[0,0,0]){
      const rotated=quatRotateWxyz(Number(local[0]),Number(local[1]),Number(local[2]),pose.quat);
      return [pose.origin[0]+rotated[0],pose.origin[1]+rotated[1],pose.origin[2]+rotated[2]];
    }
    function polygon(points,alpha=.14){
      if(points.length<3)return;
      ctx.fillStyle=colorWithAlpha(color,alpha);ctx.strokeStyle=color;ctx.lineWidth=2;
      ctx.beginPath();ctx.moveTo(...points[0]);
      for(const point of points.slice(1))ctx.lineTo(...point);
      ctx.closePath();ctx.fill();ctx.stroke();
    }

    const supportSides=new Set();
    for(const part of skeleton.parts){
      if(part.pattern==="support"){
        supportSides.add(String(part.side||"").toLowerCase());
        continue;
      }
      if(part.pattern==="surface"){
        const points=[];
        for(const anchor of part.anchors||[]){
          const pose=bodyPose(anchor.body);if(!pose)continue;
          points.push(projectWorld(localWorld(pose,anchor.local_position||[0,0,0])));
        }
        polygon(points,.12);
        continue;
      }
      if(part.pattern==="segment"){
        const points=[];
        for(const anchor of part.anchors||[]){
          const anchorPose=bodyPose(anchor.body);if(!anchorPose)continue;
          points.push(projectWorld(localWorld(anchorPose,anchor.local_position||[0,0,0])));
        }
        if(points.length>=2){
          ctx.strokeStyle=color;ctx.lineWidth=5;ctx.lineCap="round";
          ctx.beginPath();ctx.moveTo(...points[0]);
          for(const point of points.slice(1))ctx.lineTo(...point);
          ctx.stroke();
        }
        continue;
      }
      const pose=bodyPose(part.body);if(!pose)continue;
      if(part.pattern==="semantic_axis"){
        const start=projectWorld(localWorld(pose,part.local_start||[0,0,0]));
        const direction=part.direction_local||[0,0,0];
        const length=Number(part.length_m)||0;
        const end=projectWorld(localWorld(pose,[
          Number(direction[0])*length,
          Number(direction[1])*length,
          Number(direction[2])*length
        ]));
        ctx.strokeStyle=color;ctx.lineWidth=5;ctx.lineCap="round";
        ctx.beginPath();ctx.moveTo(...start);ctx.lineTo(...end);ctx.stroke();
        continue;
      }
      if(part.pattern==="triangle"){
        polygon((part.local_points||[]).map(point=>projectWorld(localWorld(pose,point))),.15);
        continue;
      }
      if(part.pattern==="circle"){
        drawHead(ctx,pose,part,projectWorld,projectVector,color);
      }
    }
    if(supportSides.size){
      drawRobotFootSupport(ctx,bin,frameIndex,projectWorld,color,supportSides);
    }
    return true;
  }

  function drawG1Hand(ctx,origin,q,projectVector,isLeft,color){
    // G1 wrist local +X is longitudinal.  The terminal semantic mapping used
    // by Primary maps MEVA Hand local +X (radial/thumb side) to G1 local +Z
    // for BOTH hands.  Do not mirror this again here.
    const finger3=quatRotateWxyz(1,0,0,q);
    const thumb3=quatRotateWxyz(0,0,1,q);
    const finger=projectVector(finger3);
    const thumb=projectVector(thumb3);
    const L=.095,W=.045;

    const thumbCorner=[
      origin[0]+finger[0]*L+thumb[0]*W,
      origin[1]+finger[1]*L+thumb[1]*W
    ];
    const otherCorner=[
      origin[0]+finger[0]*L-thumb[0]*W,
      origin[1]+finger[1]*L-thumb[1]*W
    ];

    ctx.fillStyle=colorWithAlpha(color,.14);
    ctx.strokeStyle=color;
    ctx.lineWidth=2;
    ctx.beginPath();
    ctx.moveTo(...origin);
    ctx.lineTo(...thumbCorner);
    ctx.lineTo(...otherCorner);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    const thumbBase=thumbCorner;
    const thumbDir=thumb.map(v=>v*.045);

    ctx.lineWidth=3;
    ctx.lineCap="round";
    ctx.beginPath();
    ctx.moveTo(...thumbBase);
    ctx.lineTo(
      thumbBase[0]+thumbDir[0],
      thumbBase[1]+thumbDir[1]
    );
    ctx.stroke();
  }


window.MevaMotionParts={drawHead,colorWithAlpha,drawFootPlate,drawHandTriangle,drawG1Foot,drawG1Hand,drawRobotFootSupport,drawManifestRobotParts};
})();
