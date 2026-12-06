export function sleep(ms) {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

export function buildImagePreviewUrl(missionId, previewScale, previewMode, force = false) {
  const basePath = previewMode === 'grouped'
    ? `/image_mission/${encodeURIComponent(missionId)}/mosaic/preview/grouped`
    : `/image_mission/${encodeURIComponent(missionId)}/mosaic/preview`;

  const forceParam = force ? '&force=true' : '';
  return `${basePath}?scale=${previewScale}&normalize_altitude=true${forceParam}&t=${Date.now()}`;
}

export function buildImageExportUrl(missionId, previewScale) {
  return `/image_mission/${encodeURIComponent(missionId)}/mosaic/export?scale=${previewScale}&normalize_altitude=true`;
}

// Photos are placed by GPS and the camera's measured direction only. The
// feature-based alignment refinement is not requested: on real survey photos
// it fitted tree canopies and moved the ground (roads) almost 3x further out
// of line than plain GPS placement (median 7.7 px -> 21.8 px between photos).
export function buildImagePreviewJob(missionId, previewScale, previewMode, force = false) {
  return {
    kind: previewMode === 'grouped' ? 'preview_grouped' : 'preview',
    mission_id: missionId,
    params: {
      scale: previewScale,
      normalize_altitude: true,
      ...(force ? { force: true } : {}),
    },
  };
}

export function buildImageExportJob(missionId, previewScale) {
  return {
    kind: 'export',
    mission_id: missionId,
    params: { scale: previewScale, normalize_altitude: true },
  };
}
