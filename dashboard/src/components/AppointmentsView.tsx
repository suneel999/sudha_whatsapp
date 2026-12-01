import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Lock, MoreVertical, Phone, Plus, Printer, Unlock } from 'lucide-react';
import {
  api, addDays, errorText, isoDate, DEPT_COLORS,
  type Appointment, type Block, type DayView, type DaySlot, type DeskConfig,
} from '../api';
import { Toast } from './ui';
import { BlockModal, NewAppointmentModal, RescheduleModal } from './AppointmentModals';

type StatusFilter = 'all' | 'confirmed' | 'completed' | 'no-show' | 'cancelled';

const STATUS: Record<string, { label: string; cls: string }> = {
  confirmed: { label: 'To come', cls: 'bg-sky-50 text-sky-700 ring-sky-200' },
  completed: { label: 'Done', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-200' },
  'no-show': { label: 'Not came', cls: 'bg-orange-50 text-orange-700 ring-orange-200' },
  cancelled: { label: 'Cancelled', cls: 'bg-slate-100 text-slate-500 ring-slate-200' },
};

const SOURCE: Record<string, string> = { whatsapp: 'WhatsApp', website: 'Website', staff: 'Desk' };

const GRID = 'md:grid md:grid-cols-[minmax(0,1.4fr)_minmax(0,1.4fr)_128px_92px_132px] md:items-center md:gap-3';

/** "09:00 AM" + last label "12–1 PM" -> "9 AM – 1 PM" */
function sessionRange(slots: DaySlot[]): string {
  if (!slots.length) return '';
  const start = slots[0].time.replace(':00', '').replace(/^0/, '');
  const end = slots[slots.length - 1].label.split('–').pop() || '';
  return `${start} – ${end}`;
}

const AppointmentsView: React.FC<{
  config: DeskConfig;
  focus: { date: string; bookingId: string } | null;
  onChanged: () => void;
}> = ({ config, focus, onChanged }) => {
  const today = isoDate(new Date());
  const [date, setDate] = useState(today);
  const [day, setDay] = useState<DayView | null>(null);
  const [dept, setDept] = useState('');
  const [status, setStatus] = useState<StatusFilter>('all');
  const [showEmpty, setShowEmpty] = useState(true);
  const [toast, setToast] = useState<{ text: string; tone: 'ok' | 'error' } | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [moving, setMoving] = useState<Appointment | null>(null);
  const [blocking, setBlocking] = useState<{ time?: string; label?: string } | null>(null);
  const [highlight, setHighlight] = useState<string | null>(null);

  const say = (text: string, tone: 'ok' | 'error' = 'ok') => {
    setToast({ text, tone });
    window.setTimeout(() => setToast(null), 4000);
  };

  const load = useCallback(async (d: string) => {
    try {
      setDay((await api.get('/api/desk/day', { params: { date: d } })).data);
    } catch (err) {
      say(errorText(err, 'Could not load appointments.'), 'error');
    }
  }, []);

  useEffect(() => { load(date); }, [date, load]);
  useEffect(() => {
    const t = window.setInterval(() => load(date), 30000);
    return () => window.clearInterval(t);
  }, [date, load]);

  useEffect(() => {
    if (!focus) return;
    setDate(focus.date);
    setDept('');
    setStatus('all');
    setHighlight(focus.bookingId);
    const t = window.setTimeout(() => {
      document.getElementById(`appt-${focus.bookingId}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 400);
    const t2 = window.setTimeout(() => setHighlight(null), 5000);
    return () => { window.clearTimeout(t); window.clearTimeout(t2); };
  }, [focus]);

  const refresh = () => { load(date); onChanged(); };

  const setApptStatus = async (a: Appointment, s: string) => {
    if (s === 'cancelled' && !window.confirm(`Cancel ${a.patient_name}'s appointment (${a.time_label})?`)) return;
    try {
      const r = await api.post(`/api/desk/appointments/${a.booking_id}/status`, { status: s });
      if (s === 'cancelled') say(r.data.notified ? 'Cancelled. Patient informed on WhatsApp.' : 'Cancelled. Please call the patient to inform.');
      refresh();
    } catch (err) {
      say(errorText(err), 'error');
    }
  };

  const unblock = async (b: Block) => {
    try {
      await api.delete(`/api/desk/blocks/${b.id}`);
      say('Unblocked. Patients can book again.');
      refresh();
    } catch (err) {
      say(errorText(err), 'error');
    }
  };

  const inDept = (a: Appointment) => !dept || a.department === dept;
  const matches = (a: Appointment) => inDept(a) && (status === 'all' ? true : a.status === status);
  const blockApplies = (b: Block) => !dept || !b.department || b.department === dept;
  const deptShort = (key: string | null) => config.departments.find((d) => d.key === key)?.short || 'All services';

  const all = day ? [...day.slots.flatMap((s) => s.appointments), ...day.other_appointments].filter(inDept) : [];
  const count = (s: StatusFilter) => (s === 'all' ? all.filter((a) => a.status !== 'cancelled') : all.filter((a) => a.status === s)).length;
  const stats: { key: StatusFilter; label: string; tone: string }[] = [
    { key: 'all', label: 'Booked', tone: 'text-slate-900' },
    { key: 'confirmed', label: 'To come', tone: 'text-sky-700' },
    { key: 'completed', label: 'Done', tone: 'text-emerald-700' },
    { key: 'no-show', label: 'Not came', tone: 'text-orange-700' },
    { key: 'cancelled', label: 'Cancelled', tone: 'text-slate-500' },
  ];

  const opd = config.departments[0]?.key;
  const capText = (s: DaySlot) => {
    if (dept && (day?.capacity[dept] || 0) <= 0) return `${s.booked[dept] || 0} booked`;
    const key = dept || opd;
    const n = s.booked[key] || 0;
    const cap = day?.capacity[key] || 0;
    const others = dept ? 0 : config.departments.slice(1).reduce((t, d) => t + (s.booked[d.key] || 0), 0);
    return `OP ${n}/${cap}${others ? ` · +${others} scan/lab` : ''}`;
  };
  const isFull = (s: DaySlot) => {
    const key = dept || opd;
    const cap = day?.capacity[key] || 0;
    return cap > 0 && (s.booked[key] || 0) >= cap;
  };

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <div className="inline-flex rounded-lg border border-slate-300 bg-white overflow-hidden">
          <button onClick={() => setDate(addDays(date, -1))} className="px-2.5 py-2 hover:bg-slate-50 border-r border-slate-200" aria-label="Previous day"><ChevronLeft size={18} /></button>
          <button onClick={() => setDate(today)} className={`px-3 py-2 text-sm font-semibold border-r border-slate-200 ${date === today ? 'bg-teal-700 text-white' : 'hover:bg-slate-50'}`}>Today</button>
          <button onClick={() => setDate(addDays(today, 1))} className={`px-3 py-2 text-sm font-semibold border-r border-slate-200 ${date === addDays(today, 1) ? 'bg-teal-700 text-white' : 'hover:bg-slate-50'}`}>Tomorrow</button>
          <button onClick={() => setDate(addDays(date, 1))} className="px-2.5 py-2 hover:bg-slate-50" aria-label="Next day"><ChevronRight size={18} /></button>
        </div>
        <input type="date" value={date} onChange={(e) => e.target.value && setDate(e.target.value)}
          className="px-3 py-2 rounded-lg border border-slate-300 bg-white text-sm" />
        <div className="ml-auto flex items-center gap-2">
          <button onClick={() => window.print()} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white text-sm font-semibold hover:bg-slate-50">
            <Printer size={16} /> Print
          </button>
          <button onClick={() => setNewOpen(true)} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-sm font-bold">
            <Plus size={16} /> New appointment
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-extrabold text-slate-900">{day?.long_label || ' '}</h2>
        {day && !day.closed && (
          <button onClick={() => setBlocking({})} className="inline-flex items-center gap-1.5 text-sm font-semibold text-rose-700 hover:underline print:hidden">
            <Lock size={15} /> Block whole day
          </button>
        )}
      </div>

      {/* Stats = status filter */}
      <div className="grid grid-cols-5 gap-2 print:hidden">
        {stats.map((s) => (
          <button key={s.key} onClick={() => setStatus(s.key)}
            className={`rounded-xl bg-white px-3 py-2.5 text-left border transition-colors ${status === s.key ? 'border-teal-600 ring-2 ring-teal-600/20' : 'border-slate-200 hover:border-slate-300'}`}>
            <p className={`text-2xl font-extrabold leading-none ${s.tone}`}>{day ? count(s.key) : '–'}</p>
            <p className="text-xs font-semibold text-slate-500 mt-1">{s.label}</p>
          </button>
        ))}
      </div>

      {/* Service filter */}
      <div className="flex flex-wrap items-center gap-3 print:hidden">
        <div className="inline-flex rounded-lg bg-slate-200/70 p-1">
          {[{ key: '', short: 'All services' }, ...config.departments].map((d) => (
            <button key={d.key} onClick={() => setDept(d.key)}
              className={`px-3 py-1.5 rounded-md text-sm font-semibold ${dept === d.key ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'}`}>
              {d.short}
            </button>
          ))}
        </div>
        <label className="inline-flex items-center gap-2 text-sm text-slate-600 cursor-pointer">
          <input type="checkbox" checked={showEmpty} onChange={(e) => setShowEmpty(e.target.checked)} className="accent-teal-700" />
          Show empty hours
        </label>
      </div>

      {day?.closed && <div className="rounded-xl bg-slate-200 p-4 font-semibold text-slate-700">Hospital closed on this day.</div>}

      {day && day.day_blocks.filter(blockApplies).map((b) => (
        <div key={b.id} className="flex items-center justify-between gap-3 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3">
          <p className="text-sm"><span className="font-bold text-rose-800">Whole day blocked · {deptShort(b.department)}</span>
            {b.reason && <span className="text-rose-700"> — {b.reason}</span>}</p>
          <button onClick={() => unblock(b)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-rose-200 text-rose-700 text-sm font-semibold print:hidden">
            <Unlock size={14} /> Unblock
          </button>
        </div>
      ))}

      {/* Register table */}
      {!day ? <p className="text-slate-400">Loading…</p> : (
        <div className="rounded-xl bg-white border border-slate-200 overflow-hidden">
          <div className={`hidden ${GRID} pl-8 pr-4 py-2.5 bg-slate-50 border-b border-slate-200 text-xs font-bold uppercase tracking-wide text-slate-500`}>
            <span>Patient</span><span>Service</span><span>Phone</span><span>Status</span><span className="text-right print:hidden">Action</span>
          </div>
          {['Morning', 'Evening'].filter((sn) => day.slots.some((s) => s.session === sn)).map((session) => {
            const slots = day.slots.filter((s) => s.session === session);
            return (
              <div key={session}>
                <div className="px-4 py-1.5 bg-slate-100/70 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                  {session} · {sessionRange(slots)}
                </div>
                {slots.map((s) => {
                  const rows = s.appointments.filter(matches);
                  const blocks = s.blocks.filter(blockApplies);
                  if (!rows.length && !showEmpty && !blocks.length) return null;
                  return (
                    <div key={s.time} className={`border-b border-slate-100 ${s.past && !rows.length ? 'opacity-55' : ''}`}>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2">
                        <span className="w-[96px] font-bold text-slate-900">{s.label}</span>
                        <span className={`text-xs font-semibold px-2 py-0.5 rounded ${isFull(s) ? 'bg-rose-100 text-rose-700' : 'bg-slate-100 text-slate-600'}`}>
                          {isFull(s) ? 'Full · ' : ''}{capText(s)}
                        </span>
                        {s.past && <span className="text-xs text-slate-400">over</span>}
                        {blocks.map((b) => (
                          <span key={b.id} className="inline-flex items-center gap-1 text-xs font-semibold px-2 py-0.5 rounded bg-rose-100 text-rose-700">
                            <Lock size={11} /> Blocked{b.department ? ` · ${deptShort(b.department)}` : ''}{b.reason ? ` — ${b.reason}` : ''}
                            <button onClick={() => unblock(b)} className="ml-1 underline print:hidden">Unblock</button>
                          </span>
                        ))}
                        {!rows.length && !blocks.length && <span className="text-sm text-slate-400">No patients</span>}
                        {!s.past && !day.closed && !blocks.length && (
                          <button onClick={() => setBlocking({ time: s.time, label: s.label })}
                            className="ml-auto inline-flex items-center gap-1 text-xs font-semibold text-slate-400 hover:text-rose-700 print:hidden">
                            <Lock size={12} /> Block hour
                          </button>
                        )}
                      </div>
                      {rows.map((a) => <Row key={a.booking_id} a={a} highlight={highlight} onStatus={setApptStatus} onMove={setMoving} />)}
                    </div>
                  );
                })}
              </div>
            );
          })}
          {day.other_appointments.filter(matches).length > 0 && (
            <div>
              <div className="px-4 py-1.5 bg-slate-100/70 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">Other times</div>
              {day.other_appointments.filter(matches).map((a) => (
                <Row key={a.booking_id} a={a} highlight={highlight} onStatus={setApptStatus} onMove={setMoving} />
              ))}
            </div>
          )}
        </div>
      )}

      {newOpen && (
        <NewAppointmentModal config={config} initialDate={date} onClose={() => setNewOpen(false)}
          onSaved={(a) => { setNewOpen(false); say(`Booked ${a.patient_name} — ${a.date_label}, ${a.time_label}.`); setDate(a.date); refresh(); }} />
      )}
      {moving && (
        <RescheduleModal appt={moving} onClose={() => setMoving(null)}
          onSaved={(msg) => { setMoving(null); say(msg); refresh(); }} />
      )}
      {blocking && day && (
        <BlockModal config={config} date={day.date} dateLabel={day.label} time={blocking.time} timeLabel={blocking.label}
          onClose={() => setBlocking(null)}
          onDone={(msg) => { setBlocking(null); say(msg); refresh(); }}
          onReschedule={(a) => { setBlocking(null); refresh(); setMoving(a); }} />
      )}
      <Toast text={toast?.text || null} tone={toast?.tone} />
    </div>
  );
};

const Row: React.FC<{
  a: Appointment;
  highlight: string | null;
  onStatus: (a: Appointment, s: string) => void;
  onMove: (a: Appointment) => void;
}> = ({ a, highlight, onStatus, onMove }) => {
  const st = STATUS[a.status] || STATUS.confirmed;
  const isNew = a.status === 'confirmed' && a.created_at && Date.now() / 1000 - a.created_at < 3600;
  return (
    <div id={`appt-${a.booking_id}`}
      className={`${GRID} pl-8 pr-4 py-2.5 border-t border-slate-50 hover:bg-slate-50/70 ${highlight === a.booking_id ? 'bg-amber-50' : ''}`}>
      <div className="min-w-0">
        <p className={`font-semibold text-slate-900 leading-snug ${a.status === 'cancelled' ? 'line-through text-slate-400' : ''}`}>
          {a.patient_name || 'Patient'}
          {a.age && <span className="font-normal text-slate-500">, {a.age} yrs</span>}
          {isNew ? <span className="ml-2 text-[11px] font-bold px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 align-middle">NEW</span> : null}
        </p>
        <p className="text-xs text-slate-400" title={a.booking_id}>{SOURCE[a.source] || a.source}</p>
      </div>
      <div className="min-w-0 flex items-center gap-2 mt-1 md:mt-0">
        <span className={`shrink-0 text-[11px] font-bold px-1.5 py-0.5 rounded ${DEPT_COLORS[a.department] || 'bg-slate-100'}`}>{a.department_short}</span>
        <span className="text-sm text-slate-700 leading-snug">{a.service}</span>
      </div>
      <div className="mt-1 md:mt-0">
        {a.phone && (
          <a href={`tel:${a.phone}`} className="inline-flex items-center gap-1 text-sm text-teal-700 font-semibold hover:underline">
            <Phone size={13} /> {a.phone}
          </a>
        )}
      </div>
      <div className="mt-1 md:mt-0">
        <span className={`inline-block text-xs font-bold px-2 py-0.5 rounded-full ring-1 ${st.cls}`}>{st.label}</span>
      </div>
      <div className="mt-2 md:mt-0 flex items-center justify-end gap-1.5 print:hidden">
        {a.status === 'confirmed' && (
          <button onClick={() => onStatus(a, 'completed')} className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold">Done</button>
        )}
        {a.status === 'cancelled' && (
          <button onClick={() => onMove(a)} className="px-3 py-1.5 rounded-lg border border-slate-300 text-sm font-semibold hover:bg-slate-50">Book again</button>
        )}
        <RowMenu a={a} onStatus={onStatus} onMove={onMove} />
      </div>
    </div>
  );
};

const RowMenu: React.FC<{
  a: Appointment;
  onStatus: (a: Appointment, s: string) => void;
  onMove: (a: Appointment) => void;
}> = ({ a, onStatus, onMove }) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);

  const items: { label: string; run: () => void; danger?: boolean }[] = [];
  if (a.status === 'confirmed') {
    items.push({ label: 'Not came', run: () => onStatus(a, 'no-show') });
    items.push({ label: 'Reschedule', run: () => onMove(a) });
    items.push({ label: 'Cancel appointment', run: () => onStatus(a, 'cancelled'), danger: true });
  } else if (a.status === 'completed' || a.status === 'no-show') {
    items.push({ label: 'Undo (back to To come)', run: () => onStatus(a, 'confirmed') });
  }
  if (!items.length) return null;

  return (
    <div className="relative" ref={ref}>
      <button onClick={() => setOpen((v) => !v)} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500" aria-label="More actions">
        <MoreVertical size={18} />
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-1 w-52 rounded-xl bg-white border border-slate-200 shadow-lg py-1 z-30">
          {items.map((it) => (
            <button key={it.label} onClick={() => { setOpen(false); it.run(); }}
              className={`w-full text-left px-4 py-2 text-sm hover:bg-slate-50 ${it.danger ? 'text-rose-700' : 'text-slate-700'}`}>
              {it.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};

export default AppointmentsView;
