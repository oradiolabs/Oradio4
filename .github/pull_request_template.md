Closes #

**What changes**
One or two sentences; the issue holds the why.

**Experiment** (exp/ branches)
What did the experiment want to find out, and what did it show? Also when the result is negative.

**Risk**
What could break that the tests do not cover? Name the parts that may be affected
(hardware, playback, web interface, installation, other modules), or write "Low" with the reason.

**Tests**
New or changed checks, with their IDs: regression (`tests/simulated_oradio/`, runs on this PR)
and/or functional (`tests/catalogue/<ID>.yaml`, with steps or with code in `tests/real_oradio/`).
No test? Explain why (e.g. documentation only).

**For the verifier**
What to look at after the merge: on a real Oradio4 besides the standard functional test, or, for a change without a functional test (documentation, CI), what to check instead.

**Checklist**
- [ ] The issue states the problem and what is out of scope for this change
- [ ] Code, unit tests and checks are in this PR; the regression test is green
- [ ] Touches hardware or playback: functional test run on a real Oradio4, report attached
- [ ] Small enough to review in one sitting
