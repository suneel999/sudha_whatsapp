import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Bot, Search, Send } from 'lucide-react';
import { api, errorText, timeAgo } from '../api';
import { inputCls } from './ui';

interface Patient {
  id: number;
  external_id: string;
  platform: string;
  name: string | null;
  phone: string | null;
  last_touch: number;
  automation_paused?: number | boolean;
}

interface Message {
  id: number;
  direction: 'inbound' | 'outbound';
  message: string;
  timestamp: number;
}

interface ReplyWindow { open: boolean; closes_at: number | null }

const label = (p: Patient) => p.name && !/^(unknown|anonymous|patient)$/i.test(p.name) ? p.name : (p.phone || p.external_id);

const MessagesView: React.FC = () => {
  const [search, setSearch] = useState('');
  const [patients, setPatients] = useState<Patient[]>([]);
  const [current, setCurrent] = useState<Patient | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [win, setWin] = useState<ReplyWindow | null>(null);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const loadList = useCallback(async () => {
    try {
      const r = await api.get('/api/patients', { params: { search, limit: 60, platform: 'whatsapp' } });
      setPatients(r.data);
    } catch { /* keep old list */ }
  }, [search]);

  const loadChat = useCallback(async (p: Patient) => {
    try {
      const r = await api.get(`/api/patients/${p.id}/timeline`);
      setMessages([...(r.data.interactions || [])].reverse());
      setWin(r.data.reply_window || null);
    } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    const t = window.setTimeout(loadList, 250);
    return () => window.clearTimeout(t);
  }, [loadList]);

  useEffect(() => {
    const t = window.setInterval(() => { loadList(); if (current) loadChat(current); }, 15000);
    return () => window.clearInterval(t);
  }, [loadList, loadChat, current]);

  useEffect(() => { endRef.current?.scrollIntoView(); }, [messages.length, current?.id]);

  const open = (p: Patient) => { setCurrent(p); setMessages([]); setError(null); setText(''); loadChat(p); };

  const send = async () => {
    if (!current || !text.trim()) return;
    setSending(true);
    setError(null);
    try {
      await api.post('/api/send-message', { patient_id: current.id, message: text.trim() });
      setText('');
      await loadChat(current);
    } catch (err) {
      const data = (err as { response?: { data?: { reply_window?: ReplyWindow } } })?.response?.data;
      if (data?.reply_window) setWin(data.reply_window);
      setError(errorText(err, 'Message could not be sent.'));
    } finally {
      setSending(false);
    }
  };

  const paused = !!current && (current.automation_paused === true || current.automation_paused === 1);
  const toggleBot = async () => {
    if (!current) return;
    try {
      await api.put(`/api/patients/${current.id}/automation`, { paused: !paused });
      const upd = { ...current, automation_paused: paused ? 0 : 1 };
      setCurrent(upd);
      setPatients((ps) => ps.map((p) => (p.id === upd.id ? upd : p)));
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <div className="rounded-2xl bg-white border border-slate-200 overflow-hidden flex h-[calc(100vh-150px)] min-h-[480px]">
      {/* List */}
      <div className={`${current ? 'hidden md:flex' : 'flex'} flex-col w-full md:w-80 border-r border-slate-100`}>
        <div className="p-3 border-b border-slate-100">
          <div className="relative">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name or phone"
              className={`${inputCls} pl-9 py-2`} />
          </div>
        </div>
        <div className="flex-1 overflow-y-auto">
          {patients.map((p) => (
            <button key={p.id} onClick={() => open(p)}
              className={`w-full text-left px-4 py-3 border-b border-slate-50 hover:bg-slate-50 ${current?.id === p.id ? 'bg-teal-50' : ''}`}>
              <div className="flex justify-between gap-2">
                <span className="font-semibold text-slate-900 truncate">{label(p)}</span>
                <span className="text-xs text-slate-400 shrink-0">{timeAgo(p.last_touch)}</span>
              </div>
              {p.phone && p.name && <p className="text-xs text-slate-500">{p.phone}</p>}
            </button>
          ))}
          {patients.length === 0 && <p className="p-6 text-center text-slate-400 text-sm">No chats.</p>}
        </div>
      </div>

      {/* Chat */}
      <div className={`${current ? 'flex' : 'hidden md:flex'} flex-col flex-1 min-w-0`}>
        {!current ? (
          <div className="flex-1 flex items-center justify-center text-slate-400">Choose a chat</div>
        ) : (
          <>
            <div className="flex items-center gap-3 px-4 py-3 border-b border-slate-100">
              <button className="md:hidden p-1 -ml-1" onClick={() => setCurrent(null)} aria-label="Back"><ArrowLeft size={20} /></button>
              <div className="flex-1 min-w-0">
                <p className="font-bold truncate">{label(current)}</p>
                <p className="text-xs text-slate-500">{current.phone || current.external_id}</p>
              </div>
              <button onClick={toggleBot}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold border ${
                  paused ? 'bg-amber-50 border-amber-200 text-amber-800' : 'bg-white border-slate-200 text-slate-600'}`}
                title={paused ? 'Bot is off for this patient — staff replies only' : 'Bot replies automatically'}>
                <Bot size={14} /> Bot {paused ? 'off' : 'on'}
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-4 space-y-2 bg-slate-50">
              {messages.map((m) => (
                <div key={m.id} className={`flex ${m.direction === 'outbound' ? 'justify-end' : 'justify-start'}`}>
                  <div className={`max-w-[80%] rounded-2xl px-3.5 py-2 text-sm whitespace-pre-wrap ${
                    m.direction === 'outbound' ? 'bg-teal-700 text-white' : 'bg-white border border-slate-200 text-slate-800'}`}>
                    {m.message}
                    <p className={`text-[11px] mt-1 ${m.direction === 'outbound' ? 'text-teal-100' : 'text-slate-400'}`}>
                      {new Date(m.timestamp * 1000).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: 'numeric', minute: '2-digit' })}
                    </p>
                  </div>
                </div>
              ))}
              <div ref={endRef} />
            </div>
            <div className="p-3 border-t border-slate-100">
              {win && !win.open ? (
                <p className="text-sm text-amber-800 bg-amber-50 rounded-xl p-3">
                  WhatsApp allows replies only within 24 hours of the patient's last message. Please call the patient instead.
                </p>
              ) : (
                <div className="flex gap-2">
                  <textarea value={text} onChange={(e) => setText(e.target.value)} rows={1} placeholder="Type a reply…"
                    onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }}
                    className={`${inputCls} resize-none`} />
                  <button onClick={send} disabled={sending || !text.trim()}
                    className="px-4 rounded-xl bg-teal-700 text-white disabled:opacity-50" aria-label="Send"><Send size={18} /></button>
                </div>
              )}
              {error && <p className="text-rose-600 text-sm mt-2">{error}</p>}
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default MessagesView;
