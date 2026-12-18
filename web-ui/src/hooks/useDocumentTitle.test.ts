// @vitest-environment jsdom
import { cleanup, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { APP_TITLE, formatDocumentTitle, useDocumentTitle } from './useDocumentTitle';

afterEach(() => {
  cleanup();
  document.title = APP_TITLE;
});

describe('formatDocumentTitle', () => {
  it('returns the app title when no segments are provided', () => {
    expect(formatDocumentTitle([])).toBe('LLMFed');
  });

  it('joins non-empty segments with " - " and appends LLMFed', () => {
    expect(formatDocumentTitle(['Roster', 'Apex Pro Wrestling'])).toBe(
      'Roster - Apex Pro Wrestling - LLMFed',
    );
  });

  it('omits empty, whitespace-only, null, and undefined segments', () => {
    expect(formatDocumentTitle([undefined, '', '   ', null, 'Show'])).toBe('Show - LLMFed');
    expect(formatDocumentTitle(['Card Builder', undefined, null, ''])).toBe('Card Builder - LLMFed');
    expect(formatDocumentTitle([null, undefined, ''])).toBe('LLMFed');
  });

  it('trims surrounding whitespace and avoids duplicating LLMFed', () => {
    expect(formatDocumentTitle(['  Shows Hub  ', 'LLMFed'])).toBe('Shows Hub - LLMFed');
  });
});

describe('useDocumentTitle', () => {
  it('sets document.title on mount and updates when segments change', () => {
    const { rerender } = renderHook(
      ({ name }: { name?: string }) => useDocumentTitle(name, 'Show'),
      { initialProps: { name: undefined as string | undefined } },
    );
    expect(document.title).toBe('Show - LLMFed');

    rerender({ name: 'Summer Clash' });
    expect(document.title).toBe('Summer Clash - Show - LLMFed');
  });

  it('restores LLMFed on unmount when no other hook has overridden document.title', () => {
    const { unmount } = renderHook(() => useDocumentTitle('Your Worlds'));
    expect(document.title).toBe('Your Worlds - LLMFed');

    unmount();
    expect(document.title).toBe('LLMFed');
  });

  it('does not overwrite document.title on unmount when another hook already updated it', () => {
    const first = renderHook(() => useDocumentTitle('Checking session'));
    expect(document.title).toBe('Checking session - LLMFed');

    const second = renderHook(() => useDocumentTitle('Your Worlds'));
    expect(document.title).toBe('Your Worlds - LLMFed');

    first.unmount();
    expect(document.title).toBe('Your Worlds - LLMFed');

    second.unmount();
    expect(document.title).toBe('LLMFed');
  });
});
