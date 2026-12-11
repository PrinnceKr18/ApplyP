# Mock application sites

Local test fixtures for the browser agent (M6). **Every company and job here is fictional.**
The pages reproduce the *form structure* that common applicant-tracking systems use (field
names, sections, multi-step flows, upload inputs, EEO questions) so that the agent can be
built and measured without touching any real employer's site. They carry no real branding.
Approved submissions (M7) go only here.

The browser agent may only open hosts listed in `APPLYP_BROWSER_ALLOWED_HOSTS` (by default
this server only), and requests to any other host are blocked inside the browser.

| Page | What it exercises |
|---|---|
| `boards/acme-backend-intern.html` | Single-page board-style form (`job_application[...]` names): contact, uploads, education, custom questions, work authorization, EEO, consent |
| `jobs/nimbus-data-analyst.html` | Single-page "jobs" style form (`name`, `urls[...]`, `cards[...]`, `eeo[...]`) |
| `careers/kestrel-sde-multistep.html` | Generic three-step form with Next buttons, Indian fields (CTC, notice period, CGPA), radios, a declaration |
| `careers/orbit-tricky.html` | Labels from `aria-label`, placeholders, wrapping labels, `aria-labelledby`, fieldset legends, an unknown question |
| `blockers/captcha.html` | A CAPTCHA widget: the agent must pause |
| `blockers/login.html` | A login wall: the agent must pause |
| `blockers/otp.html` | A one-time-code prompt: the agent must pause |
| `received.html` | The mock confirmation page shown after a form is posted to `/apply` |

Field labels for the mapping eval are in `evals/forms/labels.yaml`. They are kept out of the
pages so the agent can't read the answers.

Serve locally with `python mock-sites/server.py 8090` (Docker Compose runs the `mock-sites`
service on port 8090). `server.py` is a static file server plus one endpoint:

- `POST /apply`: every form posts here. The server reads the body, **keeps only the form's path
  and the field names** (never the values) and redirects to `received.html`.
- `GET /__submissions`: what was received, as JSON. `DELETE /__submissions` clears it. The
  tests use this to check that a form was submitted exactly once, and only after approval.
