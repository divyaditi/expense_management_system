# Account and admin Playwright evidence

The browser uses a loopback HTTPS origin so the application's Secure cookies and same-origin checks stay in effect. The launcher uses the backend's existing SQLite test seam and puts the database under `e2e/.tmp/`. Every local scenario reseeds the tables from the approved fixture. The mail adapter uses a controlled transport that captures synthetic messages and never contacts a live provider. These cases do not validate MySQL behavior or inbox delivery.

The release-gate case requires a reviewer to exercise both invitation and recovery with the approved provider in isolated staging. After the review, place a sanitized JSON record at `e2e/.tmp/identity-provider-release-evidence.json` with these fields:

- `environment`: `isolated_staging`.
- `approvals`: the approvals and controls listed in the approved seed's `provider-release-gate.test_harness.requires`.
- `reviewer`, `provider`, and `review_reference`: non-secret identifiers and a reference to the original review evidence.
- `flows`: separate `invitation` and `recovery` arrays, each recording the observations listed in the approved seed's `provider-release-gate.test_harness.required_observations`.
- `fake_provider`: `false`; `sanitized`: `true`.

Do not put credentials, private links, mailbox contents, or unsanitized diagnostics in this record. A missing record fails the gate; passing the artifact check does not perform the staging review. Local recovery timing samples are diagnostic only, not an indistinguishability claim.
