#!/bin/sh
# Sign or verify a sealed forge-c-hi review package with an SSH key (OpenSSH 8.2 or newer), so that a reviewer can
# check who sealed it, not only that it is intact. The seal's own hashes prove integrity; this adds authenticity.
#   sh scripts/sign_package.sh sign   PACKAGE_DIR KEY            writes review.tar.gz.sig next to the archive
#   sh scripts/sign_package.sh verify PACKAGE_DIR ALLOWED_SIGNERS IDENTITY
# ALLOWED_SIGNERS is an OpenSSH allowed-signers file ("<identity> <public key>" per line), kept by the review team.
set -eu
action=${1:?sign or verify}; pkg=${2:?package folder}
archive="$pkg/review.tar.gz"
[ -f "$archive" ] || { echo "no review.tar.gz in $pkg; run hi seal first" >&2; exit 2; }
case "$action" in
  sign)
    ssh-keygen -q -Y sign -f "${3:?private key}" -n forge-c-hi-review "$archive"
    echo "signed: $archive.sig" ;;
  verify)
    ssh-keygen -Y verify -f "${3:?allowed signers file}" -I "${4:?signer identity}" -n forge-c-hi-review \
      -s "$archive.sig" < "$archive" ;;
  *) echo "usage: sign_package.sh sign|verify ..." >&2; exit 2 ;;
esac
