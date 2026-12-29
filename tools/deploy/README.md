# Deploy tool

The version of `wrangler` that deploys bharatlas.com and collect.bharatlas.com, with every package it uses locked.

The builds hold the Cloudflare key while this tool runs. `npx wrangler` would fetch the newest of those packages on each run, so one bad release could reach the key. Installing from this lock file runs only what was reviewed.

To update it, set the new version in `package.json`, then run:

```sh
npx npm@11 install --ignore-scripts
npm audit
```

Choose a version that has been out for about a week.
