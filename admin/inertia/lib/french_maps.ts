/** Extensions de cartes locales : aucune dépendance réseau externe. */
import type { MapLayerMouseEvent } from 'react-map-gl/maplibre'
import type maplibregl from 'maplibre-gl'

type Layers = {
  installOfflineTopography: (library: typeof maplibregl, map: maplibregl.Map) => void
  handleOfflineOutdoorClick: (event: MapLayerMouseEvent) => boolean
}
let layers: Layers | null = null

export async function installFrenchMapLayers(library: typeof maplibregl, map: maplibregl.Map) {
  try {
    const ready = await fetch('/france-topo/profile.json')
    if (!ready.ok || !(await ready.json()).ready) return
    const modulePath = '/france-topo/topo.js'
    layers = (await import(/* @vite-ignore */ modulePath)) as Layers
    layers.installOfflineTopography(library, map)
  } catch (error) {
    console.warn('Les couches cartographiques françaises ne sont pas disponibles.', error)
  }
}

export function handleFrenchMapClick(event: MapLayerMouseEvent): boolean {
  return layers?.handleOfflineOutdoorClick(event) ?? false
}
