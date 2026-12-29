#!/usr/bin/env sh

set -eu

DOCKERFILE="Dockerfile.distroless"

if ! IMAGE=$(awk '
	toupper($1) == "FROM" {
		image = ($2 ~ /^--platform=/ ? 3 : 2)
		if (toupper($(image + 1)) == "AS" && tolower($(image + 2)) == "distroless") {
			matches++
			if (NF == image + 2 && $image !~ /^-/)
				base = $image
		}
	}
	END {
		if (matches != 1 || base == "")
			exit 1
		print base
	}
' "$DOCKERFILE"); then
	printf '❌ Error: expected one distroless base image in %s\n' "$DOCKERFILE" >&2
	exit 1
fi

OIDC_ISSUER="https://accounts.google.com"
IDENTITY="keyless@distroless.iam.gserviceaccount.com"

echo "🔍 Verifying signature of base image..."
cosign verify \
	"$IMAGE" \
	--certificate-oidc-issuer "$OIDC_ISSUER" \
	--certificate-identity "$IDENTITY"

echo "📄 Verifying SPDX SBOM attestation..."
cosign verify-attestation \
	"$IMAGE" \
	--certificate-oidc-issuer "$OIDC_ISSUER" \
	--certificate-identity "$IDENTITY" --type="spdx"

echo "✅ Base image signature and SPDX SBOM attestation checks passed."
