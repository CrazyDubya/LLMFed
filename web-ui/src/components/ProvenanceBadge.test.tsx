// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import ProvenanceBadge from './ProvenanceBadge';

afterEach(() => cleanup());

it('renders Written by AI for llm source or byAi=true', () => {
  const { rerender } = render(<ProvenanceBadge source="llm" />);
  let badge = screen.getByTestId('provenance-badge');
  expect(badge.textContent).toBe('Written by AI');
  expect(badge.getAttribute('data-provenance')).toBe('ai');

  rerender(<ProvenanceBadge byAi />);
  badge = screen.getByTestId('provenance-badge');
  expect(badge.textContent).toBe('Written by AI');
  expect(badge.getAttribute('data-provenance')).toBe('ai');
});

it('renders Template for template source or byAi=false', () => {
  const { rerender } = render(<ProvenanceBadge source="template" />);
  let badge = screen.getByTestId('provenance-badge');
  expect(badge.textContent).toBe('Template');
  expect(badge.getAttribute('data-provenance')).toBe('template');

  rerender(<ProvenanceBadge byAi={false} />);
  badge = screen.getByTestId('provenance-badge');
  expect(badge.textContent).toBe('Template');
  expect(badge.getAttribute('data-provenance')).toBe('template');
});
