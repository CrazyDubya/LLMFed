// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import AngleGroup from './AngleGroup';

afterEach(cleanup);

const roster = ['Ada', 'Bea', 'Cal', 'Dov'].map(name => ({ id: name.toLowerCase(), name }));

it('adds and takes out people on each side, never the same person twice', () => {
  const change = vi.fn();
  render(<AngleGroup roster={roster} lead="ada" target="dov" value={{ partners: ['bea'], against: [] }} full={false} onChange={change} />);
  const other = screen.getByLabelText('On the other side') as HTMLSelectElement;
  expect([...other.options].map(o => o.text)).toEqual(['Add someone...', 'Cal']);
  fireEvent.change(other, { target: { value: 'cal' } });
  expect(change).toHaveBeenLastCalledWith({ partners: ['bea'], against: ['cal'] });
  fireEvent.click(screen.getByRole('button', { name: 'Take out Bea' }));
  expect(change).toHaveBeenLastCalledWith({ partners: [], against: [] });
});

it('has no other side without a target and stops at six', () => {
  render(<AngleGroup roster={roster} lead="ada" target="" value={{ partners: [], against: [] }} full onChange={vi.fn()} />);
  expect(screen.queryByLabelText('On the other side')).toBeNull();
  expect((screen.getByLabelText('With them') as HTMLSelectElement).disabled).toBe(true);
});
