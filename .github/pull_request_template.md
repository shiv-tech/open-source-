## Problem and change

Describe the user-visible problem, the smallest reproduction and the result of this change. Link prior discussion if available.

## Verification

List the commands run, outcomes and skipped checks with reasons. For UI changes, include sanitized desktop and mobile evidence from a real local simulation.

## Compatibility and recovery

Describe behavior on old events, stored data and configuration. Identify migrations, rollback steps, additional dependencies and any change in data exposure.

## Review checklist

- [ ] The change preserves read-only monitoring, tenant scope, original measurements and simulated-data labeling.
- [ ] Tests include the changed behavior and a relevant failure or boundary case.
- [ ] No credentials, customer data, private endpoints, equipment commands or external notifications are included.
- [ ] Docs, public schemas, changelog and attribution reflect the change where relevant.
- [ ] I have the right to contribute the included material under the stated terms.
