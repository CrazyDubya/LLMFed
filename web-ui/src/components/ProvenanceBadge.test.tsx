// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import ProvenanceBadge from './ProvenanceBadge';

afterEach(() => cleanup());

it('renders Written by AI for llm source', () => {
  render(<ProvenanceBadge source="llm" />);
  expect(screen.getByText('Written by AI')).toBeTruthy();
});

it('renders Template for template source', () => {
  render(<ProvenanceBadge source="template" />);
  expect(screen.getByText('Template')).toBeTruthy();
});

it('renders Director Edited for edited and player_edited sources', () => {
  render(<ProvenanceBadge source="player_edited" />);
  expect(screen.getByText('Director Edited')).toBeTruthy();
});

it('falls back to Template when source is null', () => {
  render(<ProvenanceBadge source={null} />);
  expect(screen.getByText('Template')).toBeTruthy();
});
