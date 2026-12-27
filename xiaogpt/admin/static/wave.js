// Decorative sound field. No microphone access or audio sampling.
function draw(canvas) {
  const w=canvas.clientWidth, h=canvas.clientHeight;
  if(!w||!h) return;
  const dpr=Math.min(devicePixelRatio||1,2);
  canvas.width=w*dpr;
  canvas.height=h*dpr;
  const c=canvas.getContext("2d");
  c.scale(dpr,dpr);
  const fade=c.createLinearGradient(0,0,w,0);
  fade.addColorStop(0,"#ffffff00");
  fade.addColorStop(.20,"#ffffff12");
  fade.addColorStop(.47,"#ffffffcc");
  fade.addColorStop(.68,"#ffffff");
  fade.addColorStop(1,"#ffffffbb");
  const tau=2*Math.PI;
  let seed=246;
  const random=()=>((seed=(seed*16807)%2147483647)/2147483647);
  for(let i=0;i<1000;i++){
    c.fillStyle=`rgba(146,255,226,${random()*.34})`;
    const r=.2+random()*.95;
    c.fillRect(random()*w,random()*h,r,r);
  }
  function y(x,v,b) {
    const amp=.45+.55*Math.exp(-((x-.7)**2)/.032);
    const phase=(x*.95+x*x*.9)*tau+v*1.55;
    return h*(.52+v*.14+amp*(.225*Math.sin(phase-1.61+b)+.106*Math.cos(x*6*tau+v*2.9+1+b*.5))+.04*Math.cos(x*4*tau+v*4.5));
  }
  c.globalCompositeOperation="lighter";
  for (const [b,count] of [[2.6,32],[0,80]]) {
    for(let i=0;i<count;i++){
      const v=i/(count-1)*2-1;
      const brightness=1-Math.abs(v);
      c.beginPath();
      for(let x=0;x<=w+2;x+=2) c.lineTo(x,y(x/w,v,b));
      c.lineWidth=i%7===0?.95:.57;
      c.strokeStyle=b?"rgba(35,178,216,.19)":`rgba(31,210,165,${.09+.32*brightness})`;
      c.stroke();
      c.fillStyle=b?"rgba(59,200,224,.39)":`rgba(94,255,206,${.24+.55*brightness})`;
      for(let j=0;j<w;j+=4.2){
        const s=(b?.7:1.05)+random()*.5;
        c.fillRect(j,y(j/w,v,b),s,s);
      }
    }
  }
  c.globalCompositeOperation="destination-in";
  c.fillStyle=fade;
  c.fillRect(0,0,w,h);
}
const resize=new ResizeObserver(entries=>entries.forEach(e=>draw(e.target)));
export function wave() {
  resize.disconnect();
  const node=document.querySelector("#wave");
  if(node) resize.observe(node);
}
