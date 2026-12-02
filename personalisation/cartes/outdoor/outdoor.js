import {SLOPE_CLASSES} from './slopes-math.mjs';
const base=new URL('./',import.meta.url);
const SOURCE='nomad-outdoor-vector';
const SLOPE_SOURCE='nomad-outdoor-slopes';
const SLOPES='nomad-outdoor-slope-colors';
const HIKING=['nomad-outdoor-hike-halo','nomad-outdoor-hike','nomad-outdoor-hike-label'];
const CYCLING=['nomad-outdoor-bike-halo','nomad-outdoor-bike','nomad-outdoor-bike-label'];
const POINTS=['nomad-outdoor-poi-dots','nomad-outdoor-pois','nomad-outdoor-poi-label'];
const CATEGORIES={water:['Points d’eau','#1276a5','E'],shelter:['Refuges et abris','#79543a','A'],camp:['Campings','#37804e','C'],parking:['Parkings','#3c64a5','P'],viewpoint:['Points de vue','#8052a5','V'],toilets:['Toilettes','#526779','T']};
const installed=new WeakMap();let slopeProtocol;
function preferences(){
  const defaults={hiking:true,cycling:true,poi:true,slopes:true,categories:Object.keys(CATEGORIES)};
  try{
    const saved=JSON.parse(localStorage.getItem('nomad:offline-outdoor')||'{}');
    for(const key of ['hiking','cycling','poi','slopes'])if(typeof saved[key]==='boolean')defaults[key]=saved[key];
    if(Array.isArray(saved.categories))defaults.categories=saved.categories.filter(c=>c in CATEGORIES);
  }catch{}
  return defaults;
}
function save(settings){try{localStorage.setItem('nomad:offline-outdoor',JSON.stringify(settings));}catch{}}
function registerSlopes(lib){
  if(slopeProtocol)return;
  const worker=new Worker(new URL('slopes-worker.js',base),{type:'module',name:'NOMAD — pentes locales'});
  let next=0;const pending=new Map();
  function complete(id,error,data){const job=pending.get(id);if(!job)return;pending.delete(id);clearTimeout(job.timer);job.signal.removeEventListener('abort',job.abort);if(error)job.reject(error);else job.resolve({data});}
  worker.onmessage=({data})=>complete(data.id,data.error?new Error(data.error):null,data.data);
  worker.onerror=event=>{for(const id of pending.keys())complete(id,new Error(event.message||'Le calcul des pentes a échoué'));};
  slopeProtocol=async(request,controller)=>{
    const match=request.url.match(/^nomad-slopes:\/\/(\d+)\/(\d+)\/(\d+)/);
    if(!match)throw new Error('Adresse de pente incorrecte');
    if(controller.signal.aborted)throw new DOMException('Requête annulée','AbortError');
    return new Promise((resolve,reject)=>{
      const id=++next;const signal=controller.signal;
      const abort=()=>{worker.postMessage({type:'cancel',id});complete(id,new DOMException('Requête annulée','AbortError'));};
      const timer=setTimeout(()=>{worker.postMessage({type:'cancel',id});complete(id,new Error('Le calcul des pentes locales a expiré'));},60000);
      pending.set(id,{resolve,reject,signal,abort,timer});signal.addEventListener('abort',abort,{once:true});
      worker.postMessage({type:'tile',id,z:Number(match[1]),x:Number(match[2]),y:Number(match[3])});
    });
  };
  lib.addProtocol('nomad-slopes',slopeProtocol);
}
function icon(lib,map,category){
  const id='nomad-outdoor-'+category;if(map.hasImage(id))return;
  const [,color,letter]=CATEGORIES[category];const canvas=document.createElement('canvas');canvas.width=40;canvas.height=40;
  const context=canvas.getContext('2d');context.beginPath();context.arc(20,20,17,0,Math.PI*2);context.fillStyle=color;context.fill();context.strokeStyle='#fff';context.lineWidth=3;context.stroke();
  context.fillStyle='#fff';context.font='bold 22px sans-serif';context.textAlign='center';context.textBaseline='middle';context.fillText(letter,20,21);
  map.addImage(id,context.getImageData(0,0,40,40),{pixelRatio:2});
}
function textElement(tag,text,className){const el=document.createElement(tag);el.textContent=text;if(className)el.className=className;return el;}
function checkbox(key,text,checked,onChange){
  const label=document.createElement('label');const input=document.createElement('input');input.type='checkbox';input.checked=checked;input.dataset.outdoor=key;
  input.addEventListener('change',()=>onChange(input.checked));label.append(input,document.createTextNode(text));return label;
}
export function installOfflineOutdoor(lib,map,panel){
  if(installed.has(map))return;
  const settings=preferences();const state={settings,popup:null};const nativeMap=map.getMap?.()||map;installed.set(map,state);installed.set(nativeMap,state);registerSlopes(lib);
  const details=panel.querySelector('details');details.querySelector('summary').textContent='Couches hors ligne';
  // Keep the map usable on short or narrow screens; the disclosure stays keyboard accessible.
  if(matchMedia('(max-height: 700px), (max-width: 600px)').matches)details.open=false;
  const section=document.createElement('div');section.className='nomad-outdoor-settings';
  const apply=()=>{
    for(const [key,ids] of [['hiking',HIKING],['cycling',CYCLING],['poi',POINTS],['slopes',[SLOPES]]])for(const id of ids)if(map.getLayer(id))map.setLayoutProperty(id,'visibility',settings[key]?'visible':'none');
    const filter=['in',['get','category'],['literal',settings.categories]];
    for(const id of POINTS)if(map.getLayer(id))map.setFilter(id,filter);
    legend.hidden=!settings.slopes;hint.textContent=map.getZoom()<8?'Approchez pour voir les itinéraires et les pentes.':map.getZoom()<10?'Approchez pour voir les points utiles.':map.getZoom()<12?'Approchez pour voir les points d’eau, parkings et toilettes.':map.getZoom()<13?'Approchez pour voir les parkings et toilettes.':'';
    hint.hidden=!hint.textContent;
  };
  for(const [key,text] of [['hiking','Randonnée'],['cycling','Vélo et VTT'],['poi','Points utiles']])section.append(checkbox(key,text,settings[key],checked=>{settings[key]=checked;save(settings);apply();}));
  const categories=document.createElement('details');categories.className='nomad-outdoor-categories';categories.append(textElement('summary','Catégories de points'));
  for(const [key,[text,,letter]] of Object.entries(CATEGORIES))categories.append(checkbox('category-'+key,letter+' · '+text,settings.categories.includes(key),checked=>{settings.categories=checked?[...new Set([...settings.categories,key])]:settings.categories.filter(c=>c!==key);save(settings);apply();}));
  section.append(categories,checkbox('slopes','Pentes',settings.slopes,checked=>{settings.slopes=checked;save(settings);apply();}));
  const legend=document.createElement('details');legend.className='nomad-slope-legend';legend.append(textElement('summary','Légende des pentes'));
  const list=document.createElement('ul');
  for(const {color,label} of SLOPE_CLASSES){const item=document.createElement('li');const swatch=document.createElement('span');swatch.className='nomad-slope-swatch';swatch.style.setProperty('--slope-color',color[3]?`rgb(${color.slice(0,3).join(' ')})`:'transparent');swatch.setAttribute('aria-hidden','true');item.append(swatch,document.createTextNode(label));list.append(item);}
  legend.append(list);const hint=textElement('p','','nomad-outdoor-hint');hint.setAttribute('role','status');
  section.append(legend,textElement('p','Randonnée : trait rouge · Vélo/VTT : tirets bleus','nomad-route-legend'),hint,textElement('p','France et Corse · OSM, 26/11/2026','nomad-outdoor-date'));
  const status=textElement('p','');status.setAttribute('role','status');status.hidden=true;section.append(status);details.append(section);
  function installLayers(){
    if(!map.getSource(SOURCE))map.addSource(SOURCE,{type:'vector',url:'pmtiles://'+new URL('france-outdoor.tiles',base).href,attribution:`<a href="${new URL('attribution.html',base).href}">© les contributeurs OpenStreetMap · ODbL 1.0</a>`});
    if(!map.getSource(SLOPE_SOURCE))map.addSource(SLOPE_SOURCE,{type:'raster',tiles:['nomad-slopes://{z}/{x}/{y}'],tileSize:512,minzoom:0,maxzoom:14,bounds:[-63.3,-21.5,55.95,51.2],attribution:'Pentes calculées depuis les altitudes locales · Mapterhorn'});
    if(!map.getLayer(SLOPES))map.addLayer({id:SLOPES,type:'raster',source:SLOPE_SOURCE,minzoom:8,paint:{'raster-opacity':0.85,'raster-fade-duration':0,'raster-resampling':'nearest'}},map.getLayer('nomad-offline-hillshade')?'nomad-offline-hillshade':undefined);
    const before=map.getStyle().layers.find(l=>l.type==='symbol')?.id;
    for(const [key,ids,color,dash] of [['hike',HIKING,'#c32e40',false],['bike',CYCLING,'#1267b0',true]]){
      const filter=['==',['get',key],1];
      if(!map.getLayer(ids[0]))map.addLayer({id:ids[0],type:'line',source:SOURCE,'source-layer':'routes',minzoom:8,filter,layout:{'line-join':'round','line-cap':'round'},paint:{'line-color':'#fff','line-opacity':.85,'line-width':['interpolate',['linear'],['zoom'],6,2,12,4,15,6]}},before);
      if(!map.getLayer(ids[1]))map.addLayer({id:ids[1],type:'line',source:SOURCE,'source-layer':'routes',minzoom:8,filter,layout:{'line-join':'round','line-cap':dash?'butt':'round'},paint:{'line-color':color,'line-opacity':.9,'line-width':['interpolate',['linear'],['zoom'],6,1,12,2.4,15,3.5],...(dash?{'line-dasharray':[2,1.5]}:{}),'line-offset':dash?['case',['==',['get','hike'],1],1.6,0]:0}},before);
      if(!map.getLayer(ids[2]))map.addLayer({id:ids[2],type:'symbol',source:SOURCE,'source-layer':'routes',minzoom:10,filter,layout:{'symbol-placement':'line','symbol-spacing':320,'text-font':['Noto Sans Regular'],'text-field':['coalesce',['get',key+'_ref'],['get',key+'_name'],''],'text-size':11,'text-max-width':20,'text-offset':[0,dash?1.1:-1.1]},paint:{'text-color':color,'text-halo-color':'#fff','text-halo-width':1.6}});
    }
    for(const category of Object.keys(CATEGORIES))icon(lib,map,category);
    if(!map.getLayer(POINTS[0]))map.addLayer({id:POINTS[0],type:'circle',source:SOURCE,'source-layer':'pois',minzoom:10,maxzoom:14,paint:{'circle-radius':['interpolate',['linear'],['zoom'],10,3,13,4],'circle-color':['match',['get','category'],...Object.entries(CATEGORIES).flatMap(([key,value])=>[key,value[1]]),'#526779'],'circle-stroke-color':'#fff','circle-stroke-width':1}});
    if(!map.getLayer(POINTS[1]))map.addLayer({id:POINTS[1],type:'symbol',source:SOURCE,'source-layer':'pois',minzoom:14,layout:{'icon-image':['concat','nomad-outdoor-',['get','category']],'icon-padding':3,'icon-allow-overlap':true,'symbol-sort-key':['match',['get','category'],'water',5,'shelter',4,'camp',3,'viewpoint',2,'toilets',1,0]}});
    if(!map.getLayer(POINTS[2]))map.addLayer({id:POINTS[2],type:'symbol',source:SOURCE,'source-layer':'pois',minzoom:13,layout:{'text-field':['coalesce',['get','name'],''],'text-font':['Noto Sans Regular'],'text-size':11,'text-variable-anchor':['top','bottom','left','right'],'text-radial-offset':1.2,'text-max-width':14},paint:{'text-color':'#263b35','text-halo-color':'#fff','text-halo-width':1.8}});
    apply();
  }
  const click=event=>{
    if(state.passThrough)return false;
    const layers=[...POINTS,HIKING[1],CYCLING[1]].filter(id=>map.getLayer(id)&&map.getLayoutProperty(id,'visibility')!=='none');
    const features=map.queryRenderedFeatures([[event.point.x-5,event.point.y-5],[event.point.x+5,event.point.y+5]],{layers});
    const feature=features.find(f=>f.properties.category)||features[0];if(!feature)return false;
    const p=feature.properties;const content=document.createElement('div');content.className='nomad-outdoor-popup';
    if(p.category){
      const category=CATEGORIES[p.category]?.[0]||'Point utile';content.append(textElement('h3',p.name||category),textElement('p',category));if(p.category==='water')content.append(textElement('p','Potabilité : '+(p.drinking_water==='yes'||p.kind==='drinking_water'?'renseignée potable':'non renseignée')));
      for(const [key,label] of [['ele','Altitude'],['capacity','Capacité'],['opening_hours','Horaires'],['fee','Payant'],['access','Accès'],['operator','Gestionnaire'],['phone','Téléphone']])if(p[key])content.append(textElement('p',label+' : '+p[key]+(key==='ele'?' m':'')));
    }else{
      content.append(textElement('h3',p.hike_name||p.bike_name||'Itinéraire'));
      if(p.hike)content.append(textElement('p','Randonnée'+(p.hike_ref?' : '+p.hike_ref:'')));
      if(p.bike)content.append(textElement('p','Vélo / VTT'+(p.bike_ref?' : '+p.bike_ref:'')));
      if(p.surface)content.append(textElement('p','Revêtement : '+p.surface));
    }
    const pin=document.createElement('button');pin.type='button';pin.className='nomad-outdoor-add-pin';pin.textContent='Créer un repère ici';pin.addEventListener('click',buttonEvent=>{buttonEvent.stopPropagation();state.popup?.remove();state.passThrough=true;try{nativeMap.fire('click',{point:event.point,lngLat:event.lngLat,originalEvent:event.originalEvent});}finally{state.passThrough=false;}});content.append(pin);
    state.popup?.remove();state.popup=new lib.Popup({maxWidth:'280px',closeButton:true}).setLngLat(event.lngLat).setDOMContent(content).addTo(map);return true;
  };
  state.click=click;
  const error=event=>{if([SOURCE,SLOPE_SOURCE].includes(event.sourceId)){status.hidden=false;status.dataset.error='true';status.textContent='Une donnée locale de cette couche n’a pas pu être chargée.';}};
  map.on('style.load',installLayers);map.on('zoomend',apply);map.on('error',error);
  map.once('remove',()=>{map.off('style.load',installLayers);map.off('zoomend',apply);map.off('error',error);state.popup?.remove();installed.delete(map);installed.delete(nativeMap);});
  installLayers();
}

export function handleOfflineOutdoorClick(event){const state=installed.get(event.target)||installed.get(event.target?.getMap?.());return state?.click?.(event)||false;}
