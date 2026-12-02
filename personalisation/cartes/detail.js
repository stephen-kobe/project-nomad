const SOURCE = 'nomad-ign-detail';
const PREFIX = 'nomad-ign-';
const START_ZOOM = 15;

function roadWidth(border = 0) {
  return ['interpolate', ['linear'], ['zoom'],
    15, ['+', ['match', ['get', 'nature'], 'Type autoroutier', 5, 'Route à 2 chaussées', 4, 2.2], border],
    18, ['+', ['match', ['get', 'nature'], 'Type autoroutier', 16, 'Route à 2 chaussées', 12, 8], border],
  ];
}

function replacesBaseLayer(layer, sources) {
  if (!sources.includes(layer.source)) return false;
  if (layer['source-layer'] === 'buildings' && layer.type !== 'symbol') return true;
  if (layer['source-layer'] !== 'roads') return false;
  if (layer.id.startsWith('roads_labels_minor-')) return true;
  return layer.type === 'line' && layer.id.startsWith('roads_') &&
    !/^roads_(rail|runway|taxiway|pier)/.test(layer.id);
}

export async function installOfflineDetail(map, panel) {
  let profile;
  try {
    const response = await fetch(new URL('detail-profile.json', import.meta.url), { cache: 'no-cache' });
    if (!response.ok) return;
    profile = await response.json();
  } catch {
    return;
  }
  if (!panel.isConnected || !map.getStyle()) return;
  const archive = new URL(profile.vector_url, import.meta.url);
  if (archive.origin !== location.origin) return;

  let enabled = true;
  try { enabled = localStorage.getItem('nomad:offline-detail') !== 'false'; } catch {}
  let failed = false;
  const originals = new Map();
  const label = document.createElement('label');
  const input = document.createElement('input');
  input.type = 'checkbox';
  input.checked = enabled;
  label.append(input, document.createTextNode('Rues, chemins et bâtiments IGN'));
  const details = panel.querySelector('details');
  details.append(label);
  const status = document.createElement('p');
  status.hidden = true;
  status.setAttribute('role', 'status');
  details.append(status);

  const applyVisibility = () => {
    const active = enabled && !failed;
    for (const layer of map.getStyle().layers) {
      if (layer.source === SOURCE) map.setLayoutProperty(layer.id, 'visibility', active ? 'visible' : 'none');
    }
    for (const [id, original] of originals) {
      if (!map.getLayer(id)) continue;
      map.setLayoutProperty(id, 'visibility', active && original.minzoom >= START_ZOOM ? 'none' : original.visibility);
      map.setLayerZoomRange(id, original.minzoom,
        active && original.minzoom < START_ZOOM ? Math.min(original.maxzoom, START_ZOOM) : original.maxzoom);
    }
  };

  const installLayers = () => {
    if (!map.getSource(SOURCE)) {
      map.addSource(SOURCE, {
        type: 'vector', url: 'pmtiles://' + archive.href,
        attribution: `© IGN — BD TOPO 2026-09 · <a href="${new URL('attribution.html#ign-detail', import.meta.url).href}">Licence Ouverte 2.0</a>`,
      });
    }
    const style = map.getStyle();
    for (const layer of style.layers) {
      if (replacesBaseLayer(layer, profile.replace_sources || []) && !originals.has(layer.id)) {
        originals.set(layer.id, {
          minzoom: layer.minzoom ?? 0, maxzoom: layer.maxzoom ?? 24,
          visibility: layer.layout?.visibility ?? 'visible',
        });
      }
    }
    const firstLabel = style.layers.find(layer => layer.type === 'symbol')?.id;
    // Garder les itinéraires et les courbes au-dessus des rues, quel que soit l’ordre des téléchargements.
    const beforeRoadOverlays = map.getLayer('nomad-offline-contour-lines') ? 'nomad-offline-contour-lines' : firstLabel;
    const firstBuilding = style.layers.find(layer => layer['source-layer'] === 'buildings' && layer.type === 'fill')?.id ?? firstLabel;
    const roadFilter = ['!', ['in', ['get', 'nature'], ['literal', ['Sentier', 'Chemin', 'Route empierrée', 'Escalier', 'Bac ou liaison maritime']]]];
    const pathFilter = ['in', ['get', 'nature'], ['literal', ['Sentier', 'Chemin', 'Route empierrée', 'Escalier']]];
    const layers = [
      [{ id: PREFIX + 'buildings', type: 'fill', 'source-layer': 'buildings',
        paint: { 'fill-color': ['match', ['get', 'state'], 'En ruine', '#d2cbc0', '#c4b6a2'], 'fill-opacity': 0.9 } }, firstBuilding],
      [{ id: PREFIX + 'building-outlines', type: 'line', 'source-layer': 'buildings',
        paint: { 'line-color': '#8c8171', 'line-width': ['interpolate', ['linear'], ['zoom'], 15, 0.45, 19, 1.15] } }, firstBuilding],
      [{ id: PREFIX + 'road-casing', type: 'line', 'source-layer': 'roads', filter: roadFilter,
        layout: { 'line-cap': 'round', 'line-join': 'round', 'line-sort-key': ['-', 6, ['get', 'importance']] },
        paint: { 'line-color': '#a49d90', 'line-width': roadWidth(1.3) } }, beforeRoadOverlays],
      [{ id: PREFIX + 'roads', type: 'line', 'source-layer': 'roads', filter: roadFilter,
        layout: { 'line-cap': 'round', 'line-join': 'round', 'line-sort-key': ['-', 6, ['get', 'importance']] },
        paint: { 'line-color': ['match', ['get', 'nature'], 'Type autoroutier', '#f1c374', 'Route à 2 chaussées', '#f4dfa5', '#fffdf8'], 'line-width': roadWidth() } }, beforeRoadOverlays],
      [{ id: PREFIX + 'paths', type: 'line', 'source-layer': 'roads', filter: pathFilter,
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': '#8f6248', 'line-width': ['interpolate', ['linear'], ['zoom'], 15, 1.1, 19, 3], 'line-dasharray': [2, 1.5] } }, beforeRoadOverlays],
      [{ id: PREFIX + 'ferries', type: 'line', 'source-layer': 'roads', filter: ['==', ['get', 'nature'], 'Bac ou liaison maritime'],
        paint: { 'line-color': '#4d8eae', 'line-width': 1.4, 'line-dasharray': [3, 2] } }, beforeRoadOverlays],
      [{ id: PREFIX + 'street-names', type: 'symbol', 'source-layer': 'roads',
        filter: ['all', ['has', 'name'], ['!=', ['get', 'name'], '']],
        layout: { 'symbol-placement': 'line', 'symbol-spacing': 300, 'text-font': ['Noto Sans Regular'],
          'text-field': ['get', 'name'], 'text-size': ['interpolate', ['linear'], ['zoom'], 15, 11, 19, 14] },
        paint: { 'text-color': '#383832', 'text-halo-color': '#fffdf8', 'text-halo-width': 1.5 } }, firstLabel],
    ];
    for (const [layer, before] of layers) {
      if (!map.getLayer(layer.id)) map.addLayer({ ...layer, source: SOURCE, minzoom: START_ZOOM }, before);
      if (!map.getLayer(layer.id)) throw new Error('Couche IGN incorrecte : ' + layer.id);
    }
    applyVisibility();
  };

  input.addEventListener('change', () => {
    enabled = input.checked;
    try { localStorage.setItem('nomad:offline-detail', String(enabled)); } catch {}
    applyVisibility();
  });
  const onError = event => {
    if (event.sourceId !== SOURCE) return;
    failed = true;
    status.hidden = false;
    status.textContent = 'Les données IGN détaillées sont indisponibles.';
    applyVisibility();
  };
  const onStyleLoad = () => {
    originals.clear();
    try { installLayers(); } catch { onError({ sourceId: SOURCE }); }
  };
  map.on('error', onError);
  map.on('style.load', onStyleLoad);
  map.once('remove', () => {
    map.off('error', onError);
    map.off('style.load', onStyleLoad);
  });
  try {
    installLayers();
  } catch (error) {
    onError({ sourceId: SOURCE });
    console.warn('NOMAD : détail IGN indisponible', error);
  }
}
