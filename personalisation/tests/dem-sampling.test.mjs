import assert from 'node:assert/strict';
import test from 'node:test';
import { findDemTile, encodeTerrarium, decodeTerrarium, resampleHeights } from '../cartes/dem-sampling.mjs';

test('les altitudes négatives et les fractions sont conservées dans Terrarium', () => {
  const heights = new Float32Array([-430.125, -0.5, 0, 255.99609375, 256, 8848.5]);
  assert.deepEqual(decodeTerrarium(encodeTerrarium(heights)), heights);
});

test('la meilleure tuile disponible est choisie avant ses parents', () => {
  const index = { '2/2': [1, 1], '1/1': [0, 0], '0/0': [0, 0] };
  assert.deepEqual(findDemTile(index, 2, 2, 1), { zoom: 2, x: 2, y: 1 });
  assert.deepEqual(findDemTile(index, 3, 5, 3), { zoom: 2, x: 2, y: 1 });
  assert.deepEqual(findDemTile(index, 3, 7, 1), { zoom: 1, x: 1, y: 0 });
  assert.equal(findDemTile(index, 2, 2, -1), null);
  assert.equal(findDemTile({}, 2, 2, 1), null);
});

test('les coordonnées horizontales bouclent correctement', () => {
  assert.deepEqual(findDemTile({ '2/3': [1, 1] }, 2, -1, 1), { zoom: 2, x: 3, y: 1 });
});

test('le rééchantillonnage conserve une pente régulière au lieu de créer des marches', () => {
  const size = 8;
  const plane = Float32Array.from({ length: size * size }, (_, i) => (i % size) * 2 + Math.floor(i / size) * 4);
  const result = resampleHeights(plane, size, 1, 0, 1);
  for (let y = 2; y < size - 2; y += 1) {
    for (let x = 2; x < size - 2; x += 1) {
      assert.equal(result[y * size + x + 1] - result[y * size + x], 1);
      assert.equal(result[(y + 1) * size + x] - result[y * size + x], 2);
    }
  }
  assert.ok(result.every(Number.isFinite));
});

test('un relief uniforme garde la même altitude dans chaque quadrant', () => {
  const flat = new Float32Array(64).fill(123.25);
  for (const [x, y] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
    assert.ok(resampleHeights(flat, 8, x, y, 1).every(value => value === 123.25));
  }
});
