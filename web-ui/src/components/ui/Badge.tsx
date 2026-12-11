import type { ReactNode } from 'react';
import { cx } from './cx';

export type BadgeTone = 'neutral' | 'muted' | 'accent' | 'blue' | 'red' | 'green' | 'purple' | 'cyan';

const TONES: Record<BadgeTone, string> = {
  neutral: 'bg-gray-800 text-gray-300',
  muted: 'bg-gray-700 text-gray-400',
  accent: 'bg-amber-900/50 text-amber-300',
  blue: 'bg-blue-900/50 text-blue-300',
  red: 'bg-red-900/50 text-red-300',
  green: 'bg-green-900/50 text-green-300',
  purple: 'bg-purple-900/50 text-purple-300',
  cyan: 'bg-cyan-900/50 text-cyan-300',
};

export function Badge({ tone = 'neutral', className, children }: { tone?: BadgeTone; className?: string; children: ReactNode }) {
  return <span className={cx('px-2 py-0.5 rounded text-xs', TONES[tone], className)}>{children}</span>;
}

export function AlignmentBadge({ alignment }: { alignment: string }) {
  const tone: BadgeTone = alignment === 'face' ? 'blue' : alignment === 'heel' ? 'red' : 'neutral';
  return <Badge tone={tone}>{alignment}</Badge>;
}

const ROLE_TONES: Record<string, BadgeTone> = {
  leader: 'accent',
  enforcer: 'red',
  mouthpiece: 'purple',
  lieutenant: 'cyan',
  member: 'neutral',
  recruit: 'muted',
  protagonist: 'blue',
  antagonist: 'red',
  ally: 'green',
  manager: 'purple',
};

export function RoleBadge({ role }: { role: string }) {
  return <Badge tone={ROLE_TONES[role] ?? 'neutral'}>{role}</Badge>;
}

export function HeatBar({ value, label }: { value: number; label?: string }) {
  const color = value >= 70 ? 'bg-red-500' : value >= 40 ? 'bg-amber-500' : 'bg-gray-500';
  return (
    <div className="flex items-center gap-2">
      <div
        className="w-20 bg-gray-800 rounded-full h-2"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
        aria-label={label ?? `Heat ${value}`}
      >
        <div className={`${color} h-2 rounded-full`} style={{ width: `${value}%` }} />
      </div>
      <span className="text-xs text-gray-400">{label || value}</span>
    </div>
  );
}
