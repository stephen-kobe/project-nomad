const base=new URL('./',import.meta.url);
const SOURCE='nomad-hydro-vector';
const IDS=['nomad-hydro-water','nomad-hydro-banks','nomad-hydro-permanent','nomad-hydro-intermittent','nomad-hydro-underground','nomad-hydro-river-labels','nomad-hydro-lake-labels','nomad-hydro-intermittent-banks'];
const installed=new WeakSet();
export function installOfflineHydrography(lib,map,panel){
 if(installed.has(map))return;installed.add(map);
 let enabled=true;try{const saved=JSON.parse(localStorage.getItem('nomad:offline-hydro')||'{}');if(typeof saved.enabled==='boolean')enabled=saved.enabled;}catch{}
 const section=document.createElement('div');section.className='nomad-hydro-settings';
 const label=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.dataset.hydro='enabled';input.checked=enabled;
 label.append(input,document.createTextNode('Hydrographie détaillée'));
 const legend=document.createElement('p');legend.textContent='Cours d’eau : bleu · Intermittents : tirets · Souterrains : pointillés';
 const date=document.createElement('p');date.textContent='France et Corse · BD TOPAGE 2026';
 const status=document.createElement('p');status.hidden=true;status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 section.append(label,legend,date,status);const details=panel.querySelector(':scope>details');details.insertBefore(section,details.querySelector('.nomad-outdoor-settings'));
 const apply=()=>{for(const id of IDS)if(map.getLayer(id))map.setLayoutProperty(id,'visibility',enabled?'visible':'none');legend.hidden=!enabled;};
 input.addEventListener('change',()=>{enabled=input.checked;try{localStorage.setItem('nomad:offline-hydro',JSON.stringify({enabled}));}catch{}apply();});
 const width=['interpolate',['linear'],['zoom'],6,.5,10,1,13,1.6,15,2.2];
 const install=()=>{
  if(!map.getSource(SOURCE))map.addSource(SOURCE,{type:'vector',url:'pmtiles://'+new URL('france-hydro.tiles',base).href,attribution:`<a href="${new URL('attribution.html',base).href}">Hydrographie : IGN · OFB · Sandre, BD TOPAGE 2026 — Licence Ouverte 2.0</a>`});
  const before=map.getLayer('nomad-offline-contour-lines')?'nomad-offline-contour-lines':map.getStyle().layers.find(l=>l.type==='symbol')?.id;
  const add=layer=>{if(!map.getLayer(layer.id))map.addLayer({...layer,source:SOURCE},before);};
  add({id:IDS[0],type:'fill','source-layer':'water',minzoom:6,paint:{'fill-color':'#79c4e4','fill-opacity':['case',['==',['get','intermittent'],1],.35,.6]}});
  add({id:IDS[1],type:'line','source-layer':'water',minzoom:9,filter:['!=',['get','intermittent'],1],paint:{'line-color':'#2682ad','line-opacity':.8,'line-width':['interpolate',['linear'],['zoom'],9,.3,15,.8]}});
  add({id:IDS[7],type:'line','source-layer':'water',minzoom:9,filter:['==',['get','intermittent'],1],paint:{'line-color':'#2682ad','line-opacity':.8,'line-width':.8,'line-dasharray':[2.5,2]}});
  const surface=['all',['!=',['get','underground'],1],['!=',['get','fictitious'],1]];
  for(const [id,filter,color,dash] of [
   [IDS[2],['all',surface,['!=',['get','intermittent'],1]],'#087db6',null],
   [IDS[3],['all',surface,['==',['get','intermittent'],1]],'#168bb7',[2.5,2]],
   [IDS[4],['all',['==',['get','underground'],1],['!=',['get','fictitious'],1]],'#527f99',[1,2.5]]
  ])add({id,type:'line','source-layer':'waterways',minzoom:6,filter,layout:{'line-join':'round','line-cap':dash?'butt':'round'},paint:{'line-color':color,'line-width':width,'line-opacity':.9,...(dash?{'line-dasharray':dash}:{})}});
  add({id:IDS[5],type:'symbol','source-layer':'waterways',minzoom:11,filter:['all',['has','name'],surface],layout:{'symbol-placement':'line','symbol-spacing':450,'text-field':['get','name'],'text-font':['Noto Sans Regular'],'text-size':11},paint:{'text-color':'#11658c','text-halo-color':'#fff','text-halo-width':1.5}});
  add({id:IDS[6],type:'symbol','source-layer':'lake_labels',minzoom:9,layout:{'text-field':['get','name'],'text-font':['Noto Sans Regular'],'text-size':12,'text-max-width':14},paint:{'text-color':'#11658c','text-halo-color':'#fff','text-halo-width':1.5}});
  apply();
 };
 const onError=e=>{if(e.sourceId===SOURCE){status.hidden=false;status.dataset.error='true';status.textContent='Une donnée hydrographique locale n’a pas pu être chargée.';}};
 map.on('style.load',install);map.on('error',onError);map.once('remove',()=>{map.off('style.load',install);map.off('error',onError);section.remove();installed.delete(map);});install();
}
