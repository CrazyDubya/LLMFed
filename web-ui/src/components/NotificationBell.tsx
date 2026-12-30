import { useDialogFocus } from "./ui";
import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { api, type NotificationInbox, type NotificationItem, type NotificationPrefs, type PushStatus } from '../api/client';
import { useRealtimeOptional } from '../context/RealtimeContext';
import { useGame } from '../context/GameContext';

function urlBase64ToBytes(key: string): Uint8Array {
  const padded = (key + '='.repeat((4 - (key.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(padded);
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

function pushSupported(): boolean {
  return typeof window !== 'undefined' && 'serviceWorker' in navigator && 'PushManager' in window
    && typeof Notification !== 'undefined';
}

async function currentSubscription(): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.getRegistration('/sw.js');
  return registration ? registration.pushManager.getSubscription() : null;
}

function relativeTime(iso: string | null): string | null {
  if (!iso) return null;
  const parsed = Date.parse(iso.endsWith('Z') || /[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(parsed)) return null;
  const seconds = Math.max(0, Math.floor((Date.now() - parsed) / 1000));
  if (seconds < 60) return 'Just now';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

/** The bell in the header: alerts from your worlds, what you get alerted about, and browser alerts. */
export default function NotificationBell() {
  const navigate = useNavigate();
  const { worldId, setGame } = useGame();
  const realtime = useRealtimeOptional();
  const [localInbox, setLocalInbox] = useState<NotificationInbox>({ unread: 0, items: [] });
  const [open, setOpen] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [prefs, setPrefs] = useState<NotificationPrefs | null>(null);
  const [push, setPush] = useState<PushStatus | null>(null);
  const [browserOn, setBrowserOn] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const bellRef = useRef<HTMLButtonElement>(null);

  const closePopover = useCallback(() => setOpen(false), []);
  const { dialogRef, dialogProps, suppressNextFocusRestore } = useDialogFocus({
    open,
    onClose: closePopover,
    modal: false,
    returnFocusRef: bellRef,
    closeOnOutsideClick: true,
    outsideClickContainerRef: panelRef,
  });

  const inbox = realtime ? realtime.inbox : localInbox;
  const hasRealtime = realtime !== null;
  const refreshNotifications = realtime?.refreshNotifications;
  const registerAlertConsumer = realtime?.registerAlertConsumer;

  const load = useCallback(() => {
    if (refreshNotifications) {
      void refreshNotifications();
      return;
    }
    api.getNotifications().then(setLocalInbox).catch(() => undefined);
  }, [refreshNotifications]);

  // Inside RealtimeProvider, registering as an alert consumer activates /ws/user and its
  // initial snapshot fetch with zero polling. Standalone renders fall back to a one-shot fetch.
  useEffect(() => {
    if (registerAlertConsumer) {
      return registerAlertConsumer();
    }
    if (hasRealtime) return;
    load();
  }, [hasRealtime, registerAlertConsumer, load]);

  const openSettings = async () => {
    setShowSettings((value) => !value);
    if (prefs) return;
    try {
      const [loadedPrefs, status] = await Promise.all([api.getNotificationPrefs(), api.getPushKey()]);
      setPrefs(loadedPrefs);
      setPush(status);
      if (status.enabled && pushSupported()) setBrowserOn(Boolean(await currentSubscription()));
    } catch {
      setMessage('Could not load alert settings.');
    }
  };

  const toggleKind = async (kind: string, on: boolean) => {
    try {
      setPrefs(await api.setNotificationPrefs({ [kind]: on }));
    } catch {
      setMessage('Could not save that setting.');
    }
  };

  const toggleBrowser = async (on: boolean) => {
    setMessage(null);
    try {
      if (!on) {
        const sub = await currentSubscription();
        if (sub) {
          await api.removePushSubscription(sub.endpoint);
          await sub.unsubscribe();
        }
        setBrowserOn(false);
        return;
      }
      if (!push?.public_key) return;
      const permission = await Notification.requestPermission();
      if (permission !== 'granted') {
        setMessage('Your browser is blocking alerts from this site. You can allow them in its site settings.');
        return;
      }
      const registration = await navigator.serviceWorker.register('/sw.js');
      const sub = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToBytes(push.public_key) as BufferSource,
      });
      const json = sub.toJSON();
      setPush(await api.addPushSubscription({
        endpoint: sub.endpoint, p256dh: json.keys?.p256dh ?? '', auth: json.keys?.auth ?? '',
      }));
      setBrowserOn(true);
    } catch {
      setMessage('Could not turn browser alerts on in this browser.');
    }
  };

  const openItem = async ({ id, link, world_id: targetWorldId }: NotificationItem) => {
    if (link?.startsWith("/")) suppressNextFocusRestore();
    setOpen(false);
    setMessage(null);
    try {
      await api.markNotificationsRead([id]);
    } catch {
      // The alert still opens.
    }
    if (realtime) {
      const nextItems = inbox.items.map((item) => (item.id === id ? { ...item, read: true } : item));
      realtime.setInbox({
        unread: nextItems.filter((item) => !item.read).length,
        items: nextItems,
      });
    } else {
      load();
    }
    if (!link?.startsWith('/')) return;
    if (targetWorldId && targetWorldId !== worldId) {
      try {
        const player = await api.getMyPlayer(targetWorldId);
        setGame(targetWorldId, player);
      } catch {
        setMessage('Could not open the world for this alert.');
        setOpen(true);
        return;
      }
    }
    navigate(link);
  };

  const markAll = async () => {
    await api.markNotificationsRead().catch(() => undefined);
    if (realtime) {
      realtime.setInbox({
        unread: 0,
        items: inbox.items.map((item) => ({ ...item, read: true })),
      });
    } else {
      load();
    }
  };

  const label = inbox.unread > 0 ? `Alerts, ${inbox.unread} new` : 'Alerts';

  return (
    <div className="relative" ref={panelRef}>
      <button
        ref={bellRef}
        type="button"
        aria-label={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className={`relative p-2 border transition-colors ${open
          ? 'border-amber-600 bg-gray-900 text-amber-300'
          : 'border-transparent text-gray-400 hover:text-gray-200'}`}
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
          <path d="M13.7 21a2 2 0 0 1-3.4 0" />
        </svg>
        {inbox.unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 min-w-[1.1rem] bg-amber-600 px-1 text-center text-[10px] font-bold leading-[1.1rem] text-white">
            {inbox.unread > 9 ? '9+' : inbox.unread}
          </span>
        )}
      </button>
      {open && (
        <div ref={dialogRef} {...dialogProps} aria-label="Alerts" className="absolute right-0 z-50 mt-2 w-80 max-w-[90vw] rounded border border-gray-700 bg-panel shadow-lg">
          <div className="flex items-center justify-between border-b border-gray-800 px-3 py-2">
            <span className="text-sm font-semibold text-gray-200">Alerts</span>
            <div className="flex gap-3 text-xs">
              {inbox.unread > 0 && <button type="button" onClick={markAll} className="text-amber-400 hover:underline">Mark all read</button>}
              <button type="button" onClick={openSettings} className="text-gray-400 hover:text-gray-200">Settings</button>
            </div>
          </div>
          {showSettings && (
            <div className="space-y-2 border-b border-gray-800 px-3 py-2 text-sm">
              {prefs && Object.entries(prefs.descriptions).map(([kind, description]) => (
                <label key={kind} className="flex items-center gap-2 text-gray-300">
                  <input type="checkbox" checked={prefs.kinds[kind] ?? true} onChange={(e) => toggleKind(kind, e.target.checked)} />
                  {description}
                </label>
              ))}
              {push && (push.enabled && pushSupported() ? (
                <label className="flex items-center gap-2 text-gray-300">
                  <input type="checkbox" checked={browserOn} onChange={(e) => toggleBrowser(e.target.checked)} />
                  Browser alerts when this tab is closed
                </label>
              ) : (
                <p className="text-xs text-gray-500">Browser alerts aren't available here. New alerts still show in this list.</p>
              ))}
            </div>
          )}
          {message && <p role="status" className="px-3 py-2 text-xs text-amber-300">{message}</p>}
          <ul className="max-h-96 divide-y divide-gray-800 overflow-y-auto bg-inset">
            {inbox.items.length === 0 && <li className="px-3 py-4 text-sm text-gray-500">Nothing new.</li>}
            {inbox.items.map((item) => {
              const ago = relativeTime(item.created_at);
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className={`flex w-full items-start gap-2.5 px-3 py-2.5 text-left hover:bg-panel ${item.read ? 'text-gray-500' : 'text-gray-200'}`}
                  >
                    <span
                      aria-hidden="true"
                      className={`mt-1.5 h-2 w-2 shrink-0 ${item.read ? 'bg-gray-700' : 'bg-amber-600'}`}
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-medium">{item.title}</span>
                      {item.body && <span className="block text-xs text-gray-400">{item.body}</span>}
                      {ago && <span className="mt-0.5 block text-[11px] text-gray-500">{ago}</span>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
