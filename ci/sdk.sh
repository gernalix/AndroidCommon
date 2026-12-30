#!/usr/bin/env bash
# Install missing SDK components only on disposable GitHub runners.
set -euo pipefail
[[ "$GITHUB_ACTIONS" == true && "$RUNNER_ENVIRONMENT" == github-hosted ]]
sha256sum --strict --check .github/ci/gradle-wrapper.sha256
sdk="$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager"
packages=()
for package in 'platforms;android-37.1' 'build-tools;36.0.0' 'ndk;28.2.13676358'; do
  if [[ ! -f "$ANDROID_HOME/${package/;/\/}/source.properties" ]]; then
    packages+=("$package")
  fi
done
if (( ${#packages[@]} )); then
  # A transient truncated download must never be treated as an installed package.
  # Retry the official installer once, preserving SDK Manager's archive checks.
  if ! "$sdk" --sdk_root="$ANDROID_HOME" --install "${packages[@]}"; then
    echo "Retrying the pinned Android SDK installation once"
    sleep 5
    "$sdk" --sdk_root="$ANDROID_HOME" --install "${packages[@]}"
  fi
  for package in "${packages[@]}"; do
    test -s "$ANDROID_HOME/${package/;/\/}/source.properties"
  done
fi
test -s "$ANDROID_HOME/platforms/android-37.1/android.jar"
test -x "$ANDROID_HOME/ndk/28.2.13676358/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip"
