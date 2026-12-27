// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import * as poster from '../utils/poster';
import MomentCards from './MomentCards';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('draws a card for each moment and saves the one you pick', async () => {
  const save = vi.spyOn(poster, 'savePicture').mockResolvedValue();
  render(<MomentCards show="Fall Brawl" federation="PWW" date="2027-10-02" moments={[
    { key: 't', kind: 'title', badge: 'New champion', headline: 'Bolt', line: 'World Title', stars: null },
    { key: 'c', kind: 'classic', badge: 'Five-star match', headline: 'Alexandra Montgomery vs Bolt', line: 'Bolt won', stars: 5 }]} />);
  expect(screen.getByRole('img', { name: 'New champion: Bolt, World Title' })).toBeDefined();
  expect(screen.getByRole('img', { name: /Five-star match/ }).textContent).toContain('★★★★★ 5.0');
  fireEvent.click(screen.getByRole('button', { name: 'Save the Bolt card' }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(expect.anything(), 'bolt-2027-10-02.png'));
});
