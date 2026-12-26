// @vitest-environment jsdom
import { useState } from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { blankScenario, scenarioFromFile, scenarioToFile } from '../utils/scenarioFile';
import ScenarioWriter from './ScenarioWriter';

afterEach(cleanup);

const own = { ...blankScenario(), title: 'The comeback', kind: 'star' as const, target: 75 };

function Harness({ seen }: { seen: (title: string) => void }) {
  const [value, setValue] = useState(blankScenario());
  return <ScenarioWriter value={value} onChange={next => { seen(next.title); setValue(next); }} />;
}

it('survives a round trip through a file and drops what it does not know', () => {
  expect(scenarioFromFile(scenarioToFile(own))).toEqual(own);
  const extra = JSON.parse(scenarioToFile(own));
  extra.scenario.world_config = { seed: 1 };
  expect(scenarioFromFile(JSON.stringify(extra))).toEqual(own);
});

it('says why a file cannot be played', () => {
  expect(() => scenarioFromFile('hello')).toThrow("isn't a scenario");
  expect(() => scenarioFromFile(JSON.stringify({ title: 'x' }))).toThrow("isn't a scenario");
  expect(() => scenarioFromFile(scenarioToFile({ ...own, target: 500 }))).toThrow("can't be played");
});

it('writes, checks and loads a scenario', async () => {
  const seen = vi.fn();
  render(<Harness seen={seen} />);
  expect((screen.getByRole('button', { name: 'Save as a file' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Mine' } });
  expect((screen.getByRole('button', { name: 'Save as a file' }) as HTMLButtonElement).disabled).toBe(false);
  fireEvent.change(screen.getByLabelText('The goal'), { target: { value: 'star' } });
  expect((screen.getByLabelText('Target (out of 100)') as HTMLInputElement).value).toBe('80');
  const file = new File([scenarioToFile(own)], 'scenario.json');
  file.text = () => Promise.resolve(scenarioToFile(own));
  fireEvent.change(screen.getByLabelText('Load a file'), { target: { files: [file] } });
  await waitFor(() => expect(seen).toHaveBeenLastCalledWith('The comeback'));
});
