import React, { useState } from 'react';
import { Phone } from 'lucide-react';
import { api, errorText, isoDate, type Appointment, type DeskConfig } from '../api';
import { Chip, Field, Modal, SlotPicker, inputCls } from './ui';

// ---------------------------------------------------------------------------
// New appointment (walk-in / phone call)
// ---------------------------------------------------------------------------
export const NewAppointmentModal: React.FC<{
  config: DeskConfig;
  initialDate: string;
  onClose: () => void;
  onSaved: (a: Appointment) => void;
}> = ({ config, initialDate, onClose, onSaved }) => {
  const today = isoDate(new Date());
  const [department, setDepartment] = useState(config.departments[0]?.key || '');
  const [service, setService] = useState('');
  const [name, setName] = useState('');
  const [age, setAge] = useState('');
  const [phone, setPhone] = useState('');
  const [date, setDate] = useState(initialDate < today ? today : initialDate);
  const [time, setTime] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const save = async (force = false) => {
    setError(null);
    if (name.trim().length < 2) return setError('Enter the patient name.');
    if (phone.replace(/\D/g, '').length < 10) return setError('Enter a 10-digit mobile number.');
    if (!time) return setError('Pick a time.');
    setSaving(true);
    try {
      const r = await api.post('/api/desk/appointments', {
        patient_name: name.trim(), age: age.trim(), phone, department, service, date, time, force,
      });
      onSaved(r.data.appointment);
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 409 && window.confirm('This hour is full or blocked. Add the patient anyway?')) {
        setSaving(false);
        return save(true);
      }
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const services = config.services[department] || [];
  return (
    <Modal title="New appointment" onClose={onClose} wide>
      <div className="space-y-4">
        <div>
          <span className="block text-sm font-semibold text-slate-700 mb-1.5">Service</span>
          <div className="flex flex-wrap gap-2">
            {config.departments.map((d) => (
              <Chip key={d.key} active={d.key === department} onClick={() => { setDepartment(d.key); setService(''); setTime(''); }}>
                {d.short}
              </Chip>
            ))}
          </div>
          {services.length > 0 && (
            <select value={service} onChange={(e) => setService(e.target.value)} className={`${inputCls} mt-2`}>
              <option value="">— Type of visit (optional) —</option>
              {services.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          )}
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-[1fr_100px] gap-3">
          <Field label="Patient name">
            <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Anitha" autoFocus />
          </Field>
          <Field label="Age">
            <input className={inputCls} value={age} onChange={(e) => setAge(e.target.value)} placeholder="28" inputMode="numeric" />
          </Field>
        </div>
        <Field label="Mobile number">
          <input className={inputCls} value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="10-digit mobile" inputMode="tel" />
        </Field>
        <SlotPicker department={department} date={date} time={time} onChange={(d, t) => { setDate(d); setTime(t); }} />
        {error && <p className="text-rose-600 text-sm font-medium">{error}</p>}
        <button disabled={saving} onClick={() => save()} className="w-full py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold disabled:opacity-60">
          {saving ? 'Saving…' : 'Book appointment'}
        </button>
      </div>
    </Modal>
  );
};

// ---------------------------------------------------------------------------
// Reschedule
// ---------------------------------------------------------------------------
export const RescheduleModal: React.FC<{
  appt: Appointment;
  onClose: () => void;
  onSaved: (msg: string) => void;
}> = ({ appt, onClose, onSaved }) => {
  const today = isoDate(new Date());
  const [date, setDate] = useState(appt.date < today ? today : appt.date);
  const [time, setTime] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const save = async (force = false) => {
    if (!time) return setError('Pick a new time.');
    setSaving(true);
    setError(null);
    try {
      const r = await api.post(`/api/desk/appointments/${appt.booking_id}/reschedule`, { date, time, force });
      const a: Appointment = r.data.appointment;
      onSaved(`${a.patient_name} moved to ${a.date_label} ${a.time_label}.` +
        (r.data.notified ? ' Patient informed on WhatsApp.' : ' Please call the patient to inform.'));
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 409 && window.confirm('This hour is full or blocked. Move the patient anyway?')) {
        setSaving(false);
        return save(true);
      }
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="Reschedule" onClose={onClose} wide>
      <div className="space-y-4">
        <div className="rounded-xl bg-slate-50 p-3 text-sm">
          <p className="font-bold text-slate-900">{appt.patient_name}{appt.age ? `, ${appt.age}` : ''}</p>
          <p className="text-slate-600">{appt.department_short}{appt.service ? ` · ${appt.service}` : ''}</p>
          <p className="text-slate-600">Now: {appt.date_label}, {appt.time_label}</p>
        </div>
        <SlotPicker department={appt.department} date={date} time={time} excludeBookingId={appt.booking_id}
          onChange={(d, t) => { setDate(d); setTime(t); }} />
        {error && <p className="text-rose-600 text-sm font-medium">{error}</p>}
        <button disabled={saving} onClick={() => save()} className="w-full py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold disabled:opacity-60">
          {saving ? 'Saving…' : 'Move appointment'}
        </button>
      </div>
    </Modal>
  );
};

// ---------------------------------------------------------------------------
// Block an hour / whole day
// ---------------------------------------------------------------------------
const REASONS = ['Doctor not available', 'Doctor in surgery', 'Leave', 'Holiday'];

export const BlockModal: React.FC<{
  config: DeskConfig;
  date: string;
  dateLabel: string;
  time?: string;      // undefined = whole day
  timeLabel?: string;
  onClose: () => void;
  onDone: (msg: string) => void;
  onReschedule: (a: Appointment) => void;
}> = ({ config, date, dateLabel, time, timeLabel, onClose, onDone, onReschedule }) => {
  const [department, setDepartment] = useState('');
  const [reason, setReason] = useState(REASONS[0]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [affected, setAffected] = useState<Appointment[] | null>(null);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const r = await api.post('/api/desk/blocks', { date, time: time || null, department: department || null, reason });
      if (r.data.affected?.length) setAffected(r.data.affected);
      else onDone('Blocked. Patients cannot book this time now.');
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const what = time ? `${timeLabel}, ${dateLabel}` : `whole day — ${dateLabel}`;

  if (affected) {
    return (
      <Modal title="Blocked — patients already booked" onClose={() => onDone('Blocked.')}>
        <p className="text-sm text-slate-600 mb-3">
          These patients were already booked for this time. Please call them or reschedule.
        </p>
        <div className="space-y-2">
          {affected.map((a) => (
            <div key={a.booking_id} className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 p-3">
              <div className="min-w-0">
                <p className="font-bold truncate">{a.patient_name}{a.age ? `, ${a.age}` : ''}</p>
                <p className="text-sm text-slate-500">{a.time_label} · {a.department_short}</p>
              </div>
              <div className="flex gap-2 shrink-0">
                {a.phone && (
                  <a href={`tel:${a.phone}`} className="p-2 rounded-lg border border-slate-200 text-teal-700" aria-label="Call">
                    <Phone size={18} />
                  </a>
                )}
                <button onClick={() => onReschedule(a)} className="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-semibold">
                  Reschedule
                </button>
              </div>
            </div>
          ))}
        </div>
        <button onClick={() => onDone('Blocked.')} className="mt-4 w-full py-3 rounded-xl border border-slate-300 font-bold">Done</button>
      </Modal>
    );
  }

  return (
    <Modal title={`Block ${time ? 'hour' : 'whole day'}`} onClose={onClose}>
      <div className="space-y-4">
        <p className="text-base font-semibold text-slate-900">{what}</p>
        <div>
          <span className="block text-sm font-semibold text-slate-700 mb-1.5">For</span>
          <div className="flex flex-wrap gap-2">
            <Chip active={department === ''} onClick={() => setDepartment('')}>All services</Chip>
            {config.departments.map((d) => (
              <Chip key={d.key} active={department === d.key} onClick={() => setDepartment(d.key)}>{d.short}</Chip>
            ))}
          </div>
        </div>
        <div>
          <span className="block text-sm font-semibold text-slate-700 mb-1.5">Reason</span>
          <div className="flex flex-wrap gap-2 mb-2">
            {REASONS.map((r) => <Chip key={r} active={reason === r} onClick={() => setReason(r)}>{r}</Chip>)}
          </div>
          <input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (optional)" />
        </div>
        {error && <p className="text-rose-600 text-sm font-medium">{error}</p>}
        <button disabled={saving} onClick={save} className="w-full py-3 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-bold disabled:opacity-60">
          {saving ? 'Blocking…' : `Block ${time ? 'this hour' : 'whole day'}`}
        </button>
      </div>
    </Modal>
  );
};
