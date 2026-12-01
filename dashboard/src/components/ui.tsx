import React, { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { api, addDays, isoDate, shortDate, type FreeSlot } from '../api';

export const Modal: React.FC<{ title: string; onClose: () => void; children: React.ReactNode; wide?: boolean }> = ({
  title, onClose, children, wide,
}) => {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-slate-900/40 p-0 sm:p-4" onMouseDown={onClose}>
      <div
        className={`bg-white w-full ${wide ? 'sm:max-w-2xl' : 'sm:max-w-lg'} rounded-t-2xl sm:rounded-2xl shadow-xl max-h-[92vh] flex flex-col`}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100">
          <h2 className="text-lg font-bold text-slate-900">{title}</h2>
          <button onClick={onClose} className="p-2 -mr-2 rounded-lg hover:bg-slate-100 text-slate-500" aria-label="Close">
            <X size={20} />
          </button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
      </div>
    </div>
  );
};

export const Chip: React.FC<{ active: boolean; onClick: () => void; children: React.ReactNode; count?: number }> = ({
  active, onClick, children, count,
}) => (
  <button
    onClick={onClick}
    className={`px-3.5 py-2 rounded-full text-sm font-semibold border transition-colors whitespace-nowrap ${
      active ? 'bg-teal-700 text-white border-teal-700' : 'bg-white text-slate-700 border-slate-200 hover:border-slate-300'
    }`}
  >
    {children}
    {count !== undefined && <span className={`ml-1.5 ${active ? 'text-teal-100' : 'text-slate-400'}`}>{count}</span>}
  </button>
);

export const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <label className="block">
    <span className="block text-sm font-semibold text-slate-700 mb-1.5">{label}</span>
    {children}
  </label>
);

export const inputCls =
  'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 bg-white text-base focus:outline-none focus:ring-2 focus:ring-teal-600 focus:border-teal-600';

/** Date buttons for the next 7 days + time grid with free places. */
export const SlotPicker: React.FC<{
  department: string;
  date: string;
  time: string;
  onChange: (date: string, time: string) => void;
  excludeBookingId?: string;
}> = ({ department, date, time, onChange, excludeBookingId }) => {
  const [slots, setSlots] = useState<FreeSlot[] | null>(null);
  const [closed, setClosed] = useState(false);
  const today = isoDate(new Date());
  const days = Array.from({ length: 8 }, (_, i) => addDays(today, i));

  useEffect(() => {
    if (!date) return;
    let alive = true;
    setSlots(null);
    api
      .get('/api/desk/free-slots', { params: { date, department, exclude: excludeBookingId } })
      .then((r) => { if (alive) { setSlots(r.data.slots); setClosed(r.data.closed); } })
      .catch(() => { if (alive) setSlots([]); });
    return () => { alive = false; };
  }, [date, department, excludeBookingId]);

  const sessions = ['Morning', 'Evening'];
  return (
    <div className="space-y-4">
      <div>
        <span className="block text-sm font-semibold text-slate-700 mb-1.5">Date</span>
        <div className="flex flex-wrap gap-2">
          {days.map((d) => (
            <Chip key={d} active={d === date} onClick={() => onChange(d, '')}>{shortDate(d)}</Chip>
          ))}
          <input
            type="date"
            value={date}
            min={today}
            onChange={(e) => e.target.value && onChange(e.target.value, '')}
            className="px-3 py-1.5 rounded-full border border-slate-200 text-sm"
          />
        </div>
      </div>
      <div>
        <span className="block text-sm font-semibold text-slate-700 mb-1.5">Time</span>
        {!slots && <p className="text-slate-400 text-sm">Loading…</p>}
        {slots && closed && <p className="text-rose-600 text-sm font-medium">Hospital is closed on this day.</p>}
        {slots && sessions.map((s) => {
          const list = slots.filter((x) => x.session === s && !x.past);
          if (!list.length) return null;
          return (
            <div key={s} className="mb-3">
              <p className="text-xs uppercase tracking-wide font-bold text-slate-400 mb-1.5">{s}</p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {list.map((x) => {
                  const selected = x.time === time;
                  const full = !x.available;
                  return (
                    <button
                      key={x.time}
                      onClick={() => onChange(date, x.time)}
                      className={`rounded-xl border px-2 py-2 text-left transition-colors ${
                        selected
                          ? 'bg-teal-700 border-teal-700 text-white'
                          : full
                          ? 'bg-slate-50 border-slate-200 text-slate-400'
                          : 'bg-white border-slate-300 hover:border-teal-600'
                      }`}
                    >
                      <span className="block font-bold text-sm">{x.label}</span>
                      <span className={`block text-xs ${selected ? 'text-teal-100' : full ? 'text-slate-400' : 'text-emerald-700'}`}>
                        {x.blocked ? 'Blocked' : x.left <= 0 ? 'Full' : x.capacity <= 0 ? 'Open' : `${x.left} free`}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })}
        {slots && !closed && slots.every((x) => x.past) && (
          <p className="text-slate-500 text-sm">All hours are over for this day. Pick another date.</p>
        )}
      </div>
    </div>
  );
};

export const Toast: React.FC<{ text: string | null; tone?: 'ok' | 'error' }> = ({ text, tone = 'ok' }) =>
  text ? (
    <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-[60] px-4 py-3 rounded-xl shadow-lg text-sm font-semibold text-white max-w-[90vw]"
      style={{ background: tone === 'ok' ? '#0f766e' : '#be123c' }}>
      {text}
    </div>
  ) : null;
