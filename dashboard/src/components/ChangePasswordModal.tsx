import React, { useState } from 'react';
import axios from 'axios';
import { Lock, AlertCircle } from 'lucide-react';

interface ChangePasswordModalProps {
  apiBase: string;
  /** Required = shown after login with a weak/default password; cannot be dismissed. */
  required?: boolean;
  onClose: () => void;
  /** Called after a successful change (the server ends all sessions, so log out). */
  onChanged: () => void;
}

const MIN_LENGTH = 8;

const ChangePasswordModal: React.FC<ChangePasswordModalProps> = ({ apiBase, required, onClose, onChanged }) => {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [repeat, setRepeat] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (next.length < MIN_LENGTH) return setError(`New password must be at least ${MIN_LENGTH} characters.`);
    if (next !== repeat) return setError('New passwords do not match.');
    setSaving(true);
    try {
      await axios.post(`${apiBase}/api/auth/change-password`, {
        current_password: current,
        new_password: next,
      });
      // The server ends all sessions now; the login screen shows this notice
      sessionStorage.setItem('crm_notice', 'Password changed. Sign in with your new password.');
      setDone(true);
      setTimeout(onChanged, 2000);
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not change password.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[100] bg-slate-900/50 flex items-center justify-center p-4">
      <form onSubmit={submit} className="bg-white rounded-2xl shadow-xl w-full max-w-md p-6 space-y-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-cyan-50 text-cyan-600 flex items-center justify-center">
            <Lock size={18} />
          </div>
          <div>
            <h2 className="font-bold text-slate-800">Change password</h2>
            {required && (
              <p className="text-sm text-amber-600">Your password is too weak or a default one. Please set a new one to continue.</p>
            )}
          </div>
        </div>

        <input type="password" className="input w-full" placeholder="Current password" autoComplete="current-password"
          value={current} onChange={(e) => setCurrent(e.target.value)} required />
        <input type="password" className="input w-full" placeholder={`New password (min ${MIN_LENGTH} characters)`}
          autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required />
        <input type="password" className="input w-full" placeholder="Repeat new password" autoComplete="new-password"
          value={repeat} onChange={(e) => setRepeat(e.target.value)} required />

        {done && (
          <p className="text-sm text-emerald-600">Password changed. Signing you out — sign in again with your new password.</p>
        )}
        {error && (
          <p className="text-sm text-rose-600 flex items-center gap-2"><AlertCircle size={16} /> {error}</p>
        )}

        <div className="flex justify-end gap-2 pt-2">
          {!required && (
            <button type="button" className="btn" onClick={onClose} disabled={saving}>Cancel</button>
          )}
          <button type="submit" className="btn btn-primary" disabled={saving || done}>
            {saving ? 'Saving…' : 'Change password'}
          </button>
        </div>
      </form>
    </div>
  );
};

export default ChangePasswordModal;
