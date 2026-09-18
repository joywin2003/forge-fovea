# Forge the Future Hackathon

Private team repository for the Elastic Forge the Future Hackathon.

## Start here

1. Copy `.env.example` to `.env` and add your keys locally.
2. Put application code in `src/`.
3. Put notes, architecture, and screenshots in `docs/`.
4. Fill in `SUBMISSION.md` as you build. Judges read that file first.

## Run locally

Two processes. The API answers on `:8000`, the web app on `:3000`.

```bash
# API
cd src/api
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --reload        # http://localhost:8000/docs

# Web
cd src/web
npm install
npm run dev                                # http://localhost:3000
```

`NEXT_PUBLIC_API_URL` falls back to `http://localhost:8000`, so neither process
needs configuration to run the demo.

Every endpoint is the real route with the real response shape, returning dummy
data; the seams where retrieval logic drops in are marked `# TODO(logic):` and
live in `src/api/services/`. See `docs/PLAN.md`.

Roles are mocked with an `X-Role` header. The switcher at the bottom of the nav
sets it: `customer` can search, `admin` can also ingest and see benchmarks.

## Credentials

Do not commit AWS codes, API keys, or connection strings, even though this repository is private. Keep secrets in `.env`.

## Submit

Keep `SUBMISSION.md` current through the event. Use a pull request if more than one person is changing the same files.
