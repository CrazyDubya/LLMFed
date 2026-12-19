import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api, type SocialPost, type SocialPostType, type WorldNewsArticle } from '../../api/client';

type BodyBlock =
  | { kind: 'list'; items: string[] }
  | { kind: 'paragraph'; text: string }
  | { kind: 'voice'; who: string; text: string };

/** "Casual fans: ..." paragraphs in a fan review are shown with the fan type in bold. */
const VOICE_LEAD = /^([A-Z][A-Za-z ]{2,30} fans):\s+(.+)$/;

function splitArticleBody(body: string, category?: string): BodyBlock[] {
  const blocks: BodyBlock[] = [];
  for (const block of body.trim().split(/\r?\n\s*\r?\n/)) {
    if (!block) continue;
    const lines = block.split(/\r?\n/).map(line => line.trim());
    if (lines.every(line => line.startsWith('- '))) {
      const items = lines.map(line => line.slice(2));
      const previous = blocks.at(-1);
      if (previous?.kind === 'list') previous.items.push(...items);
      else blocks.push({ kind: 'list', items });
      continue;
    }
    const text = lines.join(' ');
    const voice = category === 'fan_review' ? VOICE_LEAD.exec(text) : null;
    blocks.push(voice ? { kind: 'voice', who: voice[1], text: voice[2] } : { kind: 'paragraph', text });
  }
  return blocks;
}

const NEWS_FILTERS: { label: string; category: string | null }[] = [
  { label: 'All', category: null },
  { label: 'Results', category: 'show_results' },
  { label: 'Fan reviews', category: 'fan_review' },
  { label: 'Dirt sheet', category: 'dirt_sheet' },
  { label: 'Rumors', category: 'rumors' },
  { label: 'Press', category: 'press' },
  { label: 'Title changes', category: 'title_change' },
  { label: 'Signings', category: 'signing' },
];

const POST_FILTERS: { label: string; type: SocialPostType | null }[] = [
  { label: 'All posts', type: null },
  { label: 'In character', type: 'kayfabe' },
  { label: 'Shoot', type: 'shoot' },
  { label: 'Worked shoot', type: 'worked_shoot' },
  { label: 'Personal', type: 'personal' },
];

const POST_BADGE: Record<SocialPostType, { label: string; style: string }> = {
  kayfabe: { label: 'In character', style: 'bg-amber-900/50 text-amber-300' },
  shoot: { label: 'Shoot', style: 'bg-red-900/50 text-red-300' },
  worked_shoot: { label: 'Worked shoot', style: 'bg-purple-900/50 text-purple-300' },
  personal: { label: 'Personal', style: 'bg-sky-900/50 text-sky-300' },
};

const SOCIAL_PAGE_SIZE = 20;

function chipClass(active: boolean) {
  return `rounded-full border px-3 py-1 text-xs transition ${active
    ? 'border-amber-600 bg-amber-700 text-white'
    : 'border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200'}`;
}

function StatusLine({ text }: { text: string }) {
  return (
    <p role="status" className="rounded-lg border border-gray-800 bg-panel px-4 py-8 text-center text-sm text-gray-400">
      {text}
    </p>
  );
}

export function ArticleCard({ article }: { article: WorldNewsArticle }) {
  const showId = article.category === 'fan_review' ? article.related_entities?.[0] : undefined;
  return (
    <article className="rounded-lg border border-gray-800 bg-panel p-4 sm:px-6">
      <header className="mb-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <span className={`rounded px-2 py-0.5 text-xs font-medium capitalize ${article.is_kayfabe
            ? 'bg-amber-900/50 text-amber-300'
            : 'bg-purple-900/50 text-purple-300'}`}>
            {article.category.replaceAll('_', ' ')}
          </span>
          <time dateTime={article.game_date} className="text-xs tabular-nums text-gray-400">{article.game_date}</time>
        </div>
        <h3 className="text-lg font-semibold leading-snug text-white">{article.headline}</h3>
        <p className="mt-1 text-xs text-gray-400">{article.source}</p>
      </header>
      <div className="max-w-prose space-y-3 text-sm leading-relaxed text-gray-300">
        {splitArticleBody(article.body, article.category).map((block, index) => {
          if (block.kind === 'list') {
            return (
              <ul key={index} className="list-disc space-y-1 pl-5 marker:text-gray-500">
                {block.items.map((item, itemIndex) => <li key={itemIndex}>{item}</li>)}
              </ul>
            );
          }
          if (block.kind === 'voice') {
            return <p key={index}><strong className="font-semibold text-gray-100">{block.who}:</strong> {block.text}</p>;
          }
          return <p key={index}>{block.text}</p>;
        })}
      </div>
      {showId && (
        <Link to={`/show/${showId}`} className="mt-3 inline-block text-sm text-amber-300 underline">
          View show
        </Link>
      )}
    </article>
  );
}

function SocialPostCard({ post }: { post: SocialPost }) {
  const badge = POST_BADGE[post.post_type] ?? { label: post.post_type, style: 'bg-gray-800 text-gray-300' };
  const impact = post.engagement?.popularity_impact ?? 0;
  return (
    <article aria-label={`Post by ${post.wrestler_name ?? 'Unknown'}`}
      className="rounded-lg border border-gray-800 bg-panel p-4">
      <header className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-white">{post.wrestler_name ?? 'Unknown'}</span>
          {post.target_wrestler_name && <span className="text-xs text-gray-400">at {post.target_wrestler_name}</span>}
          <span className={`rounded px-2 py-0.5 text-xs font-medium ${badge.style}`}>{badge.label}</span>
          {post.is_viral && <span className="rounded bg-green-900/50 px-2 py-0.5 text-xs font-medium text-green-300">Viral</span>}
        </div>
        <time dateTime={post.game_date} className="text-xs tabular-nums text-gray-400">{post.game_date}</time>
      </header>
      <p className="text-sm leading-relaxed text-gray-200">{post.content}</p>
      {post.engagement && (
        <dl aria-label="How your post landed" className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-400">
          <div><dt className="inline">Engagement </dt><dd className="inline tabular-nums text-gray-200">{post.engagement.engagement_score}</dd></div>
          <div><dt className="inline">Controversy </dt><dd className="inline tabular-nums text-gray-200">{post.engagement.controversy_level}</dd></div>
          <div><dt className="inline">Popularity </dt><dd className="inline tabular-nums text-gray-200">{impact > 0 ? `+${impact}` : impact}</dd></div>
        </dl>
      )}
    </article>
  );
}

function SocialFeed({ worldId }: { worldId: string }) {
  const [postType, setPostType] = useState<SocialPostType | null>(null);
  const [page, setPage] = useState(1);
  const { data, isError, isPending } = useQuery({
    queryKey: ['social-feed', worldId, postType, page],
    queryFn: ({ signal }) => api.getSocialFeed(
      worldId, { postType: postType ?? undefined, page, pageSize: SOCIAL_PAGE_SIZE }, signal,
    ),
    placeholderData: keepPreviousData,
    retry: false,
  });
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  let body;
  if (isPending) body = <StatusLine text="Loading posts…" />;
  else if (isError) body = <StatusLine text="The social feed is unavailable right now." />;
  else if (data.posts.length === 0) body = <StatusLine text="No posts yet." />;
  else {
    body = (
      <>
        <div className="space-y-3">
          {data.posts.map(post => <SocialPostCard key={post.id} post={post} />)}
        </div>
        {pages > 1 && (
          <nav aria-label="Social feed pages" className="mt-4 flex items-center justify-between text-sm text-gray-400">
            <button type="button" disabled={page <= 1} onClick={() => setPage(p => p - 1)}
              className="rounded border border-gray-700 px-3 py-1 disabled:opacity-40">Newer</button>
            <span>Page {page} of {pages}</span>
            <button type="button" disabled={page >= pages} onClick={() => setPage(p => p + 1)}
              className="rounded border border-gray-700 px-3 py-1 disabled:opacity-40">Older</button>
          </nav>
        )}
      </>
    );
  }

  return (
    <div>
      <div role="group" aria-label="Post type" className="mb-4 flex flex-wrap gap-2">
        {POST_FILTERS.map(filter => (
          <button key={filter.label} type="button" aria-pressed={postType === filter.type}
            className={chipClass(postType === filter.type)}
            onClick={() => { setPostType(filter.type); setPage(1); }}>
            {filter.label}
          </button>
        ))}
      </div>
      {body}
    </div>
  );
}

function FilteredNews({ worldId, category }: { worldId: string; category: string }) {
  const { data, isError, isPending } = useQuery({
    queryKey: ['news', worldId, category],
    queryFn: ({ signal }) => api.getNews(worldId, { category, limit: 30 }, signal),
    retry: false,
  });
  if (isPending) return <StatusLine text="Loading articles…" />;
  if (isError) return <StatusLine text="These articles are unavailable right now." />;
  if (data.length === 0) return <StatusLine text="Nothing in this section yet." />;
  return <div className="space-y-3">{data.map(article => <ArticleCard key={article.id} article={article} />)}</div>;
}

interface NewsTabProps {
  news: WorldNewsArticle[] | 'error' | null;
  /** With a world, the tab also offers article filters and the social feed. */
  worldId?: string | null;
}

export default function NewsTab({ news, worldId }: NewsTabProps) {
  const [view, setView] = useState<'headlines' | 'social'>('headlines');
  const [category, setCategory] = useState<string | null>(null);
  const status = news === null ? 'Loading world news…'
    : news === 'error' ? 'World news is unavailable right now.'
    : news.length === 0 ? 'No articles yet. Advance time to see what makes the headlines.'
    : null;
  const showingAll = view === 'headlines' && category === null;

  let content;
  if (worldId && view === 'social') content = <SocialFeed worldId={worldId} />;
  else if (worldId && category) content = <FilteredNews worldId={worldId} category={category} />;
  else {
    content = (
      <>
        {status && <StatusLine text={status} />}
        <div className="space-y-3">
          {Array.isArray(news) && news.map(article => <ArticleCard key={article.id} article={article} />)}
        </div>
      </>
    );
  }

  return (
    <section aria-labelledby="world-news-heading">
      <header className="mb-4 flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 id="world-news-heading" className="heading-display text-xl font-bold text-white">World News</h2>
          <p className="mt-1 text-sm text-gray-400">Results, reports, and stories from around the wrestling world.</p>
        </div>
        {showingAll && Array.isArray(news) && news.length > 0 && (
          <span className="text-xs text-gray-400">{news.length} {news.length === 1 ? 'article' : 'articles'}</span>
        )}
      </header>

      {worldId && (
        <div className="mb-4 space-y-3">
          <div role="tablist" aria-label="News view" className="flex gap-2">
            {(['headlines', 'social'] as const).map(key => (
              <button key={key} type="button" role="tab" aria-selected={view === key}
                className={`rounded px-3 py-1 text-sm ${view === key ? 'bg-gray-700 text-white' : 'text-gray-400 hover:text-gray-200'}`}
                onClick={() => setView(key)}>
                {key === 'headlines' ? 'Headlines' : 'Social feed'}
              </button>
            ))}
          </div>
          {view === 'headlines' && (
            <div role="group" aria-label="Article type" className="flex flex-wrap gap-2">
              {NEWS_FILTERS.map(filter => (
                <button key={filter.label} type="button" aria-pressed={category === filter.category}
                  className={chipClass(category === filter.category)} onClick={() => setCategory(filter.category)}>
                  {filter.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {content}
    </section>
  );
}
