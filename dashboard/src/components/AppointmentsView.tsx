import React, { useCallback, useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Lock, Phone, Plus, Printer, Unlock } from 'lucide-react';
import {
  api, addDays, errorText, isoDate, DEPT_COLORS,
  type Appointment, type Block, type DayView, type DaySlot, type DeskConfig,
} from '../api';
import { Chip, Toast } from './ui';
import { BlockModal, NewAppointmentModal, RescheduleModal } from './AppointmentModals';

type StatusFilter = 'all' | 'confirmed' | 'completed' | 'cancelled';

const STATUS_PILL: Record<string, { label: string; cls: string }> = {
  confirmed: { label: 'To come', cls: 'bg-sky-100 text-sky-800' },
  completed: { label: 'Done', cls: 'bg-emerald-100 text-emerald-800' },
  'no-show': { label: 'Not came', cls: 'bg-orange-100 text-orange-800' },
  cancelled: { label: 'Cancelled', cls: 'bg-slate-200 text-slate-600 line-through' },
};

/** "9–10 AM" … "12–1 PM" -> "9 AM – 1 PM" */
function sessionRange(slots: DaySlot[]): string {
  if (!slots.length) return '';
  const start = slots[0].time.replace(':00', '').replace(/^0/, '');
  const lastLabel = slots[slots.length - 1].label;
  const end = lastLabel.split('–').pop() || '';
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
      const r = await api.get('/api/desk/day', { params: { date: d } });
      setDay(r.data);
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

  const matches = (a: Appointment) =>
    (!dept || a.department === dept) &&
    (status === 'all' ||
      (status === 'confirmed' && a.status === 'confirmed') ||
      (status === 'completed' && (a.status === 'completed' || a.status === 'no-show')) ||
      (status === 'cancelled' && a.status === 'cancelled'));

  const blockApplies = (b: Block) => !dept || !b.department || b.department === dept;
  const deptShort = (key: string | null) => config.departments.find((d) => d.key === key)?.short || 'All services';

  const allAppts = day ? [...day.slots.flatMap((s) => s.appointments), ...day.other_appointments] : [];
  const countFor = (f: StatusFilter) =>
    allAppts.filter((a) => (!dept || a.department === dept) && (f === 'all' ? a.status !== 'cancelled' :
      f === 'completed' ? a.status === 'completed' || a.status === 'no-show' : a.status === f)).length;

  return (
    <div className="space-y-4">
      {/* Date bar */}
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <button onClick={() => setDate(addDays(date, -1))} className="p-2.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50" aria-label="Previous day">
          <ChevronLeft size={20} />
        </button>
        <Chip active={date === today} onClick={() => setDate(today)}>Today</Chip>
        <Chip active={date === addDays(today, 1)} onClick={() => setDate(addDays(today, 1))}>Tomorrow</Chip>
        <button onClick={() => setDate(addDays(date, 1))} className="p-2.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50" aria-label="Next day">
          <ChevronRight size={20} />
        </button>
        <input type="date" value={date} onChange={(e) => e.target.value && setDate(e.target.value)}
          className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-sm" />
        <button onClick={() => setNewOpen(true)}
          className="ml-auto inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold">
          <Plus size={18} /> New appointment
        </button>
      </div>

      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-extrabold text-slate-900">{day?.long_label || ' '}</h2>
        <div className="flex items-center gap-4 print:hidden">
          <button onClick={() => window.print()} className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-600 hover:underline">
            <Printer size={15} /> Print list
          </button>
          {day && !day.closed && (
            <button onClick={() => setBlocking({})} className="inline-flex items-center gap-1.5 text-sm font-semibold text-rose-700 hover:underline">
              <Lock size={15} /> Block whole day
            </button>
          )}
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-2 print:hidden">
        <Chip active={dept === ''} onClick={() => setDept('')}>All services</Chip>
        {config.departments.map((d) => (
          <Chip key={d.key} active={dept === d.key} onClick={() => setDept(d.key)}>{d.short}</Chip>
        ))}
      </div>
      <div className="flex flex-wrap gap-2 print:hidden">
        <Chip active={status === 'all'} onClick={() => setStatus('all')} count={countFor('all')}>All</Chip>
        <Chip active={status === 'confirmed'} onClick={() => setStatus('confirmed')} count={countFor('confirmed')}>To come</Chip>
        <Chip active={status === 'completed'} onClick={() => setStatus('completed')} count={countFor('completed')}>Done</Chip>
        <Chip active={status === 'cancelled'} onClick={() => setStatus('cancelled')} count={countFor('cancelled')}>Cancelled</Chip>
      </div>

      {!day && <p className="text-slate-400">Loading…</p>}

      {day?.closed && (
        <div className="rounded-2xl bg-slate-100 p-4 font-semibold text-slate-700">Hospital closed on this day — no bookings.</div>
      )}

      {day && day.day_blocks.filter(blockApplies).map((b) => (
        <div key={b.id} className="flex items-center justify-between gap-3 rounded-2xl bg-rose-50 border border-rose-200 p-4">
          <div>
            <p className="font-bold text-rose-800">Whole day blocked — {deptShort(b.department)}</p>
            {b.reason && <p className="text-sm text-rose-700">{b.reason}</p>}
          </div>
          <button onClick={() => unblock(b)} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-rose-200 text-rose-700 text-sm font-semibold">
            <Unlock size={15} /> Unblock
          </button>
        </div>
      ))}

      {day && ['Morning', 'Evening'].filter((sn) => day.slots.some((s) => s.session === sn)).map((session) => (
        <section key={session}>
          <h3 className="text-xs uppercase tracking-wider font-bold text-slate-400 mb-2">
            {session} · {sessionRange(day.slots.filter((s) => s.session === session))}
          </h3>
          <div className="space-y-3">
            {day.slots.filter((s) => s.session === session).map((s) => (
              <HourCard key={s.time} slot={s} day={day} config={config} dept={dept}
                list={s.appointments.filter(matches)}
                highlight={highlight}
                blockApplies={blockApplies} deptShort={deptShort}
                onBlock={() => setBlocking({ time: s.time, label: s.label })}
                onUnblock={unblock}
                onStatus={setApptStatus}
                onMove={setMoving} />
            ))}
          </div>
        </section>
      ))}

      {day && day.other_appointments.filter(matches).length > 0 && (
        <section>
          <h3 className="text-xs uppercase tracking-wider font-bold text-slate-400 mb-2">Other times</h3>
          <div className="rounded-2xl bg-white border border-slate-200 divide-y divide-slate-100">
            {day.other_appointments.filter(matches).map((a) => (
              <ApptRow key={a.booking_id} a={a} highlight={highlight} onStatus={setApptStatus} onMove={setMoving} showTime />
            ))}
          </div>
        </section>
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

const HourCard: React.FC<{
  slot: DaySlot;
  day: DayView;
  config: DeskConfig;
  dept: string;
  list: Appointment[];
  highlight: string | null;
  blockApplies: (b: Block) => boolean;
  deptShort: (k: string | null) => string;
  onBlock: () => void;
  onUnblock: (b: Block) => void;
  onStatus: (a: Appointment, s: string) => void;
  onMove: (a: Appointment) => void;
}> = ({ slot, day, config, dept, list, highlight, blockApplies, deptShort, onBlock, onUnblock, onStatus, onMove }) => {
  const blocks = slot.blocks.filter(blockApplies);
  const depts = dept ? config.departments.filter((d) => d.key === dept) : config.departments;
  const dim = slot.past && list.length === 0;
  return (
    <div className={`rounded-2xl border bg-white ${blocks.length ? 'border-rose-200' : 'border-slate-200'} ${dim ? 'opacity-60' : ''}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-3">
        <span className="text-lg font-extrabold text-slate-900 w-32">{slot.label}</span>
        <div className="flex flex-wrap gap-1.5">
          {depts.map((d) => {
            const n = slot.booked[d.key] || 0;
            const cap = day.capacity[d.key] || 3;
            return (
              <span key={d.key} className={`text-xs font-bold px-2 py-1 rounded-md ${n >= cap ? 'bg-rose-100 text-rose-700' : 'bg-slate-100 text-slate-600'}`}>
                {dept ? '' : `${d.short} `}{n}/{cap}
              </span>
            );
          })}
        </div>
        {slot.past && <span className="text-xs font-semibold text-slate-400">Time over</span>}
        <div className="ml-auto flex items-center gap-2 print:hidden">
          {blocks.map((b) => (
            <button key={b.id} onClick={() => onUnblock(b)} title="Unblock"
              className="inline-flex items-center gap-1 text-xs font-bold px-2.5 py-1.5 rounded-lg bg-rose-100 text-rose-700 hover:bg-rose-200">
              <Lock size={13} /> Blocked{b.department ? ` · ${deptShort(b.department)}` : ''} — Unblock
            </button>
          ))}
          {!slot.past && !day.closed && blocks.length === 0 && (
            <button onClick={onBlock} className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1.5 rounded-lg text-slate-500 hover:bg-slate-100">
              <Lock size={13} /> Block hour
            </button>
          )}
        </div>
      </div>
      {blocks.length > 0 && blocks[0].reason && (
        <p className="px-4 -mt-1 pb-2 text-sm text-rose-700">{blocks[0].reason}</p>
      )}
      {list.length > 0 && (
        <div className="border-t border-slate-100 divide-y divide-slate-100">
          {list.map((a) => <ApptRow key={a.booking_id} a={a} highlight={highlight} onStatus={onStatus} onMove={onMove} />)}
        </div>
      )}
    </div>
  );
};

const ApptRow: React.FC<{
  a: Appointment;
  highlight: string | null;
  onStatus: (a: Appointment, s: string) => void;
  onMove: (a: Appointment) => void;
  showTime?: boolean;
}> = ({ a, highlight, onStatus, onMove, showTime }) => {
  const pill = STATUS_PILL[a.status] || STATUS_PILL.confirmed;
  const btn = 'px-3 py-1.5 rounded-lg text-sm font-semibold border';
  return (
    <div id={`appt-${a.booking_id}`}
      className={`flex flex-col sm:flex-row sm:items-center gap-2 px-4 py-3 transition-colors ${highlight === a.booking_id ? 'bg-amber-50' : ''}`}>
      <div className="flex-1 min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`font-bold text-slate-900 ${a.status === 'cancelled' ? 'line-through text-slate-400' : ''}`}>
            {a.patient_name || 'Patient'}
          </span>
          {a.age && <span className="text-slate-500">{a.age} yrs</span>}
          <span className={`text-xs font-bold px-2 py-0.5 rounded-md ${pill.cls}`}>{pill.label}</span>
          {a.status === 'confirmed' && a.created_at && Date.now() / 1000 - a.created_at < 3600 && (
            <span className="text-xs font-bold px-2 py-0.5 rounded-md bg-amber-100 text-amber-800">New</span>
          )}
          {a.source === 'staff' && <span className="text-xs text-slate-400">added by staff</span>}
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-600 mt-0.5">
          <span className={`text-xs font-bold px-1.5 py-0.5 rounded ${DEPT_COLORS[a.department] || 'bg-slate-100'}`}>{a.department_short}</span>
          {a.service && <span>{a.service}</span>}
          {showTime && <span className="font-semibold">{a.time_label}</span>}
          {a.phone && (
            <a href={`tel:${a.phone}`} className="inline-flex items-center gap-1 text-teal-700 font-semibold hover:underline">
              <Phone size={13} /> {a.phone}
            </a>
          )}
        </div>
      </div>
      <div className="flex flex-wrap gap-2 shrink-0 print:hidden">
        {a.status === 'confirmed' && (
          <>
            <button onClick={() => onStatus(a, 'completed')} className={`${btn} bg-emerald-600 border-emerald-600 text-white hover:bg-emerald-700`}>Done</button>
            <button onClick={() => onStatus(a, 'no-show')} className={`${btn} border-slate-200 text-slate-600 hover:bg-slate-50`}>Not came</button>
            <button onClick={() => onMove(a)} className={`${btn} border-slate-200 text-slate-700 hover:bg-slate-50`}>Reschedule</button>
            <button onClick={() => onStatus(a, 'cancelled')} className={`${btn} border-rose-200 text-rose-700 hover:bg-rose-50`}>Cancel</button>
          </>
        )}
        {(a.status === 'completed' || a.status === 'no-show') && (
          <button onClick={() => onStatus(a, 'confirmed')} className={`${btn} border-slate-200 text-slate-500 hover:bg-slate-50`}>Undo</button>
        )}
        {a.status === 'cancelled' && (
          <button onClick={() => onMove(a)} className={`${btn} border-slate-200 text-slate-600 hover:bg-slate-50`}>Book again</button>
        )}
      </div>
    </div>
  );
};

export default AppointmentsView;
