// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { Boundary } from './Boundary';

beforeEach(() => { vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

let broken = true;
function Shaky() {
  if (broken) throw new Error('bad data');
  return <p>All fine</p>;
}

it('contains one broken panel and lets you retry it', () => {
  broken = true;
  render(<div><Boundary name="the rankings"><Shaky /></Boundary><p>Neighbour</p></div>);
  expect(screen.getByRole('alert').textContent).toContain('Something went wrong showing the rankings.');
  expect(screen.getByText('Neighbour')).toBeDefined();
  expect(screen.queryByRole('link')).toBeNull();

  broken = false;
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(screen.getByText('All fine')).toBeDefined();
});

it('gives a whole screen a way back', () => {
  broken = true;
  render(<Boundary name="this screen" screen><Shaky /></Boundary>);
  expect(screen.getByRole('link', { name: 'Back to your game' }).getAttribute('href')).toBe('/play');
});

it("doesn't start a panel that has to wait", () => {
  const started = vi.fn(() => <p>All fine</p>);
  const Panel = () => started();
  const { rerender } = render(<Boundary name="the news" wait><Panel /></Boundary>);
  expect(screen.getByText('Loading the news')).toBeDefined();
  expect(started).not.toHaveBeenCalled();
  rerender(<Boundary name="the news" wait={false}><Panel /></Boundary>);
  expect(screen.getByText('All fine')).toBeDefined();
});
