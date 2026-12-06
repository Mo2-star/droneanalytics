import test from 'node:test';
import assert from 'node:assert/strict';
import { escapeHtml } from '../dashboard/src/utils/html.js';
import { buildImageExportUrl, buildImagePreviewJob, buildImagePreviewUrl } from '../dashboard/src/utils/imageMission.js';

test('CSV popup text cannot inject markup or event handlers', () => {
  assert.equal(escapeHtml('<img src=x onerror="alert(1)">'), '&lt;img src=x onerror=&quot;alert(1)&quot;&gt;');
  assert.equal(escapeHtml("Tom & 'Jerry'"), 'Tom &amp; &#39;Jerry&#39;');
  assert.equal(escapeHtml(null), '');
});

test('image routes preserve mission IDs containing URL delimiters', () => {
  assert.equal(buildImageExportUrl('Mission #1?', 0.12), '/image_mission/Mission%20%231%3F/mosaic/export?scale=0.12&normalize_altitude=true');
  assert.match(buildImagePreviewUrl('Mission #1?', 0.12, 'single'), /^\/image_mission\/Mission%20%231%3F\/mosaic\/preview\?/);
});

test('mosaic previews use GPS placement without the feature refinement', () => {
  // The refinement fitted tree canopies and pushed roads out of line.
  for (const mode of ['single', 'grouped']) {
    assert.equal(buildImagePreviewJob('M', 0.12, mode).params.use_alignment_refinement, undefined);
    assert.doesNotMatch(buildImagePreviewUrl('M', 0.12, mode), /use_alignment_refinement/);
  }
  assert.equal(buildImagePreviewJob('M', 0.12, 'single').kind, 'preview');
  assert.equal(buildImagePreviewJob('M', 0.12, 'grouped').kind, 'preview_grouped');
  assert.equal(buildImagePreviewJob('M', 0.12, 'single', true).params.force, true);
});

test('mission dropdown labels stay unique when uploads share a Mission_ID', async () => {
  const { missionLabels } = await import('../dashboard/src/utils/missionLabels.js');
  const labels = missionLabels([
    { mission_id: 'M_0001' },                                                   // bundled sample
    { mission_id: 'a1', original_mission_id: 'M_0001', filename: 'north.csv' },
    { mission_id: 'b2', original_mission_id: 'MULTI', filename: 'same.csv' },
    { mission_id: 'c3', original_mission_id: 'MULTI', filename: 'same.csv' },
    { mission_id: 'd4', original_mission_id: 'SOLO', filename: 'solo.csv' },
  ]);
  assert.equal(labels.get('M_0001'), 'M_0001');
  assert.equal(labels.get('a1'), 'M_0001 · north.csv');
  assert.equal(labels.get('b2'), 'MULTI · same.csv (1)');
  assert.equal(labels.get('c3'), 'MULTI · same.csv (2)');
  assert.equal(labels.get('d4'), 'SOLO');
  assert.equal(new Set(labels.values()).size, 5);
});
