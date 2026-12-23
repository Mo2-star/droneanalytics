export const MAP_STYLES = ['light', 'dark', 'satellite', 'terrain'];

async function jsonResponse(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${response.status}`);
  return data;
}

export async function listMaps() {
  return jsonResponse(await fetch('/maps', { cache: 'no-store' }));
}

export async function removeMap(style) {
  return jsonResponse(await fetch(`/maps/${style}`, {
    method: 'DELETE', headers: { 'X-Drone-Map-Action': '1' },
  }));
}

export function uploadMap(style, file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', `/maps/${style}`);
    xhr.responseType = 'json';
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('X-Drone-Map-Action', '1');
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round(event.loaded * 100 / event.total));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response);
      else reject(new Error(xhr.response?.detail || `HTTP ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error('Local map server is unavailable'));
    xhr.onabort = () => reject(new Error('Map upload interrupted'));
    xhr.send(file);
  });
}
