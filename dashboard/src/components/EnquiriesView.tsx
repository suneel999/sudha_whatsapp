import React, { useCallback, useEffect, useState } from 'react';
import { Phone } from 'lucide-react';
import { api, errorText, timeAgo } from '../api';
import { Chip, Toast } from './ui';

interface Enquiry {
  enquiry_id: string;
  patient_name: string | null;
  phone: string | null;
  user_id: string;
  enquiry_type: string | null;
  notes: string | null;
  status: string;
  source?: string;
  created_at: number;
}

const TABS = [
  { key: 'open', label: 'New' },
  { key: 'called', label: 'Called' },
  { key: 'closed', label: 'Closed' },
];

const phoneOf = (e: Enquiry) => {
  const d = String(e.phone || e.user_id || '').replace(/\D/g, '');
  return d.length >= 10 ? d.slice(-10) : d;
};

const EnquiriesView: React.FC<{ onChanged: () => void }> = ({ onChanged }) => {
  const [tab, setTab] = useState('open');
  const [items, setItems] = useState<Enquiry[] | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api.get('/api/enquiries', { params: { limit: 300 } });
      setItems(r.data);
    } catch {
      setItems([]);
    }
  }, []);

  useEffect(() => { load(); const t = window.setInterval(load, 30000); return () => window.clearInterval(t); }, [load]);

  const setStatus = async (e: Enquiry, status: string) => {
    try {
      await api.put(`/api/enquiries/${e.enquiry_id}/status`, { status });
      await load();
      onChanged();
    } catch (err) {
      setToast(errorText(err));
      window.setTimeout(() => setToast(null), 4000);
    }
  };

  const norm = (s: string) => (s === 'new' ? 'open' : s || 'open');
  const shown = (items || []).filter((e) => norm(e.status) === tab);
  const count = (k: string) => (items || []).filter((e) => norm(e.status) === k).length;

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-extrabold text-slate-900">Call-back list</h2>
        <p className="text-sm text-slate-500">Admission / surgery enquiries from WhatsApp and contact requests from the website. Call them back.</p>
      </div>
      <div className="flex gap-2">
        {TABS.map((t) => <Chip key={t.key} active={tab === t.key} onClick={() => setTab(t.key)} count={count(t.key)}>{t.label}</Chip>)}
      </div>
      {!items && <p className="text-slate-400">Loading…</p>}
      {items && shown.length === 0 && (
        <div className="rounded-2xl bg-white border border-slate-200 p-8 text-center text-slate-500">Nothing here.</div>
      )}
      <div className="space-y-3">
        {shown.map((e) => {
          const phone = phoneOf(e);
          return (
            <div key={e.enquiry_id} className="rounded-xl bg-white border border-slate-200 p-4 flex flex-col sm:flex-row sm:items-center gap-3">
              <div className="flex-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-bold text-slate-900">{e.patient_name || 'Patient'}</span>
                  <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded ${e.source === 'website' ? 'bg-indigo-100 text-indigo-800' : 'bg-green-100 text-green-800'}`}>{e.source === 'website' ? 'Website' : 'WhatsApp'}</span>
                  <span className="text-xs text-slate-400">{timeAgo(e.created_at)}</span>
                </div>
                <p className="text-sm text-slate-700">{e.enquiry_type || 'Admission enquiry'}</p>
                {e.notes && e.notes !== e.enquiry_type && <p className="text-sm text-slate-500">{e.notes}</p>}
                {phone && (
                  <a href={`tel:${phone}`} className="inline-flex items-center gap-1 text-sm text-teal-700 font-semibold mt-1 hover:underline">
                    <Phone size={13} /> {phone}
                  </a>
                )}
              </div>
              <div className="flex gap-2 shrink-0">
                {norm(e.status) === 'open' && (
                  <button onClick={() => setStatus(e, 'called')} className="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-semibold">Mark called</button>
                )}
                {norm(e.status) !== 'closed' && (
                  <button onClick={() => setStatus(e, 'closed')} className="px-3 py-2 rounded-lg border border-slate-200 text-sm font-semibold">Close</button>
                )}
                {norm(e.status) !== 'open' && (
                  <button onClick={() => setStatus(e, 'open')} className="px-3 py-2 rounded-lg border border-slate-200 text-sm font-semibold text-slate-500">Move to New</button>
                )}
              </div>
            </div>
          );
        })}
      </div>
      <Toast text={toast} tone="error" />
    </div>
  );
};

export default EnquiriesView;
