/// <reference types="node" />
import { existsSync, readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

const at = (path: string) => new URL(`../${path}`, import.meta.url);

/** Width and height from a PNG's header. */
function pngSize(path: string) {
  const bytes = readFileSync(at(path));
  return `${bytes.readUInt32BE(16)}x${bytes.readUInt32BE(20)}`;
}

it('can be installed: full screen, with every icon there at its stated size', () => {
  const manifest = JSON.parse(readFileSync(at('public/manifest.webmanifest'), 'utf8'));
  expect(manifest).toMatchObject({ name: 'LLMFed', display: 'standalone', start_url: '/play' });
  const sizes = manifest.icons.map((i: { src: string; sizes: string }) => {
    expect(pngSize(`public${i.src}`)).toBe(i.sizes);
    return i.sizes;
  });
  expect(sizes).toEqual(expect.arrayContaining(['192x192', '512x512']));
});

it('is linked from the page', () => {
  const html = readFileSync(at('index.html'), 'utf8');
  for (const file of ['manifest.webmanifest', 'apple-touch-icon.png', 'favicon.svg']) {
    expect(html).toContain(`href="/${file}"`);
    expect(existsSync(at(`public/${file}`))).toBe(true);
  }
});
