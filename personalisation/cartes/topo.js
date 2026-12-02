import {installOfflineNature,handleOfflineNatureClick,isNaturePinPassThrough} from './nature/nature.js';
import {installOfflineHydrography} from './hydro/hydro.js';
import {installOfflineOutdoor,handleOfflineOutdoorClick as handleLegacyOutdoorClick} from './outdoor/outdoor.js';
import {installOfflineDetail} from './detail.js';
import mlcontour from './vendor/contour.mjs';
const base=new URL('./',import.meta.url);
const SOURCE_DEM='nomad-offline-dem';
const SOURCE_CONTOUR='nomad-offline-contours';
const HILLS='nomad-offline-hillshade';
const LINES='nomad-offline-contour-lines';
const LABELS='nomad-offline-contour-labels';
const states=new WeakMap();
let sharedDEM;
function preferences(){try{return {...{hillshade:true,contours:true},...JSON.parse(localStorage.getItem('nomad:offline-topography')||'{}')};}catch{return {hillshade:true,contours:true};}}
function store(settings){try{localStorage.setItem('nomad:offline-topography',JSON.stringify(settings));}catch{}}
function addStyles(){if(document.getElementById('nomad-topography-css'))return;const link=document.createElement('link');link.id='nomad-topography-css';link.rel='stylesheet';link.href=new URL('topo.css',base).href;document.head.append(link);}
function manager(lib){
 if(sharedDEM)return sharedDEM;
 if(mlcontour.workerUrl?.startsWith('blob:'))URL.revokeObjectURL(mlcontour.workerUrl);
 mlcontour.workerUrl=new URL('contour-worker.js',base).href;
 sharedDEM=new mlcontour.DemSource({id:'nomad-offline-topography',url:new URL('dem/',base).href+'{z}/{x}/{y}.webp',maxzoom:14,minzoom:0,encoding:'terrarium',worker:true,sparse:false,cacheSize:32,timeoutMs:20000});
 sharedDEM.setupMaplibre(lib);return sharedDEM;
}
export function installOfflineTopography(lib,map){
 if(!map||states.has(map))return;
 try{
  addStyles();const settings=preferences();const dem=manager(lib);const state={settings,control:null,failed:false};states.set(map,state);
  const applyVisibility=()=>{
   if(map.getLayer(HILLS))map.setLayoutProperty(HILLS,'visibility',settings.hillshade?'visible':'none');
   for(const id of [LINES,LABELS])if(map.getLayer(id))map.setLayoutProperty(id,'visibility',settings.contours?'visible':'none');
  };
  class TopographyControl{
   onAdd(){
    const panel=document.createElement('div');panel.className='maplibregl-ctrl nomad-topo-control';
    const details=document.createElement('details');details.open=true;
    const title=document.createElement('summary');title.textContent='Topographie';details.append(title);
    for(const [key,text] of [['hillshade','Relief ombré'],['contours','Courbes de niveau']]){
     const label=document.createElement('label');const input=document.createElement('input');input.type='checkbox';input.checked=Boolean(settings[key]);input.dataset.topography=key;
     input.addEventListener('change',()=>{settings[key]=input.checked;store(settings);applyVisibility();});label.append(input,document.createTextNode(text));details.append(label);
    }
    const note=document.createElement('p');note.textContent='France · altitudes en mètres';details.append(note);
    this.status=document.createElement('p');this.status.setAttribute('role','status');this.status.setAttribute('aria-live','polite');this.status.hidden=true;details.append(this.status);
    panel.append(details);for(const type of ['click','dblclick','mousedown','touchstart','keydown','wheel'])panel.addEventListener(type,event=>event.stopPropagation());this.panel=panel;return panel;
   }
   onRemove(){this.panel?.remove();}
   getDefaultPosition(){return 'bottom-right';}
  }
  state.control=new TopographyControl();map.addControl(state.control);
  const installLayers=()=>{
   if(!map.getSource(SOURCE_DEM))map.addSource(SOURCE_DEM,{type:'raster-dem',tiles:[dem.sharedDemProtocolUrl],tileSize:512,minzoom:0,maxzoom:14,encoding:'terrarium',attribution:`Relief : <a href="${new URL('attribution.html',base).href}">Mapterhorn · IGN et sources ouvertes</a>`});
   if(!map.getSource(SOURCE_CONTOUR))map.addSource(SOURCE_CONTOUR,{type:'vector',tiles:[dem.contourProtocolUrl({multiplier:1,overzoom:0,thresholds:{10:[200,1000],11:[100,500],12:[50,250],13:[20,100],14:[10,50],15:[5,25]},contourLayer:'contours',elevationKey:'ele',levelKey:'level'})],minzoom:10,maxzoom:17});
   if(!map.getLayer(HILLS)){
    const overlays=map.getStyle().layers.filter(layer=>layer.type==='symbol'||layer.type==='line'||layer['source-layer']==='buildings').map(layer=>layer.id);
    map.addLayer({id:HILLS,type:'hillshade',source:SOURCE_DEM,paint:{'hillshade-exaggeration':0.35,'hillshade-shadow-color':'#493f35','hillshade-highlight-color':'#fffdf4','hillshade-accent-color':'#5b5043','hillshade-illumination-direction':315,'hillshade-illumination-anchor':'viewport'}});
    for(const id of overlays)map.moveLayer(id);
   }
   const firstLabel=map.getStyle().layers.find(layer=>layer.type==='symbol')?.id;
   if(!map.getLayer(LINES))map.addLayer({id:LINES,type:'line',source:SOURCE_CONTOUR,'source-layer':'contours',minzoom:10,filter:['>', ['get','ele'],0],paint:{'line-color':'#775d42','line-opacity':0.7,'line-width':['match',['get','level'],1,1.05,0.55]}},firstLabel);
   if(!map.getLayer(LABELS))map.addLayer({id:LABELS,type:'symbol',source:SOURCE_CONTOUR,'source-layer':'contours',minzoom:11,filter:['all',['>', ['get','level'],0],['>', ['get','ele'],0]],layout:{'symbol-placement':'line','symbol-spacing':300,'text-font':['Noto Sans Regular'],'text-size':11,'text-field':['concat',['number-format',['get','ele'],{'max-fraction-digits':0}],' m']},paint:{'text-color':'#654b33','text-halo-color':'#fffdf7','text-halo-width':1.5}});
   applyVisibility();
  };
  const onError=event=>{if(event.sourceId===SOURCE_DEM||event.sourceId===SOURCE_CONTOUR){state.failed=true;const p=state.control.status;p.hidden=false;p.dataset.error='true';p.textContent='Certaines données de relief ne sont pas disponibles.';console.warn('NOMAD topography:',event.error);}};
  map.on('error',onError);map.on('style.load',installLayers);map.once('remove',()=>{map.off('style.load',installLayers);map.off('error',onError);states.delete(map);});
  installLayers();installOfflineDetail(map,state.control.panel);installOfflineOutdoor(lib,map,state.control.panel);installOfflineHydrography(lib,map,state.control.panel);installOfflineNature(lib,map,state.control.panel);
 }catch(error){console.error('NOMAD: impossible d’ajouter la topographie.',error);}
}

export function handleOfflineOutdoorClick(event){if(isNaturePinPassThrough(event))return false;return handleLegacyOutdoorClick(event)||handleOfflineNatureClick(event);}
