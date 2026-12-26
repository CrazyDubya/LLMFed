// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import FormStrip from './FormStrip';

afterEach(cleanup);

it('shows the letters newest first with the average, and reads them out in words', () => {
  render(<FormStrip entry={{ results: ['W', 'L', 'D'], average: 3.25 }} />);
  const strip = screen.getByTestId('form-strip');
  expect(strip.textContent).toBe('WLD3.3★');
  expect(strip.getAttribute('aria-label')).toBe('Last 3: won, lost, drew, average 3.25 stars');
});

it('shows nothing for a wrestler with no matches', () => {
  const { container } = render(<FormStrip entry={{ results: [], average: null }} />);
  expect(container.textContent).toBe('');
});
