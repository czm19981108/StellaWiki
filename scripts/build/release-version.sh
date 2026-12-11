#!/usr/bin/env bash
# Build a new offline release only after its source is committed and pushed to DEV.
# Usage: bash scripts/build/release-version.sh VERSION
set -euo pipefail

if [[ "$#" -ne 1 || ! "$1" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "usage: bash $0 VERSION" >&2
  exit 2
fi
version="$1"
repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

[[ "$(git rev-parse --show-toplevel)" == "$repo_root" ]] || {
  echo "run from the StellaWiki Git checkout" >&2; exit 1;
}
[[ "$(git branch --show-current)" == DEV ]] || {
  echo "release builds must start from DEV" >&2; exit 1;
}
[[ "$(git remote get-url origin)" =~ github\.com[:/]czm19981108/StellaWiki(\.git)?$ ]] || {
  echo "origin must be czm19981108/StellaWiki" >&2; exit 1;
}
[[ -z "$(git status --porcelain --untracked-files=normal | grep '^UU\|^AA\|^DD' || true)" ]] || {
  echo "resolve merge conflicts before building" >&2; exit 1;
}
git fetch origin DEV
git merge-base --is-ancestor origin/DEV HEAD || {
  echo "local DEV is behind or diverged from origin/DEV" >&2; exit 1;
}
if git rev-parse -q --verify "refs/tags/$version" >/dev/null; then
  echo "version tag already exists: $version" >&2; exit 1;
fi
if git ls-remote --exit-code origin "refs/tags/$version" >/dev/null 2>&1; then
  echo "remote version tag already exists: $version" >&2; exit 1;
fi

git add -A
while IFS= read -r -d '' path; do
  case "$path" in
    *.env|*.env.*) [[ "$path" == *.env.example ]] || { echo "refusing env file: $path" >&2; exit 1; } ;;
    *.pem|*.p12|*.pfx|*.tar|*.tar.gz|*.zip|*/node_modules/*|*/.next/*|*/.venv/*)
      echo "refusing generated or sensitive file: $path" >&2; exit 1 ;;
  esac
done < <(git diff --cached --name-only -z --diff-filter=ACMR)
git diff --cached --check
if git diff --cached --quiet; then
  echo "no source changes staged for $version" >&2
  exit 1
fi
git commit -m "Release: $version"
git push -u origin DEV
local_head="$(git rev-parse HEAD)"
remote_head="$(git ls-remote origin refs/heads/DEV | awk '{print $1}')"
[[ "$local_head" == "$remote_head" ]] || {
  echo "DEV push could not be verified" >&2; exit 1;
}

bash scripts/build/build-and-save-images.sh "$version" \
  "stellawiki-app-images-$version-amd64.tar.gz"
bash scripts/build/package-source.sh "$version"
sha256sum -c "stellawiki-app-images-$version-amd64.tar.gz.sha256"
sha256sum -c "stellawiki-source-$version.tar.gz.sha256"
[[ -z "$(git status --porcelain --untracked-files=normal)" ]] || {
  echo "source changed during build; artifacts must be rebuilt" >&2; exit 1;
}
git tag -a "$version" -m "StellaWiki $version"
git push origin "refs/tags/$version"
printf 'release=%s commit=%s remote=origin/DEV\n' "$version" "$local_head"
