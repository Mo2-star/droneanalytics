import { useEffect, useRef, useState } from 'react';
import { compareMissionLog, makeRequirements, sendAgentMessage } from '../services/missionAgent';
import './MissionAgent.css';

const COPY = {
  en: {
    title: 'Mission assistant', mode: 'Offline · guided assistant', open: 'Mission assistant', close: 'Close',
    welcome: 'Define a civilian mission, prepare a map-based draft, then compare an uploaded log with the requirements you confirm.',
    requirements: 'Define mission requirements', planning: 'Plan route', comparison: 'Compare logs', limits: 'Missing data',
    answers: {
      requirements: 'Enter your objective and numerical limits. Confirm them before comparing a log. Empty limits are not evaluated.',
      planning: 'Choose draft altitude and overlap, apply them, close the assistant and draw or edit an area on the map. The existing planner will calculate a draft for review, not issue flight commands.',
      comparison: 'Select the uploaded telemetry mission in the dashboard, confirm its requirements, and run the comparison. The report shows violations, missing samples and evidence.',
      limits: 'A missing or incompatible measurement is inconclusive. Sample results cannot establish full-flight compliance, terrain clearance, legal permission, or flight safety.',
      unknown: 'I could not match that request locally. Choose one of the suggested actions; this version does not use a language model.',
    },
    chatPlaceholder: 'Ask about requirements, planning or logs', send: 'Send', clear: 'Clear chat',
    objective: 'Mission objective', max_altitude_m: 'Maximum recorded altitude (m)', max_speed_m_s: 'Maximum recorded speed (m/s)', min_battery_pct: 'Minimum battery (%)', min_signal_pct: 'Minimum signal (%)',
    optional: 'Leave unneeded limits blank.', confirm: 'Confirm requirements', confirmed: 'Requirements confirmed', unconfirmed: 'Confirm changes before comparison.', invalid: 'Enter an objective and valid numeric limits.', oneLimit: 'Set at least one limit.',
    planAltitude: 'Draft planning altitude AGL (m)', overlapH: 'Side overlap (%)', overlapV: 'Forward overlap (%)', apply: 'Apply to map planner', resetPlan: 'Restore planner defaults', planApplied: 'Applied to subsequent areas drawn or edited until reset. Review each draft on the map.', planNotice: 'Geometric draft only. No terrain, obstacles, airspace or flight-authority validation.', planInvalid: 'Enter altitude from 1 to 1000 m and overlap from 0 to 99%.',
    selectedLog: 'Selected telemetry log', noLog: 'No log selected', compare: 'Compare selected log', comparing: 'Comparing…', altitudeConfirm: 'I verified that the log and altitude limit use the same height reference.',
    pass: 'Within limits in recorded samples', fail: 'Discrepancy found', unknown: 'Not assessable', sample: 'Recorded samples', observed: 'Observed extreme', limit: 'Requirement', valid: 'Valid samples', violations: 'Violating samples', evidence: 'First violating rows', row: 'Row', download: 'Export report (JSON)',
    reason: {limit_exceeded: 'Recorded limit violation', within_limit: 'All recorded values available and within limit', partial_data: 'Some samples missing or invalid', no_data: 'Measurement not available', altitude_reference_unconfirmed: 'Height reference not confirmed'},
    reportNotice: 'Results apply only to the normalized samples in this log. A pass is not a certification of full-flight compliance.',
    error: 'Could not complete request. Check the local server.',
  },
  he: {
    title: 'סוכן משימות', mode: 'מקומי · עוזר מונחה', open: 'סוכן משימות', close: 'סגירה',
    welcome: 'הגדירו משימה אזרחית, הכינו טיוטת מסלול על המפה והשוו לוג שהועלה לדרישות שאישרתם.',
    requirements: 'הגדרת משימה', planning: 'תכנון מסלול', comparison: 'השוואת לוגים', limits: 'נתונים חסרים',
    answers: {
      requirements: 'הזינו מטרה ומגבלות מספריות ואשרו אותן לפני ההשוואה. מגבלות ריקות לא ייבדקו.',
      planning: 'בחרו גובה תכנון וחפיפה, החילו אותם, סגרו את העוזר ושרטטו או ערכו אזור במפה. המתכנן הקיים יחשב טיוטה לבדיקה ולא ישלח פקודות טיסה.',
      comparison: 'בחרו בלוח הבקרה את הלוג שהועלה, אשרו דרישות והריצו השוואה. הדוח יציג חריגות, נתונים חסרים ועדויות.',
      limits: 'מדידה חסרה או לא תואמת אינה ניתנת להערכה. המדגם אינו מוכיח עמידה בכל הטיסה, מרווח מהקרקע, הרשאה או בטיחות טיסה.',
      unknown: 'לא נמצאה התאמה מקומית לבקשה. בחרו פעולה מוצעת; גרסה זו אינה משתמשת במודל שפה.',
    },
    chatPlaceholder: 'שאלו על דרישות, תכנון או לוגים', send: 'שליחה', clear: 'ניקוי שיחה',
    objective: 'מטרת המשימה', max_altitude_m: 'גובה מרבי כפי שנמדד (מטר)', max_speed_m_s: 'מהירות מרבית כפי שנמדדה (מ׳/ש׳)', min_battery_pct: 'סוללה מינימלית (%)', min_signal_pct: 'קליטה מינימלית (%)',
    optional: 'השאירו מגבלות לא נדרשות ריקות.', confirm: 'אישור דרישות', confirmed: 'הדרישות אושרו', unconfirmed: 'יש לאשר את השינויים לפני ההשוואה.', invalid: 'הזינו מטרה ומגבלות מספריות תקינות.', oneLimit: 'הגדירו לפחות מגבלה אחת.',
    planAltitude: 'גובה תכנון AGL בטיוטה (מטר)', overlapH: 'חפיפה צדית (%)', overlapV: 'חפיפה קדמית (%)', apply: 'החלה על מתכנן המפה', resetPlan: 'חזרה לברירת המחדל', planApplied: 'הוחל על אזורים שישורטטו או ייערכו עד איפוס. בדקו כל טיוטה במפה.', planNotice: 'טיוטה גאומטרית בלבד, ללא אימות תוואי שטח, מכשולים, מרחב אווירי או הרשאת טיסה.', planInvalid: 'יש להזין גובה בין 1 ל-1000 מטר וחפיפה בין 0 ל-99%.',
    selectedLog: 'לוג הטלמטריה שנבחר', noLog: 'לא נבחר לוג', compare: 'השוואה ללוג הנבחר', comparing: 'משווה…', altitudeConfirm: 'בדקתי שהלוג ומגבלת הגובה משתמשים באותו ייחוס גובה.',
    pass: 'בתוך המגבלות במדגם המתועד', fail: 'נמצא פער', unknown: 'לא ניתן להערכה', sample: 'דגימות מתועדות', observed: 'ערך קיצון שנמדד', limit: 'דרישה', valid: 'דגימות תקינות', violations: 'דגימות חורגות', evidence: 'שורות חורגות ראשונות', row: 'שורה', download: 'ייצוא דוח (JSON)',
    reason: {limit_exceeded: 'חריגה מתועדת מהמגבלה', within_limit: 'כל הערכים המתועדים זמינים ובתחום', partial_data: 'חלק מהדגימות חסרות או לא תקינות', no_data: 'המדידה אינה זמינה', altitude_reference_unconfirmed: 'ייחוס הגובה לא אושר'},
    reportNotice: 'התוצאות חלות רק על הדגימות המנורמלות בלוג. עמידה אינה אישור לעמידה לאורך כל הטיסה.',
    error: 'לא ניתן להשלים את הבקשה. בדקו את השרת המקומי.',
  },
  ar: {
    title: 'مساعد المهام', mode: 'محلي · مساعد إرشادي', open: 'مساعد المهام', close: 'إغلاق',
    welcome: 'حدّد مهمة مدنية، جهّز مسودة على الخريطة ثم قارن السجل المرفوع بالمتطلبات التي تؤكدها.',
    requirements: 'تعريف المهمة', planning: 'تخطيط المسار', comparison: 'مقارنة السجلات', limits: 'بيانات ناقصة',
    answers: {
      requirements: 'أدخل الهدف والحدود الرقمية وأكدها قبل المقارنة. لا تُفحص الحدود الفارغة.',
      planning: 'اختر ارتفاع المسودة والتداخل وطبّقهما، ثم أغلق المساعد وارسم أو حرّر منطقة على الخريطة. المخطط الحالي ينشئ مسودة للمراجعة ولا يرسل أوامر طيران.',
      comparison: 'اختر سجل القياسات المرفوع من اللوحة وأكد المتطلبات وشغّل المقارنة لعرض التجاوزات والبيانات الناقصة والأدلة.',
      limits: 'القياسات الناقصة أو غير المتوافقة غير قابلة للتقييم. العينة لا تثبت الامتثال طوال الرحلة أو سلامة الطيران أو التصريح.',
      unknown: 'لم أجد تطابقًا محليًا. اختر إجراءً مقترحًا؛ هذه النسخة لا تستخدم نموذج لغة.',
    },
    chatPlaceholder: 'اسأل عن المهمة أو السجلات', send: 'إرسال', clear: 'مسح المحادثة',
    objective: 'هدف المهمة', max_altitude_m: 'أقصى ارتفاع مسجل (م)', max_speed_m_s: 'أقصى سرعة مسجلة (م/ث)', min_battery_pct: 'أدنى بطارية (%)', min_signal_pct: 'أدنى إشارة (%)',
    optional: 'اترك الحدود غير المطلوبة فارغة.', confirm: 'تأكيد المتطلبات', confirmed: 'تم تأكيد المتطلبات', unconfirmed: 'أكد التغييرات قبل المقارنة.', invalid: 'أدخل هدفًا وحدودًا رقمية صالحة.', oneLimit: 'حدّد حدًا واحدًا على الأقل.',
    planAltitude: 'ارتفاع المسودة AGL (م)', overlapH: 'التداخل الجانبي (%)', overlapV: 'التداخل الأمامي (%)', apply: 'تطبيق على مخطط الخريطة', resetPlan: 'استعادة الإعدادات الافتراضية', planApplied: 'طُبّقت على المناطق التي تُرسم أو تُحرّر حتى إعادة الضبط. راجع كل مسودة على الخريطة.', planNotice: 'مسودة هندسية فقط دون التحقق من التضاريس أو العوائق أو المجال الجوي أو تصريح الطيران.', planInvalid: 'أدخل ارتفاعًا بين 1 و1000 متر وتداخلًا بين صفر و99%.',
    selectedLog: 'سجل القياسات المحدد', noLog: 'لم يُحدد سجل', compare: 'مقارنة السجل المحدد', comparing: 'جارٍ المقارنة…', altitudeConfirm: 'تحققت من توافق مرجع الارتفاع في السجل والحد المحدد.',
    pass: 'ضمن الحدود في العينات المسجلة', fail: 'تم العثور على تجاوز', unknown: 'غير قابل للتقييم', sample: 'عينات مسجلة', observed: 'القيمة القصوى/الدنيا المرصودة', limit: 'الحد المطلوب', valid: 'عينات صالحة', violations: 'عينات متجاوزة', evidence: 'أول صفوف التجاوز', row: 'صف', download: 'تصدير التقرير (JSON)',
    reason: {limit_exceeded: 'تجاوز مسجل للحد', within_limit: 'جميع القيم المسجلة متاحة وضمن الحد', partial_data: 'بعض العينات ناقصة أو غير صالحة', no_data: 'القياس غير متاح', altitude_reference_unconfirmed: 'مرجع الارتفاع غير مؤكد'},
    reportNotice: 'النتائج تخص العينات الموحّدة في السجل فقط؛ النجاح ليس شهادة امتثال طوال الرحلة.',
    error: 'تعذر إكمال الطلب. تحقق من الخادم المحلي.',
  },
};
const LIMITS = ['max_altitude_m', 'max_speed_m_s', 'min_battery_pct', 'min_signal_pct'];
const DEFAULT_PLAN = { altitude: '100', side: '70', forward: '70' };

function Report({ report, c }) {
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }));
    const a = document.createElement('a');
    a.href = url; a.download = 'mission-comparison.json'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <div className="ma-report" aria-live="polite">
    <strong className={'ma-status ' + report.overall}>{c[report.overall]}</strong>
    <p>{c.sample}: {report.sample_count}</p>
    {report.checks.map(check => <article key={check.metric}>
      <strong>{c[check.metric]} · <span className={'ma-status ' + check.status}>{c[check.status]}</span></strong>
      <p>{c.limit}: {check.limit} {check.unit} · {c.observed}: {check.observed == null ? '—' : check.observed + ' ' + check.unit}</p>
      <p>{c.valid}: {check.valid_samples}/{check.total_samples} · {c.violations}: {check.violations ?? '—'}</p>
      <p>{c.reason[check.reason]}</p>
      {check.evidence.length > 0 && <details><summary>{c.evidence}</summary><ul>{check.evidence.map(e =>
        <li key={e.row}>{c.row} {e.row} · {e.timestamp || '—'} · {e.value} {check.unit}</li>
      )}</ul></details>}
    </article>)}
    <p className="ma-muted">{c.reportNotice}</p>
    <button type="button" onClick={download}>{c.download}</button>
  </div>;
}

export default function MissionAgent({ lang, selectedMission, missionLabel, missionRevision, onPlanSettings }) {
  const [languageOverride, setLanguageOverride] = useState(null);
  const language = languageOverride || lang || 'en';
  const c = COPY[language] || COPY.en;
  const [open, setOpen] = useState(false);
  const [section, setSection] = useState('requirements');
  const [history, setHistory] = useState([]);
  const [message, setMessage] = useState('');
  const [chatBusy, setChatBusy] = useState(false);
  const [form, setForm] = useState({ objective: '', ...Object.fromEntries(LIMITS.map(k => [k, ''])) });
  const [approved, setApproved] = useState(null);
  const [formError, setFormError] = useState('');
  const [plan, setPlan] = useState(DEFAULT_PLAN);
  const [planStatus, setPlanStatus] = useState('');
  const [altitudeConfirmed, setAltitudeConfirmed] = useState(false);
  const [report, setReport] = useState(null);
  const [compareBusy, setCompareBusy] = useState(false);
  const [compareError, setCompareError] = useState('');
  const chatRequest = useRef(null);
  const compareRequest = useRef(null);
  const launcher = useRef(null);
  const closeButton = useRef(null);
  const chatList = useRef(null);

  useEffect(() => {
    if (open) closeButton.current?.focus();
  }, [open]);
  useEffect(() => {
    if (chatList.current) chatList.current.scrollTop = chatList.current.scrollHeight;
  }, [history, open]);
  useEffect(() => {
    compareRequest.current?.abort();
    compareRequest.current = null;
    setReport(null); setCompareBusy(false); setCompareError(''); setAltitudeConfirmed(false);
  }, [selectedMission, missionRevision, approved]);
  useEffect(() => () => { chatRequest.current?.abort(); compareRequest.current?.abort(); }, []);

  function close() {
    setOpen(false);
    requestAnimationFrame(() => launcher.current?.focus());
  }
  function clearChat() {
    chatRequest.current?.abort(); chatRequest.current = null;
    setChatBusy(false); setHistory([]); setMessage('');
  }
  const add = (who, text) => setHistory(old => [...old.slice(-39), { who, text }]);
  function choose(intent) {
    if (intent !== 'limits') setSection(intent);
    add('assistant', c.answers[intent]);
  }
  async function send(event) {
    event.preventDefault();
    const text = message.trim();
    if (!text || chatRequest.current) return;
    const controller = new AbortController();
    chatRequest.current = controller;
    add('user', text); setMessage(''); setChatBusy(true);
    try {
      const response = await sendAgentMessage(text, language, controller.signal);
      if (controller.signal.aborted) return;
      const intent = response.intent;
      if (['requirements', 'planning', 'comparison'].includes(intent)) setSection(intent);
      add('assistant', c.answers[intent] || c.answers.unknown);
    } catch {
      if (!controller.signal.aborted) add('assistant', c.error);
    } finally {
      if (chatRequest.current === controller) { chatRequest.current = null; setChatBusy(false); }
    }
  }
  function edit(key, value) {
    compareRequest.current?.abort(); compareRequest.current = null;
    setForm(old => ({ ...old, [key]: value }));
    setApproved(null); setFormError('');
  }
  function confirm(event) {
    event.preventDefault();
    try {
      const value = makeRequirements(form);
      if (!LIMITS.some(k => k in value)) { setFormError(c.oneLimit); return; }
      setApproved(value); setFormError(''); setSection('comparison');
      add('assistant', c.confirmed);
    } catch { setFormError(c.invalid); }
  }
  function applyPlan(event) {
    event.preventDefault();
    const { altitude, side, forward } = plan;
    if (![altitude, side, forward].every(v => v.trim() && Number.isFinite(Number(v))) ||
      Number(altitude) < 1 || Number(altitude) > 1000 || [side, forward].some(v => +v < 0 || +v > 99)) {
      setPlanStatus(c.planInvalid); return;
    }
    onPlanSettings({ altitude_m: +altitude, overlap_h: +side / 100, overlap_v: +forward / 100 });
    setPlanStatus(c.planApplied);
    add('assistant', c.planApplied);
  }
  async function runComparison() {
    if (!approved || !selectedMission || compareRequest.current) return;
    const controller = new AbortController();
    compareRequest.current = controller;
    setCompareBusy(true); setCompareError(''); setReport(null);
    try {
      const data = await compareMissionLog({
        mission_id: selectedMission, requirements: approved, altitude_reference_confirmed: altitudeConfirmed,
      }, controller.signal);
      if (!controller.signal.aborted) setReport(data);
    } catch {
      if (!controller.signal.aborted) setCompareError(c.error);
    } finally {
      if (compareRequest.current === controller) { compareRequest.current = null; setCompareBusy(false); }
    }
  }

  return <>
    {!open && <button ref={launcher} type="button" className="ma-launcher" onClick={() => setOpen(true)}>{c.open}</button>}
    {open && <section className="ma-panel" role="dialog" aria-label={c.title} dir={language === 'en' ? 'ltr' : 'rtl'}
      onKeyDown={e => { if (e.key === 'Escape') close(); }}>
      <div className="ma-header">
        <div><strong>{c.title}</strong><small>{c.mode}</small></div>
        <select aria-label="Assistant language" value={language} onChange={e => setLanguageOverride(e.target.value)}>
          <option value="en">EN</option><option value="he">HE</option><option value="ar">AR</option>
        </select>
        <button ref={closeButton} type="button" onClick={close} aria-label={c.close}>×</button>
      </div>
      <div className="ma-content">
        <p className="ma-welcome">{c.welcome}</p>
        <div className="ma-chat" ref={chatList} role="log" aria-live="polite">
          {history.map((entry, index) => <p key={index} className={'ma-bubble ' + entry.who} dir="auto">{entry.text}</p>)}
        </div>
        <form className="ma-composer" onSubmit={send}>
          <input aria-label={c.chatPlaceholder} placeholder={c.chatPlaceholder} value={message} onChange={e => setMessage(e.target.value)} maxLength={500} />
          <button type="submit" disabled={chatBusy || !message.trim()}>{c.send}</button>
        </form>
        <button type="button" className="ma-clear" onClick={clearChat}>{c.clear}</button>
        <nav className="ma-actions" aria-label={c.title}>
          {['requirements', 'planning', 'comparison', 'limits'].map(intent =>
            <button type="button" key={intent} aria-pressed={section === intent} onClick={() => choose(intent)}>{c[intent]}</button>)}
        </nav>
        {section === 'requirements' && <form className="ma-form" onSubmit={confirm}>
          <label>{c.objective}<textarea required maxLength={500} value={form.objective} onChange={e => edit('objective', e.target.value)} /></label>
          <p className="ma-muted">{c.optional}</p>
          {LIMITS.map(k => <label key={k}>{c[k]}<input type="number" step="any" min={0} max={k.endsWith('_pct') ? 100 : undefined}
            value={form[k]} onChange={e => edit(k, e.target.value)} /></label>)}
          {formError && <p role="alert">{formError}</p>}
          <button type="submit" className="ma-primary">{c.confirm}</button>
        </form>}
        {section === 'planning' && <form className="ma-form" onSubmit={applyPlan}>
          <p className="ma-muted">{c.planNotice}</p>
          {[['altitude', 'planAltitude'], ['side', 'overlapH'], ['forward', 'overlapV']].map(([k, label]) =>
            <label key={k}>{c[label]}<input required type="number" step="any" min={k === 'altitude' ? 1 : 0} max={k === 'altitude' ? 1000 : 99}
              value={plan[k]} onChange={e => { setPlan(old => ({ ...old, [k]: e.target.value })); setPlanStatus(''); }} /></label>)}
          <button className="ma-primary" type="submit">{c.apply}</button>
          <button type="button" onClick={() => { onPlanSettings(null); setPlan(DEFAULT_PLAN); setPlanStatus(''); }}>{c.resetPlan}</button>
          {planStatus && <p role="status">{planStatus}</p>}
        </form>}
        {section === 'comparison' && <div className="ma-form">
          <p><strong>{c.selectedLog}:</strong> {missionLabel || selectedMission || c.noLog}</p>
          {approved ? <div className="ma-approved"><strong>{c.confirmed}</strong><p>{approved.objective}</p>
            {LIMITS.filter(k => k in approved).map(k => <p key={k}>{c[k]}: {approved[k]}</p>)}</div> : <p>{c.unconfirmed}</p>}
          {approved?.max_altitude_m != null && <label className="ma-check">
            <input type="checkbox" checked={altitudeConfirmed} disabled={compareBusy} onChange={e => { setAltitudeConfirmed(e.target.checked); setReport(null); }} />{c.altitudeConfirm}
          </label>}
          <button type="button" className="ma-primary" disabled={!approved || !selectedMission || compareBusy} onClick={runComparison}>{compareBusy ? c.comparing : c.compare}</button>
          {compareError && <p role="alert">{compareError}</p>}
          {report && <Report report={report} c={c} />}
        </div>}
      </div>
    </section>}
  </>;
}
