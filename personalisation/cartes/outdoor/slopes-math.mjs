// Ground-distance-corrected Horn gradient on Terrarium elevation samples.
export const SLOPE_CLASSES = [
  {min:0,max:5,color:[0,0,0,0],label:'Moins de 5°'},
  {min:5,max:15,color:[242,214,75,90],label:'5–15°'},
  {min:15,max:25,color:[239,148,53,120],label:'15–25°'},
  {min:25,max:35,color:[213,72,56,140],label:'25–35°'},
  {min:35,max:45,color:[157,66,137,150],label:'35–45°'},
  {min:45,max:90,color:[81,49,119,160],label:'45° et plus'}
];
export function groundPixelSize(z,y,row,size=512){
  const mercatorY=(y+(row+.5)/size)/2**z;
  const latitude=Math.atan(Math.sinh(Math.PI*(1-2*mercatorY)));
  return 40075016.68557849*Math.cos(latitude)/(2**z*size);
}
export function slopeDegrees(nw,n,ne,w,e,sw,s,se,metres){
  const dx=((ne+2*e+se)-(nw+2*w+sw))/(8*metres);
  const dy=((sw+2*s+se)-(nw+2*n+ne))/(8*metres);
  return Math.atan(Math.hypot(dx,dy))*180/Math.PI;
}
export function renderSlopes(tiles,z,y,size=512){
  const rgba=new Uint8ClampedArray(size*size*4);
  function h(x,row){
    const tx=x<0?-1:x>=size?1:0;const ty=row<0?-1:row>=size?1:0;
    return tiles[(ty+1)*3+tx+1][((row+size)%size)*size+(x+size)%size];
  }
  for(let row=0;row<size;row++){
    const metres=groundPixelSize(z,y,row,size);
    for(let x=0;x<size;x++){
      // Sea and other non-positive surfaces stay transparent.
      if(h(x,row)<=0)continue;
      const slope=slopeDegrees(h(x-1,row-1),h(x,row-1),h(x+1,row-1),h(x-1,row),h(x+1,row),h(x-1,row+1),h(x,row+1),h(x+1,row+1),metres);
      const index=slope<5?0:slope<15?1:slope<25?2:slope<35?3:slope<45?4:5;
      rgba.set(SLOPE_CLASSES[index].color,4*(row*size+x));
    }
  }
  return rgba;
}
