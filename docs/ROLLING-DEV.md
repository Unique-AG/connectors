# Rolling dev builds

Rolling dev builds ship `main` to QA without a release. Each service has one branch, `dev/<service>/main`. ArgoCD in QA follows this branch. A new build moves the branch, and QA follows it. You do not change a pin.

The workflow builds only `main`. It does not build a branch, a tag, or a pull request. Merge to `main` first.

## Why

A dev build makes four things. Each one has a different job.

| Part | Job | Why it exists |
|---|---|---|
| The workflow `[Release] Dev Build` | Builds and signs an image when you start it | Images exist only for the commits that you want in QA. A merge to `main` builds no image. |
| The branch `dev/<service>/main` | Gives ArgoCD one ref that always holds the latest dev build | QA follows each build without a PR in the monorepo overlay. The workflow also reads the count `n` from the branch. |
| The stamp commit on the branch | Sets the dev version in `Chart.yaml` and the image tag in `values.yaml` | The chart on `main` names the image of the last release. Without the stamp, ArgoCD deploys the release image. |
| The tag `dev-<service>@<release>-dev.<n>` | Marks the commit of `main` that the build used | Terraform needs a commit that never goes away. Each build replaces the branch, so the old stamp commit is on no branch, and Terraform cannot fetch it. A commit of `main` stays. The tag lets you find that commit from the dev version. |

The stamp changes only the Helm chart. The Terraform modules are the same in the stamp commit and in the commit of `main`. So Terraform pins the commit of `main`, and ArgoCD follows the branch.

The tag name does not start with `<service>@`. release-please reads tags with that name as releases.

## How

### A run

1. The `plan` job reads the latest commit of `main` and the count from the branch and the dev tags. It makes the version `<release>-dev.<n>`.
2. The `build` job builds, signs, and pushes the image `<release>-dev.<n>` from that commit.
3. The `publish-branch` job pushes the tag `dev-<service>@<release>-dev.<n>` to that commit.
4. The same job adds the stamp commit and replaces the branch with it. ArgoCD in QA then deploys the new image.
5. The summary of the run shows the image, the source commit, and the tag.

### Pin Terraform to a dev build

Do this only when the dev build changes `deploy/terraform/` of the service, for example to add a Graph scope.

1. Get the SHA of the tag:

   ```bash
   git ls-remote https://github.com/Unique-AG/connectors.git "refs/tags/dev-<service>@<release>-dev.<n>"
   ```

2. Use the `bump-service` skill with the target `dev`. It pins this SHA in the infrastructure repository:

   ```hcl
   source = "github.com/unique-ag/connectors.git//services/<service>/deploy/terraform/azure/<module>?ref=<SHA>" # x-<service>-version <service>@<release>-dev.<n>
   ```

3. Merge the PR in the infrastructure repository. The pin stays valid after later dev builds. Change it only when the module changes again.

Never pin the head of `dev/<service>/main`. That head is the stamp commit, and the next dev build removes it.

## Terms

| Term | Meaning |
|---|---|
| Dev build | A signed image of the latest commit on `main`. The workflow `[Release] Dev Build` makes it. |
| `<release>-dev.<n>` | The version of a dev build. The number `n` counts the builds of one release. |
| `dev/<service>/main` | A branch with two commits: the commit of `main` that was built, and a stamp commit. The name ends in `main`, because the branch ships `main`. |
| Stamp commit | A commit that sets the dev version in `Chart.yaml` and in the image tag of `values.yaml`. |
| Dev tag | The tag `dev-<service>@<release>-dev.<n>` on the commit of `main` that a dev build used. Terraform pins its SHA. |

## Rules

- Start every run from `main`. The run builds the latest commit of `main`.
- A release of a service starts a dev build. This build has `n = 0`.
- Each manual run adds 1 to `n`.
- A new release sets `n` back to 0.
- Each run replaces the branch. The branch holds only the latest build. Old images stay in the registries.
- The branch stays in the repository. ArgoCD reads it, and the workflow reads the count from it. Do not delete it. Do not commit to it.
- A dev build pushes no chart, starts no image scan, publishes no docs, writes no build cache, and creates no release. It creates one dev tag.
- Do not move or delete a dev tag. A Terraform pin can use it.

## Example

The diagram shows `teams-mcp` from one release to the next.

```mermaid
sequenceDiagram
  participant dev as Developer
  participant main as Branch main
  participant rp as Release Please workflow
  participant build as Dev Build workflow
  participant reg as Registries
  participant branch as Branch dev/teams-mcp/main
  participant argo as ArgoCD in QA

  Note over dev,argo: Part 1 - Release 0.4.12
  rp->>build: Start build after the release
  build->>main: Read the latest commit
  build->>reg: Push image 0.4.12-dev.0
  build->>branch: Replace with the commit and a stamp
  argo->>branch: Read the branch
  Note right of argo: QA runs main at the release

  Note over dev,argo: Part 2 - Ship more of main
  dev->>main: Merge a pull request
  dev->>build: Start from main
  build->>main: Read the latest commit
  build->>branch: Read version 0.4.12-dev.0
  build->>reg: Push image 0.4.12-dev.1
  build->>branch: Replace with the commit and a stamp
  argo->>branch: Read the branch
  Note right of argo: QA runs main with the pull request
  dev->>main: Merge another pull request
  dev->>build: Start from main
  build->>reg: Push image 0.4.12-dev.2
  build->>branch: Replace with the commit and a stamp

  Note over dev,argo: Part 3 - Release 0.4.13
  rp->>build: Start build after the release
  build->>branch: Read version 0.4.12-dev.2
  build->>reg: Push image 0.4.13-dev.0
  build->>branch: Replace with the commit and a stamp
  argo->>branch: Read the branch
  Note right of argo: QA runs main at the release

  Note over dev,argo: Part 4 - Start from another branch
  dev->>build: Start from a branch other than main
  build-->>dev: Stop. Start from main.
  Note right of branch: The branch does not change
```

| Step | Image | Branch holds | QA runs |
|---|---|---|---|
| 1. Release 0.4.12 | `0.4.12-dev.0` | `main` and stamp | `main` at the release |
| 2. Merge, then run | `0.4.12-dev.1` | `main` and stamp | `main` |
| 3. Merge again, then run | `0.4.12-dev.2` | `main` and stamp | `main` |
| 4. Release 0.4.13 | `0.4.13-dev.0` | `main` and stamp | `main` at the release |
| 5. Start from another branch | None. The run stops. | No change | No change |

## How the count works

The `plan` job reads the version on `dev/<service>/main`. It compares the release in that version with the release on `main`.

| Case | Count |
|---|---|
| Same release | The count of the branch plus 1 |
| Newer release on `main` | 0 |
| The branch does not exist, or its version is not `<release>-dev.<n>` | 0 |

The job then reads the dev tags of the release on `main`. If the highest tag `dev-<service>@<release>-dev.<m>` gives a larger count, the count is `m` plus 1. A count is never used twice, even when someone deletes the branch.

## Set up QA

Do this one time for each service.

1. Make sure that the branch `dev/<service>/main` exists. It exists after the first release of the service, or after one manual run.
2. Use the `bump-service` skill with the target `dev` for the QA cluster.
3. Merge the PR that the skill opens.

The pin in the app spec then looks like this:

```yaml
targetRevision: dev/teams-mcp/main # x-teams-mcp-version: rolling dev of main
```

The comment shows that the pin has no fixed version.

## Run a dev build

1. Open Actions, then `[Release] Dev Build`.
2. Choose Run workflow. Keep the branch `main`.
3. Choose the service.
4. Wait for the run to end. The summary shows the image and the source commit.
5. Refresh the app in ArgoCD to see the build at once.

The image label `org.opencontainers.image.revision` holds the full commit SHA of the build.

## Change an env variable in QA

The env variables of QA are not part of a dev build. They come from the overlay `values.yaml` of the service in the monorepo, which stays on `master`.

| You want to change | Do this |
|---|---|
| An env variable in QA | Change the overlay `values.yaml` in a monorepo PR. ArgoCD syncs it. Do not start a dev build. |
| A default value in the code | Merge to `main`, then start a dev build. |
| A key in the chart `values.yaml` | Merge to `main`, start a dev build, then copy the change to the overlay. |

## Return to a release

Use the `bump-service` skill with the target `<version>` for the QA cluster. The PR sets the pin to the release again. The cluster then stops following the branch.

## Edge cases

| Case | What happens | What to do |
|---|---|---|
| The branch does not exist yet | The first run builds `n = 0` and creates the branch. | Run once for the service, or wait for its next release. Then set the QA pin. |
| Two runs for one service | The runs go one after the other. GitHub keeps one waiting run for each service. A newer waiting run replaces an older one. | Look at the run list. Start your run again if it is cancelled. |
| You use Re-run in GitHub | The run stops with an error. | Start a new run. |
| The run starts from a branch other than `main` | The run stops. | Start the run from `main`. |
| You need to test a branch or a pull request | The workflow does not build them. | Merge to `main`, then start a run. |
| Someone deletes the branch | The count continues from the highest dev tag. The next run creates the branch again. For a build older than the dev tags, the count restarts at 0, and the build stops if an image `<release>-dev.0` exists from another commit. | Start a new run. If it stops on an old image, delete that image tag by hand in the registries, then start a new run. |
| Someone commits to the branch | The next run replaces the commit. The count restarts if the version is not `<release>-dev.<n>`. | Do not commit to the branch. |
| The release build fails | The job `dev <service>` of the release run fails. QA stays on the last dev build. | Open the job. Start `[Release] Dev Build` by hand for the service. |
| The service is not in the dropdown | You cannot choose it for a manual run. A release still builds it. | Add the service to `release-dev.yaml`. |
| `main` adds, renames, or removes a key in the chart `values.yaml` | The chart ignores an overlay key that it no longer reads. ArgoCD shows green. | Copy each change to the QA overlay values in the monorepo. |
| `main` changes `deploy/terraform/` | A dev build does not move Terraform. | Use `bump-service` with the target `dev` to pin the SHA of the dev tag. See [Pin Terraform to a dev build](#pin-terraform-to-a-dev-build). |
| The dev tag exists already | The run stops at the tag step. The branch does not change. | Start a new run. The new run counts past the highest dev tag. Do not delete the tag. |
| A prod cluster follows the branch | Prod runs code that is not released. | Never do this. |
