/* Result Viewer page adapter: controls and graphs remain in the page scope. */
window.RetargetViewer={draw(canvas,bin,frame,kind,color,viewMode){
  window.MevaMotionViewer.draw(canvas,bin,frame,kind,color,{viewMode});
}};
