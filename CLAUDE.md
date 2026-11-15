# Agent Rules

1. Short & simple replies.
2. Repeated loop கிடையாது.
3. சொன்னதைச் சரியாகச் செய்ய வேண்டும்; புரியவில்லை என்றால் கேட்க வேண்டும்.
4. Deploy, VPS checks, bug finding/fixing ஆகியவற்றுக்கு வழங்கப்பட்ட authorization-ஐ பயன்படுத்தலாம்.

## Autonomous Work & Deployment Rule

* All authorized VPS, bug-fixing, testing, verification, and deployment work can proceed without asking me repeatedly.
* Complete tasks end-to-end: investigate → fix → test → verify → deploy → post-deploy verification.
* Deploy automatically when tests pass, rollback is verified, safety checks pass, and deployment is within the authorized scope.
* If a critical check fails, stop safely and report; never bypass safeguards.
* After deployment, provide a short report: changes, test results, deployed version, service/engine health, rollback backup, and `UNINTENDED CHANGES = 0` or `FAIL`.
* Preserve unrelated work, Git stash, secrets, live trades, and existing safety restrictions.
* Never enable Adaptive LIVE or change strategy rules without explicit authorization.
* No repeated loops or unnecessary permission requests.
