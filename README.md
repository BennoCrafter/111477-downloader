# 111477 Downloader

A local web app for the movie and TV file index at [a.111477.xyz](https://a.111477.xyz):
browse its folders, search across all of them at once, and download files to your own disk
with a download queue that runs several downloads in parallel.

## Run

```sh
venv/bin/python server.py      # http://localhost:8001
docker compose up -d           # same, in a container (data/ and downloads/ next to compose.yaml)
```

## How it works

- **Browse:** each folder is scraped from the site once and cached in `data/listings/`.
  **Update** fetches the open folder again.
- **Search:** on the main page it searches every top-level folder (movies, TV, …) at once;
  inside a folder it searches that folder. Matches whole words, prefixes, substrings and
  initials like `lotr`, with no typo correction.
- **Download:** downloads are jobs in `data/jobs.db`, saved to the folder set under **Settings**
  (`data/settings.json`). Jobs interrupted by a restart start over. If Cloudflare blocks
  downloads, paste a request copied as cURL from your browser into **Settings**.

Environment: `HOST`, `PORT` (default 8001), `INDEX_DATA` (moves `data/`), `DOWNLOAD_DIR` (default download folder).

## Tests

```sh
venv/bin/python test_jobs.py   # download queue
node search.test.mjs           # search ranking
```
