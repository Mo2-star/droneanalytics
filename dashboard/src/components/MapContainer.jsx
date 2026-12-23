import { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { escapeHtml } from '../utils/html';
import { liveStore, MAX_COVERED } from '../services/liveStore';
import 'leaflet-draw';
import 'leaflet-draw/dist/leaflet.draw.css';

// ── Planned-route rendering thresholds ──────────────────────────────────────
// <= FULL_EDIT_THRESHOLD    : every waypoint rendered as a draggable marker
// <= REDUCED_EDIT_THRESHOLD : polyline + every Nth waypoint draggable (sparse)
// >  REDUCED_EDIT_THRESHOLD : polyline + start/end only, drag disabled
const FULL_EDIT_THRESHOLD    = 200;
const REDUCED_EDIT_THRESHOLD = 500;

// ── Camera-direction rendering ──────────────────────────────────────────────
// Above this many waypoints, only every Nth direction arrow is drawn.
const MAX_VIEW_ARROWS = 500;
// Measured gimbal angles are amber; angles estimated from the flight path are slate.
const VIEW_COLOR_MEASURED = '#f59e0b';
const VIEW_COLOR_DERIVED  = '#94a3b8';
// Below this tilt from vertical the camera counts as pointing straight down.
const NEAR_NADIR_DEG = 5;
// Image-mission overlay colour (telemetry missions use blue/cyan).
const IMAGE_COLOR = '#a855f7';
// Live drone overlay (trail, current view, covered area).
const LIVE_COLOR = '#22c55e';

/**
 * MapContainer — vanilla Leaflet map, initialized once, updated via effects.
 *
 * Props:
 *  fpData         – footprints API response (or null)
 *  hmData         – heatmap API response (or null)
 *  layers         – { path, footprints, heatmap, markers, viewDirection } booleans
 *  lang           – 'en' | 'he'
 *  t              – translator function
 *  activeWaypoint – number (index)
 *  onWaypointClick– (lat, lon, idx) => void
 *  onPolygonDrawn – callback when user draws a polygon for mission planning
 *  plannedMission – mission planning API response (or null)
 *  onWaypointDragged - callback when user drags a planned waypoint
 *  mapFocusPoint  – { lat, lon, x, y, missionId, target } or null
 *  imageFpData    – image-mission footprints API response (or null)
 *  activeImage    – index of the selected image (-1 for none)
 *  onImageClick   – (idx) => void
 */
export default function MapContainer({
  fpData,
  hmData,
  layers,
  lang,
  t,
  mapStyle,
  localMap,
  onlineMapAllowed = false,
  mapCoverage,
  onOpenMapManager,
  activeWaypoint,
  onWaypointClick,
  onPolygonDrawn,
  plannedMission,
  onWaypointDragged,
  mapFocusPoint,
  imageFpData,
  activeImage = -1,
  onImageClick,
}) {
  const mapRef     = useRef(null); // Leaflet map instance
  const mapDivRef  = useRef(null); // DOM div
  const layersRef  = useRef(null); // Leaflet layer groups
  const drawLayerRef = useRef(null); // Layer for drawn polygons
  const planLayerRef = useRef(null); // Layer for planned mission waypoints
  const focusLayerRef = useRef(null); // Layer for Task 4 selected map point
  const baseTileLayerRef = useRef(null); // active basemap layer
  const fittedImageDataRef = useRef(null); // image mission the view was last fitted to
  const onPolygonDrawnRef = useRef(onPolygonDrawn);
  useEffect(() => {
    onPolygonDrawnRef.current = onPolygonDrawn;
  }, [onPolygonDrawn]);

  // Hint shown in the map when the route is too large for full interactive editing
  const [routeHint, setRouteHint] = useState(null);
  const [missingTiles, setMissingTiles] = useState(false);

  // ── Initialize map once ─────────────────────────────────────────
  useEffect(() => {
    if (mapRef.current) return; // already initialized

    const map = L.map(mapDivRef.current, {
      center: [32.08, 34.78],
      zoom: 11,
      zoomControl: true,
      attributionControl: true,
    });

    const lg = {
      path:       L.layerGroup().addTo(map),
      footprints: L.layerGroup().addTo(map),
      heatmap:    L.layerGroup().addTo(map),
      markers:    L.layerGroup().addTo(map),
      viewDirection: L.layerGroup().addTo(map), // one arrow per waypoint
      viewCone:      L.layerGroup().addTo(map), // what the active waypoint's camera saw
      imageMission:  L.layerGroup().addTo(map), // image mission: route, footprints, camera positions
      imageArrows:   L.layerGroup().addTo(map), // image mission camera directions
      imageCone:     L.layerGroup().addTo(map), // what the selected image's camera saw
    };
    
    // Add draw layer
    const drawnItems = new L.FeatureGroup();
    map.addLayer(drawnItems);
    drawLayerRef.current = drawnItems;
    
    // Add planned mission layer
    const planLayer = L.layerGroup().addTo(map);
    planLayerRef.current = planLayer;

    const focusLayer = L.layerGroup().addTo(map);
    focusLayerRef.current = focusLayer;

    // Initialize Leaflet Draw Control
    const drawControl = new L.Control.Draw({
      draw: {
        polyline: false,
        marker: false,
        circlemarker: false,
        circle: false,
        polygon: true,
        rectangle: false,
      },
      edit: {
        featureGroup: drawnItems,
        remove: true
      }
    });
    map.addControl(drawControl);

    map.on(L.Draw.Event.CREATED, function (e) {
      drawnItems.clearLayers(); // Keep only one polygon at a time
      const layer = e.layer;
      drawnItems.addLayer(layer);
      
      // Extract coordinates and send to parent
      let latlngs = [];
      if (layer instanceof L.Polygon || layer instanceof L.Rectangle) {
        // Get the lat/lons of the polygon vertices
        latlngs = layer.getLatLngs()[0].map(pt => ({ lat: pt.lat, lon: pt.lng }));
      }
      
      if (onPolygonDrawnRef.current && latlngs.length >= 3) {
        onPolygonDrawnRef.current(latlngs);
      }
    });
    
    // Listen for deleted / edited items to clear the planned mission if needed
    map.on(L.Draw.Event.DELETED, function (e) {
        onPolygonDrawnRef.current?.(null); // Clear selection
    });
    map.on(L.Draw.Event.EDITED, () => {
      const polygon = drawnItems.getLayers()[0];
      if (polygon) {
        onPolygonDrawnRef.current?.(polygon.getLatLngs()[0].map(pt => ({ lat: pt.lat, lon: pt.lng })));
      }
    });

    mapRef.current    = map;
    layersRef.current = lg;
    const resizeObserver = new ResizeObserver(() => map.invalidateSize({ pan: false }));
    resizeObserver.observe(mapDivRef.current);

    return () => {
      resizeObserver.disconnect();
      map.remove();
      mapRef.current    = null;
      layersRef.current = null;
      drawLayerRef.current = null;
      planLayerRef.current = null;
      focusLayerRef.current = null;
      baseTileLayerRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (baseTileLayerRef.current) {
      map.removeLayer(baseTileLayerRef.current);
      baseTileLayerRef.current = null;
    }
    setMissingTiles(false);
    if (mapStyle === 'none') return;
    const online = mapStyle === 'osm-online';
    if (online ? !onlineMapAllowed : !localMap?.available) return;
    const nextBaseLayer = online
      ? L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
          maxZoom: 24,
          maxNativeZoom: 19,
          noWrap: true,
          referrerPolicy: 'strict-origin-when-cross-origin',
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a>',
        })
      : L.tileLayer(`/tiles/${mapStyle}/{z}/{x}/{y}?v=${encodeURIComponent(localMap.revision)}`, {
          maxZoom: 24,
          minNativeZoom: localMap.min_zoom,
          maxNativeZoom: localMap.max_zoom,
          noWrap: true,
          attribution: escapeHtml(localMap.attribution || localMap.name || 'Local map'),
        });
    nextBaseLayer.on('loading', () => setMissingTiles(false));
    nextBaseLayer.on('tileerror', () => setMissingTiles(true));
    nextBaseLayer.addTo(map);
    baseTileLayerRef.current = nextBaseLayer;
  }, [mapStyle, localMap, onlineMapAllowed]);

  useEffect(() => {
    if (!mapCoverage || !mapRef.current) return;
    const [west, south, east, north] = mapCoverage.bounds;
    mapRef.current.fitBounds([[south, west], [north, east]], { maxZoom: 16 });
  }, [mapCoverage]);

  // ── Live drone: marker, trail, current view and covered area ────
  // Updated straight from the live store (about 4 times a second), without
  // going through React state, so the rest of the dashboard never re-renders.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return undefined;

    const group = L.layerGroup().addTo(map);
    const coveredGroup = L.layerGroup().addTo(group);
    const trailLine = L.polyline([], {
      color: LIVE_COLOR, weight: 3, opacity: 0.9, interactive: false,
    }).addTo(group);
    const viewPolygon = L.polygon([], {
      color: LIVE_COLOR, weight: 2, dashArray: '5 4', fillColor: LIVE_COLOR, fillOpacity: 0.18, interactive: false,
    });
    let marker = null;
    const coveredLayers = [];
    let renderedTotal = 0;
    let epoch = -1;
    let hadPosition = false;

    const stopFollowing = () => liveStore.setFollow(false);
    map.on('dragstart', stopFollowing);

    function render() {
      const live = liveStore.getState();

      if (live.epoch !== epoch) {            // trail was cleared or a new flight began
        coveredGroup.clearLayers();
        coveredLayers.length = 0;
        renderedTotal = 0;
        epoch = live.epoch;
        hadPosition = false;
      }

      trailLine.setLatLngs(live.trail);

      const fresh = Math.min(live.coveredTotal - renderedTotal, live.covered.length);
      for (let i = live.covered.length - fresh; i < live.covered.length; i += 1) {
        const polygon = L.polygon(live.covered[i], {
          stroke: false, fillColor: LIVE_COLOR, fillOpacity: 0.12, interactive: false,
        }).addTo(coveredGroup);
        coveredLayers.push(polygon);
        if (coveredLayers.length > MAX_COVERED) coveredGroup.removeLayer(coveredLayers.shift());
      }
      renderedTotal = live.coveredTotal;

      const footprint = live.footprint;
      const corners = footprint?.view_corners ?? footprint?.corners;
      if (corners?.length === 4) {
        viewPolygon.setLatLngs(corners.map((c) => [c.lat, c.lon]));
        if (!group.hasLayer(viewPolygon)) group.addLayer(viewPolygon);
      } else if (group.hasLayer(viewPolygon)) {
        group.removeLayer(viewPolygon);
      }

      const data = live.data;
      if (!data || !isNum(data.lat) || !isNum(data.lon)) {
        if (marker) { group.removeLayer(marker); marker = null; }
        return;
      }
      const position = [data.lat, data.lon];
      const heading = data.heading_deg ?? data.yaw_deg ?? 0;
      if (!marker) {
        marker = L.marker(position, { icon: makeLiveIcon(), interactive: false, keyboard: false, zIndexOffset: 1000 });
        group.addLayer(marker);
      } else {
        marker.setLatLng(position);
      }
      const arrow = marker.getElement()?.querySelector('.live-drone-svg');
      if (arrow) arrow.style.transform = `rotate(${heading}deg)`;

      if (!hadPosition) {                    // first fix of this flight: jump there
        hadPosition = true;
        map.setView(position, Math.max(map.getZoom(), 17), { animate: false });
      } else if (live.follow && !map.getBounds().pad(-0.3).contains(position)) {
        map.panTo(position);
      }
    }

    render();
    const unsubscribe = liveStore.subscribe(render);
    return () => {
      unsubscribe();
      map.off('dragstart', stopFollowing);
      map.removeLayer(group);
    };
  }, []);

  // ── Re-render mission data when fpData / hmData / lang change ───
  useEffect(() => {
    const map = mapRef.current;
    const lg  = layersRef.current;
    if (!map || !lg) return;

    // Clear the telemetry layers (view cone and image mission have their own effects)
    ['path', 'footprints', 'heatmap', 'markers', 'viewDirection'].forEach((name) => lg[name].clearLayers());

    const fps = fpData?.footprints;
    if (!fps || fps.length === 0) return;

    // Flight path polyline
    const latlngs = fps.map(f => [f.nadir.lat, f.nadir.lon]);
    const path = L.polyline(latlngs, {
      color: '#3b82f6', weight: 2.5, opacity: 0.85, dashArray: '6 4',
    });
    lg.path.addLayer(path);

    // Footprints + markers
    fps.forEach((fp, i) => {
      // Camera footprint polygon — the real (possibly tilted) view when the
      // backend provides it, otherwise the straight-down rectangle.
      const poly = L.polygon((fp.view_corners ?? fp.corners).map(c => [c.lat, c.lon]), {
        color: '#06b6d4', weight: 1,
        fillColor: '#06b6d4', fillOpacity: 0.06, opacity: 0.5,
      });
      poly.bindPopup(makePopup(fp, i + 1, t));
      lg.footprints.addLayer(poly);

      // Waypoint circle marker
      const isFirst = i === 0, isLast = i === fps.length - 1;
      const color   = isFirst ? '#22c55e' : isLast ? '#ef4444' : '#3b82f6';
      const marker  = L.circleMarker([fp.nadir.lat, fp.nadir.lon], {
        radius: isFirst || isLast ? 9 : 5,
        color, fillColor: color, fillOpacity: 0.9, weight: 2,
      });
      marker.bindPopup(makePopup(fp, i + 1, t));
      marker.on('click', () => onWaypointClick(fp.nadir.lat, fp.nadir.lon, i));
      lg.markers.addLayer(marker);
    });

    // Camera direction arrows (thinned out on very long missions)
    const arrowStep = Math.ceil(fps.length / MAX_VIEW_ARROWS);
    fps.forEach((fp, i) => {
      if (i % arrowStep !== 0 && i !== fps.length - 1) return;
      const arrow = makeViewArrow(fp);
      if (arrow) lg.viewDirection.addLayer(arrow);
    });

    // Start / End labels
    addLabel(lg.markers, fps[0].nadir, t('pStart'), '#22c55e');
    addLabel(lg.markers, fps[fps.length - 1].nadir, t('pEnd'), '#ef4444');

    // Heatmap cells
    if (hmData?.cells) {
      hmData.cells.forEach(cell => {
        const col = cell.count >= 3 ? '#ef4444' : cell.count === 2 ? '#eab308' : '#22c55e';
        const delta = 0.0014;
        const rect = L.rectangle(
          [[cell.lat - delta, cell.lon - delta], [cell.lat + delta, cell.lon + delta]],
          { color: col, weight: 0, fillColor: col, fillOpacity: 0.32 }
        );
        rect.bindTooltip(`${t('pCoverageCount')}: ${cell.count}x`, { sticky: true });
        lg.heatmap.addLayer(rect);
      });
    }

    // Fit bounds
    try { map.fitBounds(path.getBounds(), { padding: [30, 30] }); } catch (_) {}

  }, [fpData, hmData, lang, t, onWaypointClick]);

  // ── Toggle layer visibility ──────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    const lg  = layersRef.current;
    if (!map || !lg) return;

    const toggle = (name, show) => {
      if (show) { if (!map.hasLayer(lg[name])) lg[name].addTo(map); }
      else       { if (map.hasLayer(lg[name])) map.removeLayer(lg[name]); }
    };

    toggle('path',       layers.path);
    toggle('footprints', layers.footprints);
    toggle('heatmap',    layers.heatmap);
    toggle('markers',    layers.markers);
    // Missing flag (callers that predate this layer) means "shown".
    const showView = layers.viewDirection !== false;
    toggle('viewDirection', showView);
    toggle('viewCone',      showView);
    const showImages = layers.imageMission !== false;
    toggle('imageMission', showImages);
    toggle('imageArrows',  showImages && showView);
    toggle('imageCone',    showImages && showView);
  }, [layers]);

  // ── Image mission overlay ───────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    const lg  = layersRef.current;
    if (!map || !lg) return;
    lg.imageMission.clearLayers();
    lg.imageArrows.clearLayers();

    const fps = imageFpData?.footprints;
    if (!fps || fps.length === 0) return;

    const route = L.polyline(fps.map(f => [f.nadir.lat, f.nadir.lon]), {
      color: IMAGE_COLOR, weight: 2, opacity: 0.8, dashArray: '2 6',
    });
    lg.imageMission.addLayer(route);

    fps.forEach((fp, i) => {
      const poly = L.polygon((fp.view_corners ?? fp.corners).map(c => [c.lat, c.lon]), {
        color: IMAGE_COLOR, weight: 1, fillColor: IMAGE_COLOR, fillOpacity: 0.06, opacity: 0.5,
      });
      poly.bindPopup(makeImagePopup(fp, i + 1, t));
      lg.imageMission.addLayer(poly);

      const marker = L.circleMarker([fp.nadir.lat, fp.nadir.lon], {
        radius: 5, color: IMAGE_COLOR, fillColor: IMAGE_COLOR, fillOpacity: 0.9, weight: 2,
      });
      marker.bindPopup(makeImagePopup(fp, i + 1, t));
      marker.on('click', () => onImageClick?.(i));
      lg.imageMission.addLayer(marker);
    });

    const arrowStep = Math.ceil(fps.length / MAX_VIEW_ARROWS);
    fps.forEach((fp, i) => {
      if (i % arrowStep !== 0 && i !== fps.length - 1) return;
      const arrow = makeViewArrow(fp);
      if (arrow) lg.imageArrows.addLayer(arrow);
    });

    // Fit once per newly loaded mission, not on every language switch.
    if (fittedImageDataRef.current !== imageFpData) {
      fittedImageDataRef.current = imageFpData;
      try { map.fitBounds(route.getBounds(), { padding: [30, 30] }); } catch (_) {}
    }
  }, [imageFpData, t, onImageClick]);

  // ── View cone for the selected image ────────────────────────────
  useEffect(() => {
    const lg = layersRef.current;
    if (!lg) return;
    lg.imageCone.clearLayers();

    const fp = imageFpData?.footprints?.[activeImage];
    if (!fp) return;
    for (const shape of makeViewCone(fp, t)) lg.imageCone.addLayer(shape);
  }, [activeImage, imageFpData, t]);

  // ── View cone for the active waypoint ───────────────────────────
  useEffect(() => {
    const lg = layersRef.current;
    if (!lg) return;
    lg.viewCone.clearLayers();

    const fp = fpData?.footprints?.[activeWaypoint];
    if (!fp) return;
    for (const shape of makeViewCone(fp, t)) lg.viewCone.addLayer(shape);
  }, [activeWaypoint, fpData, t]);

  // ── Fly to active waypoint when changed via sidebar ─────────────
  useEffect(() => {
    const map = mapRef.current;
    const lg  = layersRef.current;
    if (!map || !lg || activeWaypoint < 0) return;

    const fps = fpData?.footprints;
    if (!fps || !fps[activeWaypoint]) return;

    const { lat, lon } = fps[activeWaypoint].nadir;
    map.flyTo([lat, lon], 15, { duration: 0.8 });
  }, [activeWaypoint, fpData]);
  
  // ── Render planned mission on map ───────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    const planLayer = planLayerRef.current;
    if (!map || !planLayer) return;

    planLayer.clearLayers();

    if (!plannedMission?.waypoints?.length) {
      setRouteHint(null);
      return;
    }

    const wps     = plannedMission.waypoints;
    const count   = wps.length;
    const latlngs = wps.map(wp => [wp.lat, wp.lon]);

    // Route polyline — always rendered regardless of mode
    const path = L.polyline(latlngs, {
      color: '#f59e0b', weight: 2, opacity: 0.9, dashArray: '4 4',
    });
    planLayer.addLayer(path);

    if (count <= FULL_EDIT_THRESHOLD) {
      // Full mode: every waypoint rendered as a draggable marker
      setRouteHint(null);
      latlngs.forEach((coord, idx) => {
        planLayer.addLayer(makeWpMarker(coord, idx, count, true, onWaypointDragged));
      });
    } else if (count <= REDUCED_EDIT_THRESHOLD) {
      // Sparse mode: start/end + every Nth waypoint, all draggable
      const step = Math.ceil(count / FULL_EDIT_THRESHOLD);
      setRouteHint(
        `Large route (${count} waypoints) — showing every ${step}th marker. Drag enabled on visible markers only.`
      );
      latlngs.forEach((coord, idx) => {
        if (idx === 0 || idx === count - 1 || idx % step === 0) {
          planLayer.addLayer(makeWpMarker(coord, idx, count, true, onWaypointDragged));
        }
      });
    } else {
      // Path-only mode: start/end endpoints only, drag disabled
      setRouteHint(
        `Very large route (${count} waypoints) — interactive editing disabled. Export the route to modify it.`
      );
      planLayer.addLayer(makeWpMarker(latlngs[0],         0,         count, false, null));
      planLayer.addLayer(makeWpMarker(latlngs[count - 1], count - 1, count, false, null));
    }

    try { map.fitBounds(path.getBounds(), { padding: [20, 20] }); } catch (_) {}
  }, [plannedMission, onWaypointDragged]);

  useEffect(() => {
    const map = mapRef.current;
    const focusLayer = focusLayerRef.current;
    if (!map || !focusLayer) return;

    focusLayer.clearLayers();
    if (!mapFocusPoint) return;

    const pos = [mapFocusPoint.lat, mapFocusPoint.lon];
    const ring = L.circleMarker(pos, {
      radius: 10,
      color: '#f8fafc',
      weight: 3,
      fillColor: '#06b6d4',
      fillOpacity: 0.95,
    });
    const halo = L.circleMarker(pos, {
      radius: 18,
      color: '#06b6d4',
      weight: 2,
      fillOpacity: 0,
      opacity: 0.45,
    });
    const label = L.marker(pos, {
      icon: L.divIcon({
        className: 'task4-focus-label',
        html: `
          <div class="task4-focus-pill">
            <strong>${escapeHtml(mapFocusPoint.missionId)}</strong><br/>
            x=${mapFocusPoint.x}, y=${mapFocusPoint.y}<br/>
            ${mapFocusPoint.lat.toFixed(6)}, ${mapFocusPoint.lon.toFixed(6)}
          </div>
        `,
        iconAnchor: [0, 34],
      }),
    });

    ring.bindPopup(`
      <div class="popup-title">Task 4 Selection</div>
      <b>Mission</b> ${escapeHtml(mapFocusPoint.missionId)}<br>
      <b>Pixel</b> ${mapFocusPoint.x}, ${mapFocusPoint.y}<br>
      <b>Lat</b> ${mapFocusPoint.lat.toFixed(6)}<br>
      <b>Lon</b> ${mapFocusPoint.lon.toFixed(6)}
    `);

    focusLayer.addLayer(halo);
    focusLayer.addLayer(ring);
    focusLayer.addLayer(label);
    map.flyTo(pos, Math.max(map.getZoom(), 16), { duration: 0.8 });
  }, [mapFocusPoint]);

  return (
    <div id="map" style={{ position: 'relative' }}>
      <div ref={mapDivRef} style={{ width: '100%', height: '100%' }} />
      {mapStyle === 'osm-online' && (
        <div className="offline-map-notice" role="status">
          {!onlineMapAllowed
            ? (lang === 'he' ? 'מפת אונליין אינה זמינה במצב זה' : 'Online map is unavailable in this mode')
            : missingTiles
              ? (lang === 'he' ? 'אין גישה למפת OpenStreetMap. בדקו את החיבור או בחרו מפה מקומית.' : 'OpenStreetMap is not reachable. Check your connection or choose a local map.')
              : (lang === 'he' ? 'OpenStreetMap אונליין – האזור המוצג נשלח לספק המפה' : 'OpenStreetMap online – the viewed area is shared with the map provider')}
        </div>
      )}
      {mapStyle !== 'none' && mapStyle !== 'osm-online' && (!localMap?.available || missingTiles) && (
        <div className="offline-map-notice" role="status">
          {localMap?.available
            ? (lang === 'he' ? 'חלק מהאזור אינו מכוסה במפה המקומית' : 'Some tiles are outside the local map coverage')
            : (lang === 'he' ? 'השכבה אינה מותקנת – המפה המקומית ריקה' : 'Local map not installed – no basemap')}
          {onOpenMapManager && <button type="button" className="theme-toggle" onClick={onOpenMapManager}>{lang === 'he' ? 'ניהול מפות' : 'Manage maps'}</button>}
        </div>
      )}
      {routeHint && (
        <div style={{
          position: 'absolute',
          bottom: 24,
          left: '50%',
          transform: 'translateX(-50%)',
          background: 'rgba(15, 20, 40, 0.92)',
          color: '#f59e0b',
          border: '1px solid rgba(245, 158, 11, 0.35)',
          borderRadius: 8,
          padding: '6px 16px',
          fontSize: 12,
          fontWeight: 500,
          pointerEvents: 'none',
          zIndex: 1000,
          whiteSpace: 'nowrap',
          maxWidth: '90%',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}>
          {routeHint}
        </div>
      )}
    </div>
  );
}

// ── Helpers ──────────────────────────────────────────────────────

/**
 * Build a single planned-waypoint marker.
 * @param {[number, number]} coord     - [lat, lon]
 * @param {number}           idx       - waypoint index (0-based)
 * @param {number}           total     - total waypoint count
 * @param {boolean}          draggable - whether the marker can be dragged
 * @param {Function|null}    onDragged - (idx, lat, lon) callback; ignored when draggable=false
 */
function makeWpMarker(coord, idx, total, draggable, onDragged) {
  const isFirst = idx === 0, isLast = idx === total - 1;
  const color   = isFirst ? '#22c55e' : isLast ? '#ef4444' : '#f59e0b';

  const icon = L.divIcon({
    className: 'custom-wp-drag-icon',
    html: `<div style="width:14px;height:14px;background-color:${color};border-radius:50%;border:2px solid white;box-shadow:0 0 3px rgba(0,0,0,0.5);"></div>`,
    iconSize:     [14, 14],
    iconAnchor:   [7, 7],
    tooltipAnchor: [10, 0],
  });

  const marker = L.marker(coord, { icon, draggable });
  marker.bindTooltip(`Planned WP #${idx + 1}`);

  if (draggable && onDragged) {
    marker.on('dragend', (e) => {
      const { lat, lng } = e.target.getLatLng();
      onDragged(idx, lat, lng);
    });
  }

  return marker;
}

function addLabel(layerGroup, pos, text, color) {
  const icon = L.divIcon({
    html: `<div style="background:${color}20;border:1px solid ${color};color:${color};padding:2px 7px;border-radius:6px;font-family:Inter,sans-serif;font-size:11px;font-weight:600;white-space:nowrap;">${text}</div>`,
    className: '',
    iconAnchor: [0, 0],
  });
  layerGroup.addLayer(L.marker([pos.lat, pos.lon], { icon }));
}

/** Marker for the live drone: a dot with an arrow that is rotated to the heading. */
function makeLiveIcon() {
  const html = `
    <svg class="live-drone-svg" width="44" height="44" viewBox="-22 -22 44 44" aria-hidden="true"
         style="overflow:visible;pointer-events:none">
      <circle r="9" fill="${LIVE_COLOR}" fill-opacity=".25"/>
      <circle r="5" fill="${LIVE_COLOR}" stroke="#ffffff" stroke-width="2"/>
      <path d="M0 -21 L-6 -10 L6 -10 Z" fill="${LIVE_COLOR}" stroke="rgba(0,0,0,.45)" stroke-width=".8"/>
    </svg>`;
  return L.divIcon({ className: 'live-drone', html, iconSize: [44, 44], iconAnchor: [22, 22] });
}

/** Compass name for a bearing, from the translated 8-point list. */
function compassName(deg, t) {
  const names = t('compass').split(',');
  return names[Math.round((((deg % 360) + 360) % 360) / 45) % 8] ?? '';
}

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
// Percentage for a popup, or '—' when the log has no such field.
const pct = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? `${n.toFixed(1)}%` : '—'; };

/**
 * Small arrow at the waypoint pointing where the camera faced.
 * Fixed screen size so it stays readable at every zoom level.
 * Returns null when the footprint carries no camera direction.
 */
function makeViewArrow(fp) {
  if (!isNum(fp.camera_yaw)) return null;
  const measured = fp.angles_source === 'gimbal';
  const color = measured ? VIEW_COLOR_MEASURED : VIEW_COLOR_DERIVED;
  const dash = measured ? '' : 'stroke-dasharray="3 2"';
  const html = `
    <svg width="44" height="44" viewBox="-22 -22 44 44" aria-hidden="true"
         style="overflow:visible;pointer-events:none;transform:rotate(${fp.camera_yaw}deg)">
      <line x1="0" y1="-4" x2="0" y2="-15" stroke="${color}" stroke-width="2.5" stroke-linecap="round" ${dash}/>
      <path d="M0 -22 L-5.5 -13 L5.5 -13 Z" fill="${color}" stroke="rgba(0,0,0,.35)" stroke-width=".8"/>
    </svg>`;
  return L.marker([fp.nadir.lat, fp.nadir.lon], {
    icon: L.divIcon({ className: 'view-arrow', html, iconSize: [44, 44], iconAnchor: [22, 22] }),
    interactive: false,
    keyboard: false,
  });
}

/**
 * Shapes showing what the camera saw at one waypoint: the view footprint,
 * a "flashlight" from the drone to its far edge (tilted cameras only),
 * a line to the image centre (look_at), and a dashed far edge when the
 * backend clipped the view at its maximum range.
 */
function makeViewCone(fp, t) {
  if (!Array.isArray(fp.view_corners) || fp.view_corners.length !== 4) return [];
  const measured = fp.angles_source === 'gimbal';
  const color = measured ? VIEW_COLOR_MEASURED : VIEW_COLOR_DERIVED;
  const drone = [fp.nadir.lat, fp.nadir.lon];
  const [farLeft, farRight] = fp.view_corners.map(c => [c.lat, c.lon]);
  const shapes = [];

  const view = L.polygon(fp.view_corners.map(c => [c.lat, c.lon]), {
    color, weight: 2, fillColor: color, fillOpacity: 0.2,
  });
  view.bindTooltip(escapeHtml(`${t('pCam')} ${viewDetails(fp, t)}`), { sticky: true });
  shapes.push(view);

  if (isNum(fp.camera_pitch) && Math.abs(fp.camera_pitch) > NEAR_NADIR_DEG) {
    shapes.push(L.polygon([drone, farLeft, farRight], {
      color, weight: 1, opacity: 0.7, fillColor: color, fillOpacity: 0.08, interactive: false,
    }));
  }
  if (fp.view_truncated) {
    shapes.push(L.polyline([farLeft, farRight], {
      color, weight: 4, dashArray: '2 8', lineCap: 'round', interactive: false,
    }));
  }
  if (fp.look_at) {
    const target = [fp.look_at.lat, fp.look_at.lon];
    shapes.push(L.polyline([drone, target], { color, weight: 2, interactive: false }));
    shapes.push(L.circleMarker(target, {
      radius: 6, color: '#ffffff', weight: 2, fillColor: color, fillOpacity: 1, interactive: false,
    }));
  }
  return shapes;
}

/** "90° E · tilt 45° (measured)" — plain text, escape before inserting as HTML. */
function viewDetails(fp, t) {
  if (!isNum(fp.camera_yaw)) return '';
  const tilt = isNum(fp.camera_pitch) ? ` · ${t('pTilt')} ${Math.round(fp.camera_pitch)}°` : '';
  const source = fp.angles_source === 'gimbal' ? t('camGimbal') : t('camDerived');
  return `${Math.round(fp.camera_yaw)}° ${compassName(fp.camera_yaw, t)}${tilt} (${source})`;
}

function makeImagePopup(fp, idx, t) {
  return `
    <div class="popup-title">📷 ${t('pImage')} #${idx}</div>
    ${fp.filename ? `<b>${t('pFile')}</b> ${escapeHtml(fp.filename)}<br>` : ''}
    ${fp.timestamp ? `<b>${t('pTime')}</b> ${escapeHtml(fp.timestamp)}<br>` : ''}
    <b>${t('pAlt')}</b>  ${escapeHtml(fp.altitude_m)} m<br>
    <b>${t('pFoot')}</b> ${escapeHtml(fp.width_m)} m × ${escapeHtml(fp.height_m)} m<br>
    ${isNum(fp.camera_yaw) ? `<b>${t('pCam')}</b> ${escapeHtml(viewDetails(fp, t))}<br>` : ''}
    ${fp.view_truncated ? `<i>${escapeHtml(t('pCamTrunc'))}</i>` : ''}
  `;
}

function makePopup(fp, idx, t) {
  const tamper = fp.gps_tampering === '1' ? t('pTamper') : '';
  const leak   = fp.data_leak     === '1' ? t('pLeak')   : '';
  const mem    = fp.memory_integrity !== 'OK' ? `${t('pMem')} ${escapeHtml(fp.memory_integrity)}` : '';
  const alerts = [tamper, leak, mem].filter(Boolean).join('<br>') || t('pAllClear');

  return `
    <div class="popup-title">📍 WP #${idx}</div>
    <b>${t('pTime')}</b> ${escapeHtml(fp.timestamp)}<br>
    <b>${t('pType')}</b> ${escapeHtml(fp.mission_type)}<br>
    <b>${t('pAlt')}</b>  ${fp.altitude_m} m<br>
    <b>${t('pFoot')}</b> ${fp.width_m} m × ${fp.height_m} m<br>
    ${isNum(fp.camera_yaw) ? `<b>${t('pCam')}</b> ${escapeHtml(viewDetails(fp, t))}<br>` : ''}
    ${fp.view_truncated ? `<i>${escapeHtml(t('pCamTrunc'))}</i><br>` : ''}
    <b>${t('pBat')}</b>  ${pct(fp.battery_pct)}<br>
    <b>${t('pSig')}</b>  ${pct(fp.signal_pct)}<br>
    <b>${t('pWeather')}</b> ${escapeHtml(fp.weather)} ${escapeHtml(fp.wind_m_s)} ${t('windLbl')}<br>
    <b>${t('pSec')}</b>  ${alerts}
  `;
}
