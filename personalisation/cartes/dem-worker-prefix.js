import { findDemTile, decodeTerrarium, encodeTerrarium, resampleHeights } from './dem-sampling.mjs';

const nativeFetch = self.fetch.bind(self);
const base = new URL('./', self.location.href);
const coverage = nativeFetch(new URL('outdoor/dem-index.json', base), { cache: 'no-cache' })
  .then(response => {
    if (!response.ok) throw new Error('Index du relief local indisponible');
    return response.json();
  });

self.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : String(input), self.location.href);
  const match = url.pathname.match(/\/france-topo\/dem\/(\d+)\/(\d+)\/(\d+)\.webp$/);
  if (url.origin !== self.location.origin || !match) return nativeFetch(input, options);
  const [zoom, x, y] = match.slice(1).map(Number);
  const tile = findDemTile(await coverage, zoom, x, y);
  if (!tile) return nativeFetch(new URL('flat.webp', base), options);
  const parentUrl = new URL(`dem/${tile.zoom}/${tile.x}/${tile.y}.webp`, base);
  const response = await nativeFetch(parentUrl, options);
  if (!response.ok || tile.zoom === zoom) return response;

  // Interpoler les altitudes décodées ; interpoler les canaux RGB fausserait le relief.
  const bitmap = await createImageBitmap(await response.blob(), {
    colorSpaceConversion: 'none', premultiplyAlpha: 'none',
  });
  const canvas = new OffscreenCanvas(512, 512);
  const context = canvas.getContext('2d', { willReadFrequently: true });
  context.drawImage(bitmap, 0, 0, 512, 512);
  bitmap.close();
  const heights = decodeTerrarium(context.getImageData(0, 0, 512, 512).data);
  const resampled = resampleHeights(heights, 512, x, y, zoom - tile.zoom);
  context.putImageData(new ImageData(encodeTerrarium(resampled), 512, 512), 0, 0);
  // PNG conserve exactement les canaux d’altitude après rééchantillonnage.
  return new Response(await canvas.convertToBlob({ type: 'image/png' }), {
    headers: { 'Content-Type': 'image/png' },
  });
};
