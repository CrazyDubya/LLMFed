// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import EventPoster from './EventPoster';
import Face from './Face';

const who = { name: 'Vic Storm', seed: 4711, gender: 'male', height_cm: 185, weight_kg: 100, alignment: 'heel', age: 28 };
const poster = { headline: 'Night One', federation: 'WAR', date: '2026-03-02', venue: null, main_event: ['Vic Storm', 'Danny Voss'], main_event_title: null, undercard: [], result: null };

afterEach(cleanup);

describe('Face', () => {
  it('is a picture with a name', () => {
    render(<Face who={who} size={64} />);
    expect(screen.getByRole('img', { name: 'Portrait of Vic Storm' }).getAttribute('width')).toBe('64');
  });

  it('puts the main event on the poster and makes room for them', () => {
    const { container, rerender } = render(<EventPoster poster={poster} />);
    expect(container.querySelector('svg')?.getAttribute('viewBox')).toBe('0 0 600 850');
    expect(screen.queryByTestId('poster-faces')).toBeNull();
    rerender(<EventPoster poster={{ ...poster, main_event_faces: [who, { ...who, name: 'Danny Voss', seed: 9 }] }} />);
    expect(container.querySelector('svg')?.getAttribute('viewBox')).toBe('0 0 600 990');
    expect(screen.getByTestId('poster-faces').children).toHaveLength(2);
  });
});
