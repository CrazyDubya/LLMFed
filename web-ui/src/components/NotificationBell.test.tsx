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
