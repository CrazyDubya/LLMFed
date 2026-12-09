// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type SocialPost, type WorldNewsArticle } from '../../api/client';
import NewsTab from './NewsTab';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderTab(news: WorldNewsArticle[] = []) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter>
      <QueryClientProvider client={client}><NewsTab news={news} worldId="w" /></QueryClientProvider>
    </MemoryRouter>,
  );
}

const review: WorldNewsArticle = {
  id: 'r1', headline: 'What the fans thought of Spring Slam', category: 'fan_review', game_date: '2026-03-08',
  body: 'Casual fans: Loved the main event.\n\nHardcore fans: Wanted more violence.', is_kayfabe: false,
  source: 'The Cheap Seats',
};

it('links a fan review to the show in its first related entity', () => {
  renderTab([{ ...review, related_entities: ['spring-slam', 'federation'] }]);

  expect(screen.getByRole('link', { name: 'View show' }).getAttribute('href')).toBe('/show/spring-slam');
});

it.each([
  { category: 'show_results', related_entities: ['spring-slam'] },
  { category: 'fan_review', related_entities: undefined },
  { category: 'fan_review', related_entities: null },
  { category: 'fan_review', related_entities: [] },
  { category: 'fan_review', related_entities: ['', 'federation'] },
])('omits the show link for $category with references $related_entities', (article) => {
  renderTab([{ ...review, ...article }]);

  expect(within(screen.getByRole('article')).queryByRole('link', { name: 'View show' })).toBeNull();
});

const post = (id: string, extra: Partial<SocialPost> = {}): SocialPost => ({
  id, wrestler_id: 'star', wrestler_name: 'Star', target_wrestler_id: null, target_wrestler_name: null,
  game_date: '2026-03-07', platform: 'twitter', post_type: 'kayfabe', content: `Post ${id}`, is_viral: false,
  fan_reaction: null, is_own: false, engagement: null, ...extra,
});

it('filters articles by type and shows each fan group in a review', async () => {
  const getNews = vi.spyOn(api, 'getNews').mockResolvedValue([review]);
  renderTab();
  fireEvent.click(screen.getByRole('button', { name: 'Fan reviews' }));

  const article = await screen.findByRole('article');
  expect(getNews).toHaveBeenCalledWith('w', { category: 'fan_review', limit: 30 }, expect.anything());
  expect(within(article).getByText('Casual fans:').tagName).toBe('STRONG');
  expect(within(article).getByText('Wanted more violence.', { exact: false })).toBeDefined();
  expect(screen.getByRole('button', { name: 'Fan reviews' }).getAttribute('aria-pressed')).toBe('true');

  fireEvent.click(screen.getByRole('button', { name: 'All' }));
  expect(screen.getByText('No articles yet. Advance time to see what makes the headlines.')).toBeDefined();
});

it('shows the social feed with post types, targets and numbers only on your own posts', async () => {
  const getFeed = vi.spyOn(api, 'getSocialFeed').mockResolvedValue({
    world_id: 'w', page: 1, page_size: 20, total: 2,
    posts: [
      post('p2', { wrestler_name: 'Mine', post_type: 'worked_shoot', target_wrestler_name: 'Foe', is_own: true,
        engagement: { engagement_score: 55, controversy_level: 20, popularity_impact: 3 } }),
      post('p1', { post_type: 'shoot', is_viral: true }),
    ],
  });
  renderTab();
  fireEvent.click(screen.getByRole('tab', { name: 'Social feed' }));

  const mine = await screen.findByRole('article', { name: 'Post by Mine' });
  expect(within(mine).getByText('Worked shoot')).toBeDefined();
  expect(within(mine).getByText('at Foe')).toBeDefined();
  expect(within(mine).getByText('+3')).toBeDefined();
  const theirs = screen.getByRole('article', { name: 'Post by Star' });
  expect(within(theirs).getByText('Shoot')).toBeDefined();
  expect(within(theirs).getByText('Viral')).toBeDefined();
  expect(within(theirs).queryByLabelText('How your post landed')).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: 'Shoot' }));
  await vi.waitFor(() => expect(getFeed).toHaveBeenLastCalledWith(
    'w', { postType: 'shoot', page: 1, pageSize: 20 }, expect.anything(),
  ));
});

it('pages through a long feed', async () => {
  const getFeed = vi.spyOn(api, 'getSocialFeed').mockImplementation(async (_w, query) => ({
    world_id: 'w', page: query?.page ?? 1, page_size: 20, total: 45, posts: [post(`page-${query?.page}`)],
  }));
  renderTab();
  fireEvent.click(screen.getByRole('tab', { name: 'Social feed' }));
  expect(await screen.findByText('Page 1 of 3')).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Older' }));
  expect(await screen.findByText('Post page-2')).toBeDefined();
  expect(getFeed).toHaveBeenLastCalledWith('w', { postType: undefined, page: 2, pageSize: 20 }, expect.anything());
});
