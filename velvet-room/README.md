# Velvet Room

Velvet Room is a spoiler-safe Persona companion. It has a Next.js interface, a FastAPI service, deterministic game tools, optional LiteLLM chat, and a Supabase and Stripe account flow.

```text
backend/
  agent/              AI orchestration
  data_loaders/       Pack validation and PostgreSQL import
  engines/            Deterministic game mechanics
  tests/              Pack and database verification
frontend/
  app/                Next.js App Router
  components/         shadcn/ui components
supabase/
  migrations/         Schema, row policies, and registry metadata
```

The registry enables Persona 3 Reload (`p3r`), Persona 4 Golden (`p4g`), and Persona 5 Royal (`p5r`). Persona 4 Revival (`p4_revival`) starts inactive. The packs in `data/packs/` include community-derived mechanics, item sources, enemy affinities, and one sourced Social Link introduction per launch game.

## Run the local demo

Use Python 3.11 or later and Node.js 22 or later. From `velvet-room/`, run these commands in PowerShell.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"
npm ci
npm ci --prefix frontend
npm run dev:demo
```

Open `http://127.0.0.1:3000` and choose **Quick tools**. Try **Search Personas** with `Jack Frost`, or select **Check weaknesses** and use the same name. The demo creates an in-memory PostgreSQL catalog with pgvector, applies the migrations, and imports the launch packs. It supports typed tools and slash commands locally. Its database resets on restart.

## Supabase development

The full development stack needs the Supabase CLI and a Docker-compatible runtime. Run the Python commands from the repository root. [Supabase local development](https://supabase.com/docs/guides/local-development)

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install -e ".[dev,ai]"
supabase start
supabase status
```

Set `VELVET_INGEST_DATABASE_URL` in the shell to the local direct PostgreSQL connection string from `supabase status`. Install the packs and run the API with `VELVET_DATABASE_URL` configured.

```powershell
velvet-load-pack data/packs/p3r --apply
velvet-load-pack data/packs/p4g --apply
velvet-load-pack data/packs/p5r --apply
python -m uvicorn backend.main:app --reload
```

The health endpoint is `/healthz`. In a separate terminal, run the frontend from its directory. Next.js proxies `/api` to `http://127.0.0.1:8000` by default. Set `VELVET_API_ORIGIN` at build and development startup if the API is elsewhere.

```powershell
cd frontend
npm ci
npm run dev
```

To run the migration integration tests, start a fresh local Supabase stack from the repository root. Set `VELVET_TEST_DATABASE_URL` to its local direct connection string from `supabase status`. The database tests expect a fresh catalog and roll back their fixtures.

```powershell
supabase migration up --local
python -m ruff check backend
python -m ruff format --check backend
python -m pytest -ra
python -m build
```

Use `npm run lint`, `npm run build`, and `npm run typecheck` in `frontend/`.

## Data-pack format

A pack directory contains a UTF-8 `manifest.json` and one JSON or CSV file for each supplied section. JSON files contain arrays of objects. CSV uses model field names as headers, blank cells for optional fields, and quoted JSON arrays for `embedding` and `ingredient_ids`. Each row gets its `game_id` from the manifest. The loader rejects game IDs embedded in individual rows.

```json
{
  "format_version": 1,
  "revision": 1,
  "game_id": "example_game",
  "game": {
    "display_name": "Example Game",
    "sort_order": 50,
    "theme": {"accent": "#6543BD"}
  },
  "fusion_ruleset": {
    "level_offset": 1,
    "level_divisor": 2,
    "rounding": "floor",
    "rank_selection": "at_or_above",
    "exclude_ingredients": true,
    "inheritance_mode": "weighted",
    "default_inheritance_weight": 0
  }
}
```

Include `game` to register a new title or update registry display metadata. Omit it to use the existing registry row. Identifiers use lowercase ASCII letters, digits, and underscores, start with a letter, and have a maximum length of 63 characters.

| Section filename stem | Required | Columns and purpose |
| --- | --- | --- |
| `arcanas`, `elements` | Yes | `id`, `name`. Arcana rows optionally set `sort_order` for triangle-fusion ties |
| `personas` | Yes | `id`, `name`, `arcana_id`, `base_level`, visibility fields. Optional `inheritance_type_id`, `fusion_ingredient_eligible`, `normal_fusion_eligible` |
| `skills` | Yes | `id`, `name`, `element_id`, visibility fields. Optional `inheritable` |
| `fusion_chart` | Yes | `arcana_a`, `arcana_b`, `result_arcana_id`. Optional `level_offset`, `rounding`, `rank_selection`, `exclude_ingredients` overrides |
| `social_links` | Yes | `id`, `name`, `arcana_id`, visibility fields |
| `items` | Yes | `id`, `name`, `kind`, visibility fields |
| `lore_chunks` | Yes | `id`, `source`, `content`, `embedding_model`, `embedding`, visibility fields. Optional `social_link_id` |
| `inheritance_types` | Optional | `id`, `name` |
| `inheritance_weights` | Optional | `inheritance_type_id`, `element_id`, `weight` |
| `persona_skills` | Optional | `persona_id`, `skill_id`. Optional `learn_level` for skills acquired after the base level |
| `persona_affinities` | Optional | `persona_id`, `element_id`, `affinity` with values `weak`, `normal`, `resist`, `null`, `repel`, or `drain` |
| `fusion_rank_modifiers` | Optional | `modifier_persona_id`, `target_arcana_id`, `rank_offset` |
| `triangle_chart` | Optional | Same fields as `fusion_chart`. Uses the lower-level pair's output Arcana and the highest-level ingredient's Arcana. Supply a `triangle_ruleset` in the manifest |
| `enemies`, `enemy_affinities` | Optional | Enemy rows have `id`, `name`, and visibility fields. Affinity rows have `enemy_id`, `element_id`, and `affinity` |
| `special_fusions` | Optional | `id`, `result_persona_id`, `ingredient_ids`, visibility fields |
| `social_link_entries` | Optional | `id`, `social_link_id`, `rank`, `content`, visibility fields |
| `item_sources` | Optional | `id`, `item_id`, `location`, `method`, visibility fields. Optional `details` |

Visibility fields are `spoiler_level` from 0 through 3 and `in_game_month` as the story-month ordinal. Use 0 for material accessible before progress is set, 1 for a game's first playable month, and count upward through calendar-year changes. Tag both values explicitly. Lore connected to a social link also inherits that link's visibility restrictions. Use a stable embedding model and revision identifier across a compatible set of embeddings.

Normal fusion rules specify the divisor, rounding, offset, and candidate selection. Rank selection accepts `at_or_above`, `above`, `at_or_below`, and `below`. Arcana pairs are unordered, and an absent pair represents no normal result. Special recipes are ingredient multisets with their own visibility gates. A rank modifier describes a signed step on the other ingredient's Arcana ladder. Inheritance supports `eligible_skills` and `weighted`, with a game-wide default weight plus type and element overrides. Triangle rules configure whether current levels determine ingredient order or contribute to the level formula. Rules can opt into `clamp_upper` to choose the highest eligible outcome when an upward threshold exceeds the ladder.

## Import and activate

Run validation before installing. Installation requires a direct PostgreSQL connection with permission to import the private catalog. Supply the connection string to the loader process through `VELVET_INGEST_DATABASE_URL`.

```powershell
velvet-load-pack path/to/pack
velvet-load-pack path/to/pack --apply
```

Validation checks file structure, field values, duplicate keys, and special recipe references and visibility. PostgreSQL checks the remaining relational constraints during installation.

Each revision is a full snapshot of one game's content. Required files for empty sections can contain `[]` or a CSV header. Omitted optional sections are cleared on replacement. Imports take a lock on the game's registry row and commit atomically. Replaying an identical revision is a no-op. Changed content requires a higher revision.

After reviewing the installed pack and spoiler tags, activate the title through the registry. The API and frontend discover the title from its registry row.

```sql
update velvet.games set is_active = true where game_id = 'p4_revival';
```

## Database access

The private `velvet` schema sits outside Supabase's exposed Data API schemas. Its domain tables use composite game keys and row-level security. The trusted backend can assume `velvet_runtime` through a dedicated, unprivileged login and set `velvet.game_id`, `velvet.spoiler_level`, and `velvet.in_game_month` transaction-locally after request validation. With no game selected, runtime reads return zero game rows. Unset spoiler and month values default to zero. Import credentials are separate from runtime privileges.

`velvet.search_lore` intersects explicit search bounds with row policies and searches one game and embedding model at a time. It uses exact cosine distance over 768-dimensional pgvector embeddings. This keeps filtering deterministic for small catalogs. A different embedding dimension would require a migration.

The API has two private database roles. Give the backend login membership in `velvet_runtime` and `velvet_accounts` with `SET` permission. A local throwaway database can use its owner connection for development. Keep the hosted connection string on the server.

## Chat, auth, and billing configuration

| Variable | Where | Use |
| --- | --- | --- |
| `VELVET_DATABASE_URL` | API | PostgreSQL connection for lookups and accounts |
| `VELVET_INGEST_DATABASE_URL` | Loader | Direct PostgreSQL connection for migrations and imports |
| `VELVET_FRONTEND_ORIGIN` | API | Browser origin for CORS and Checkout return URLs |
| `VELVET_SUPABASE_URL`, `VELVET_SUPABASE_PUBLISHABLE_KEY` | API | Verify a Supabase user's access token |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Frontend build | Supabase email sign-in and browser sessions |
| `VELVET_LLM_MODELS` | API | Up to three comma-separated LiteLLM model IDs, in fallback order |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | API | Provider credentials for the configured models |
| `VELVET_OLLAMA_URL` | API | Optional local Ollama base URL for an `ollama_chat/…` model |
| `VELVET_EMBEDDING_MODEL`, `VELVET_EMBEDDING_INDEX` | API | Optional remote embedding model and matching pack index label |
| `VELVET_STRIPE_SECRET_KEY`, `VELVET_STRIPE_WEBHOOK_SECRET`, `VELVET_STRIPE_PRICE_ID` | API | Stripe secret key, endpoint signing secret, and recurring Pro Price ID |
| `VELVET_FREE_DAILY_LIMIT`, `VELVET_PRO_DAILY_LIMIT` | API | Chat requests per account per UTC day, default 12 and 120 |

Configure your Supabase Auth redirect URL to match the frontend origin and enable email sign-in. Install the Python `ai` extra for provider-backed chat. Configure LiteLLM models with tool support for Gemini Flash, Groq, or Ollama. The planner picks a typed tool and discards free-form model output. Pack lore uses a local lexical vector index by default. To use semantic embeddings, load lore generated by the configured model under the matching index label. [Supabase Auth](https://supabase.com/docs/guides/auth) · [LiteLLM Python SDK](https://docs.litellm.ai/docs/python_sdk)

Set the Stripe webhook to `POST /api/billing/webhook` and subscribe to the snapshot events `customer.subscription.created`, `customer.subscription.updated`, and `customer.subscription.deleted`. Test with Stripe test credentials. A signed event reconciles the current subscription under a database lock. Pro applies to the same account across all games when the configured price has a current active or trialing subscription. [Stripe webhooks](https://docs.stripe.com/webhooks)

## Launch data and verification

The community mechanics snapshot includes standard fusion rosters, including available roster additions from the source, and a limited starter set of written guides. Reverse lookup assumes Personas are at base level. Forward rules that use current levels accept optional level inputs. The results describe recipes and affinities in the selected pack. Save-specific unlocks and roster ownership are outside that calculation.

The launch adapter reproduces the packs from the Git revision recorded in [launch_sources.json](data/launch_sources.json). It retains factual mechanics and uses new prose for the sourced introductions. [Community source and license](https://github.com/aqiu384/megaten-fusion-tool/blob/d2a17c2d9e8feda7665f60a08880a198e142ed26/LICENSE.md)

```powershell
python -m backend.data_loaders.community path/to/pinned/community/checkout
```

Review a pack's mechanics and visibility tags before incrementing its revision for a release. For database integration tests, use a fresh migrated test catalog and set `VELVET_TEST_DATABASE_URL`. Tests roll back their own fixtures.
