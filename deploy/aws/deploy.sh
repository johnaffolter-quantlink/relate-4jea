#!/usr/bin/env bash
# Deploy dist/ to S3 + CloudFront in YOUR AWS account. Shows the account and asks before it changes anything.
# Usage: deploy/aws/deploy.sh [stack-name]   (uses your normal AWS credentials / AWS_PROFILE; nothing is stored here)
set -euo pipefail
cd "$(dirname "$0")/../.."
STACK="${1:-sovctx-explorer}"
command -v aws >/dev/null || { echo "Install the AWS CLI first: https://aws.amazon.com/cli/"; exit 1; }
python3 deploy/build_site.py
ACCT=$(aws sts get-caller-identity --query Account --output text)
echo "AWS account $ACCT, stack $STACK, region ${AWS_REGION:-${AWS_DEFAULT_REGION:-default}}"
read -r -p "Create or update this stack and upload dist/? [y/N] " yn
[ "$yn" = "y" ] || { echo "Nothing changed."; exit 0; }
aws cloudformation deploy --stack-name "$STACK" --template-file deploy/aws/template.yaml
out() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
BUCKET=$(out BucketName); DIST=$(out DistributionId)
# CloudFront only compresses files up to 10 MB; the page is larger, so upload it gzipped.
TMP=$(mktemp -d); gzip -9 -c dist/index.html > "$TMP/index.html"
aws s3 cp "$TMP/index.html" "s3://$BUCKET/index.html" --content-type "text/html; charset=utf-8" --content-encoding gzip
aws s3 sync dist "s3://$BUCKET" --exclude index.html --delete
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" >/dev/null
echo "Done: $(out Url)"
