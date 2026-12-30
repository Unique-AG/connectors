import assert from 'node:assert';
import { describe, it } from 'node:test';
import {
  changedPackages,
  cooldownBlocksUv,
  findDowngrades,
  findMissing,
  findUnplanned,
  findYoung,
  hasUvCooldown,
  movedPnpmImporters,
  normalizeName,
  parsePnpmPackages,
  parseRequirements,
  parseUvDryRun,
  parseUvPackages,
  pinEdit,
  pinnedVersion,
  restoreUvLockHeader,
  transitiveUpdates,
  uvCooldownFlags,
  uvFolderUpdates,
  youngVersionOf,
} from './locks.mjs';

const pnpmLock = (zod, nypm) => `lockfileVersion: '9.0'

importers:

  .:
    dependencies:
      zod:
        version: ${zod}

  packages/utils:
    dependencies:
      zod:
        version: 4.6.5

packages:

  '@babel/types@7.29.8':
    resolution: {integrity: sha512-aaa}

  nypm@${nypm}:
    resolution: {integrity: sha512-bbb}

  zod@${zod}:
    resolution: {integrity: sha512-ccc}

snapshots:

  zod@${zod}: {}
`;

const uvLock = (httpx2) => `version = 1
revision = 5

[[package]]
name = "httpx2"
version = "${httpx2}"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "backstop-mcp"
version = "0.1.1"
source = { virtual = "." }
`;

describe('parsePnpmPackages', () => {
  it('reads scoped and plain package keys from the packages section only', () => {
    const packages = parsePnpmPackages(pnpmLock('4.6.5', '0.6.10'));
    assert.deepStrictEqual(
      [...packages],
      [
        ['@babel/types', ['7.29.8']],
        ['nypm', ['0.6.10']],
        ['zod', ['4.6.5']],
      ],
    );
  });
});

describe('parseUvPackages', () => {
  it('reads registry packages and skips local ones', () => {
    assert.deepStrictEqual([...parseUvPackages(uvLock('2.14.0'))], [['httpx2', ['2.14.0']]]);
  });

  it('normalizes the package names', () => {
    const lock = `[[package]]
name = "Typing_Extensions"
version = "4.15.0"
source = { registry = "https://pypi.org/simple" }
`;
    assert.deepStrictEqual([...parseUvPackages(lock)], [['typing-extensions', ['4.15.0']]]);
  });
});

describe('changedPackages', () => {
  it('lists the versions that left and arrived for each name', () => {
    const before = parsePnpmPackages(pnpmLock('4.6.5', '0.6.10'));
    const after = parsePnpmPackages(pnpmLock('4.6.7', '0.6.10'));
    assert.deepStrictEqual(changedPackages(before, after), [
      { name: 'zod', from: ['4.6.5'], to: ['4.6.7'] },
    ]);
  });

  it('lists a package that is new or gone', () => {
    const changes = changedPackages(new Map([['old', ['1.0.0']]]), new Map([['new', ['2.0.0']]]));
    assert.deepStrictEqual(changes, [
      { name: 'new', from: [], to: ['2.0.0'] },
      { name: 'old', from: ['1.0.0'], to: [] },
    ]);
  });
});

describe('findDowngrades', () => {
  it('names the packages whose newest version went down', () => {
    const before = new Map([
      ['a', ['2.0.0']],
      ['b', ['1.0.0', '2.0.0']],
      ['c', ['1.0.0']],
    ]);
    const after = new Map([
      ['a', ['1.9.0']],
      ['b', ['2.0.0']],
      ['c', ['1.0.1']],
    ]);
    assert.deepStrictEqual(findDowngrades(before, after), ['a']);
  });
});

describe('movedPnpmImporters', () => {
  it('lists the importers whose block changed', () => {
    const moved = movedPnpmImporters(pnpmLock('4.6.5', '0.6.10'), pnpmLock('4.6.7', '0.6.10'));
    assert.deepStrictEqual(moved, ['.']);
  });

  it('lists nothing when only the packages section changed', () => {
    assert.deepStrictEqual(
      movedPnpmImporters(pnpmLock('4.6.5', '0.6.10'), pnpmLock('4.6.5', '0.6.11')),
      [],
    );
  });
});

describe('parseRequirements', () => {
  it('reads names, extras and specifiers from quoted strings', () => {
    const text = `dependencies = [
    "uvicorn[standard]==0.54.0",
    "fastmcp>=4.1,<5",
    "Typing_Extensions==4.0; python_version > '3.9'",
]
[tool.uv.sources]
mcp-configs = { path = "../mcp-configs" }
`;
    assert.deepStrictEqual(parseRequirements(text), [
      { name: 'uvicorn', spec: '==0.54.0' },
      { name: 'fastmcp', spec: '>=4.1,<5' },
      { name: 'typing-extensions', spec: '==4.0' },
    ]);
  });
});

describe('pinnedVersion', () => {
  it('returns the version of an exact pin only', () => {
    assert.strictEqual(pinnedVersion('==1.2.3'), '1.2.3');
    assert.strictEqual(pinnedVersion('>=1.2.3'), undefined);
  });
});

describe('pinEdit', () => {
  it('changes the pin of one package and keeps extras and markers', () => {
    const text = `    "uvicorn[standard]==0.54.0",
    "uvicorn-extra==0.54.0",
    "Typing_Extensions==4.0; python_version > '3.9'",
`;
    assert.strictEqual(
      pinEdit(pinEdit(text, 'uvicorn', '0.55.0'), 'typing-extensions', '4.1'),
      `    "uvicorn[standard]==0.55.0",
    "uvicorn-extra==0.54.0",
    "Typing_Extensions==4.1; python_version > '3.9'",
`,
    );
  });

  it('leaves a range untouched', () => {
    const text = '    "fastmcp>=4.1,<5",\n';
    assert.strictEqual(pinEdit(text, 'fastmcp', '5.0.0'), text);
  });
});

describe('restoreUvLockHeader', () => {
  it('removes the exclude-newer options and keeps the old revision', () => {
    const before = 'version = 1\nrevision = 5\nrequires-python = ">=3.14"\n';
    const after = `version = 1
revision = 3
requires-python = ">=3.14"

[options]
exclude-newer = "0001-01-01T00:00:00Z" # This has no effect.
exclude-newer-span = "P3D"

[[package]]
name = "a"
`;
    assert.strictEqual(
      restoreUvLockHeader(after, before),
      'version = 1\nrevision = 5\nrequires-python = ">=3.14"\n\n[[package]]\nname = "a"\n',
    );
  });

  it('removes the table of package exemptions', () => {
    const after = `version = 1

[options]
exclude-newer = "0001-01-01T00:00:00Z" # This has no effect.
exclude-newer-span = "P3D"

[options.exclude-newer-package]
idna = "2026-12-14T09:00:00Z"
redis = "2026-12-14T14:36:39Z"

[[package]]
name = "a"
`;
    assert.strictEqual(
      restoreUvLockHeader(after, 'version = 1\n'),
      'version = 1\n\n[[package]]\nname = "a"\n',
    );
  });
});

const now = Date.parse('2026-12-17T02:00:00Z');
const uvPackage = (name, version, ...times) => `
[[package]]
name = "${name}"
version = "${version}"
source = { registry = "https://pypi.org/simple" }
wheels = [
${times.map((time) => `    { url = "https://files/${name}.whl", upload-time = "${time}" },`).join('\n')}
]
`;

describe('findYoung', () => {
  const young = (before, after) => findYoung({ before, after, cooldownDays: 3, now });
  const held = uvPackage('redis', '8.2.1', '2026-12-16T00:00:00Z');

  it('names a version younger than the cooldown that is new in the lock', () => {
    assert.deepStrictEqual(young(held, uvPackage('redis', '8.2.2', '2026-12-15T00:00:00Z')), [
      'redis 8.2.2',
    ]);
  });

  it('accepts a young version that the lock already held', () => {
    assert.deepStrictEqual(young(held, held), []);
  });

  it('accepts a new version that is old enough', () => {
    assert.deepStrictEqual(young(held, uvPackage('redis', '8.3.0', '2026-12-13T00:00:00Z')), []);
  });

  it('accepts a local package, which has no upload time', () => {
    const local = '\n[[package]]\nname = "mcp-auth"\nsource = { editable = "../mcp-auth" }\n';
    assert.deepStrictEqual(young('', local), []);
  });
});

describe('uvCooldownFlags', () => {
  const flags = (lock, pyproject = '[project]\n') =>
    uvCooldownFlags({ pyproject, lock, cooldownDays: 3, now });

  it('passes only the cooldown when every locked version is old enough', () => {
    assert.deepStrictEqual(flags(uvPackage('idna', '3.1', '2026-12-01T00:00:00Z')), [
      '--exclude-newer',
      '3 days',
    ]);
  });

  it('keeps a locked version younger than the cooldown available, and nothing newer', () => {
    const lock =
      uvPackage('idna', '3.1', '2026-12-01T00:00:00Z') +
      uvPackage('redis', '8.2.1', '2026-12-14T14:36:36.881Z', '2026-12-14T14:36:38.114Z');
    assert.deepStrictEqual(flags(lock), [
      '--exclude-newer',
      '3 days',
      '--exclude-newer-package',
      'redis=2026-12-14T14:36:39.114Z',
    ]);
  });

  it('uses the last upload of a package that the lock holds in two versions', () => {
    const lock =
      uvPackage('redis', '8.2.1', '2026-12-15T00:00:00Z') +
      uvPackage('redis', '7.9.9', '2026-12-14T12:00:00Z');
    assert.deepStrictEqual(flags(lock).slice(2), [
      '--exclude-newer-package',
      'redis=2026-12-15T00:00:01.000Z',
    ]);
  });

  it('passes nothing when the project sets its own cooldown', () => {
    const lock = uvPackage('redis', '8.2.1', '2026-12-15T00:00:00Z');
    assert.deepStrictEqual(flags(lock, '[tool.uv]\nexclude-newer = "3 days"\n'), []);
  });
});

describe('parseUvDryRun', () => {
  it('groups the update lines by project', () => {
    const output = `
== packages/a: uv lock --upgrade --dry-run
Resolved 3 packages in 1ms
Update tomlkit v0.15.1 -> v0.15.2

== services/b: uv lock --upgrade --dry-run
Resolved 3 packages in 1ms
`;
    assert.deepStrictEqual(
      [...parseUvDryRun(output)],
      [
        ['packages/a', [{ name: 'tomlkit', from: '0.15.1', to: '0.15.2' }]],
        ['services/b', []],
      ],
    );
  });
});

describe('hasUvCooldown', () => {
  it('finds an exclude-newer setting in any project', () => {
    assert.strictEqual(hasUvCooldown('[tool.uv]\nexclude-newer = "3 days"\n'), true);
    assert.strictEqual(hasUvCooldown('[tool.uv]\npackage = false\n'), false);
  });
});

describe('normalizeName', () => {
  it('lowercases and joins separators with a dash', () => {
    assert.strictEqual(normalizeName('Typing_Extensions.Core'), 'typing-extensions-core');
  });
});

describe('findUnplanned', () => {
  const before = new Map([
    ['qs', ['6.17.0']],
    ['confbox', ['0.3.1']],
  ]);
  const members = [{ name: 'qs', to: '6.17.1' }];

  it('accepts a lock where only the member moved to its target', () => {
    const after = new Map([
      ['qs', ['6.17.1']],
      ['confbox', ['0.3.1']],
    ]);
    assert.deepStrictEqual(findUnplanned(before, after, members), []);
  });

  it('reports a package that moved and is not a member', () => {
    const after = new Map([
      ['qs', ['6.17.1']],
      ['confbox', ['0.3.2']],
    ]);
    assert.deepStrictEqual(findUnplanned(before, after, members), [
      'confbox changed but is not in the entry',
    ]);
  });

  it('accepts a new package and a new version next to the old one', () => {
    const held = new Map([
      ['tar-fs', ['3.1.3']],
      ['tar-stream', ['3.1.7']],
    ]);
    const after = new Map([
      ['tar-fs', ['3.1.4']],
      ['tar-stream', ['3.1.7', '3.3.0']],
      ['bare-buffer', ['3.7.4']],
    ]);
    assert.deepStrictEqual(findUnplanned(held, after, [{ name: 'tar-fs', to: '3.1.4' }]), []);
  });

  it('reports a package that the lock lost', () => {
    const after = new Map([['qs', ['6.17.1']]]);
    assert.deepStrictEqual(findUnplanned(before, after, members), [
      'confbox changed but is not in the entry',
    ]);
  });

  it('reports a member that is not at its target', () => {
    assert.deepStrictEqual(findUnplanned(before, before, members), ['qs is not at 6.17.1']);
  });

  it('checks every target version of a member with several versions', () => {
    const several = [{ name: 'parser', to: '7.1.1, 8.0.1' }];
    const held = new Map([['parser', ['7.1.0', '8.0.0']]]);
    const after = new Map([['parser', ['7.1.1', '8.0.0']]]);
    assert.deepStrictEqual(findUnplanned(held, after, several), ['parser is not at 8.0.1']);
  });
});

describe('findMissing', () => {
  it('lists the names that a lock lost', () => {
    const lock = new Map([['ruff', ['0.17.2']]]);
    assert.deepStrictEqual(findMissing(lock, ['ruff', 'httpx']), ['httpx']);
  });
});

const YOUNG_OUTPUT =
  'ERR_PNPM_NO_MATURE_MATCHING_VERSION  Version 7.1.2 (released 44 hours ago) of @azure/msal-node does not meet the minimumReleaseAge constraint\n';

describe('youngVersionOf', () => {
  it('returns the package name of a minimumReleaseAge failure', () => {
    assert.strictEqual(youngVersionOf(YOUNG_OUTPUT), '@azure/msal-node');
  });

  it('returns null for another pnpm error', () => {
    assert.strictEqual(
      youngVersionOf('ERR_PNPM_FETCH_404  GET https://registry/zod: Not Found'),
      null,
    );
  });
});

describe('transitiveUpdates', () => {
  const lockOf = (version) => pnpmLock(version, '0.2.1');

  it('lists the lock changes when the update succeeded', () => {
    const { lockChanges, needsPerson } = transitiveUpdates({
      result: { status: 0, stdout: '', stderr: '' },
      before: lockOf('4.6.5'),
      after: lockOf('4.6.7'),
      cooldownDays: 3,
    });
    assert.deepStrictEqual(lockChanges, [{ name: 'zod', from: ['4.6.5'], to: ['4.6.7'] }]);
    assert.deepStrictEqual(needsPerson, []);
  });

  it('drops the lock changes and asks for a person when only young versions match', () => {
    const { lockChanges, needsPerson } = transitiveUpdates({
      result: { status: 1, stdout: '', stderr: YOUNG_OUTPUT },
      before: lockOf('4.6.5'),
      after: lockOf('4.6.5'),
      cooldownDays: 3,
    });
    assert.deepStrictEqual(lockChanges, []);
    assert.strictEqual(needsPerson.length, 1);
    assert.strictEqual(needsPerson[0].ecosystem, 'npm');
    assert.strictEqual(needsPerson[0].name, '@azure/msal-node');
    assert.match(needsPerson[0].reason, /younger than 3 days/);
  });

  it('throws with the output on any other failure', () => {
    assert.throws(
      () =>
        transitiveUpdates({
          result: { status: 1, stdout: '', stderr: 'ERR_PNPM_OTHER boom' },
          before: '',
          after: '',
          cooldownDays: 3,
        }),
      /ERR_PNPM_OTHER boom/,
    );
  });
});

const UV_COOLDOWN_OUTPUT = `Using CPython 3.14.6
Resolving despite existing lockfile due to addition of global exclude newer 2026-10-26T15:08:36.036331Z
  × No solution found when resolving dependencies for split (markers:
  │ python_full_version >= '3.15'):
  ╰─▶ Because there is no version of ruff==0.17.3 and mcp-architecture:dev
      depends on ruff==0.17.3, we can conclude that mcp-architecture:dev's
      requirements are unsatisfiable.

hint: \`ruff\` was filtered by \`exclude-newer\` to only include packages uploaded before 2026-10-26T15:08:36.262887Z.
`;

describe('cooldownBlocksUv', () => {
  it('matches a failed resolution that the cooldown causes', () => {
    assert.strictEqual(cooldownBlocksUv(UV_COOLDOWN_OUTPUT), true);
  });

  it('does not match another uv error', () => {
    assert.strictEqual(cooldownBlocksUv('error: Failed to parse pyproject.toml'), false);
    assert.strictEqual(
      cooldownBlocksUv('× No solution found when resolving dependencies: conflict'),
      false,
    );
  });
});

describe('uvFolderUpdates', () => {
  const folder = 'packages/mcp-architecture';

  it('lists the updates of a successful dry run', () => {
    const { updates, needsPerson } = uvFolderUpdates({
      result: { status: 0, stdout: '', stderr: 'Update ruff v0.17.2 -> v0.17.3\n' },
      folder,
      cooldownDays: 3,
    });
    assert.deepStrictEqual(updates, [{ name: 'ruff', from: '0.17.2', to: '0.17.3' }]);
    assert.deepStrictEqual(needsPerson, []);
  });

  it('drops the updates and asks for a person when the cooldown blocks the lock', () => {
    const { updates, needsPerson } = uvFolderUpdates({
      result: { status: 1, stdout: '', stderr: UV_COOLDOWN_OUTPUT },
      folder,
      cooldownDays: 3,
    });
    assert.deepStrictEqual(updates, []);
    assert.deepStrictEqual(needsPerson, [
      {
        ecosystem: 'uv',
        name: folder,
        reason:
          'uv finds no solution with the cooldown of 3 days. The job skips the updates of this project until the pins are old enough.',
      },
    ]);
  });

  it('throws with the output on any other failure', () => {
    assert.throws(
      () =>
        uvFolderUpdates({
          result: { status: 2, stdout: '', stderr: 'error: boom' },
          folder,
          cooldownDays: 3,
        }),
      /packages\/mcp-architecture:\n.*error: boom/s,
    );
  });
});
