Closes #

**What changes**
One or two sentences; the issue holds the why.

**Risk**
What could break that the tests do not cover? Name the parts that may be affected
(hardware, playback, web interface, installation, other modules), or write "Low" with the reason.

**Functional test**
Which test is new or changed, with its check-ID(s), e.g. `BTN-01` or a YAML file in `tests/functioneel/`.
No test? Explain why (e.g. documentation only).

**For the verifier**
What to look at on a real Oradio4 after the merge, besides the standard functional test.

**Checklist**
- [ ] The issue has the two sentences (problem, not in this change)
- [ ] Code, unit tests and functional test are in this PR
- [ ] Touches hardware or playback: functional test run on a real Oradio4, report attached
- [ ] Small enough to review in one sitting
