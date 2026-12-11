# Mock application sites

Local test fixtures for the browser agent (M6). **Every company and job here is fictional.**
The pages reproduce the *form structure* that common applicant-tracking systems use (field
names, sections, multi-step flows, upload inputs, EEO questions) so that the agent can be
built and measured without touching any real employer's site. They carry no real branding.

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
| `not-submitted.html` | Where every form posts: nothing is ever sent anywhere |

Field labels for the mapping eval are in `evals/forms/labels.yaml`. They are kept out of the
pages so the agent can't read the answers.

Serve locally with `python -m http.server 8090 -d mock-sites` (Docker Compose runs the
`mock-sites` service on port 8090).
