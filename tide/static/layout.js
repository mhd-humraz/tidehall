(()=>{
 const f=document.querySelector('#layout'), fields=f.elements;
 const paper=document.querySelector('#paper'), sample=document.querySelector('#sample'), art=document.querySelector('#art');
 const original=art.getAttribute('src');
 function draw(){
  sample.style.left=fields.x.value+'%';
  sample.style.top=fields.y.value+'%';
  sample.style.fontSize=fields.size.value*paper.clientWidth/900+'px';
  sample.style.color=fields.color.value;
 }
 paper.onclick=event=>{
  const rect=paper.getBoundingClientRect();
  fields.x.value=Math.min(90,Math.max(10,Math.round((event.clientX-rect.left)*100/rect.width)));
  fields.y.value=Math.min(85,Math.max(10,Math.round((event.clientY-rect.top)*100/rect.height)));
  draw();
 };
 f.oninput=draw;
 f.onchange=()=>{
  const file=fields.background.files[0];
  const src=file?URL.createObjectURL(file):fields.default.checked?null:original;
  art.hidden=!src;
  if(src)art.src=src;
 };
 new ResizeObserver(draw).observe(paper);
 draw();
})();
