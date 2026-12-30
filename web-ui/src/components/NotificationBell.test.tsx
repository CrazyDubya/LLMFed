// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type NotificationInbox } from '../api/client';
import { AuthProvider } from '../context/AuthContext';
import { GameProvider, useGame } from '../context/GameContext';
import NotificationBell from './NotificationBell';

afterEach(() => {
  cleanup();
  localStorage.clear();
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

function TalentScreen() {
  const { worldId, federationId } = useGame();
  return <><p>Talent screen</p><p>{worldId} / {federationId}</p></>;
}

function renderBell(worldId = 'w') {
  localStorage.setItem('worldId', worldId);
  localStorage.setItem('playerId', 'original-player');
  localStorage.setItem('playerType', 'promoter');
  localStorage.setItem('federationId', 'original-fed');
  return render(
    <AuthProvider>
      <GameProvider>
        <MemoryRouter initialEntries={['/promoter']}>
          <Routes>
            <Route path="/promoter" element={<NotificationBell />} />
            <Route path="/promoter/talent-offers" element={<TalentScreen />} />
          </Routes>
        </MemoryRouter>
      </GameProvider>
    </AuthProvider>,
  );
}

it('shows how many alerts are new and opens one where it points', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  const read = vi.spyOn(api, 'markNotificationsRead').mockResolvedValue({ marked: 1 });
  const getPlayer = vi.spyOn(api, 'getMyPlayer');
  renderBell();

  fireEvent.click(await screen.findByRole('button', { name: 'Alerts, 2 new' }));
  expect(screen.getByText('Sign them before 2026-05-01.')).toBeDefined();
  fireEvent.click(screen.getByText('A rival made Ace an offer'));
  expect(read).toHaveBeenCalledWith(['a']);
  expect(await screen.findByText('Talent screen')).toBeDefined();
  expect(screen.getByText('w / original-fed')).toBeDefined();
  expect(getPlayer).not.toHaveBeenCalled();
});

it('opens a cross-world alert in the world and federation it came from', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  vi.spyOn(api, 'markNotificationsRead').mockResolvedValue({ marked: 1 });
  const getPlayer = vi.spyOn(api, 'getMyPlayer').mockResolvedValue({
    id: 'alert-player', player_type: 'promoter', federation_id: 'alert-fed',
  });
  renderBell('original-world');

  fireEvent.click(await screen.findByRole('button', { name: 'Alerts, 2 new' }));
  fireEvent.click(screen.getByText('A rival made Ace an offer'));

  expect(await screen.findByText('Talent screen')).toBeDefined();
  expect(screen.getByText('w / alert-fed')).toBeDefined();
  expect(getPlayer).toHaveBeenCalledWith('w');
});

it('does not open a cross-world alert in the current world if the lookup fails', async () => {
  vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  vi.spyOn(api, 'markNotificationsRead').mockResolvedValue({ marked: 1 });
  vi.spyOn(api, 'getMyPlayer').mockRejectedValue(new Error('No player found in this world'));
  renderBell('original-world');

  fireEvent.click(await screen.findByRole('button', { name: 'Alerts, 2 new' }));
  fireEvent.click(screen.getByText('A rival made Ace an offer'));

  expect(await screen.findByText('Could not open the world for this alert.')).toBeDefined();
  expect(screen.queryByText('Talent screen')).toBeNull();
  expect(localStorage.getItem('worldId')).toBe('original-world');
});

it('marks an alert without a destination read without switching worlds', async () => {
  const get = vi.spyOn(api, 'getNotifications').mockResolvedValue(inbox());
  const read = vi.spyOn(api, 'markNotificationsRead').mockResolvedValue({ marked: 1 });
  const getPlayer = vi.spyOn(api, 'getMyPlayer');
  renderBell('original-world');

  fireEvent.click(await screen.findByRole('button', { name: 'Alerts, 2 new' }));
  fireEvent.click(screen.getByText('Away proposed a loan'));

  expect(read).toHaveBeenCalledWith(['b']);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(getPlayer).not.toHaveBeenCalled();
  expect(localStorage.getItem('worldId')).toBe('original-world');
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
