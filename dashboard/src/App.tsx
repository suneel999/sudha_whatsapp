import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import axios from 'axios';
import { CalendarDays, ClipboardList, KeyRound, LogOut, MessageCircle, Search, Stethoscope, X } from 'lucide-react';
import LoginForm from './components/LoginForm';
import ChangePasswordModal from './components/ChangePasswordModal';
import AppointmentsView from './components/AppointmentsView';
import EnquiriesView from './components/EnquiriesView';
import MessagesView from './components/MessagesView';
import { API_BASE, api, type Appointment, type DeskConfig } from './api';

type Tab = 'appointments' | 'enquiries' | 'messages';

interface User { username: string; full_name?: string; role?: string }

function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem('crm_token'));
  const [user, setUser] = useState<User | null>(() => {
    try { return JSON.parse(localStorage.getItem('crm_user') || 'null'); } catch { return null; }
  });
  const [passwordModal, setPasswordModal] = useState<'closed' | 'optional' | 'required'>(() =>
    localStorage.getItem('crm_pw_change_required') === '1' ? 'required' : 'closed');
  const [tab, setTab] = useState<Tab>('appointments');
  const [config, setConfig] = useState<DeskConfig | null>(null);
  const [summary, setSummary] = useState<{ today_waiting: number; new_enquiries: number }>({ today_waiting: 0, new_enquiries: 0 });
  const [focus, setFocus] = useState<{ date: string; bookingId: string } | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  const logout = useCallback(async () => {
    try { await api.post('/api/auth/logout'); } catch { /* ignore */ }
    setToken(null);
    setUser(null);
    setConfig(null);
    setPasswordModal('closed');
    localStorage.removeItem('crm_token');
    localStorage.removeItem('crm_user');
    localStorage.removeItem('crm_pw_change_required');
  }, []);

  // Attach the token to every request; sign out on 401.
  useEffect(() => {
    const clients = [api, axios];
    const ids = clients.map((c) => [
      c.interceptors.request.use((cfg) => {
        if (token) cfg.headers.Authorization = `Bearer ${token}`;
        return cfg;
      }),
      c.interceptors.response.use((r) => r, (err) => {
        if (err.response?.status === 401 && !String(err.config?.url || '').includes('/auth/login')) logout();
        return Promise.reject(err);
      }),
    ]);
    return () => clients.forEach((c, i) => {
      c.interceptors.request.eject(ids[i][0]);
      c.interceptors.response.eject(ids[i][1]);
    });
  }, [token, logout]);

  // Auto sign-out after 30 min idle (shared front-desk computers).
  const logoutRef = useRef(logout);
  logoutRef.current = logout;
  useEffect(() => {
    if (!token) return;
    let last = Date.now();
    const mark = () => { last = Date.now(); };
    const evs = ['mousemove', 'mousedown', 'keydown', 'touchstart', 'scroll'];
    evs.forEach((e) => window.addEventListener(e, mark, { passive: true }));
    const t = window.setInterval(() => {
      if (Date.now() - last > 30 * 60 * 1000) {
        sessionStorage.setItem('crm_notice', 'You were signed out after 30 minutes of inactivity.');
        logoutRef.current();
      }
    }, 30000);
    return () => { evs.forEach((e) => window.removeEventListener(e, mark)); window.clearInterval(t); };
  }, [token]);

  const loadSummary = useCallback(async () => {
    try { setSummary((await api.get('/api/desk/summary')).data); } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    if (!token) return;
    api.get('/api/desk/config').then((r) => setConfig(r.data)).catch(() => undefined);
    loadSummary();
    const t = window.setInterval(loadSummary, 30000);
    return () => window.clearInterval(t);
  }, [token, loadSummary]);

  const onLoginSuccess = (newToken: string, newUser: User, pwChange?: boolean) => {
    localStorage.setItem('crm_token', newToken);
    localStorage.setItem('crm_user', JSON.stringify(newUser));
    setToken(newToken);
    setUser(newUser);
    if (pwChange) {
      localStorage.setItem('crm_pw_change_required', '1');
      setPasswordModal('required');
    }
  };

  if (!token) return <LoginForm onLoginSuccess={onLoginSuccess} apiBase={API_BASE} />;

  const tabs: { key: Tab; label: string; icon: ReactNode; badge?: number }[] = [
    { key: 'appointments', label: 'Appointments', icon: <CalendarDays size={18} />, badge: summary.today_waiting },
    { key: 'enquiries', label: 'Enquiries', icon: <ClipboardList size={18} />, badge: summary.new_enquiries },
    { key: 'messages', label: 'Messages', icon: <MessageCircle size={18} /> },
  ];

  const initial = (user?.full_name || user?.username || '?').slice(0, 1);
  const titles: Record<Tab, string> = { appointments: 'Appointments', enquiries: 'Enquiries', messages: 'Messages' };

  return (
    <div className="min-h-screen bg-slate-100 md:flex">
      {passwordModal !== 'closed' && (
        <ChangePasswordModal apiBase={API_BASE} required={passwordModal === 'required'}
          onClose={() => setPasswordModal('closed')}
          onChanged={() => { localStorage.removeItem('crm_pw_change_required'); logout(); }} />
      )}

      {/* Sidebar (desktop) */}
      <aside className="hidden md:flex w-56 shrink-0 flex-col bg-[#0b3b3c] text-white sticky top-0 h-screen print:hidden">
        <div className="px-5 py-5 border-b border-white/10">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-white/15 flex items-center justify-center"><Stethoscope size={20} /></div>
            <div>
              <p className="font-extrabold leading-tight">Sudha Hospital</p>
              <p className="text-xs text-teal-100/70 leading-tight">Front desk</p>
            </div>
          </div>
        </div>
        <nav className="flex-1 px-3 py-4 space-y-1">
          {tabs.map((t) => (
            <button key={t.key} onClick={() => setTab(t.key)}
              className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-semibold transition-colors ${
                tab === t.key ? 'bg-white text-[#0b3b3c]' : 'text-teal-50/80 hover:bg-white/10 hover:text-white'}`}>
              {t.icon}<span className="flex-1 text-left">{t.label}</span>
              {!!t.badge && <span className="min-w-5 h-5 px-1.5 rounded-full bg-rose-500 text-white text-xs leading-5 text-center">{t.badge}</span>}
            </button>
          ))}
        </nav>
        <div className="px-3 py-4 border-t border-white/10 space-y-1">
          <div className="flex items-center gap-3 px-3 pb-2">
            <span className="w-8 h-8 rounded-full bg-white/15 flex items-center justify-center text-sm font-bold uppercase">{initial}</span>
            <span className="text-sm font-semibold truncate">{user?.full_name || user?.username}</span>
          </div>
          <button onClick={() => setPasswordModal('optional')}
            className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-teal-50/80 hover:bg-white/10"><KeyRound size={16} /> Change password</button>
          <button onClick={logout}
            className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-teal-50/80 hover:bg-white/10"><LogOut size={16} /> Sign out</button>
        </div>
      </aside>

      {/* Top bar (phone) */}
      <header className="md:hidden bg-[#0b3b3c] text-white sticky top-0 z-40 print:hidden">
        <div className="px-4 py-3 flex items-center justify-between">
          <p className="font-extrabold">Sudha Hospital</p>
          <div className="relative">
            <button onClick={() => setMenuOpen((v) => !v)} aria-label="Account"
              className="w-8 h-8 rounded-full bg-white/15 font-bold uppercase">{initial}</button>
            {menuOpen && (
              <div className="absolute right-0 mt-2 w-52 rounded-xl bg-white text-slate-800 shadow-lg py-1 z-50">
                <button onClick={() => { setMenuOpen(false); setPasswordModal('optional'); }}
                  className="w-full flex items-center gap-2 px-4 py-2.5 text-sm hover:bg-slate-50"><KeyRound size={16} /> Change password</button>
                <button onClick={() => { setMenuOpen(false); logout(); }}
                  className="w-full flex items-center gap-2 px-4 py-2.5 text-sm text-rose-700 hover:bg-rose-50"><LogOut size={16} /> Sign out</button>
              </div>
            )}
          </div>
        </div>
        <nav className="flex px-2">
          {tabs.map((t) => (
            <button key={t.key} onClick={() => setTab(t.key)}
              className={`flex-1 flex items-center justify-center gap-1.5 py-2.5 text-sm font-semibold border-b-2 ${
                tab === t.key ? 'border-white text-white' : 'border-transparent text-teal-100/70'}`}>
              {t.label}
              {!!t.badge && <span className="min-w-5 h-5 px-1 rounded-full bg-rose-500 text-xs leading-5">{t.badge}</span>}
            </button>
          ))}
        </nav>
      </header>

      <div className="flex-1 min-w-0">
        <div className="bg-white border-b border-slate-200 px-4 md:px-8 py-3 flex items-center gap-4 print:hidden">
          <h1 className="hidden md:block text-lg font-bold text-slate-900 shrink-0">{titles[tab]}</h1>
          <PatientSearch onPick={(a) => { setTab('appointments'); setFocus({ date: a.date, bookingId: a.booking_id }); }} />
        </div>
        <main className="px-4 md:px-8 py-5 max-w-6xl">
          {tab === 'appointments' && (config
            ? <AppointmentsView config={config} focus={focus} onChanged={loadSummary} />
            : <p className="text-slate-400">Loading…</p>)}
          {tab === 'enquiries' && <EnquiriesView onChanged={loadSummary} />}
          {tab === 'messages' && <MessagesView />}
        </main>
      </div>
    </div>
  );
}

function PatientSearch({ onPick }: { onPick: (a: Appointment) => void }) {
  const [q, setQ] = useState('');
  const [results, setResults] = useState<Appointment[] | null>(null);

  useEffect(() => {
    if (q.trim().length < 2) { setResults(null); return; }
    const t = window.setTimeout(async () => {
      try { setResults((await api.get('/api/desk/search', { params: { q: q.trim() } })).data.results); }
      catch { setResults([]); }
    }, 300);
    return () => window.clearTimeout(t);
  }, [q]);

  return (
    <div className="relative flex-1 min-w-0 max-w-xl">
      <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find patient — name, phone or booking ID"
        className="w-full pl-9 pr-9 py-2.5 rounded-xl border border-slate-200 bg-slate-50 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600 focus:bg-white" />
      {q && (
        <button onClick={() => setQ('')} className="absolute right-2 top-1/2 -translate-y-1/2 p-1 text-slate-400" aria-label="Clear">
          <X size={16} />
        </button>
      )}
      {results && (
        <div className="absolute left-0 right-0 mt-2 rounded-xl bg-white border border-slate-200 shadow-lg max-h-96 overflow-y-auto z-50">
          {results.length === 0 && <p className="p-4 text-sm text-slate-500">No appointments found.</p>}
          {results.map((a) => (
            <button key={a.booking_id} onClick={() => { onPick(a); setQ(''); }}
              className="w-full text-left px-4 py-2.5 border-b border-slate-50 hover:bg-slate-50">
              <div className="flex justify-between gap-2">
                <span className="font-semibold truncate">{a.patient_name}{a.age ? `, ${a.age}` : ''}</span>
                <span className="text-xs text-slate-500 shrink-0">{a.date_label} · {a.time_label}</span>
              </div>
              <p className="text-xs text-slate-500">
                {a.department_short}{a.service ? ` · ${a.service}` : ''} · {a.phone}
                {a.status !== 'confirmed' && ` · ${a.status === 'completed' ? 'Done' : a.status === 'no-show' ? 'Not came' : 'Cancelled'}`}
              </p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default App;
