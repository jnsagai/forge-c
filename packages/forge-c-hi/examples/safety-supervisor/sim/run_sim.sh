#!/bin/sh
# run_sim.sh <program.c>: build one target program with the product sources and run it on the simulator platform.
# Prints the text of the diagnostic USART (the HI-TEST lines). Environment: RENODE (path of renode), SIM_SECONDS,
# HI_TEST_CFLAGS (flags of the test build, set by the verification gate).
# Run from the project root. Files next to the program that are not test_*.c (the hardware port) are built in.
set -eu
prog=$1; here=$(dirname "$0"); root=$(pwd); dir=$(dirname "$prog"); out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
RENODE=${RENODE:-renode}
port=$(find "$dir" -maxdepth 1 -name '*.c' ! -name 'test_*.c' | sort)
src=$(find src \( -name '*.c' -o -name '*.S' \) 2>/dev/null | sort)   # product sources, C and assembly
build() {
  arm-none-eabi-gcc -mcpu=cortex-m55 -mthumb -mfloat-abi=soft -std=c11 -O2 -Wall -Wextra -Werror ${HI_TEST_CFLAGS:-} \
    -Iinclude -I"$dir" -nostartfiles -specs=nano.specs -specs=nosys.specs -T "$here/link.ld" "$here/startup.c" "$prog" \
    $port $src "$@" -o "$out/t.elf" >&2
}
build
# A program may ask for the linked byte size of a function F as the weak absolute symbol __hi_integ_F_size. The first
# link leaves it 0; the size is read from that image and the program is linked again with the symbol defined. An
# absolute symbol does not change the code, so the size holds for the final image (checked below).
sizes=""
for s in $(grep -oh '__hi_integ_[A-Za-z0-9_]*_size' "$prog" $port 2>/dev/null | sort -u); do
  f=${s#__hi_integ_}; f=${f%_size}
  n=$(arm-none-eabi-nm -S "$out/t.elf" | awk -v f="$f" '$4 == f && ($3 == "T" || $3 == "t") {print $2; exit}')
  [ -n "$n" ] || { echo "run_sim.sh: $s requested, but function $f is not in the image" >&2; exit 3; }
  sizes="$sizes -Wl,--defsym=$s=0x$n"
done
if [ -n "$sizes" ]; then
  build $sizes
  for d in $sizes; do  # the defined size must still equal the function's size in the final image
    s=${d#-Wl,--defsym=}; v=${s#*=}; s=${s%%=*}; f=${s#__hi_integ_}; f=${f%_size}
    n=$(arm-none-eabi-nm -S "$out/t.elf" | awk -v f="$f" '$4 == f && ($3 == "T" || $3 == "t") {print $2; exit}')
    [ "0x$n" = "$v" ] || { echo "run_sim.sh: size of $f changed between links ($v, 0x$n)" >&2; exit 3; }
  done
fi
if [ -n "${HI_SIM_BUILD_ONLY:-}" ]; then  # for tests of this runner: report the linked size symbols and stop
  arm-none-eabi-nm "$out/t.elf" | awk '$3 ~ /^__hi_integ_.*_size$/ {print $3, "0x" $1}'
  exit 0
fi
# store the CRC-32/MPEG-2 reference values of the program code and the configuration block (CON-SUP-124, CON-SUP-142)
for s in text:app_crc cfg:cfg_crc; do
  : > "$out/sec.bin"; arm-none-eabi-objcopy -O binary -j ".${s%%:*}" "$out/t.elf" "$out/sec.bin"
  python3 -c '
import sys
c = 0xFFFFFFFF
for b in open(sys.argv[1], "rb").read():
    c ^= b << 24
    for _ in range(8):
        c = ((c << 1) ^ 0x04C11DB7 if c & 0x80000000 else c << 1) & 0xFFFFFFFF
open(sys.argv[2], "wb").write(c.to_bytes(4, "little"))' "$out/sec.bin" "$out/crc.bin"
  arm-none-eabi-objcopy --update-section ".${s##*:}=$out/crc.bin" "$out/t.elf"
done
cat > "$out/go.resc" <<RESC
\$cs=@$root/$here/HiStm32n6Watchdogs.cs
\$repl=@$root/$here/stm32n6_supervisor.repl
\$elf=@$out/t.elf
\$uart=@$out/uart.txt
\$seconds="${SIM_SECONDS:-5}"
include @$root/$here/run.resc
RESC
# optional stimulus: <program>.uart, one "<microseconds> <text>" per line. After that much more simulated time the text
# and a line feed are received by USART1, one character every 87 us.
if [ -f "${prog%.c}.uart" ]; then python3 - "${prog%.c}.uart" >> "$out/go.resc" <<'PY'
import sys
for line in open(sys.argv[1], encoding="ascii"):
    if line.strip() and not line.startswith("#"):
        us, _, text = line.rstrip("\n").partition(" ")
        print(f'emulation RunFor "{int(us) / 1e6:.6f}"')
        for c in text + "\n":
            print(f'usart1 WriteChar {ord(c)}')
            print('emulation RunFor "0.000087"')
PY
fi
printf 'emulation RunFor $seconds\nquit\n' >> "$out/go.resc"
"$RENODE" --console --disable-xwt --plain -e "include @$out/go.resc; quit" > "$out/log.txt" 2>&1 < /dev/null || { tail -5 "$out/log.txt" >&2; exit 3; }
[ -f "$out/uart.txt" ] || { grep -i error -A3 "$out/log.txt" | head -5 >&2; exit 3; }
cat "$out/uart.txt"
