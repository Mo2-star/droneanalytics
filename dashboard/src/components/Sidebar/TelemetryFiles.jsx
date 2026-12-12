import { useRef, useState } from 'react';

export default function TelemetryFiles({ missions, selected, lang, onSelect, onUpload, onDelete, status }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const he = lang === 'he';
  const groups = new Map();
  for (const mission of missions) {
    const id = mission.file_id || 'default';
    if (!groups.has(id)) groups.set(id, { name: mission.filename || (he ? 'נתוני ברירת מחדל' : 'Default dataset'), missions: [] });
    groups.get(id).missions.push(mission);
  }
  async function run(action) {
    if (busy) return;
    setBusy(true);
    try { await action(); } finally { setBusy(false); }
  }
  function upload(files) {
    if (files.length) return run(() => onUpload(files));
  }
  return <section className="panel-section telemetry-files">
    <h3>{he ? 'קובצי טלמטריה' : 'Telemetry files'} ({[...groups.keys()].filter(id => id !== 'default').length})</h3>
    <button className="upload-btn" disabled={busy} onClick={() => input.current.click()}>{he ? '+ הוספת קבצים' : '+ Add files'}</button>
    <input ref={input} type="file" multiple accept=".csv,.srt,.txt,.tsv,.tlog,.bin" hidden onChange={e => { const files = Array.from(e.target.files); e.target.value = ''; upload(files); }} />
    <div className="telemetry-drop" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); upload(Array.from(e.dataTransfer.files)); }}>{he ? 'גרור לכאן קובצי טלמטריה (CSV / SRT / לוג טיסה)' : 'Drop telemetry files here (CSV / SRT / flight log)'}</div>
    {status && <p role="status">{status}</p>}
    {[...groups].map(([id, group]) => <div className="telemetry-group" key={id}>
      <div className="telemetry-file-heading"><strong title={group.name}><bdi>{group.name}</bdi></strong>{id !== 'default' && <button disabled={busy} aria-label={`${he ? 'מחיקה' : 'Delete'} ${group.name}`} onClick={() => run(() => onDelete(id))}>×</button>}</div>
      {group.missions.map(m => <button key={m.mission_id} className="telemetry-mission" aria-pressed={selected === m.mission_id} onClick={() => onSelect(m.mission_id)}><bdi>{m.original_mission_id || m.mission_id}</bdi> ({m.waypoints})</button>)}
    </div>)}
  </section>;
}
