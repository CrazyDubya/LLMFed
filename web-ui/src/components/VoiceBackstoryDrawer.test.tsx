// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type WrestlerPersona } from '../api/client';
import VoiceBackstoryDrawer from './VoiceBackstoryDrawer';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const persona: WrestlerPersona = {
  wrestler_id: 'w-1',
  name: 'Jackson Vane',
  voice_style: {
    vocabulary: 'street',
    cadence: 'rapid_fire',
    promo_tempo: 'aggressive',
    speech_patterns: ['yelling'],
    catchphrases: ['No mercy in the main event'],
  },
  backstory: {
    wrestling_motivation: 'legacy',
    pre_wrestling_career: 'Dockyard bouncer',
    origin_story: 'Came up in the waterfront gyms.',
    family_situation: 'single',
  },
  options: {
    vocabularies: ['simple', 'elaborate', 'street', 'academic', 'minimal'],
    cadences: ['rapid_fire', 'slow_burn', 'staccato', 'conversational'],
    promo_tempos: ['aggressive', 'methodical', 'erratic', 'cool'],
    speech_patterns: ['yelling', 'third_person', 'whispering', 'monotone'],
  },
};

it('loads voice and backstory fields and saves updates via PUT', async () => {
  vi.spyOn(api, 'getWrestlerPersona').mockResolvedValue(persona);
  const put = vi.spyOn(api, 'updateWrestlerPersona').mockResolvedValue({
    ...persona,
    voice_style: { ...persona.voice_style, vocabulary: 'academic' },
    backstory: { ...persona.backstory, pre_wrestling_career: 'History professor' },
  });
  const onClose = vi.fn();
  const onSaved = vi.fn();

  render(<VoiceBackstoryDrawer wrestlerId="w-1" wrestlerName="Jackson Vane" open onClose={onClose} onSaved={onSaved} />);

  const vocab = await screen.findByLabelText('Vocabulary') as HTMLSelectElement;
  expect(vocab.value).toBe('street');

  fireEvent.change(vocab, { target: { value: 'academic' } });
  fireEvent.change(screen.getByLabelText('Pre-wrestling career'), { target: { value: 'History professor' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

  await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put).toHaveBeenCalledWith('w-1', expect.objectContaining({
    voice_style: expect.objectContaining({ vocabulary: 'academic' }),
    backstory: expect.objectContaining({ pre_wrestling_career: 'History professor' }),
  }));
  expect(onSaved).toHaveBeenCalledTimes(1);
  expect(onClose).toHaveBeenCalledTimes(1);
});
