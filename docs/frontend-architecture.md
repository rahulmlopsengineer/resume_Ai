# ResumeAI frontend architecture

The frontend is the existing Next.js 16 App Router application in `frontend/`. It uses React 19, TypeScript, and CSS design tokens in `src/app/globals.css`. Phase 6 work extends the existing application shell and page components; it does not replace the API or duplicate backend state.

## Runtime structure

- `src/app/layout.tsx` provides the root document, Geist fonts, `AuthProvider`, and shared `AppShell`.
- `src/app/components.tsx` owns in-memory API session state, the token verification screen, navigation, page headers, and shared badges.
- `src/lib/api.ts` centralizes authenticated fetches, safe error messages, and response shape checks.
- App Router pages load workspace data from the FastAPI API. API responses are not cached; sensitive resume text and the shared bearer token are not written to browser storage.
- Job details combine job requirements, upload, processing status, analysis history, candidate filtering, and manual review so the recruiter can work within one job context.
- Candidate details render backend analysis and evidence, provide the authorized download link, and persist review status, notes, and history through backend routes.

## Existing pages

| Route | Purpose | API data/actions |
|---|---|---|
| `/` | Workspace overview | `/dashboard/summary`, `/jobs`, per-job `/resume-batches` |
| `/jobs` | Job search and creation | `GET/POST /jobs` |
| `/jobs/[jobId]` | Requirements, resume upload, analysis, and candidate review | job detail/patch, batches, analysis runs, matching analysis, candidates, CSV export, review status |
| `/jobs/[jobId]/candidates/[candidateId]` | Profile, evidence, extraction, notes, history, and resume access | candidate detail, runs, extraction, notes, status, resume download |
| `/batches` and `/batches/[batchId]` | Batch/task processing and retry | job batch lists, batch detail/tasks, task retry |
| `/candidates` | Candidate work across jobs | jobs and paged candidate lists |
| `/shortlist` | Manually shortlisted candidates | candidate lists filtered by `shortlisted` |
| `/settings` | API base URL and sign-out | Browser-local configuration only |

## Authentication constraints

The API currently authenticates with one configured recruiter bearer token. The sign-in screen asks for that token and verifies it by requesting `/dashboard/summary` before admitting the user. It is kept in React memory and is cleared after refresh or sign-out. There is no email/password, password recovery, user session, or per-user role endpoint. This frontend does not pretend to provide those capabilities. The server remains responsible for ownership and authorization.

## Missing backend API capabilities

- No evaluation report endpoint exists. The Phase 5 report is generated as a local artifact and cannot be queried by an authenticated frontend. An evaluation dashboard needs a small authenticated read/download API that exposes the report version and JSON/Markdown content, with admin authorization before the UI should link it.
- No recruiter account, individual identity, workspace membership, or role API exists. User management and role-gated evaluation access need backend authentication and authorization first.
- There is no recent activity feed with human-readable actor identities; the overview uses actual persisted audit actions returned by `/dashboard/summary`.
- No archive, location, employment type, or job publishing lifecycle API exists; job cards do not fabricate these fields.

## Visual and accessibility conventions

CSS variables define the light palette, focus outlines remain visible, status uses text labels as well as color, reduced-motion preferences are honored, and navigation, tables, forms, dialogs, and evidence use semantic controls. At narrow widths the sidebar becomes a horizontal navigation strip, dashboard columns collapse, and wide tables scroll within their container.

## Local checks

Run from `frontend/`:

```powershell
npm run lint
npm test
npm run build
```

The API must be running at the configured `NEXT_PUBLIC_API_BASE_URL` (default `http://127.0.0.1:8000/api/v1`) and the recruiter token must be configured in the backend environment.
