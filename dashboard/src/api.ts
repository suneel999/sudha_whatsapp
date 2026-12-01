import axios from 'axios';

export const API_BASE = window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'
  ? 'http://localhost:8000'
  : 'https://chat.sudhahospitalkphb.com';

export const api = axios.create({ baseURL: API_BASE });

export interface Appointment {
  booking_id: string;
  patient_name: string;
  age: string;
  phone: string;
  user_id: string;
  department: string;
  department_short: string;
  service: string;
  date: string;
  date_label: string;
  time: string;
  time_label: string;
  status: 'confirmed' | 'completed' | 'no-show' | 'cancelled';
  source: string;
  created_at: number;
}

export interface Block {
  id: number;
  date: string;
  time: string | null;
  department: string | null;
  reason: string | null;
  created_by: string | null;
}

export interface SlotDef {
  time: string;
  label: string;
  session: string;
}

export interface DaySlot extends SlotDef {
  past: boolean;
  booked: Record<string, number>;
  blocks: Block[];
  appointments: Appointment[];
}

export interface DayView {
  date: string;
  label: string;
  long_label: string;
  closed: boolean;
  day_blocks: Block[];
  slots: DaySlot[];
  other_appointments: Appointment[];
  capacity: Record<string, number>;
  counts: { total: number; waiting: number; done: number; no_show: number; cancelled: number };
}

export interface FreeSlot {
  time: string;
  label: string;
  session: string;
  left: number;
  capacity: number;
  past: boolean;
  blocked: boolean;
  available: boolean;
}

export interface DeskConfig {
  departments: { key: string; short: string }[];
  services: Record<string, string[]>;
  slots: SlotDef[];
  hours: string;
  capacity: Record<string, number>;
}

/** Local YYYY-MM-DD (not UTC). */
export function isoDate(d: Date): string {
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${m}-${day}`;
}

export function addDays(dateStr: string, n: number): string {
  const [y, m, d] = dateStr.split('-').map(Number);
  return isoDate(new Date(y, m - 1, d + n));
}

export function shortDate(dateStr: string): string {
  const [y, m, d] = dateStr.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  const today = isoDate(new Date());
  if (dateStr === today) return 'Today';
  if (dateStr === addDays(today, 1)) return 'Tomorrow';
  return dt.toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short' });
}

export function timeAgo(ts: number | null | undefined): string {
  if (!ts) return '';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' });
}

export function errorText(err: unknown, fallback = 'Something went wrong. Please try again.'): string {
  const data = (err as { response?: { data?: { message?: string; error?: string } } })?.response?.data;
  return data?.message || data?.error || fallback;
}

export const DEPT_COLORS: Record<string, string> = {
  'Out Patient Services': 'bg-teal-100 text-teal-800',
  'Ultrasound Scanning': 'bg-violet-100 text-violet-800',
  'Lab Services': 'bg-amber-100 text-amber-800',
};
