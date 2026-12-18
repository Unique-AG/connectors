import assert from 'node:assert';
import { describe, it } from 'node:test';
import {
  classifyOpenPull,
  closedBodiesOf,
  closedKeysOf,
  entryKey,
  isPersonCommit,
  markerKeyOf,
  markerOf,
} from './state.mjs';

const entry = (to) => ({
  slug: 'npm-nestjs',
  members: [
    { name: '@nestjs/core', to },
    { name: '@nestjs/common', to },
  ],
});

describe('entryKey', () => {
  it('changes with a target version and not with the order of the members', () => {
    const reversed = { ...entry('11.2.4'), members: [...entry('11.2.4').members].reverse() };
    assert.strictEqual(entryKey(entry('11.2.4')), entryKey(reversed));
    assert.notStrictEqual(entryKey(entry('11.2.4')), entryKey(entry('11.2.5')));
    assert.match(entryKey(entry('11.2.4')), /^npm-nestjs:[0-9a-f]{12}$/);
  });
});

describe('markers', () => {
  it('reads the key back from a pull request body and ignores a body with no marker', () => {
    const key = entryKey(entry('11.2.4'));
    assert.strictEqual(markerKeyOf(`text\n\n${markerOf(key)}\n`), key);
    assert.strictEqual(markerKeyOf('no marker'), null);
    assert.strictEqual(markerKeyOf(null), null);
    assert.deepStrictEqual(closedKeysOf([markerOf(key), 'none', null]), new Set([key]));
  });
});

describe('classifyOpenPull', () => {
  const key = entryKey(entry('11.2.4'));
  const pull = { body: markerOf(key), behindBy: 3, humanCommits: false, labels: [] };

  it('keeps a pull request that is up to date', () => {
    assert.strictEqual(classifyOpenPull({ key, pull: { ...pull, behindBy: 0 } }), 'keep');
  });

  it('rebuilds a pull request that nobody touched', () => {
    assert.strictEqual(classifyOpenPull({ key, pull }), 'rebuild');
  });

  it('only merges main into a pull request that has a commit from a person', () => {
    assert.strictEqual(classifyOpenPull({ key, pull: { ...pull, humanCommits: true } }), 'update');
  });

  for (const label of ['ai-assisted', 'human-required']) {
    it(`rebuilds a pull request that carries the label ${label} and has no other commit`, () => {
      assert.strictEqual(
        classifyOpenPull({ key, pull: { ...pull, labels: ['dependencies', label] } }),
        'rebuild',
      );
    });
  }

  it('rebuilds a pull request on request, even one with a commit from a person', () => {
    const touched = { ...pull, behindBy: 0, humanCommits: true };
    assert.strictEqual(classifyOpenPull({ key, pull: touched, recreate: true }), 'rebuild');
  });

  it('replaces a pull request for other versions, and one with no marker', () => {
    assert.strictEqual(classifyOpenPull({ key: entryKey(entry('11.3.0')), pull }), 'replace');
    assert.strictEqual(classifyOpenPull({ key, pull: { ...pull, body: '' } }), 'replace');
  });
});

describe('isPersonCommit', () => {
  it('counts a commit of the job, or one GitHub made for it, as no person', () => {
    for (const commit of [
      { author: 'github-actions[bot]', committer: 'github-actions[bot]' },
      { author: 'gh-workflow-automations[bot]', committer: 'web-flow' },
      { author: 'github-actions[bot]', committer: 'web-flow' },
    ]) {
      assert.strictEqual(isPersonCommit(commit), false);
    }
  });

  it('counts a commit a person wrote, amended, or that no account matches, as a person', () => {
    for (const commit of [
      { author: 'octocat', committer: 'web-flow' },
      { author: 'gh-workflow-automations[bot]', committer: 'octocat' },
      { author: 'cursoragent', committer: 'cursoragent' },
      { author: null, committer: null },
    ]) {
      assert.strictEqual(isPersonCommit(commit), true);
    }
  });
});

describe('closedBodiesOf', () => {
  const node = (body, ...labels) => ({ body, labels: { nodes: labels.map((name) => ({ name })) } });
  const page = (...nodes) => ({ data: { repository: { pullRequests: { nodes } } } });

  it('joins the bodies of every page and drops the superseded ones', () => {
    const pages = [
      page(node('a', 'dependencies'), node('b', 'dependencies', 'superseded')),
      page(node('c', 'dependencies'), node(null, 'dependencies')),
    ];
    assert.deepStrictEqual(closedBodiesOf(pages), ['a', 'c', null]);
  });

  it('returns nothing for no pages', () => {
    assert.deepStrictEqual(closedBodiesOf([]), []);
  });
});
