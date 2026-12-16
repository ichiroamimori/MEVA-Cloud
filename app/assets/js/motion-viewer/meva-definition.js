/* Shared Canvas motion rendering; no page controls or playback state. */
(()=>{
"use strict";
  const MEVA_SKELETON_EDGES = [
    [["segment","Pelvis"],["joint","LeftHip"]],
    [["segment","Pelvis"],["joint","RightHip"]],
    [["segment","Pelvis"],["joint","LumbosacralJoint"]],
    [["joint","LumbosacralJoint"],["joint","ThoracolumbarJoint"]],
    [["joint","ThoracolumbarJoint"],["joint","Neck"]],

    [["joint","Neck"],["joint","LeftSCJoint"]],
    [["joint","LeftSCJoint"],["joint","LeftShoulder"]],
    [["joint","LeftShoulder"],["joint","LeftElbow"]],
    [["joint","LeftElbow"],["joint","LeftWrist"]],

    [["joint","Neck"],["joint","RightSCJoint"]],
    [["joint","RightSCJoint"],["joint","RightShoulder"]],
    [["joint","RightShoulder"],["joint","RightElbow"]],
    [["joint","RightElbow"],["joint","RightWrist"]],

    [["joint","LeftHip"],["joint","LeftKnee"]],
    [["joint","LeftKnee"],["joint","LeftAnkle"]],
    [["joint","RightHip"],["joint","RightKnee"]],
    [["joint","RightKnee"],["joint","RightAnkle"]]
  ];

const HEAD = Object.freeze({local_center:[0,.0675,0], radius_m:.0675, direction_local:[1,0,0]});

window.MevaMotionDefinition = {edges:MEVA_SKELETON_EDGES, head:HEAD};
})();
