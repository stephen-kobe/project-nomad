import {renderSlopes} from './slopes-math.mjs';
import {findDemTile,decodeTerrarium,resampleHeights} from '../dem-sampling.mjs';
const base=new URL('../',import.meta.url);
const index=fetch(new URL('dem-index.json',import.meta.url)).then(r=>{if(!r.ok)throw new Error('Index des altitudes indisponible');return r.json();});
const demCache=new Map();const nativeCache=new Map();const pngCache=new Map();const cancelled=new Set();
let queue=Promise.resolve();
function cached(cache,key,make,max){
  if(cache.has(key)){const value=cache.get(key);cache.delete(key);cache.set(key,value);return value;}
  const value=make();cache.set(key,value);value.catch(()=>cache.delete(key));
  while(cache.size>max)cache.delete(cache.keys().next().value);
  return value;
}
async function heights(z,x,y){
  const count=2**z;x=((x%count)+count)%count;
  const tile=findDemTile(await index,z,x,y);
  if(!tile)return new Float32Array(512*512);
  return cached(demCache,z+'/'+x+'/'+y,async()=>{
    const source=await cached(nativeCache,`${tile.zoom}/${tile.x}/${tile.y}`,async()=>{
      const r=await fetch(new URL(`dem/${tile.zoom}/${tile.x}/${tile.y}.webp`,base));
      if(!r.ok)throw new Error(`Altitude locale absente : ${tile.zoom}/${tile.x}/${tile.y} (${r.status})`);
      const bitmap=await createImageBitmap(await r.blob(),{colorSpaceConversion:'none',premultiplyAlpha:'none'});
      if(bitmap.width!==512||bitmap.height!==512){bitmap.close();throw new Error('Dimensions d’altitude incorrectes');}
      const canvas=new OffscreenCanvas(512,512);const ctx=canvas.getContext('2d',{willReadFrequently:true});
      ctx.drawImage(bitmap,0,0);bitmap.close();
      return decodeTerrarium(ctx.getImageData(0,0,512,512).data);
    },8);
    return resampleHeights(source,512,x,y,z-tile.zoom);
  },32);
}
async function png(z,x,y){
  return cached(pngCache,z+'/'+x+'/'+y,async()=>{
    const tiles=[];
    // Fetch rows in groups of three, keeping memory and local IO bounded.
    for(let dy=-1;dy<=1;dy++)tiles.push(...await Promise.all([-1,0,1].map(dx=>heights(z,x+dx,y+dy))));
    const canvas=new OffscreenCanvas(512,512);const ctx=canvas.getContext('2d');
    ctx.putImageData(new ImageData(renderSlopes(tiles,z,y),512,512),0,0);
    return (await canvas.convertToBlob({type:'image/png'})).arrayBuffer();
  },32);
}
self.onmessage=({data})=>{
  if(data.type==='cancel'){cancelled.add(data.id);return;}
  queue=queue.catch(()=>{}).then(async()=>{
    if(cancelled.delete(data.id))return;
    try{
      const buffer=await png(data.z,data.x,data.y);
      if(cancelled.delete(data.id))return;
      // Keep the cached PNG intact; transfer a separate copy to the map.
      const copy=buffer.slice(0);self.postMessage({id:data.id,data:copy},[copy]);
    }catch(error){if(!cancelled.delete(data.id))self.postMessage({id:data.id,error:String(error)});}
  });
};
