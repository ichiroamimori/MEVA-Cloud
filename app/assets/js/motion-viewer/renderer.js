/* Shared Canvas motion rendering; no page controls or playback state. */
(()=>{
"use strict";
const {resizeCanvas,makeProjector}=window.MevaMotionProjection;
const {edges:MEVA_SKELETON_EDGES}=window.MevaMotionDefinition;
const {drawHead,drawFootPlate,drawHandTriangle,drawG1Foot,drawG1Hand,drawRobotFootSupport,drawManifestRobotParts}=window.MevaMotionParts;
  function drawMevaJointSkeleton(ctx,bin,frameIndex,projectWorld,segmentIdx,rawSegmentPoint,color){
    const jointArr=bin.arrays.joint_pos;
    const jointNames=bin.header.joint_names||[];
    if(!jointArr || !jointNames.length) return false;
    const jointIdx=new Map(jointNames.map((n,i)=>[n,i]));
    const jointCount=jointNames.length;
    function jointPoint(name){
      const j=jointIdx.get(name);
      if(j==null) return null;
      const b=(frameIndex*jointCount+j)*3;
      return [jointArr[b],jointArr[b+1],jointArr[b+2]];
    }
    function endpoint(spec){
      const [kind,name]=spec;
      if(kind==="joint") return jointPoint(name);
      const j=segmentIdx.get(name);
      return j==null ? null : rawSegmentPoint(j);
    }

    ctx.strokeStyle=color;
    ctx.lineWidth=6;
    ctx.lineCap="round";
    for(const [aSpec,bSpec] of MEVA_SKELETON_EDGES){
      const aw=endpoint(aSpec), bw=endpoint(bSpec);
      if(!aw || !bw) continue;
      const a=projectWorld(aw), b=projectWorld(bw);
      ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();
    }

    // Joint centers are small and distinct from segment-origin dots.
    ctx.fillStyle=color;
    for(let j=0;j<jointCount;j++){
      const b=(frameIndex*jointCount+j)*3;
      const p=projectWorld([jointArr[b],jointArr[b+1],jointArr[b+2]]);
      ctx.beginPath();ctx.arc(p[0],p[1],2.4,0,Math.PI*2);ctx.fill();
    }
    return true;
  }

  function drawPointsSkeleton(canvas,bin,frameIndex,kind,color,options={}){
    const {ctx,w,h,dpr}=resizeCanvas(canvas);
    ctx.clearRect(0,0,w,h);ctx.fillStyle="#f8fbfb";ctx.fillRect(0,0,w,h);
    const arr=kind==="retarget"?bin.arrays.link_pos:bin.arrays.segment_pos;
    const quat=kind==="retarget"?bin.arrays.link_quat:bin.arrays.segment_quat;
    if(!arr)return;
    const pr=makeProjector(bin,frameIndex,kind,w,h,options);
    const {projectWorld,projectVector,rawPoint,idx,names,count,mode}=pr;

    // World XY mode gets a fixed grid so translation can be perceived.
    if(mode==="world_xy"){
      ctx.strokeStyle="#e5eded";ctx.lineWidth=1;
      for(let x=0;x<w;x+=50){ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,h);ctx.stroke()}
      for(let y=0;y<h;y+=50){ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke()}
    }

    const P=j=>projectWorld(rawPoint(j));

    if(kind==="retarget"){
      if(bin.arrays.body_parent_index){
        const parents=bin.arrays.body_parent_index;
        const hiddenEdges=new Set(bin.header.robot_skeleton?.hide_parent_edges||[]);
        ctx.strokeStyle=color;ctx.lineWidth=5;ctx.lineCap="round";
        for(let j=0;j<count;j++){const pj=parents[j];if(pj<0||pj>=count||hiddenEdges.has(names[j]))continue;const a=P(pj),b=P(j);ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke()}
      }else{
        ctx.fillStyle=color;
        for(let j=0;j<count;j++){const p=P(j);ctx.beginPath();ctx.arc(p[0],p[1],3.2,0,Math.PI*2);ctx.fill()}
      }

      const drewManifestParts=drawManifestRobotParts(
        ctx,bin,frameIndex,projectWorld,projectVector,idx,count,color
      );
      const drewFootSupport=drewManifestParts ? true : drawRobotFootSupport(
        ctx,bin,frameIndex,projectWorld,color
      );
      if(quat){
        // Existing BINs do not contain manifest-derived support points. Keep
        // only their historical G1 cue as a backward-compatible fallback.
        if(!drewFootSupport){
          for(const name of ["left_ankle_roll_link","right_ankle_roll_link"]){
            const j=idx.get(name); if(j==null) continue;
            const qb=(frameIndex*count+j)*4;
            drawG1Foot(ctx,P(j),[quat[qb],quat[qb+1],quat[qb+2],quat[qb+3]],projectVector,color);
          }
        }
        if(!drewManifestParts){
          for(const [name,isLeft] of [["left_wrist_yaw_link",true],["right_wrist_yaw_link",false]]){
            const j=idx.get(name); if(j==null) continue;
            const qb=(frameIndex*count+j)*4;
            drawG1Hand(ctx,P(j),[quat[qb],quat[qb+1],quat[qb+2],quat[qb+3]],projectVector,isLeft,color);
          }
        }
      }
      return;
    }

    // MEVA skeleton is drawn from anatomical joint centers in viewer.bin v3.
    // This removes the old duplicate LowerLeg lines and avoids treating
    // segment origins as if they were joint centers.
    const hasJointSkeleton=drawMevaJointSkeleton(
      ctx,bin,frameIndex,projectWorld,idx,rawPoint,color
    );
    if(!hasJointSkeleton){
      ctx.fillStyle=color;ctx.font="12px Segoe UI";
      ctx.fillText("MEVA joint skeleton unavailable: regenerate MEVA viewer.bin",18,24);
    }



    if(quat){
      const hi=idx.get("Head");
      if(hi!=null){
        const qb=(frameIndex*count+hi)*4;
        const jointNames=bin.header.joint_names||[],neck=jointNames.indexOf("Neck");
        const offset=(frameIndex*jointNames.length+neck)*3;
        const origin=neck>=0&&bin.arrays.joint_pos
          ? Array.from(bin.arrays.joint_pos.slice(offset,offset+3)) : rawPoint(hi);
        drawHead(ctx,{origin,quat:Array.from(quat.slice(qb,qb+4))},window.MevaMotionDefinition.head,projectWorld,projectVector,color);
      }
      for(const seg of ["LeftFoot","RightFoot"]){
        const j=idx.get(seg);if(j==null)continue;const qb=(frameIndex*count+j)*4;
        const ji=(bin.header.joint_names||[]).indexOf(seg.replace("Foot","Ankle"));
        const jb=(frameIndex*(bin.header.joint_names||[]).length+ji)*3;
        const ankle=ji>=0&&bin.arrays.joint_pos ? projectWorld(Array.from(bin.arrays.joint_pos.slice(jb,jb+3))) : null;
        drawFootPlate(ctx,P(j),[quat[qb],quat[qb+1],quat[qb+2],quat[qb+3]],projectVector,Math.min(w,h),color,ankle);
      }
      for(const seg of ["LeftHand","RightHand"]){
        const j=idx.get(seg);if(j==null)continue;const qb=(frameIndex*count+j)*4;
        drawHandTriangle(ctx,P(j),[quat[qb],quat[qb+1],quat[qb+2],quat[qb+3]],projectVector,seg==="LeftHand",color);
      }
    }
  }


window.MevaMotionViewer={draw:drawPointsSkeleton};
})();
