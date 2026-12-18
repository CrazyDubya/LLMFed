// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type NotificationInbox } from '../api/client';
import NotificationBell from './NotificationBell';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const inbox = (over: Partial<NotificationInbox> = {}): NotificationInbox => ({
  unread: 2,
  items: [
    { id: 'a', kind: 'offer', title: 'A rival made Ace an offer', body: 'Sign them before 2026-05-01.',
      link: '/promoter/talent-offers', world_id: 'w', created_at: null, read: false },
    { id: 'b', kind: 'deal', title: 'Away proposed a loan', body: '', link: null, world_id: 'w',
      created_at: null, read: false },
  ],
  ...over,
});

function renderBell() {
  return render(
    <MemoryRouter initialEntries={['/promoter']}>
      <Routes>
        <Route path="/promoter" element={<NotificationBell />} />
        <Route path="/promoter/talent-offers" element={<p>Talent screen</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

it('shows how many alerts are new and opens one where it points', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  const read = vi.spyOn(api, 'markNotificationsRead').mockResolvedValue({ marked: 1 });
  renderBell();

  fireEvent.click(await screen.findByRole('button', { name: 'Alerts, 2 new' }));
  expect(screen.getByText('Sign them before 2026-05-01.')).toBeDefined();
  fireEvent.click(screen.getByText('A rival made Ace an offer'));
  expect(read).toHaveBeenCalledWith(['a']);
  expect(await screen.findByText('Talent screen')).toBeDefined();
});

it('marks everything read', async () => {
  const get = vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  const read = vi.spyOn(api, 'markNotificationsRead').mockResolvedValue({ marked: 2 });
  renderBell();
  fireEvent.click(await screen.findByRole('button', { name: 'Alerts, 2 new' }));
  get.mockResolvedValue(inbox({ unread: 0, items: [] }));
  fireEvent.click(screen.getByRole('button', { name: 'Mark all read' }));
  expect(read).toHaveBeenCalledWith();
  expect(await screen.findByText('Nothing new.')).toBeDefined();
  expect(screen.getByRole('button', { name: 'Alerts' })).toBeDefined();
});

it('lets you switch a kind of alert off and says when browser alerts are not available', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox({ unread: 0, items: [] }));
  vi.spyOn(api, 'getNotificationPrefs').mockResolvedValue({
    kinds: { offer: true, deal: true },
    descriptions: { offer: 'Rival offers and contract offers', deal: 'Deals proposed by another promoter' },
  });
  vi.spyOn(api, 'getPushKey').mockResolvedValue({ enabled: false, public_key: null, subscriptions: 0 });
  const save = vi.spyOn(api, 'setNotificationPrefs').mockResolvedValue({
    kinds: { offer: false, deal: true },
    descriptions: { offer: 'Rival offers and contract offers', deal: 'Deals proposed by another promoter' },
  });
  renderBell();
  fireEvent.click(await screen.findByRole('button', { name: 'Alerts' }));
  fireEvent.click(screen.getByRole('button', { name: 'Settings' }));

  const offers = await screen.findByLabelText('Rival offers and contract offers');
  fireEvent.click(offers);
  expect(save).toHaveBeenCalledWith({ offer: false });
  await waitFor(() => expect((offers as HTMLInputElement).checked).toBe(false));
  expect(screen.getByText(/Browser alerts aren't available here/)).toBeDefined();
});

it('exposes aria-haspopup, moves focus into Alerts on open, and restores focus to the bell on Escape', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  renderBell();

  const bell = await screen.findByRole('button', { name: 'Alerts, 2 new' });
  expect(bell.getAttribute('aria-haspopup')).toBe('dialog');
  expect(bell.getAttribute('aria-expanded')).toBe('false');

  bell.focus();
  fireEvent.click(bell);
  const dialog = screen.getByRole('dialog', { name: 'Alerts' });
  expect(dialog.hasAttribute('aria-modal')).toBe(false);
  expect(bell.getAttribute('aria-expanded')).toBe('true');
  expect(dialog.contains(document.activeElement)).toBe(true);
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Mark all read' }));

  fireEvent.keyDown(window, { key: 'Escape' });
  expect(screen.queryByRole('dialog', { name: 'Alerts' })).toBeNull();
  expect(document.activeElement).toBe(bell);
});

it('closes on outside click without stealing focus from the clicked control', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox({ unread: 0, items: [] }));
  render(
    <MemoryRouter initialEntries={['/promoter']}>
      <div>
        <NotificationBell />
        <button type="button">Other header control</button>
      </div>
    </MemoryRouter>,
  );

  const bell = await screen.findByRole('button', { name: 'Alerts' });
  const other = screen.getByRole('button', { name: 'Other header control' });

  fireEvent.click(bell);
  expect(screen.getByRole('dialog', { name: 'Alerts' })).toBeTruthy();

  other.focus();
  fireEvent.mouseDown(other);
  expect(screen.queryByRole('dialog', { name: 'Alerts' })).toBeNull();
  expect(document.activeElement).toBe(other);
});

it('navigates on a linked alert without forcing focus back to the bell', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  vi.spyOn(api, 'markNotificationsRead').mockResolvedValue({ marked: 1 });
  render(
    <MemoryRouter initialEntries={['/promoter']}>
      <NotificationBell />
      <Routes>
        <Route path="/promoter" element={<p>Promoter home</p>} />
        <Route path="/promoter/talent-offers" element={<p>Talent screen</p>} />
      </Routes>
    </MemoryRouter>,
  );

  const bell = await screen.findByRole('button', { name: 'Alerts, 2 new' });
  fireEvent.click(bell);
  const alertBtn = screen.getByRole('button', { name: /A rival made Ace an offer/ });
  alertBtn.focus();
  fireEvent.click(alertBtn);

  expect(screen.queryByRole('dialog', { name: 'Alerts' })).toBeNull();
  expect(document.activeElement).not.toBe(bell);
  expect(await screen.findByText('Talent screen')).toBeDefined();
});
