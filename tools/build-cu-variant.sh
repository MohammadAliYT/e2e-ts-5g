#!/usr/bin/env bash
# Build a second nr-softmodem with extra OAI patches (applied in the given order), for the CU or the DUs, or with TARGET=nr-uesoftmodem a
# second UE program. The binary of the lab, its build folder and the source tree upstream/oai do not change.
# Reason: Ubuntu updated gcc-11 (12 Dec) and libc6-dev (10 Dec) after the build of the lab binary (3 Dec), so "ninja nr-softmodem"
# would compile all 12671 steps again with another compiler version ("ninja -d explain -n", 14 Dec).
#   tools/build-cu-variant.sh oai-cu-srb1-sn-log.patch srblog
#   -> build/cu-variant/srblog/nr-softmodem-srblog       use: CU_BIN=<that file> (RAN/run-node.sh, CU only)
#   tools/build-cu-variant.sh oai-cu-srb1-sn-log.patch oai-cu-srb1-reorder-limit.patch srb1limit
#   tools/build-cu-variant.sh oai-du-harq-log.patch duharq                             use: DU_BIN (RAN/run-node.sh, both DUs)
#   TARGET=nr-uesoftmodem tools/build-cu-variant.sh oai-ue-harq-log.patch ueharq       use: UE_BIN (UE/run-ue.sh, both UEs)
#   TARGET=nr-uesoftmodem tools/build-cu-variant.sh oai-ue-harq-log.patch oai-ue-dl-type-order.patch ueharqfix
# Steps: copy the files of the patch, apply the patch to the copies, compile them with the flags of the lab build
# (ninja -t commands), link them in front of the libraries of the lab build (the linker then does not take the old object).
# Only patches that change .c files: a changed header needs a full build. No sudo.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
name=${*: -1}
target=${TARGET:-nr-softmodem}
[[ $target == nr-softmodem || $target == nr-uesoftmodem ]] || { echo "TARGET: nr-softmodem or nr-uesoftmodem"; exit 1; }
[[ $# -ge 2 && $name =~ ^[a-z0-9-]+$ ]] || { echo "usage: $0 <patch in Controller/patches>... <name>"; exit 1; }
patches=("${@:1:$#-1}"); patches=("${patches[@]/#/$root/Controller/patches/}")
oai=$root/upstream/oai
build=$oai/cmake_targets/ran_build/build
out=$root/build/cu-variant/$name
bin=$out/$target-$name
[[ $EUID -ne 0 ]] || { echo "run without sudo"; exit 1; }
for p in "${patches[@]}"; do [[ -s $p ]] || { echo "no patch: $p"; exit 1; }; done
[[ -x $build/$target ]] || { echo "no lab binary in $build"; exit 1; }
pgrep '^nr-(ue)?softmodem' >/dev/null && { echo "the lab runs: build later (a build takes CPU time from it)"; exit 1; }
sum=$(sha256sum <"$build/$target")

mapfile -t files < <(sed -n 's#^+++ b/##p' "${patches[@]}" | sort -u)
((${#files[@]})) || { echo "no files in the patch"; exit 1; }
for f in "${files[@]}"; do
  [[ $f == *.c && -f $oai/$f ]] || { echo "only existing .c files: $f"; exit 1; }
  [[ ! $oai/$f -nt $build/$target ]] || { echo "$f is newer than the lab binary: the variant would have more changes than the patch"; exit 1; }
done
rm -rf "$out"; mkdir -p "$out/src" "$out/obj"
for f in "${files[@]}"; do mkdir -p "$out/src/$(dirname "$f")"; cp "$oai/$f" "$out/src/$f"; done
for p in "${patches[@]}"; do patch -s -p1 -F0 -d "$out/src" <"$p"; done
for f in "${files[@]}"; do cmp -s "$oai/$f" "$out/src/$f" && { echo "patch not applied to $f"; exit 1; }; done

cd "$build"
ninja -t commands "$target" >"$out/commands.txt"
objs=()
for f in "${files[@]}"; do
  c=$(grep -F -- " -c $oai/$f" "$out/commands.txt" || true)
  [[ -n $c && $(wc -l <<<"$c") == 1 ]] || { echo "want one compile command for $f"; exit 1; }
  o=$out/obj/$(basename "$f").o
  c=$(sed -E 's# -MD -MT [^ ]+ -MF [^ ]+##; s# -o [^ ]+##; s# -c [^ ]+$##' <<<"$c")
  echo "compile $f"
  eval "$c -iquote $oai/$(dirname "$f") -o $o -c $out/src/$f"   # -iquote: headers in the folder of the original file
  objs+=("$o")
done
l=$(tail -1 "$out/commands.txt")
[[ $(grep -o -- " -o $target " <<<"$l" | wc -l) == 1 ]] || { echo "link command not found"; exit 1; }
echo "link $bin"
eval "${l/ -o $target / ${objs[*]} -o $bin }"
[[ $(sha256sum <"$build/$target") == "$sum" ]] || { echo "ERROR: the lab binary changed"; exit 1; }
! ldd "$bin" | grep 'not found' || { echo "ERROR: a library is missing"; exit 1; }
echo "ok $bin (the lab binary did not change)"
