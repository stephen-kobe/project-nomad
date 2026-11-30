const base=new URL('./',import.meta.url),RASTER='nomad-nature-landcover-source',VECTOR='nomad-nature-protection-source';
const IDS={landcover:['nomad-nature-landcover'],protected:['nomad-nature-protected-fill','nomad-nature-protected-lines','nomad-nature-protected-labels'],natura:['nomad-nature-natura-fill','nomad-nature-natura-lines','nomad-nature-natura-labels']};
const states=new WeakMap();
function el(tag,text){const e=document.createElement(tag);if(text)e.textContent=text;return e;}
function preferences(){let p={landcover:true,protected:true,natura:true};try{const s=JSON.parse(localStorage.getItem('nomad:offline-nature')||'{}');for(const k of Object.keys(p))if(typeof s[k]==='boolean')p[k]=s[k];}catch{}return p;}
export function isNaturePinPassThrough(event){return Boolean(states.get(event.target)?.passThrough);}
export function handleOfflineNatureClick(event){return states.get(event.target)?.click?.(event)||false;}
export function installOfflineNature(lib,map,panel){
 if(states.has(map))return;const nativeMap=map.getMap?.()||map,settings=preferences(),state={settings,popup:null};states.set(map,state);states.set(nativeMap,state);
 const section=el('div');section.className='nomad-nature-settings';const details=panel.querySelector(':scope>details');details.insertBefore(section,details.querySelector('.nomad-outdoor-settings'));
 const legend=el('details');legend.className='nomad-nature-legend';legend.append(el('summary','Légende et sources'));
 const classes=el('ul');classes.className='nomad-nature-classes';legend.append(classes,el('p','Occupation du sol : grille de 10 m, IGN OCS GE. Les formations herbacées regroupent notamment cultures et prairies.'),el('p','Vert : espaces protégés · Violet et hachures : Natura 2000.'),el('p','Les pentes peuvent être masquées pour mieux lire les couleurs du sol.'));
 const sourceLink=el('a','Sources et millésimes');sourceLink.href=new URL('attribution.html',base).href;sourceLink.target='_blank';sourceLink.rel='noopener';const sourceLine=el('p');sourceLine.append(sourceLink);legend.append(sourceLine);
 const status=el('p');status.hidden=true;status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 const apply=()=>{for(const[k,ids]of Object.entries(IDS))for(const id of ids)if(map.getLayer(id))map.setLayoutProperty(id,'visibility',settings[k]?'visible':'none');classes.hidden=!settings.landcover;};
 for(const[key,text]of [['landcover','Occupation du sol (10 m)'],['protected','Espaces protégés'],['natura','Natura 2000']]){
  const label=el('label'),input=el('input');input.type='checkbox';input.checked=settings[key];input.dataset.nature=key;input.addEventListener('change',()=>{settings[key]=input.checked;try{localStorage.setItem('nomad:offline-nature',JSON.stringify(settings));}catch{}apply();});label.append(input,document.createTextNode(text));section.append(label);
 }
 section.append(legend,el('p','France et Corse · Périmètres détaillés dès le zoom 6'),status);
 // Pin buttons in existing route/POI popups fire a map click synchronously.
 // Let that click reach NOMAD's editor without another overlay consuming it.
 const container=nativeMap.getContainer(),pinPassThrough=e=>{if(e.target?.closest?.('.nomad-outdoor-add-pin')){state.passThrough=true;clearTimeout(state.passTimer);state.passTimer=setTimeout(()=>{state.passThrough=false;},0);}};
 container.addEventListener('click',pinPassThrough,true);
 const abort=new AbortController();fetch(new URL('classes.json',base),{signal:abort.signal}).then(r=>{if(!r.ok)throw Error('Légende indisponible');return r.json();}).then(rows=>{for(const c of rows){const li=el('li'),swatch=el('span');swatch.className='nomad-nature-swatch';swatch.style.backgroundColor=`rgb(${c.color.slice(0,3).join(' ')})`;swatch.setAttribute('aria-hidden','true');li.append(swatch,document.createTextNode(c.label));classes.append(li);}}).catch(e=>{if(e.name!=='AbortError'){status.hidden=false;status.textContent='La légende locale n’a pas pu être chargée.';}});
 function install(){
  if(!map.getSource(RASTER))map.addSource(RASTER,{type:'raster',url:'pmtiles://'+new URL('france-landcover.tiles',base).href,tileSize:512,attribution:`<a href="${new URL('attribution.html',base).href}">Sol : IGN OCS GE · 10 m</a>`});
  if(!map.getSource(VECTOR))map.addSource(VECTOR,{type:'vector',url:'pmtiles://'+new URL('france-protection.tiles',base).href,attribution:`<a href="${new URL('attribution.html',base).href}">Protection/Natura 2000 : INPN · PatriNat</a>`});
  if(!map.getLayer(IDS.landcover[0]))map.addLayer({id:IDS.landcover[0],type:'raster',source:RASTER,paint:{'raster-opacity':.55,'raster-resampling':'nearest','raster-fade-duration':0}},map.getLayer('nomad-outdoor-slope-colors')?'nomad-outdoor-slope-colors':map.getLayer('nomad-offline-hillshade')?'nomad-offline-hillshade':undefined);
  const pattern='nomad-nature-hatch';if(!map.hasImage(pattern)){const canvas=document.createElement('canvas');canvas.width=canvas.height=32;const c=canvas.getContext('2d');c.strokeStyle='rgba(117,66,158,.3)';c.lineWidth=1.5;for(let n=-32;n<=32;n+=16){c.beginPath();c.moveTo(n,0);c.lineTo(n+32,32);c.stroke();}map.addImage(pattern,c.getImageData(0,0,32,32));}
  const before=map.getLayer('nomad-hydro-water')?'nomad-hydro-water':map.getStyle().layers.find(l=>l.type==='symbol')?.id;
  for(const[key,layer,color]of [['protected','protected','#207c43'],['natura','natura','#75429e']]){
   const ids=IDS[key],add=l=>{if(!map.getLayer(l.id))map.addLayer({...l,source:VECTOR,'source-layer':layer},before);};
   add({id:ids[0],type:'fill',minzoom:6,paint:key==='natura'?{'fill-pattern':pattern,'fill-opacity':.65}:{'fill-color':color,'fill-opacity':.08}});
   add({id:ids[1],type:'line',minzoom:6,paint:{'line-color':color,'line-opacity':.9,'line-width':['interpolate',['linear'],['zoom'],6,.6,12,1.2,15,2],...(key==='natura'?{'line-dasharray':[3,2]}:{})}});
   add({id:ids[2],type:'symbol',minzoom:11,layout:{'text-field':['get','name'],'text-font':['Noto Sans Regular'],'text-size':11,'text-max-width':18,'text-padding':6},paint:{'text-color':color,'text-halo-color':'#fff','text-halo-width':1.6}});
  }apply();
 }
 state.click=event=>{
  if(state.passThrough)return false;const layers=[...IDS.protected,...IDS.natura].filter(id=>map.getLayer(id)&&map.getLayoutProperty(id,'visibility')!=='none');if(!layers.length)return false;
  const features=map.queryRenderedFeatures(event.point,{layers});if(!features.length)return false;
  const unique=[...new Map(features.map(f=>[(f.properties.code||'')+'|'+f.properties.kind,f])).values()];const content=el('div');content.className='nomad-outdoor-popup nomad-nature-popup';content.tabIndex=0;
  content.append(el('h3','Périmètres naturels'));
  for(const f of unique){const p=f.properties;content.append(el('h4',p.name||p.code),el('p',p.kind||'Espace protégé'));if(p.status)content.append(el('p','Statut : '+p.status));if(p.date)content.append(el('p','Date de la donnée : '+p.date.slice(0,10)));}
  const pin=el('button','Créer un repère ici');pin.type='button';pin.className='nomad-outdoor-add-pin';pin.addEventListener('click',e=>{e.stopPropagation();state.popup?.remove();state.passThrough=true;try{nativeMap.fire('click',{point:event.point,lngLat:event.lngLat,originalEvent:event.originalEvent});}finally{state.passThrough=false;}});content.append(pin);
  state.popup?.remove();state.popup=new lib.Popup({maxWidth:'320px',maxHeight:'60vh'}).setLngLat(event.lngLat).setDOMContent(content).addTo(map);return true;
 };
 const error=e=>{if([RASTER,VECTOR].includes(e.sourceId)){status.hidden=false;status.dataset.error='true';status.textContent='Une donnée locale de ces couches n’a pas pu être chargée.';}};
 map.on('style.load',install);map.on('error',error);map.once('remove',()=>{abort.abort();clearTimeout(state.passTimer);container.removeEventListener('click',pinPassThrough,true);map.off('style.load',install);map.off('error',error);state.popup?.remove();section.remove();states.delete(map);states.delete(nativeMap);});install();
}
