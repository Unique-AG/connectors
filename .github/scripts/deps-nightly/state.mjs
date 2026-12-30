import { createHash } from 'node:crypto';

const MARKER = /<!-- deps-nightly:(\S+) -->/;

export function entryKey({ slug, members }) {
  const targets = members
    .map(({ name, to }) => `${name}@${to}`)
    .sort()
    .join('\n');
  return `${slug}:${createHash('sha256').update(targets).digest('hex').slice(0, 12)}`;
}

export const markerOf = (key) => `<!-- deps-nightly:${key} -->`;

export const markerKeyOf = (body) => MARKER.exec(body ?? '')?.[1] ?? null;

export const closedKeysOf = (bodies) => new Set(bodies.map(markerKeyOf).filter(Boolean));

const BOTS = new Set(['github-actions[bot]', 'gh-workflow-automations[bot]']);

// web-flow is GitHub itself: it commits what the API creates and the merges of main.
export const isPersonCommit = ({ author, committer }) =>
  !BOTS.has(author) || !(BOTS.has(committer) || committer === 'web-flow');

export function classifyOpenPull({ key, pull, recreate = false }) {
  if (markerKeyOf(pull.body) !== key) {
    return 'replace';
  }
  if (recreate) {
    return 'rebuild';
  }
  if (pull.behindBy === 0) {
    return 'keep';
  }
  return pull.humanCommits ? 'update' : 'rebuild';
}

export const closedBodiesOf = (pages) =>
  pages
    .flatMap((page) => page.data.repository.pullRequests.nodes)
    .filter(({ labels }) => !labels.nodes.some(({ name }) => name === 'superseded'))
    .map(({ body }) => body);
