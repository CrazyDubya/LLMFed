// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { type ContentPack, packFromFile, packSummary, STARTER } from '../utils/contentPack';
import ContentPackPicker from './ContentPackPicker';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const pick = (text: string) => {
  const file = new File([text], 'pack.json');
  Object.defineProperty(file, 'text', { value: () => Promise.resolve(text) });
  fireEvent.change(screen.getByLabelText('Load a content pack'), { target: { files: [file] } });
};

function Page({ seen }: { seen: (p: ContentPack | null) => void }) {
  const [pack, setPack] = useState<ContentPack | null>(null);
  return <ContentPackPicker value={pack} onChange={p => { setPack(p); seen(p); }} />;
}

it('reads its own starter and drops what it does not know', () => {
  const pack = packFromFile(STARTER.replace('"title"', '"danger": 1, "title"'));
  expect(pack.title).toBe('Fog Coast');
  expect(pack).not.toHaveProperty('danger');
  expect(packSummary(pack)).toBe('30 names, 6 towns, 3 buildings, 3 networks, 3 sponsors and 3 celebrities');
});

it('loads one, says what is in it and takes it out', async () => {
  const seen = vi.fn();
  render(<Page seen={seen} />);
  pick('nonsense');
  expect((await screen.findByRole('alert')).textContent).toBe("That file isn't a content pack.");
  pick(STARTER);
  expect(await screen.findByText(/Using Fog Coast: 30 names/)).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Take it out' }));
  await waitFor(() => expect(seen).toHaveBeenLastCalledWith(null));
});
