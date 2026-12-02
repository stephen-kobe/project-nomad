export function findDemTile(index, zoom, x, y) {
  const count = 2 ** zoom;
  if (y < 0 || y >= count) return null;
  x = ((x % count) + count) % count;
  for (let level = zoom; level >= 0; level -= 1) {
    const scale = 2 ** (zoom - level);
    const tileX = Math.floor(x / scale);
    const tileY = Math.floor(y / scale);
    const intervals = index[level + '/' + tileX] || [];
    for (let i = 0; i < intervals.length; i += 2) {
      if (tileY >= intervals[i] && tileY <= intervals[i + 1]) {
        return { zoom: level, x: tileX, y: tileY };
      }
    }
  }
  return null;
}

export function decodeTerrarium(pixels) {
  const heights = new Float32Array(pixels.length / 4);
  for (let i = 0; i < heights.length; i += 1) {
    heights[i] = pixels[4 * i] * 256 + pixels[4 * i + 1] + pixels[4 * i + 2] / 256 - 32768;
  }
  return heights;
}

export function encodeTerrarium(heights) {
  const pixels = new Uint8ClampedArray(heights.length * 4);
  for (let i = 0; i < heights.length; i += 1) {
    const value = Math.max(0, Math.min(16777215, Math.round((heights[i] + 32768) * 256)));
    pixels[4 * i] = value >>> 16;
    pixels[4 * i + 1] = (value >>> 8) & 255;
    pixels[4 * i + 2] = value & 255;
    pixels[4 * i + 3] = 255;
  }
  return pixels;
}

export function resampleHeights(heights, size, tileX, tileY, zoomDifference) {
  if (zoomDifference === 0) return heights;
  const scale = 2 ** zoomDifference;
  const left = ((tileX % scale) + scale) % scale;
  const top = ((tileY % scale) + scale) % scale;
  const result = new Float32Array(size * size);
  for (let y = 0; y < size; y += 1) {
    const sourceY = Math.max(0, Math.min(size - 1, (top * size + y + 0.5) / scale - 0.5));
    const y0 = Math.floor(sourceY);
    const y1 = Math.min(size - 1, y0 + 1);
    const weightY = sourceY - y0;
    for (let x = 0; x < size; x += 1) {
      const sourceX = Math.max(0, Math.min(size - 1, (left * size + x + 0.5) / scale - 0.5));
      const x0 = Math.floor(sourceX);
      const x1 = Math.min(size - 1, x0 + 1);
      const weightX = sourceX - x0;
      const upper = heights[y0 * size + x0] * (1 - weightX) + heights[y0 * size + x1] * weightX;
      const lower = heights[y1 * size + x0] * (1 - weightX) + heights[y1 * size + x1] * weightX;
      result[y * size + x] = upper * (1 - weightY) + lower * weightY;
    }
  }
  return result;
}
